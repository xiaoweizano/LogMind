"""安全工具：Argon2id 密码哈希（ADR-0004）。

会话管理、CSRF 与限速逻辑自 Phase 2 实现；本模块只提供密码哈希原语。
"""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """校验密码；哈希无效或参数不匹配一律返回 False，不抛出。"""
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
