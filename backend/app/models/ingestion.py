"""批次与 checkpoint 模型（ARCHITECTURE.md §5.1 / ADR-0003）。"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import BigInteger, DateTime, ForeignKey, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class BatchStatus(StrEnum):
    PENDING = "pending"
    CH_COMMITTED = "ch_committed"
    OS_COMMITTED = "os_committed"
    OS_SKIPPED = "os_skipped"
    COMMITTED = "committed"
    FAILED = "failed"


class TaskBatch(Base):
    """每个写入批次的落账记录；offset 只在 committed 后推进。"""

    __tablename__ = "task_batches"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("ingestion_tasks.id"), index=True, nullable=False
    )
    batch_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    byte_start: Mapped[int] = mapped_column(BigInteger, nullable=False)
    byte_end: Mapped[int] = mapped_column(BigInteger, nullable=False)
    events_count: Mapped[int] = mapped_column(BigInteger, default=0)
    status: Mapped[BatchStatus] = mapped_column(
        String(32), default=BatchStatus.PENDING.value, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TaskCheckpoint(Base):
    """任务级断点：仅记录已 committed 的批次边界。"""

    __tablename__ = "task_checkpoints"

    task_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("ingestion_tasks.id"), primary_key=True
    )
    file_generation_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    committed_offset: Mapped[int] = mapped_column(BigInteger, default=0)
    committed_batch_seq: Mapped[int] = mapped_column(BigInteger, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
