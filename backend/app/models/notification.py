"""告警通知模型：项目级 Webhook 通道与投递 outbox（V1.1 扩展）。

设计要点（实施计划 §功能1）：
- 通道按项目隔离；secret 以 Fernet 密文存储，接口只出不进。
- 投递走事务性 outbox：检测事务内写行，提交后再投递；scheduler 兜底重试。
- dedup_key 唯一约束保证同一事件（异常组/问题事件）只投递一次。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, str_enum


class NotificationChannelType(StrEnum):
    SLACK = "slack"
    WECOM = "wecom"
    DINGTALK = "dingtalk"
    FEISHU = "feishu"
    CUSTOM = "custom"


class NotificationEventType(StrEnum):
    ANOMALY_GROUP_CREATED = "anomaly_group.created"
    INCIDENT_CREATED = "incident.created"
    INCIDENT_STATUS_CHANGED = "incident.status_changed"


ALL_EVENT_TYPES: tuple[str, ...] = tuple(e.value for e in NotificationEventType)


class DeliveryStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
    GAVE_UP = "gave_up"


class NotificationChannel(Base):
    __tablename__ = "notification_channels"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    channel_type: Mapped[NotificationChannelType] = mapped_column(
        str_enum(NotificationChannelType), nullable=False
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    # Fernet 密文（自定义通道 HMAC 签名密钥 / 钉钉加签密钥）；可为空
    secret_encrypted: Mapped[str] = mapped_column(Text, default="")
    # 订阅的事件类型列表（NotificationEventType 子集）
    events: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    # 最低严重级（None = 全部）
    min_severity: Mapped[str | None] = mapped_column(String(16), nullable=True)
    enabled: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class NotificationOutbox(Base):
    __tablename__ = "notification_outbox"
    __table_args__ = (
        UniqueConstraint("dedup_key", name="uq_notification_outbox_dedup"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), index=True, nullable=False)
    channel_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("notification_channels.id", ondelete="CASCADE"),
        index=True, nullable=False,
    )
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    # 形如 "{event_type}:{channel_id}:{resource_id}"；唯一约束防重复投递
    dedup_key: Mapped[str] = mapped_column(String(200), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[DeliveryStatus] = mapped_column(
        str_enum(DeliveryStatus), default=DeliveryStatus.PENDING, nullable=False
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True, nullable=False
    )
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
