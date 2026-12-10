"""平台适配器：统一载荷 → 各平台消息体与 httpx 请求。

各平台要点：
- Slack：Block Kit，颜色按严重级；可选签名（Slack 自定义签名不在标准内，此处不签名）。
- 企业微信：markdown 消息；机器人 webhook 无签名。
- 钉钉：markdown 消息；启用加签时 sign = base64(HMAC-SHA256(key=secret, timestamp+"\n"+secret))。
- 飞书：interactive 卡片。
- 自定义：POST JSON 原始载荷；secret 存在时附 X-LogMind-Timestamp 与
  X-LogMind-Signature = hex(HMAC-SHA256(secret, timestamp + "." + body))。
消息体只含标题/严重级/项目/次数/深链，不携带原始日志。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any

import httpx

from app.models.notification import NotificationChannel, NotificationChannelType
from app.services.notifications.crypto import decrypt_secret

_SEVERITY_LABEL = {
    "critical": "严重",
    "high": "高",
    "medium": "中",
    "low": "低",
    "info": "提示",
}
_SEVERITY_COLOR = {
    "critical": "#c0392b",
    "high": "#e67e22",
    "medium": "#f1c40f",
    "low": "#3498db",
    "info": "#95a5a6",
}


def _label(severity: str) -> str:
    return _SEVERITY_LABEL.get(severity, severity)


def _color(severity: str) -> str:
    return _SEVERITY_COLOR.get(severity, "#95a5a6")


_STATUS_LABELS = {
    "open": "重新打开",
    "acknowledged": "已确认",
    "resolved": "已解决",
    "ignored": "已忽略",
}


def _status_text(payload: dict[str, Any]) -> str:
    status = payload.get("status")
    if not status:
        return ""
    return f"\n状态：{_STATUS_LABELS.get(str(status), str(status))}"


def _summary_text(payload: dict[str, Any]) -> str:
    return (
        f"[{_label(payload.get('severity', ''))}] {payload.get('title', '')}"
        f"\n项目：{payload.get('project_name', '')}"
        f"\n次数：{payload.get('occurrence_count', 0)}"
        f"{_status_text(payload)}"
        f"\n查看：{payload.get('deep_link', '')}"
    )


def _slack_body(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "attachments": [
            {
                "color": _color(payload.get("severity", "")),
                "title": payload.get("title", ""),
                "fields": [
                    {"title": "严重级", "value": _label(payload.get("severity", "")),
                     "short": True},
                    {"title": "项目", "value": payload.get("project_name", ""), "short": True},
                    {"title": "次数", "value": str(payload.get("occurrence_count", 0)),
                     "short": True},
                    *(
                        [{"title": "状态",
                           "value": _STATUS_LABELS.get(str(payload["status"]),
                                                     str(payload["status"])),
                           "short": True}]
                        if payload.get("status") else []
                    ),
                ],
                "actions": [
                    {"type": "button", "text": "在 LogMind 中查看",
                     "url": payload.get("deep_link", "")}
                ],
            }
        ]
    }


def _wecom_body(payload: dict[str, Any]) -> dict[str, Any]:
    status_line = ""
    if payload.get("status"):
        label = _STATUS_LABELS.get(str(payload["status"]), str(payload["status"]))
        status_line = f"\n> 状态：{label}"
    content = (
        f"**{_label(payload.get('severity', ''))} · {payload.get('title', '')}**\n"
        f"> 项目：{payload.get('project_name', '')}\n"
        f"> 次数：{payload.get('occurrence_count', 0)}{status_line}\n"
        f"> [查看详情]({payload.get('deep_link', '')})"
    )
    return {"msgtype": "markdown", "markdown": {"content": content}}


def _dingtalk_request(channel: NotificationChannel, payload: dict[str, Any]) -> httpx.Request:
    url = channel.url
    secret = decrypt_secret(channel.secret_encrypted)
    if secret:
        timestamp = str(int(time.time() * 1000))
        string_to_sign = f"{timestamp}\n{secret}"
        digest = hmac.new(
            secret.encode(), string_to_sign.encode(), hashlib.sha256
        ).digest()
        sign = base64.b64encode(digest).decode()
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}timestamp={timestamp}&sign={sign}"
    body = {
        "msgtype": "markdown",
        "markdown": {
            "title": payload.get("title", ""),
            "text": _summary_text(payload).replace("\n", "\n\n"),
        },
    }
    return httpx.Request("POST", url, json=body)


def _feishu_body(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {"tag": "plain_text", "content": payload.get("title", "")},
                "template": (
                    "red" if payload.get("severity") in ("critical", "high") else "orange"
                ),
            },
            "elements": [
                {"tag": "div", "text": {"tag": "lark_md",
                 "content": _summary_text(payload).replace("\n", " \n")}},
            ],
        },
    }


def build_request(
    *, channel: NotificationChannel, payload: dict[str, Any]
) -> httpx.Request:
    """按通道类型构造出站请求（URL 已在创建/更新时做过 SSRF 校验）。"""
    channel_type = channel.channel_type
    if channel_type == NotificationChannelType.DINGTALK:
        return _dingtalk_request(channel, payload)
    if channel_type == NotificationChannelType.SLACK:
        body: dict[str, Any] = _slack_body(payload)
    elif channel_type == NotificationChannelType.WECOM:
        body = _wecom_body(payload)
    elif channel_type == NotificationChannelType.FEISHU:
        body = _feishu_body(payload)
    else:  # custom
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        headers = {"Content-Type": "application/json"}
        secret = decrypt_secret(channel.secret_encrypted)
        if secret:
            timestamp = str(int(time.time()))
            signature = hmac.new(
                secret.encode(), timestamp.encode() + b"." + raw, hashlib.sha256
            ).hexdigest()
            headers["X-LogMind-Timestamp"] = timestamp
            headers["X-LogMind-Signature"] = signature
        return httpx.Request("POST", channel.url, content=raw, headers=headers)
    return httpx.Request("POST", channel.url, json=body)


def sign_custom(secret: str, timestamp: str, body: bytes) -> str:
    """自定义通道签名（导出供文档/测试复用）。"""
    return hmac.new(
        secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256
    ).hexdigest()
