"""密码哈希工具测试（Argon2id）。"""

from __future__ import annotations

from app.core.security import hash_password, verify_password


def test_hash_and_verify_roundtrip() -> None:
    password_hash = hash_password("s3cret-password")
    assert password_hash.startswith("$argon2id$")
    assert verify_password(password_hash, "s3cret-password")


def test_wrong_password_fails() -> None:
    password_hash = hash_password("s3cret-password")
    assert not verify_password(password_hash, "wrong")


def test_invalid_hash_returns_false() -> None:
    assert not verify_password("not-a-hash", "whatever")
