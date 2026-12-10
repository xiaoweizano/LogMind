"""认证服务：登录限速、会话签发/吊销、管理员初始化（ADR-0004）。"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.core.permissions import utc_now
from app.models import AuthSession, User
from app.models.enums import GlobalRole, UserStatus
from app.search.query import QueryRateLimiter
from app.services.audit.service import write_audit

logger = logging.getLogger(__name__)

GENERIC_LOGIN_ERROR = "邮箱或密码错误"

# IP 维度限速：Redis INCR+EXPIRE 滑动窗口（多实例共享）；Redis 不可用时降级为
# 进程内限速器（单实例语义，不因缓存故障拒绝登录；SECURITY_DEPLOYMENT §1）。
# 测试可用 set_ip_limit_for_test 覆盖阈值（覆盖优先于配置）。
_ip_limiter = QueryRateLimiter(per_minute=60)
_ip_limiter_rate = 60
_ip_limiter_override: int | None = None
_IP_WINDOW_SECONDS = 60
# Redis 熔断：连续失败后 60s 内直接走进程内，避免每次登录都等待连接超时
_redis_unavailable_until: float = 0.0


def _redis_rate_allow(key: str, per_minute: int) -> bool | None:
    """Redis 计数；不可用返回 None（调用方降级到进程内）。"""
    global _redis_unavailable_until
    import time as _time

    if _time.monotonic() < _redis_unavailable_until:
        return None
    try:
        from app.db.redis_client import get_redis

        client = get_redis()
        bucket = f"logmind:ratelimit:login:{key}:{utc_now().strftime('%Y%m%d%H%M')}"
        pipe = client.pipeline()
        pipe.incr(bucket)
        pipe.expire(bucket, _IP_WINDOW_SECONDS * 2)
        count = int(pipe.execute()[0])
        return count <= per_minute
    except Exception:
        _redis_unavailable_until = _time.monotonic() + _IP_WINDOW_SECONDS
        logger.warning("redis rate limit unavailable; falling back to in-process", exc_info=True)
        return None


def login_ip_allowed(ip: str | None, per_minute: int) -> bool:
    global _ip_limiter, _ip_limiter_rate
    if not ip:
        return True
    effective = _ip_limiter_override if _ip_limiter_override is not None else per_minute
    from_redis = _redis_rate_allow(ip, effective)
    if from_redis is not None:
        return from_redis
    if effective != _ip_limiter_rate:
        _ip_limiter = QueryRateLimiter(per_minute=effective)
        _ip_limiter_rate = effective
    return _ip_limiter.allow(f"login:{ip}")


def set_ip_limit_for_test(per_minute: int | None) -> None:
    """测试覆盖阈值；传 None 恢复按配置值。"""
    global _ip_limiter, _ip_limiter_rate, _ip_limiter_override
    _ip_limiter_override = per_minute
    rate = per_minute if per_minute is not None else 60
    _ip_limiter = QueryRateLimiter(per_minute=rate)
    _ip_limiter_rate = rate


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.execute(
        select(User).where(User.email == email.strip().lower())
    ).scalar_one_or_none()


def authenticate(
    db: Session, *, email: str, password: str, ip: str | None, settings: Settings,
    user_agent: str | None = None,
) -> tuple[User, str, str]:
    """校验凭据并签发会话。返回 (user, session_token, csrf_cookie_value)。

    失败统一为 AUTH_REQUIRED 通用消息，不泄露账号存在性；锁定为 RATE_LIMITED。
    """
    email_normalized = email.strip().lower()
    now = utc_now()
    user = get_user_by_email(db, email_normalized)

    if user is None:
        # 对不存在账号执行一次哑校验，保持响应时间一致性
        security.verify_password(security.hash_password("timing-equalizer"), password)
        write_audit(
            db,
            action="auth.login_failed",
            outcome="denied",
            ip_address=ip,
            metadata={"reason": "unknown_email"},
        )
        db.commit()
        raise AppError(ErrorCode.AUTH_REQUIRED, GENERIC_LOGIN_ERROR)

    if user.locked_until is not None and _aware(user.locked_until) > now:
        write_audit(
            db,
            action="auth.login_locked",
            outcome="denied",
            actor_user_id=user.id,
            ip_address=ip,
        )
        db.commit()
        raise AppError(
            ErrorCode.RATE_LIMITED,
            "登录失败次数过多，账号已临时锁定，请稍后重试",
        )

    if user.status == UserStatus.DISABLED:
        write_audit(
            db,
            action="auth.login_failed",
            outcome="denied",
            actor_user_id=user.id,
            ip_address=ip,
            metadata={"reason": "disabled"},
        )
        db.commit()
        raise AppError(ErrorCode.AUTH_REQUIRED, "账户已被禁用")

    if not security.verify_password(user.password_hash, password):
        user.failed_login_count += 1
        if user.failed_login_count >= settings.login_max_failed_attempts:
            user.locked_until = now + timedelta(seconds=settings.login_lockout_seconds)
            write_audit(
                db,
                action="auth.account_locked",
                outcome="denied",
                actor_user_id=user.id,
                ip_address=ip,
            )
        write_audit(
            db,
            action="auth.login_failed",
            outcome="denied",
            actor_user_id=user.id,
            ip_address=ip,
            metadata={"failed_count": user.failed_login_count},
        )
        db.commit()
        raise AppError(ErrorCode.AUTH_REQUIRED, GENERIC_LOGIN_ERROR)

    # 登录成功
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    token, csrf_cookie_value = _start_session(db, user=user, ip=ip, settings=settings)
    write_audit(
        db,
        action="auth.login",
        actor_user_id=user.id,
        ip_address=ip,
        metadata={"user_agent": (user_agent or "")[:255]},
    )
    db.commit()
    return user, token, csrf_cookie_value


def _start_session(
    db: Session, *, user: User, ip: str | None, settings: Settings
) -> tuple[str, str]:
    token = security.new_session_token()
    csrf_value = security.new_csrf_value()
    now = utc_now()
    auth_session = AuthSession(
        user_id=user.id,
        token_hash=security.hash_token(token),
        csrf_token_hash=security.hash_token(csrf_value),
        expires_at=now + timedelta(seconds=settings.session_absolute_seconds),
        ip_hash=security.hash_ip(ip),
    )
    db.add(auth_session)
    db.flush()
    return token, security.make_csrf_cookie(csrf_value)


def revoke_session_by_token(db: Session, *, token: str) -> None:
    db.execute(delete(AuthSession).where(AuthSession.token_hash == security.hash_token(token)))
    db.commit()


def revoke_all_user_sessions(
    db: Session, *, user_id: UUID, except_token: str | None = None
) -> None:
    """吊销用户全部会话（改密/禁用时）；except_token 保留当前会话。"""
    conditions = [AuthSession.user_id == user_id]
    if except_token is not None:
        conditions.append(AuthSession.token_hash != security.hash_token(except_token))
    db.execute(delete(AuthSession).where(*conditions))
    db.commit()


def change_password(
    db: Session,
    *,
    user: User,
    current_password: str,
    new_password: str,
    ip: str | None,
) -> None:
    """修改密码：校验原密码与策略；按 ADR-0004 使全部会话失效。"""
    if not security.verify_password(user.password_hash, current_password):
        write_audit(
            db,
            action="auth.password_change",
            outcome="denied",
            actor_user_id=user.id,
            ip_address=ip,
        )
        db.commit()
        raise AppError(ErrorCode.AUTH_REQUIRED, "当前密码不正确")
    policy_error = security.validate_password_policy(new_password)
    if policy_error:
        raise AppError(ErrorCode.VALIDATION_ERROR, policy_error)
    user.password_hash = security.hash_password(new_password)
    revoke_all_user_sessions(db, user_id=user.id)
    write_audit(db, action="auth.password_change", actor_user_id=user.id, ip_address=ip)
    db.commit()


def bootstrap_admin(
    db: Session,
    *,
    email: str,
    password: str,
    display_name: str,
    ip: str | None = None,
) -> User:
    """创建首个 System Admin；已存在任何管理员时拒绝（SECURITY_DEPLOYMENT.md §1）。"""
    existing_admin = db.execute(
        select(func.count())
        .select_from(User)
        .where(User.global_role == GlobalRole.SYSTEM_ADMIN)
    ).scalar_one()
    if existing_admin:
        raise AppError(ErrorCode.CONFLICT, "系统管理员已存在，拒绝重复初始化")
    existing = get_user_by_email(db, email)
    if existing is not None:
        raise AppError(ErrorCode.CONFLICT, "邮箱已被占用")
    policy_error = security.validate_password_policy(password)
    if policy_error:
        raise AppError(ErrorCode.VALIDATION_ERROR, policy_error)
    user = User(
        email=email.strip().lower(),
        display_name=display_name,
        password_hash=security.hash_password(password),
        global_role=GlobalRole.SYSTEM_ADMIN,
        status=UserStatus.ACTIVE,
    )
    db.add(user)
    db.flush()
    write_audit(
        db,
        action="bootstrap.admin_created",
        actor_user_id=user.id,
        resource_type="user",
        resource_id=str(user.id),
        ip_address=ip,
    )
    db.commit()
    return user


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
