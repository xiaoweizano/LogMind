"""安全工具：Argon2id 密码哈希、会话 token、CSRF 签名（ADR-0004）。

- 会话 token：高熵随机值，服务端只存 SHA-256 摘要。
- CSRF：double-submit；cookie 值为 `token.hmac`（HttpOnly=False 供前端读取，
  改动请求须携带 `X-CSRF-Token` 头并等于 cookie 值）。
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import get_settings

_hasher = PasswordHasher()

SESSION_COOKIE = "logmind_session"
CSRF_COOKIE = "logmind_csrf"
CSRF_HEADER = "X-CSRF-Token"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """校验密码；哈希无效或参数不匹配一律返回 False，不抛出。"""
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def hash_ip(ip: str | None) -> str | None:
    """审计/会话中的 IP 摘要：保留可关联性，不存原值。"""
    if not ip:
        return None
    return hashlib.sha256(f"ip:{ip}:{get_settings().secret_key}".encode()).hexdigest()[:32]


def new_csrf_value() -> str:
    return secrets.token_urlsafe(24)


def _csrf_signature(value: str) -> str:
    key = get_settings().secret_key.encode("utf-8")
    return hmac.new(key, f"csrf:{value}".encode(), hashlib.sha256).hexdigest()[:32]


def make_csrf_cookie(value: str) -> str:
    return f"{value}.{_csrf_signature(value)}"


def csrf_value_from_cookie(cookie_value: str | None) -> str | None:
    """校验 cookie 签名并返回明文值；无效返回 None。"""
    if not cookie_value or "." not in cookie_value:
        return None
    value, _, signature = cookie_value.rpartition(".")
    if not value or not signature:
        return None
    if not hmac.compare_digest(signature, _csrf_signature(value)):
        return None
    return value


_WEAK_PASSWORDS = frozenset(
    {
        "password", "password1", "password123", "1234567890", "12345678901",
        "qwertyuiop", "qwerty12345", "admin12345", "administrator",
        "letmein123", "welcome123", "changeme123", "iloveyou123",
    }
)


def validate_password_policy(password: str) -> str | None:
    """返回错误说明；None 表示通过。V1 基线策略，后续可配置化。

    规则：≥10 字符；不得全为数字；不得为常见弱密码。
    """
    if len(password) < 10:
        return "密码长度至少 10 个字符"
    if len(password) > 200:
        return "密码长度不能超过 200 个字符"
    if password.isdigit():
        return "密码不能全部为数字"
    if password.lower() in _WEAK_PASSWORDS:
        return "密码过于常见，请更换更复杂的密码"
    return None
