"""日志检索 schema。"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    query: str = Field(default="", max_length=1024)
    level: str | None = None
    service: str | None = None
    host: str | None = None
    logger: str | None = None
    trace_id: str | None = None
    source_id: UUID | None = None
    file_id: UUID | None = None
    time_start: datetime
    time_end: datetime
    limit: int = Field(default=50, ge=1, le=500)
    cursor: str | None = None


class ExportRequest(BaseModel):
    """检索结果导出：复用搜索条件，不接受分页字段（服务端按页循环）。"""

    query: str = Field(default="", max_length=1024)
    level: str | None = None
    service: str | None = None
    host: str | None = None
    logger: str | None = None
    trace_id: str | None = None
    source_id: UUID | None = None
    file_id: UUID | None = None
    time_start: datetime
    time_end: datetime
    format: Literal["csv", "jsonl"] = "csv"
