"""用户管理 API（System Admin 专用；自读走 /auth/me）。"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request

from app.api.v1.auth import client_ip
from app.core.errors import AppError, ErrorCode
from app.core.permissions import DbSession, SystemAdmin
from app.models import User
from app.schemas.common import Page, clamp_paging
from app.schemas.user import UserCreate, UserOut, UserUpdate
from app.services.users.service import create_user, get_user, list_users, update_user

router = APIRouter(prefix="/users", tags=["users"], dependencies=[])


def _to_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        global_role=user.global_role,
        status=user.status,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
    )


@router.get("", response_model=Page[UserOut])
def list_all_users(
    db: DbSession,
    admin: SystemAdmin,
    limit: int = 50,
    offset: int = 0,
) -> Page[UserOut]:
    limit_n, offset_n = clamp_paging(limit, offset)
    users, total = list_users(db, limit=limit_n, offset=offset_n)
    return Page(items=[_to_out(u) for u in users], total=total, limit=limit_n, offset=offset_n)


@router.post("", response_model=UserOut, status_code=201)
def create_new_user(
    payload: UserCreate,
    db: DbSession,
    admin: SystemAdmin,
    request: Request,
) -> UserOut:
    user = create_user(db, data=payload, actor=admin, ip=client_ip(request))
    return _to_out(user)


def _get_target_or_404(db: DbSession, user_id: UUID) -> User:
    user = get_user(db, user_id)
    if user is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    return user


@router.get("/{user_id}", response_model=UserOut)
def get_one_user(db: DbSession, admin: SystemAdmin, user_id: UUID) -> UserOut:
    return _to_out(_get_target_or_404(db, user_id))


@router.patch("/{user_id}", response_model=UserOut)
def patch_user(
    payload: UserUpdate,
    db: DbSession,
    admin: SystemAdmin,
    user_id: UUID,
    request: Request,
) -> UserOut:
    target = _get_target_or_404(db, user_id)
    updated = update_user(db, target=target, data=payload, actor=admin, ip=client_ip(request))
    return _to_out(updated)
