"""项目与成员 schema。"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.models.enums import ProjectRole, ProjectStatus
from app.schemas.common import EmailAddress


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=500)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)


class ProjectOut(BaseModel):
    id: UUID
    name: str
    description: str
    status: ProjectStatus
    created_at: datetime
    updated_at: datetime


class ProjectDetailOut(ProjectOut):
    my_role: ProjectRole | None = None
    member_count: int = 0


class MemberAdd(BaseModel):
    email: EmailAddress | None = None
    user_id: UUID | None = None
    role: ProjectRole

    @model_validator(mode="after")
    def _require_identifier(self) -> MemberAdd:
        if not self.email and not self.user_id:
            raise ValueError("email 或 user_id 至少提供一个")
        return self


class MemberOut(BaseModel):
    user_id: UUID
    email: str
    display_name: str
    role: ProjectRole
    added_at: datetime
