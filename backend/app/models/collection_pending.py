"""采集未闭合事件的跨批次暂存（V1.1：堆栈跨采集批次续接）。

logrotate 常在堆栈中途轮转；同一文件的下一次采集必须接着上一批未闭合的
堆栈行，否则一个异常会被拆成两个事件。暂存在 PostgreSQL（任务事实来源），
键 = (source_id, file_name, generation)。
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Integer, String, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class CollectionPendingBlock(Base):
    __tablename__ = "collection_pending_blocks"

    source_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("data_sources.id"), primary_key=True
    )
    file_name: Mapped[str] = mapped_column(String(255), primary_key=True)
    generation: Mapped[int] = mapped_column(Integer, primary_key=True)
    lines_json: Mapped[list] = mapped_column(JSONB, default=list)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
