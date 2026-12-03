"""文件与上传相关 schema（Phase 3）。"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class UploadInitRequest(BaseModel):
    original_name: str = Field(min_length=1, max_length=255)
    total_size: int = Field(ge=0)


class UploadInitResponse(BaseModel):
    upload_id: UUID
    part_size: int
    received_parts: list[int]


class UploadStatusResponse(BaseModel):
    upload_id: UUID
    source_id: UUID
    status: str
    original_name: str
    total_size: int
    part_size: int
    received_parts: list[int]
    completed_at: datetime | None


class UploadCompleteRequest(BaseModel):
    parts: list[int] = Field(min_length=1)


class FileOut(BaseModel):
    id: UUID
    project_id: UUID
    source_id: UUID
    original_name: str
    size_bytes: int
    sha256: str
    status: str
    created_at: datetime


class UploadCompleteResponse(BaseModel):
    files: list[FileOut]
    duplicate: bool


class TaskOut(BaseModel):
    id: UUID
    project_id: UUID
    source_id: UUID
    log_file_id: UUID
    status: str
    bytes_total: int
    bytes_processed: int
    events_parsed: int
    events_written: int
    parse_errors: int
    current_stage: str | None
    error_code: str | None
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
