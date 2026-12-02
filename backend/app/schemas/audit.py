"""审计日志 schema。"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel


class AuditOut(BaseModel):
    id: UUID
    actor_user_id: UUID | None
    project_id: UUID | None
    action: str
    resource_type: str | None
    resource_id: str | None
    outcome: str
    ip_address: str | None
    metadata_json: dict[str, Any]
    created_at: datetime
