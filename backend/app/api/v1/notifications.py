"""告警通知 API：通道 CRUD、测试消息、投递记录（项目管理员）。"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field, field_validator

from app.api.v1.auth import client_ip
from app.core.errors import AppError, ErrorCode
from app.core.permissions import (
    DbSession,
    ProjectContext,
    require_project_role,
)
from app.models.detection import Severity
from app.models.enums import ProjectRole
from app.models.notification import (
    DeliveryStatus,
    NotificationChannel,
    NotificationChannelType,
    NotificationEventType,
    NotificationOutbox,
)
from app.services.audit.service import write_audit
from app.services.notifications.adapters import build_request
from app.services.notifications.crypto import encrypt_secret
from app.services.notifications.service import build_payload

router = APIRouter(tags=["notifications"])

ProjectAdminCtx = Annotated[
    ProjectContext, Depends(require_project_role(ProjectRole.PROJECT_ADMIN))
]

_MIN_SEVERITIES = {s.value for s in Severity}


class ChannelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    channel_type: NotificationChannelType
    url: str = Field(min_length=1, max_length=2000)
    secret: str = Field(default="", max_length=500)
    events: list[NotificationEventType] = Field(default_factory=list)
    min_severity: str | None = None
    enabled: bool = True

    @field_validator("events")
    @classmethod
    def _non_empty_events(cls, value: list[NotificationEventType]) -> list[NotificationEventType]:
        if not value:
            return [NotificationEventType.ANOMALY_GROUP_CREATED]
        return value

    @field_validator("min_severity")
    @classmethod
    def _valid_severity(cls, value: str | None) -> str | None:
        if value is not None and value not in _MIN_SEVERITIES:
            raise ValueError(f"min_severity 必须是 {sorted(_MIN_SEVERITIES)} 之一")
        return value


class ChannelUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    url: str | None = Field(default=None, min_length=1, max_length=2000)
    secret: str | None = Field(default=None, max_length=500)
    events: list[NotificationEventType] | None = None
    min_severity: str | None = None
    enabled: bool | None = None


def _validate_outbound_url(url: str) -> str:
    """Webhook URL 的 SSRF 校验（与 AI Provider 同规则：https、80/443、拒绝内网）。"""
    from app.ai.ssrf import validate_provider_base_url

    try:
        return validate_provider_base_url(url, is_local=False)
    except AppError as exc:
        raise AppError(
            ErrorCode.VALIDATION_ERROR, f"Webhook URL 不合规：{exc.message}"
        ) from exc


def _channel_out(channel: NotificationChannel) -> dict[str, Any]:
    return {
        "id": str(channel.id),
        "project_id": str(channel.project_id),
        "name": channel.name,
        "channel_type": channel.channel_type.value,
        "url": channel.url,
        "has_secret": bool(channel.secret_encrypted),
        "events": list(channel.events or []),
        "min_severity": channel.min_severity,
        "enabled": bool(channel.enabled),
        "last_sent_at": channel.last_sent_at.isoformat() if channel.last_sent_at else None,
        "last_error": channel.last_error,
        "created_at": channel.created_at.isoformat(),
    }


def _channel_or_404(db: DbSession, project_id: UUID, channel_id: UUID) -> NotificationChannel:
    channel = db.get(NotificationChannel, channel_id)
    if channel is None or channel.project_id != project_id:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    return channel


@router.get("/projects/{project_id}/notification-channels")
def list_channels(project_id: UUID, ctx: ProjectAdminCtx, db: DbSession) -> list[dict[str, Any]]:
    from sqlalchemy import select

    rows = db.execute(
        select(NotificationChannel)
        .where(NotificationChannel.project_id == project_id)
        .order_by(NotificationChannel.created_at)
    ).scalars().all()
    return [_channel_out(c) for c in rows]


@router.post("/projects/{project_id}/notification-channels", status_code=201)
def create_channel(
    project_id: UUID,
    payload: ChannelCreate,
    ctx: ProjectAdminCtx,
    db: DbSession,
    request: Request,
) -> dict[str, Any]:
    url = _validate_outbound_url(payload.url)
    channel = NotificationChannel(
        project_id=project_id,
        name=payload.name,
        channel_type=payload.channel_type,
        url=url,
        secret_encrypted=encrypt_secret(payload.secret),
        events=[e.value for e in payload.events],
        min_severity=payload.min_severity,
        enabled=1 if payload.enabled else 0,
        created_by=ctx.user.id,
    )
    db.add(channel)
    db.flush()
    write_audit(
        db,
        action="webhook.created",
        actor_user_id=ctx.user.id,
        project_id=project_id,
        resource_type="notification_channel",
        resource_id=str(channel.id),
        ip_address=client_ip(request),
        metadata={"name": channel.name, "type": channel.channel_type.value},
    )
    db.commit()
    return _channel_out(channel)


@router.patch("/projects/{project_id}/notification-channels/{channel_id}")
def update_channel(
    project_id: UUID,
    channel_id: UUID,
    payload: ChannelUpdate,
    ctx: ProjectAdminCtx,
    db: DbSession,
    request: Request,
) -> dict[str, Any]:
    channel = _channel_or_404(db, project_id, channel_id)
    if payload.name is not None:
        channel.name = payload.name
    if payload.url is not None:
        channel.url = _validate_outbound_url(payload.url)
    if payload.secret is not None:
        channel.secret_encrypted = encrypt_secret(payload.secret)
    if payload.events is not None:
        if not payload.events:
            raise AppError(ErrorCode.VALIDATION_ERROR, "至少订阅一个事件类型")
        channel.events = [e.value for e in payload.events]
    if payload.min_severity is not None:
        if payload.min_severity not in _MIN_SEVERITIES:
            raise AppError(ErrorCode.VALIDATION_ERROR, "min_severity 无效")
        channel.min_severity = payload.min_severity
    if payload.enabled is not None:
        channel.enabled = 1 if payload.enabled else 0
    write_audit(
        db,
        action="webhook.updated",
        actor_user_id=ctx.user.id,
        project_id=project_id,
        resource_type="notification_channel",
        resource_id=str(channel.id),
        ip_address=client_ip(request),
        metadata={"name": channel.name, "enabled": bool(channel.enabled)},
    )
    db.commit()
    return _channel_out(channel)


@router.delete("/projects/{project_id}/notification-channels/{channel_id}", status_code=204)
def delete_channel(
    project_id: UUID,
    channel_id: UUID,
    ctx: ProjectAdminCtx,
    db: DbSession,
    request: Request,
) -> None:
    channel = _channel_or_404(db, project_id, channel_id)
    write_audit(
        db,
        action="webhook.deleted",
        actor_user_id=ctx.user.id,
        project_id=project_id,
        resource_type="notification_channel",
        resource_id=str(channel.id),
        ip_address=client_ip(request),
        metadata={"name": channel.name},
    )
    db.delete(channel)
    db.commit()


@router.post("/projects/{project_id}/notification-channels/{channel_id}/test")
def test_channel(
    project_id: UUID,
    channel_id: UUID,
    ctx: ProjectAdminCtx,
    db: DbSession,
    request: Request,
) -> dict[str, Any]:
    """发送一条测试消息并同步返回投递结果（不写 outbox，便于即时反馈）。"""
    import httpx

    channel = _channel_or_404(db, project_id, channel_id)
    payload = build_payload(
        event_type=NotificationEventType.ANOMALY_GROUP_CREATED.value,
        title="LogMind 测试通知：通道配置正常",
        severity="info",
        project_id=project_id,
        project_name=ctx.project.name,
        occurrence_count=0,
        deep_link="/",
    )
    from app.core.config import get_settings

    ok = False
    error: str | None = None
    try:
        outbound = build_request(channel=channel, payload=payload)
        with httpx.Client(
            timeout=get_settings().notification_timeout_seconds,
            follow_redirects=False,
        ) as client:
            resp = client.send(outbound)
        ok = resp.status_code < 400
        if not ok:
            error = f"HTTP {resp.status_code}: {resp.text[:180]}"
    except Exception as exc:
        error = str(exc)[:450]
    write_audit(
        db,
        action="webhook.tested",
        outcome="success" if ok else "failed",
        actor_user_id=ctx.user.id,
        project_id=project_id,
        resource_type="notification_channel",
        resource_id=str(channel.id),
        ip_address=client_ip(request),
        metadata={"ok": ok},
    )
    db.commit()
    return {"ok": ok, "error": error}


@router.get("/projects/{project_id}/notification-deliveries")
def list_deliveries(
    project_id: UUID,
    ctx: ProjectAdminCtx,
    db: DbSession,
    status: Annotated[str | None, Query()] = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    from sqlalchemy import func, select

    query = select(NotificationOutbox).where(NotificationOutbox.project_id == project_id)
    if status is not None:
        if status not in {s.value for s in DeliveryStatus}:
            raise AppError(ErrorCode.VALIDATION_ERROR, "状态过滤值无效")
        query = query.where(NotificationOutbox.status == DeliveryStatus(status))
    total = db.execute(
        select(func.count()).select_from(query.subquery())
    ).scalar_one()
    rows = db.execute(
        query.order_by(NotificationOutbox.created_at.desc())
        .limit(min(limit, 100))
        .offset(max(offset, 0))
    ).scalars().all()
    return {
        "total": total,
        "items": [
            {
                "id": str(r.id),
                "channel_id": str(r.channel_id),
                "event_type": r.event_type,
                "status": r.status.value,
                "attempts": r.attempts,
                "last_error": r.last_error,
                "created_at": r.created_at.isoformat(),
                "sent_at": r.sent_at.isoformat() if r.sent_at else None,
            }
            for r in rows
        ],
    }


