"""告警通知：事件 → outbox → Celery 投递 → 重试清扫。

分层：
- plan_notifications：检测事务内调用，按通道订阅/最低严重级匹配，写 outbox 行
  （dedup_key 唯一约束保证同一事件只投一次；flush 时用 savepoint 吞掉重复）。
- enqueue_pending：提交后 best-effort 投递 Celery 任务，broker 故障不影响检测。
- deliver / sweep_pending_notifications：worker 与 scheduler 两条投递路径，
  都调用 deliver_one（统一状态机与重试语义）。
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.detection import Severity
from app.models.notification import (
    DeliveryStatus,
    NotificationChannel,
    NotificationEventType,
    NotificationOutbox,
)
from app.services.notifications.adapters import build_request

logger = logging.getLogger(__name__)

_SEVERITY_ORDER = [s.value for s in reversed(list(Severity))]  # info → critical

# 重试退避（秒）：第 n 次失败后 next_attempt_at = now + 30 * 2^(n-1)，上限 30 分钟
_BACKOFF_BASE_SECONDS = 30
_BACKOFF_MAX_SECONDS = 1800


def severity_at_least(severity: str, minimum: str | None) -> bool:
    """severity 是否达到通道最低门槛（未知值按最低处理）。"""
    if not minimum:
        return True
    try:
        order = [s.value for s in Severity]
        return order.index(severity) <= order.index(minimum)
    except ValueError:
        return True


def build_payload(
    *,
    event_type: str,
    title: str,
    severity: str,
    project_id: UUID,
    project_name: str,
    occurrence_count: int,
    deep_link: str,
    status: str | None = None,
) -> dict[str, Any]:
    """通知载荷：只含聚合信息与深链，绝不携带原始日志正文。"""
    payload: dict[str, Any] = {
        "event_type": event_type,
        "title": title,
        "severity": severity,
        "project_id": str(project_id),
        "project_name": project_name,
        "occurrence_count": occurrence_count,
        "deep_link": deep_link,
        "occurred_at": datetime.now(UTC).isoformat(),
    }
    if status is not None:
        payload["status"] = status
    return payload


def plan_notifications(
    db: Session,
    *,
    project_id: UUID,
    event_type: NotificationEventType,
    resource_id: UUID,
    severity: str,
    payload: dict[str, Any],
    dedup_suffix: str | None = None,
) -> int:
    """为匹配的通道写入 outbox 行（不提交；由调用方事务提交）。

    返回新建行数。dedup_key 冲突（同事件已投递过）静默跳过。
    """
    channels = db.execute(
        select(NotificationChannel).where(
            NotificationChannel.project_id == project_id,
            NotificationChannel.enabled == 1,
        )
    ).scalars().all()
    created = 0
    for channel in channels:
        if event_type.value not in (channel.events or []):
            continue
        if not severity_at_least(severity, channel.min_severity):
            continue
        base_key = f"{event_type.value}:{channel.id}:{resource_id}"
        dedup_key = f"{base_key}:{dedup_suffix}" if dedup_suffix else base_key
        row = NotificationOutbox(
            project_id=project_id,
            channel_id=channel.id,
            event_type=event_type.value,
            dedup_key=dedup_key,
            payload_json=payload,
            status=DeliveryStatus.PENDING,
        )
        try:
            with db.begin_nested():
                db.add(row)
                db.flush()  # 立即触发唯一约束检查（savepoint 内失败只回滚该行）
        except IntegrityError:
            continue  # 已存在（重复检测/重试），不重复投递
        created += 1
    return created


def enqueue_pending(db: Session | None = None, *, limit: int = 200) -> int:
    """把 pending 的 outbox 行投给 Celery（best-effort；失败留给 scheduler 兜底）。"""
    from app.db.postgres import session_scope
    from app.tasks.notification_tasks import deliver_notification

    if not get_settings().dispatch_enabled:
        return 0  # 测试/无 broker 环境：scheduler sweep 兜底
    dispatched = 0
    with session_scope() if db is None else _noop_scope(db) as session:
        rows = session.execute(
            select(NotificationOutbox)
            .where(NotificationOutbox.status == DeliveryStatus.PENDING)
            .order_by(NotificationOutbox.created_at)
            .limit(limit)
        ).scalars().all()
        ids = [str(r.id) for r in rows]
    for outbox_id in ids:
        try:
            deliver_notification.delay(outbox_id)
            dispatched += 1
        except Exception:  # broker 不可用：scheduler sweep 会重试
            logger.warning("enqueue notification failed; scheduler will retry", exc_info=True)
            break
    return dispatched


class _noop_scope:
    """复用调用方 session（不提交）；配合 session_scope 的上下文协议。"""

    def __init__(self, session: Session) -> None:
        self.session = session

    def __enter__(self) -> Session:
        return self.session

    def __exit__(self, *exc: object) -> None:
        return None


_ERROR_FIELDS = ("msg", "message", "error", "errmsg", "errMsg", "error_msg")
_MAX_REMOTE_DETAIL = 120


def _safe_error_summary(resp: Any) -> str:
    """远程错误摘要：只保留状态码与常见的错误字段，避免把整段响应写进 last_error。

    响应体可能包含 URL、令牌或日志片段（会显示在 UI 中），因此：
    - 只尝试解析 JSON 并取少量白名单字段；
    - 提取不到就只留 `HTTP <code>`；
    - 详情截断到 120 字符。
    """
    summary = f"HTTP {resp.status_code}"
    try:
        body = resp.json()
    except Exception:
        return summary
    if not isinstance(body, dict):
        return summary
    detail: Any = None
    for field in _ERROR_FIELDS:
        value = body.get(field)
        if isinstance(value, str) and value.strip():
            detail = value.strip()
            break
        if isinstance(value, dict):
            inner = value.get("message") or value.get("msg")
            if isinstance(inner, str) and inner.strip():
                detail = inner.strip()
                break
    if detail:
        return f"{summary}: {detail[:_MAX_REMOTE_DETAIL]}"
    return summary


def _next_attempt(attempts: int) -> datetime:
    delay = min(_BACKOFF_BASE_SECONDS * (2 ** max(attempts - 1, 0)), _BACKOFF_MAX_SECONDS)
    return datetime.now(UTC) + timedelta(seconds=delay)


def deliver_one(db: Session, outbox_id: UUID) -> str:
    """投递单条 outbox 行，返回终态 sent/pending(重试)/gave_up。

    终态与重试时间落库；异常不外抛（调用方决定日志级别）。
    """
    outbox = db.get(NotificationOutbox, outbox_id)
    if outbox is None or outbox.status in (DeliveryStatus.SENT, DeliveryStatus.GAVE_UP):
        return "skipped"
    channel = db.get(NotificationChannel, outbox.channel_id)
    if channel is None or not channel.enabled:
        outbox.status = DeliveryStatus.GAVE_UP
        outbox.last_error = "通道已删除或停用"
        db.commit()
        return DeliveryStatus.GAVE_UP.value

    settings = get_settings()
    outbox.attempts += 1
    try:
        request = build_request(channel=channel, payload=outbox.payload_json)
        import httpx

        with httpx.Client(
            timeout=settings.notification_timeout_seconds,
            follow_redirects=False,
        ) as client:
            resp = client.send(request)
        if resp.status_code >= 400:
            raise RuntimeError(_safe_error_summary(resp))
    except Exception as exc:
        message = str(exc)[:450]
        outbox.last_error = message
        channel.last_error = message
        if outbox.attempts >= settings.notification_max_attempts:
            outbox.status = DeliveryStatus.GAVE_UP
            db.commit()
            logger.warning("notification gave up after %s attempts: %s",
                           outbox.attempts, message)
            return DeliveryStatus.GAVE_UP.value
        outbox.status = DeliveryStatus.PENDING
        outbox.next_attempt_at = _next_attempt(outbox.attempts)
        db.commit()
        logger.info("notification will retry (#%s): %s", outbox.attempts, message)
        return DeliveryStatus.PENDING.value

    outbox.status = DeliveryStatus.SENT
    outbox.sent_at = datetime.now(UTC)
    outbox.last_error = None
    channel.last_sent_at = outbox.sent_at
    channel.last_error = None
    db.commit()
    return DeliveryStatus.SENT.value


def sweep_pending_notifications(*, limit: int = 100) -> int:
    """scheduler 兜底：重投到期的 pending 行（broker 丢失/worker 崩溃）。"""
    from app.db.postgres import session_scope
    from app.tasks.notification_tasks import deliver_notification

    if not get_settings().dispatch_enabled:
        return 0
    now = datetime.now(UTC)
    with session_scope() as db:
        rows = db.execute(
            select(NotificationOutbox.id)
            .where(
                NotificationOutbox.status == DeliveryStatus.PENDING,
                NotificationOutbox.next_attempt_at <= now,
            )
            .order_by(NotificationOutbox.next_attempt_at)
            .limit(limit)
        ).scalars().all()
        ids = [str(r) for r in rows]
    dispatched = 0
    for outbox_id in ids:
        try:
            deliver_notification.delay(outbox_id)
            dispatched += 1
        except Exception:
            logger.warning("sweep notification dispatch failed", exc_info=True)
            break
    if dispatched:
        logger.info("swept %s pending notifications", dispatched)
    return dispatched
