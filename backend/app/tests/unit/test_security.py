"""安全原语单测：CSRF 签名、token 摘要、密码策略。"""

from __future__ import annotations

from app.core import security


def test_csrf_cookie_roundtrip() -> None:
    value = security.new_csrf_value()
    cookie = security.make_csrf_cookie(value)
    assert cookie == f"{value}.{cookie.rpartition('.')[2]}"
    assert security.csrf_value_from_cookie(cookie) == value


def test_csrf_cookie_tamper_rejected() -> None:
    value = security.new_csrf_value()
    cookie = security.make_csrf_cookie(value)
    tampered = cookie[:-1] + ("0" if cookie[-1] != "0" else "1")
    assert security.csrf_value_from_cookie(tampered) is None
    assert security.csrf_value_from_cookie("no-signature") is None
    assert security.csrf_value_from_cookie(None) is None


def test_session_token_hash_is_deterministic() -> None:
    token = security.new_session_token()
    assert security.hash_token(token) == security.hash_token(token)
    assert security.hash_token(token) != security.hash_token(security.new_session_token())
    assert len(security.hash_token(token)) == 64


def test_password_policy() -> None:
    assert security.validate_password_policy("short") is not None
    assert security.validate_password_policy("a" * 201) is not None
    assert security.validate_password_policy("This-is-a-long-password") is None


def test_password_policy_rejects_all_digits() -> None:
    assert security.validate_password_policy("1234567890123") == "密码不能全部为数字"


def test_password_policy_rejects_common_weak() -> None:
    assert security.validate_password_policy("password123") == "密码过于常见，请更换更复杂的密码"
    assert security.validate_password_policy("Administrator") == "密码过于常见，请更换更复杂的密码"


def test_password_policy_accepts_strong() -> None:
    assert security.validate_password_policy("Tr0ub4dor&3xyz") is None
