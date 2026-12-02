"""报告模型（DATA_MODEL.md / PRODUCT_SPEC §5.8）。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import JSON, DateTime, ForeignKey, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Report(Base):
    __tablename__ = "reports"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(200))
    report_type: Mapped[str] = mapped_column(String(50), default="window_summary")
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    params_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    data_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    file_paths: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # fmt → storage_key
    status: Mapped[str] = mapped_column(String(32), default="ready")
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
