"""认证 API：登录 / 登出 / 会话信息 / 修改密码。

登录不要求 CSRF（尚无会话）；登录成功设置会话 cookie（HttpOnly）与
CSRF cookie（可读），后续状态变更请求必须带 X-CSRF-Token（见 permissions）。
"""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.core import security
from app.core.permissions import CurrentUser, DbSession, SettingsDep
from app.models import User
from app.schemas.auth import ChangePasswordRequest, LoginRequest, MembershipOut, MeResponse
from app.services.audit.service import write_audit
from app.services.auth.service import authenticate, change_password, revoke_session_by_token
from app.services.projects.service import list_memberships

router = APIRouter(prefix="/auth", tags=["auth"])


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _set_auth_cookies(response: Response, settings, token: str, csrf_cookie: str) -> None:  # type: ignore[no-untyped-def]
    secure = settings.app_env == "prod"
    response.set_cookie(
        security.SESSION_COOKIE,
        token,
        max_age=settings.session_absolute_seconds,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        security.CSRF_COOKIE,
        csrf_cookie,
        max_age=settings.session_absolute_seconds,
        httponly=False,
        secure=secure,
        samesite="lax",
        path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(security.SESSION_COOKIE, path="/")
    response.delete_cookie(security.CSRF_COOKIE, path="/")


def me_payload(db: DbSession, user: User) -> MeResponse:
    memberships = [
        MembershipOut(project_id=project.id, project_name=project.name, role=member.role)
        for member, project in list_memberships(db, user_id=user.id)
    ]
    return MeResponse(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        global_role=user.global_role.value,
        status=user.status.value,
        memberships=memberships,
    )


@router.post("/login", response_model=MeResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: DbSession,
    settings: SettingsDep,
) -> MeResponse:
    from app.services.auth.service import login_ip_allowed

    ip = client_ip(request)
    if not login_ip_allowed(ip, settings.login_ip_rate_per_min):
        from app.core.errors import AppError, ErrorCode

        raise AppError(ErrorCode.RATE_LIMITED, "该来源登录过于频繁，请稍后重试")
    user, token, csrf_cookie = authenticate(
        db,
        email=payload.email,
        password=payload.password,
        ip=client_ip(request),
        settings=settings,
        user_agent=request.headers.get("User-Agent"),
    )
    _set_auth_cookies(response, settings, token, csrf_cookie)
    return me_payload(db, user)


@router.get("/me", response_model=MeResponse)
def me(user: CurrentUser, db: DbSession) -> MeResponse:
    return me_payload(db, user)


@router.post("/logout", status_code=204)
def logout(
    request: Request,
    response: Response,
    db: DbSession,
    user: CurrentUser,
) -> None:
    print("DEBUG logout entered, user=", user.email)
    token = request.cookies.get(security.SESSION_COOKIE)
    if token:
        write_audit(
            db,
            action="auth.logout",
            actor_user_id=user.id,
            ip_address=client_ip(request),
        )
        revoke_session_by_token(db, token=token)
    _clear_auth_cookies(response)


@router.post("/password/change", status_code=204)
def password_change(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    db: DbSession,
    user: CurrentUser,
    settings: SettingsDep,
) -> None:
    change_password(
        db,
        user=user,
        current_password=payload.current_password,
        new_password=payload.new_password,
        ip=client_ip(request),
    )
    # ADR-0004：全部会话失效，客户端需重新登录
    _clear_auth_cookies(response)
