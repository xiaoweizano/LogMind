"""用户管理服务（System Admin 专用操作）。"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import security
from app.core.errors import AppError, ErrorCode
from app.models import User
from app.models.enums import GlobalRole, UserStatus
from app.schemas.user import UserCreate, UserUpdate
from app.services.audit.service import write_audit
from app.services.auth.service import get_user_by_email, revoke_all_user_sessions


def create_user(
    db: Session, *, data: UserCreate, actor: User, ip: str | None
) -> User:
    if get_user_by_email(db, data.email) is not None:
        raise AppError(ErrorCode.CONFLICT, "邮箱已被占用")
    policy_error = security.validate_password_policy(data.password)
    if policy_error:
        raise AppError(ErrorCode.VALIDATION_ERROR, policy_error)
    user = User(
        email=data.email.strip().lower(),
        display_name=data.display_name,
        password_hash=security.hash_password(data.password),
        global_role=data.global_role,
        status=UserStatus.ACTIVE,
    )
    db.add(user)
    db.flush()
    write_audit(
        db,
        action="user.created",
        actor_user_id=actor.id,
        resource_type="user",
        resource_id=str(user.id),
        ip_address=ip,
        metadata={"email": user.email, "global_role": user.global_role.value},
    )
    db.commit()
    return user


def update_user(
    db: Session, *, target: User, data: UserUpdate, actor: User, ip: str | None
) -> User:
    """system admin 更新用户；禁止禁用自己、禁止降级最后一名 system admin。"""
    changed: list[str] = []
    if data.display_name is not None and data.display_name != target.display_name:
        target.display_name = data.display_name
        changed.append("display_name")
    if data.global_role is not None and data.global_role != target.global_role:
        if target.id == actor.id:
            raise AppError(ErrorCode.CONFLICT, "不能修改自己的全局角色")
        if (
            target.global_role == GlobalRole.SYSTEM_ADMIN
            and data.global_role == GlobalRole.USER
            and _system_admin_count(db) <= 1
        ):
            raise AppError(ErrorCode.CONFLICT, "至少保留一名系统管理员")
        target.global_role = data.global_role
        changed.append("global_role")
    if data.status is not None and data.status != target.status:
        if target.id == actor.id:
            raise AppError(ErrorCode.CONFLICT, "不能禁用自己")
        target.status = data.status
        changed.append("status")
        if data.status == UserStatus.DISABLED:
            revoke_all_user_sessions(db, user_id=target.id)
    if data.password is not None:
        policy_error = security.validate_password_policy(data.password)
        if policy_error:
            raise AppError(ErrorCode.VALIDATION_ERROR, policy_error)
        target.password_hash = security.hash_password(data.password)
        changed.append("password")
        revoke_all_user_sessions(db, user_id=target.id)
    if not changed:
        raise AppError(ErrorCode.VALIDATION_ERROR, "没有需要更新的字段")
    db.flush()
    write_audit(
        db,
        action="user.updated",
        actor_user_id=actor.id,
        resource_type="user",
        resource_id=str(target.id),
        ip_address=ip,
        metadata={"changed": changed},
    )
    db.commit()
    return target


def list_users(db: Session, *, limit: int, offset: int) -> tuple[list[User], int]:
    total = db.execute(select(func.count()).select_from(User)).scalar_one()
    stmt = select(User).order_by(User.created_at.desc(), User.id.desc()).limit(limit).offset(offset)
    return list(db.execute(stmt).scalars()), total


def get_user(db: Session, user_id: UUID) -> User | None:
    return db.get(User, user_id)


def _system_admin_count(db: Session) -> int:
    return db.execute(
        select(func.count()).select_from(User).where(User.global_role == GlobalRole.SYSTEM_ADMIN)
    ).scalar_one()
