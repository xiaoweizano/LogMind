"""权限核心：认证、会话校验、CSRF 与项目角色依赖（默认拒绝）。

角色模型（PRODUCT_SPEC.md §3）：
- 全局：system_admin / user（users.global_role）
- 项目：viewer < analyst < project_admin（project_members.role）
规则：
- 非成员访问项目资源 → 404（不泄露资源存在性，ACCEPTANCE §2）；
- 成员但角色不足 → 403；
- system_admin 拥有全部项目的等价 project_admin 权限。
CSRF（ADR-0004）：状态变更请求的 X-CSRF-Token 头必须等于 HttpOnly 之外的
logmind_csrf cookie 值（带服务端签名），且其摘要与会话记录绑定。
"""

from __future__ import annotations

import hmac as hmac_module
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorCode
from app.core.security import CSRF_COOKIE, CSRF_HEADER, csrf_value_from_cookie
from app.db.postgres import get_session
from app.models import AuthSession, Project, ProjectMember, User
from app.models.enums import GlobalRole, ProjectRole, ProjectStatus, UserStatus

logger = logging.getLogger(__name__)

_ROLE_RANK: dict[ProjectRole, int] = {
    ProjectRole.VIEWER: 0,
    ProjectRole.ANALYST: 1,
    ProjectRole.PROJECT_ADMIN: 2,
}

_STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


@dataclass
class ProjectContext:
    """权限校验通过后的项目上下文（避免路由内重复查询）。"""

    project: Project
    user: User
    role: ProjectRole
    is_system_admin: bool
    event: Any | None = None  # 资源级端点附带的事件对象（logs 路由使用）


def rank_of(role: ProjectRole) -> int:
    return _ROLE_RANK[role]


def utc_now() -> datetime:
    return datetime.now(UTC)


def hmac_compare(a: str, b: str) -> bool:
    return hmac_module.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _resolve_session(
    request: Request, db: Session, settings: Settings
) -> tuple[AuthSession, User] | None:
    """从 cookie 解析会话；滑动续期（不超过绝对上限）在此完成。"""
    token = request.cookies.get(security.SESSION_COOKIE)
    if not token:
        return None
    token_hash = security.hash_token(token)
    auth_session = db.execute(
        select(AuthSession).where(AuthSession.token_hash == token_hash)
    ).scalar_one_or_none()
    if auth_session is None:
        return None
    now = utc_now()
    if _aware(auth_session.expires_at) <= now:
        return None
    user = db.get(User, auth_session.user_id)
    if user is None or user.status != UserStatus.ACTIVE:
        return None
    sliding_expiry = now + timedelta(seconds=settings.session_sliding_seconds)
    absolute_expiry = _aware(auth_session.created_at) + timedelta(
        seconds=settings.session_absolute_seconds
    )
    auth_session.last_active_at = now
    auth_session.expires_at = min(sliding_expiry, absolute_expiry)
    return auth_session, user


def _verify_csrf_for_request(request: Request, auth_session: AuthSession) -> None:
    """状态变更请求的 CSRF 校验。

    协议：cookie 值为 `token.签名`（可读）；`X-CSRF-Token` 头必须携带与 cookie
    完全一致的值；token 须通过服务端签名校验，且其摘要与会话记录绑定。
    """
    if request.method not in _STATE_CHANGING_METHODS:
        return
    cookie_value = request.cookies.get(CSRF_COOKIE)
    token = csrf_value_from_cookie(cookie_value)
    header_value = request.headers.get(CSRF_HEADER)
    if (
        not token
        or not cookie_value
        or not header_value
        or not hmac_compare(header_value, cookie_value)
        or not hmac_compare(security.hash_token(token), auth_session.csrf_token_hash)
    ):
        raise AppError(ErrorCode.PERMISSION_DENIED, "CSRF token missing or invalid")


def get_current_user(
    request: Request,
    db: Annotated[Session, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> User:
    """认证依赖：无有效会话 → 401；状态变更请求附带 CSRF 校验。"""
    resolved = _resolve_session(request, db, settings)
    if resolved is None:
        raise AppError(ErrorCode.AUTH_REQUIRED, "Authentication required")
    auth_session, user = resolved
    _verify_csrf_for_request(request, auth_session)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
DbSession = Annotated[Session, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def require_system_admin(user: CurrentUser) -> User:
    if user.global_role != GlobalRole.SYSTEM_ADMIN:
        raise AppError(ErrorCode.PERMISSION_DENIED, "System admin privilege required")
    return user


SystemAdmin = Annotated[User, Depends(require_system_admin)]


def require_project_role(min_role: ProjectRole):
    """项目访问依赖工厂。非成员或项目不存在 → 404；角色不足 → 403。"""

    def dependency(project_id: UUID, db: DbSession, user: CurrentUser) -> ProjectContext:
        return check_project_access(db, user, project_id, min_role)

    return dependency


def check_project_access(
    db: Session, user: User, project_id: UUID, min_role: ProjectRole
) -> ProjectContext:
    """非依赖版本：供无 project_id 路径参数的资源（uploads/tasks/files）复用。"""
    project = db.get(Project, project_id)
    if project is None or project.status != ProjectStatus.ACTIVE:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    if user.global_role == GlobalRole.SYSTEM_ADMIN:
        return ProjectContext(
            project=project, user=user, role=ProjectRole.PROJECT_ADMIN, is_system_admin=True
        )
    membership = db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == user.id
        )
    ).scalar_one_or_none()
    if membership is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    if rank_of(membership.role) < rank_of(min_role):
        raise AppError(ErrorCode.PERMISSION_DENIED, "Insufficient project role")
    return ProjectContext(
        project=project, user=user, role=membership.role, is_system_admin=False
    )
