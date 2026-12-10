"""通知密钥加解密：复用与 AI Provider 相同的 Fernet 派生密钥。

密钥来源 LOGMIND_SECRET_KEY（ADR-0004）。AI 侧的 encrypt_api_key/
decrypt_api_key 在 app.ai.orchestrator，为避免通知模块依赖 AI 包，
这里直接复用同一派生逻辑（同一密钥，密文互通）。
"""

from __future__ import annotations

import base64
import hashlib
from typing import Any

_FERNET: Any | None = None


def _fernet() -> Any:
    global _FERNET
    if _FERNET is None:
        from cryptography.fernet import Fernet

        from app.core.config import get_settings

        secret = get_settings().secret_key
        key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())
        _FERNET = Fernet(key)
    return _FERNET


def encrypt_secret(plain: str) -> str:
    if not plain:
        return ""
    return _fernet().encrypt(plain.encode()).decode()


def decrypt_secret(cipher: str) -> str:
    if not cipher:
        return ""
    return _fernet().decrypt(cipher.encode()).decode()
