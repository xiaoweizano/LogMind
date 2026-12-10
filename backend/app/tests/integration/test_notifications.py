"""告警通知集成测试：通道 CRUD、SSRF、测试消息、outbox 去重与投递状态机。

外发 HTTP 全部注入假 transport（httpx.MockTransport），不产生真实网络请求。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services.notifications import adapters
from app.tests.integration.conftest import auth_delete, auth_patch, auth_post


class _FakeTransport(httpx.BaseTransport):
    def __init__(self, status: int = 200, body: str = '{"code":0}') -> None:
        self.status = status
        self.body = body
        self.requests: list[httpx.Request] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        request.read()
        self.requests.append(request)
        return httpx.Response(self.status, text=self.body)


@pytest.fixture()
def fake_http(monkeypatch: pytest.MonkeyPatch) -> _FakeTransport:  # type: ignore[no-untyped-def]
    transport = _FakeTransport()
    original_client = httpx.Client

    def _client(*args: Any, **kwargs: Any) -> httpx.Client:
        kwargs["transport"] = transport
        return original_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", _client)
    # 测试环境无外网 DNS：注入解析器。IP 字面量原样返回（保留私网拒绝语义），
    # 域名解析为公网地址；同时缩短连接超时，避免误用真实 Client 时拖慢用例
    from app.ai import ssrf

    def _resolve(host: str) -> list[str]:
        import ipaddress

        try:
            return [str(ipaddress.ip_address(host))]
        except ValueError:
            return ["93.184.216.34"]

    monkeypatch.setattr(ssrf, "resolve_host", _resolve)
    return transport


def _me_project(client: TestClient) -> str:
    me = client.get("/api/v1/auth/me").json()
    return str(me["memberships"][0]["project_id"])


def _create_channel(client: TestClient, project_id: str, **overrides: Any) -> Any:  # type: ignore[no-untyped-def]
    payload: dict[str, Any] = {
        "name": "运维群",
        "channel_type": "custom",
        "url": "https://hooks.example.com/logmind",
        "secret": "s3cret",
        "events": ["anomaly_group.created", "incident.created"],
        "min_severity": None,
        "enabled": True,
    }
    payload.update(overrides)
    return auth_post(client, f"/api/v1/projects/{project_id}/notification-channels", json=payload)


def test_channel_crud_and_secret_never_returned(client: TestClient, admin: dict, fake_http) -> None:  # type: ignore[no-untyped-def]
    project_id = _me_project(client)
    created = _create_channel(client, project_id)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["has_secret"] is True
    assert "secret" not in body and "s3cret" not in created.text
    channel_id = body["id"]

    listed = client.get(f"/api/v1/projects/{project_id}/notification-channels")
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert "s3cret" not in listed.text

    patched = auth_patch(
        client,
        f"/api/v1/projects/{project_id}/notification-channels/{channel_id}",
        json={"name": "运维群-改", "enabled": False},
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "运维群-改"
    assert patched.json()["enabled"] is False

    deleted = auth_delete(
        client, f"/api/v1/projects/{project_id}/notification-channels/{channel_id}"
    )
    assert deleted.status_code == 204
    assert client.get(
        f"/api/v1/projects/{project_id}/notification-channels"
    ).json() == []


def test_channel_requires_project_admin(
    client: TestClient, admin: dict, make_user, make_member, make_client
) -> None:  # type: ignore[no-untyped-def]
    project_id = _me_project(client)
    make_user("analyst-notify@test.local")
    make_member(project_id, "analyst-notify@test.local", role="analyst")
    analyst = make_client()
    auth_post(analyst, "/api/v1/auth/login", json={
        "email": "analyst-notify@test.local", "password": "User-pass-1234",
    })
    resp = auth_post(analyst, f"/api/v1/projects/{project_id}/notification-channels", json={
        "name": "x", "channel_type": "slack", "url": "https://hooks.slack.com/x",
    })
    assert resp.status_code == 403
    # 列表对 analyst 也不可见（项目管理员管理面）
    assert analyst.get(
        f"/api/v1/projects/{project_id}/notification-channels"
    ).status_code == 403


def test_channel_rejects_internal_url(client: TestClient, admin: dict, fake_http) -> None:  # type: ignore[no-untyped-def]
    project_id = _me_project(client)
    resp = _create_channel(client, project_id, url="https://127.0.0.1/hook")
    assert resp.status_code == 422
    resp2 = _create_channel(client, project_id, url="http://hooks.example.com/x")
    assert resp2.status_code == 422  # 云端必须 https


def test_test_message_sends_and_audits(client: TestClient, admin: dict, fake_http) -> None:  # type: ignore[no-untyped-def]
    project_id = _me_project(client)
    channel_id = _create_channel(client, project_id).json()["id"]
    resp = auth_post(
        client, f"/api/v1/projects/{project_id}/notification-channels/{channel_id}/test"
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert len(fake_http.requests) == 1
    req = fake_http.requests[0]
    assert req.headers["X-LogMind-Signature"]
    assert req.headers["X-LogMind-Timestamp"]
    audit = client.get("/api/v1/audit-logs", params={"action": "webhook.tested"})
    assert audit.json()["total"] >= 1


def test_test_message_reports_failure(client: TestClient, admin: dict, fake_http) -> None:  # type: ignore[no-untyped-def]
    fake_http.status = 500
    project_id = _me_project(client)
    channel_id = _create_channel(client, project_id).json()["id"]
    resp = auth_post(
        client, f"/api/v1/projects/{project_id}/notification-channels/{channel_id}/test"
    )
    assert resp.status_code == 200
    assert resp.json()["ok"] is False
    assert "500" in resp.json()["error"]


def test_detection_creates_deduped_outbox(
    client: TestClient, admin: dict, fake_http
) -> None:  # type: ignore[no-untyped-def]
    """新建异常组时写 outbox；重复检测（同 fingerprint）不重复写。"""
    from sqlalchemy import select

    from app.db.postgres import session_scope
    from app.detection.service import analyze_events
    from app.models import AnomalyGroup, NotificationOutbox
    from app.models.notification import NotificationEventType

    project_id = _me_project(client)
    _create_channel(client, project_id)  # 订阅 anomaly_group.created
    event = {
        "event_id": "evt-notify-1",
        "event_time": datetime.now(UTC),
        "level": "ERROR",
        "message": "payment timeout",
        "service": "pay",
        "host": "web01",
    }
    with session_scope() as db:
        analyze_events(db, project_id=project_id, source_id=None, events=[event])  # type: ignore[arg-type]
    with session_scope() as db:
        group = db.execute(
            select(AnomalyGroup).where(AnomalyGroup.project_id == project_id)
        ).scalars().first()
        assert group is not None
        rows = db.execute(select(NotificationOutbox)).scalars().all()
        assert len(rows) == 1
        assert rows[0].event_type == NotificationEventType.ANOMALY_GROUP_CREATED.value
        assert rows[0].dedup_key.endswith(str(group.id))
    # 第二次同样事件 → 只更新组计数，不新增 outbox
    with session_scope() as db:
        analyze_events(db, project_id=project_id, source_id=None, events=[event])  # type: ignore[arg-type]
    with session_scope() as db:
        rows = db.execute(select(NotificationOutbox)).scalars().all()
        assert len(rows) == 1


def test_no_channel_no_outbox(client: TestClient, admin: dict) -> None:
    from sqlalchemy import select

    from app.db.postgres import session_scope
    from app.detection.service import analyze_events
    from app.models import NotificationOutbox

    project_id = _me_project(client)
    event = {
        "event_id": "evt-notify-2",
        "event_time": datetime.now(UTC),
        "level": "ERROR",
        "message": "disk full",
        "service": "db",
        "host": "db01",
    }
    with session_scope() as db:
        analyze_events(db, project_id=project_id, source_id=None, events=[event])  # type: ignore[arg-type]
    with session_scope() as db:
        assert db.execute(select(NotificationOutbox)).scalars().all() == []


def test_min_severity_filters_outbox(
    client: TestClient, admin: dict, fake_http
) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy import select

    from app.db.postgres import session_scope
    from app.detection.service import analyze_events
    from app.models import NotificationOutbox

    project_id = _me_project(client)
    _create_channel(client, project_id, min_severity="critical")
    event = {  # WARNING → 模板组 medium，低于 critical 门槛
        "event_id": "evt-notify-3",
        "event_time": datetime.now(UTC),
        "level": "WARNING",
        "message": "slow response",
        "service": "api",
        "host": "web02",
    }
    with session_scope() as db:
        analyze_events(db, project_id=project_id, source_id=None, events=[event])  # type: ignore[arg-type]
    with session_scope() as db:
        assert db.execute(select(NotificationOutbox)).scalars().all() == []


def test_delivery_state_machine(client: TestClient, admin: dict, fake_http) -> None:  # type: ignore[no-untyped-def]
    """投递成功置 sent；失败累计 attempts 并按退避重试，超过上限 gave_up。"""
    from sqlalchemy import select

    from app.core.config import get_settings
    from app.db.postgres import session_scope
    from app.models import NotificationChannel, NotificationOutbox
    from app.models.notification import (
        DeliveryStatus,
        NotificationEventType,
    )
    from app.services.notifications.service import build_payload, deliver_one

    project_id = _me_project(client)
    channel_id = _create_channel(client, project_id).json()["id"]
    payload = build_payload(
        event_type=NotificationEventType.ANOMALY_GROUP_CREATED.value,
        title="t", severity="high", project_id=project_id,  # type: ignore[arg-type]
        project_name="p", occurrence_count=1, deep_link="/anomalies",
    )
    with session_scope() as db:
        channel = db.get(NotificationChannel, channel_id)
        row = NotificationOutbox(
            project_id=project_id,
            channel_id=channel.id,  # type: ignore[union-attr]
            event_type=NotificationEventType.ANOMALY_GROUP_CREATED.value,
            dedup_key="manual:1",
            payload_json=payload,
        )
        db.add(row)
        db.flush()
        row_id = row.id

    # 成功
    with session_scope() as db:
        assert deliver_one(db, row_id) == DeliveryStatus.SENT.value
    with session_scope() as db:
        row = db.get(NotificationOutbox, row_id)
        assert row.status == DeliveryStatus.SENT and row.sent_at is not None  # type: ignore[union-attr]

    # 失败 → 重试
    fake_http.status = 502
    with session_scope() as db:
        assert deliver_one(db, row_id) == "skipped"  # 已 sent，不再投递
    with session_scope() as db:
        row = db.get(NotificationOutbox, row_id)
        row.status = DeliveryStatus.PENDING  # type: ignore[union-attr]
        row.sent_at = None  # type: ignore[union-attr]
        row.attempts = 0  # type: ignore[union-attr]
        db.commit()
    attempts_cap = get_settings().notification_max_attempts
    with session_scope() as db:
        assert deliver_one(db, row_id) == DeliveryStatus.PENDING.value
    with session_scope() as db:
        row = db.get(NotificationOutbox, row_id)
        assert row.attempts == 1  # type: ignore[union-attr]
        assert row.last_error and "502" in row.last_error  # type: ignore[union-attr]
        row.attempts = attempts_cap  # type: ignore[union-attr]
        db.commit()
    with session_scope() as db:
        assert deliver_one(db, row_id) == DeliveryStatus.GAVE_UP.value
    with session_scope() as db:
        row = db.get(NotificationOutbox, row_id)
        assert row.status == DeliveryStatus.GAVE_UP  # type: ignore[union-attr]
        channel = db.get(NotificationChannel, channel_id)
        assert channel.last_error  # type: ignore[union-attr]

    rows = select(NotificationOutbox)
    assert rows is not None


def test_deliveries_listing(client: TestClient, admin: dict, fake_http) -> None:  # type: ignore[no-untyped-def]
    project_id = _me_project(client)
    channel_id = _create_channel(client, project_id).json()["id"]
    resp = client.get(
        f"/api/v1/projects/{project_id}/notification-deliveries",
        params={"status": "pending"},
    )
    assert resp.status_code == 200
    assert "items" in resp.json()
    assert channel_id


def test_adapters_build_platform_payloads() -> None:
    from app.models.notification import NotificationChannel, NotificationChannelType
    from app.services.notifications.crypto import encrypt_secret

    payload = {
        "event_type": "anomaly_group.created",
        "title": "DB timeout spike",
        "severity": "high",
        "project_name": "支付",
        "occurrence_count": 3,
        "deep_link": "https://logmind.local/anomalies?group=1",
    }
    for ctype in NotificationChannelType:
        channel = NotificationChannel(
            name="t", channel_type=ctype, url="https://hooks.example.com/x",
            secret_encrypted=encrypt_secret("key"), events=[],
        )
        request = adapters.build_request(channel=channel, payload=payload)
        assert request.method == "POST"
        body = json.loads(request.content) if request.content else None
        assert body is not None
        text = json.dumps(body, ensure_ascii=False)
        assert "DB timeout spike" in text
        assert "原始" not in text  # 不带日志正文
    # 钉钉加签参数
    channel = NotificationChannel(
        name="t", channel_type=NotificationChannelType.DINGTALK,
        url="https://oapi.dingtalk.com/robot/send?access_token=x",
        secret_encrypted=encrypt_secret("SEC123"), events=[],
    )
    request = adapters.build_request(channel=channel, payload=payload)
    assert "timestamp=" in str(request.url) and "sign=" in str(request.url)


def test_adapter_signature_matches_documentation() -> None:
    secret, timestamp, body = "s3cret", "1700000000", b'{"a":1}'
    import hashlib
    import hmac

    expected = hmac.new(
        secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256
    ).hexdigest()
    assert adapters.sign_custom(secret, timestamp, body) == expected
