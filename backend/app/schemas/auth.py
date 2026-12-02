"""认证相关 schema。"""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field

from app.models.enums import ProjectRole
from app.schemas.common import EmailAddress


class LoginRequest(BaseModel):
    email: EmailAddress
    password: str = Field(min_length=1, max_length=200)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=1, max_length=200)


class MembershipOut(BaseModel):
    project_id: UUID
    project_name: str
    role: ProjectRole


class MeResponse(BaseModel):
    id: UUID
    email: str
    display_name: str
    global_role: str
    status: str
    memberships: list[MembershipOut]
