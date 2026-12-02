"""用户管理 schema。"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.enums import GlobalRole, UserStatus
from app.schemas.common import EmailAddress


class UserCreate(BaseModel):
    email: EmailAddress
    display_name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)
    global_role: GlobalRole = GlobalRole.USER


class UserUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    status: UserStatus | None = None
    password: str | None = Field(default=None, min_length=1, max_length=200)
    global_role: GlobalRole | None = None


class UserOut(BaseModel):
    id: UUID
    email: str
    display_name: str
    global_role: GlobalRole
    status: UserStatus
    created_at: datetime
    last_login_at: datetime | None
