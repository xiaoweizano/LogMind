"""认证流程集成测试：登录、锁定、CSRF、登出、改密（ADR-0004）。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.errors import AppError, ErrorCode
from app.db.postgres import session_scope
from app.services.auth.service import bootstrap_admin
from app.tests.integration.conftest import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    CSRF_COOKIE,
    USER_PASSWORD,
    auth_post,
)


def _login(client: TestClient, email: str, password: str):  # type: ignore[no-untyped-def]
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def test_login_success_sets_cookies_and_me(client: TestClient, admin: dict) -> None:
    resp = client.get("/api/v1/auth/me")
    assert resp.status_code == 200
    body = resp.json()
    assert body["email"] == ADMIN_EMAIL
    assert body["global_role"] == "system_admin"
    # 登录响应的 cookie 标志：会话 HttpOnly + SameSite=Lax，CSRF 可读
    login_resp = client.post(
        "/api/v1/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}
    )
    assert login_resp.status_code == 200
    raw_cookies = login_resp.headers.get_list("set-cookie")
    session_cookie = next(c for c in raw_cookies if c.startswith("logmind_session="))
    assert "HttpOnly" in session_cookie
    assert "samesite=lax" in session_cookie.lower()
    assert any(c.startswith("logmind_csrf=") for c in raw_cookies)


def test_login_wrong_password_is_generic(client: TestClient, admin: dict) -> None:
    resp = _login(client, ADMIN_EMAIL, "Wrong-pass-9999")
    assert resp.status_code == 401
    error = resp.json()["error"]
    assert error["code"] == "AUTH_REQUIRED"
    assert error["message"] == "邮箱或密码错误"


def test_login_unknown_email_same_generic_error(client: TestClient, admin: dict) -> None:
    resp = _login(client, "nobody@test.local", "Whatever-pass-1")
    assert resp.status_code == 401
    assert resp.json()["error"]["message"] == "邮箱或密码错误"


def test_login_lockout_after_repeated_failures(client: TestClient, admin: dict) -> None:
    for _ in range(3):  # LOGMIND_LOGIN_MAX_FAILED_ATTEMPTS=3
        resp = _login(client, ADMIN_EMAIL, "Wrong-pass-9999")
        assert resp.status_code == 401
    locked = _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    assert locked.status_code == 429
    assert locked.json()["error"]["code"] == "RATE_LIMITED"


def test_state_change_requires_csrf_token(client: TestClient, admin: dict) -> None:
    no_header = client.post(
        "/api/v1/users",
        json={"email": "a@test.local", "display_name": "a", "password": USER_PASSWORD},
    )
    assert no_header.status_code == 403
    wrong = client.post(
        "/api/v1/users",
        json={"email": "a@test.local", "display_name": "a", "password": USER_PASSWORD},
        headers={"X-CSRF-Token": "forged-token"},
    )
    assert wrong.status_code == 403
    ok = auth_post(
        client,
        "/api/v1/users",
        json={"email": "a@test.local", "display_name": "a", "password": USER_PASSWORD},
    )
    assert ok.status_code == 201


def test_logout_invalidates_session(client: TestClient, admin: dict) -> None:
    assert client.get("/api/v1/auth/me").status_code == 200
    resp = auth_post(client, "/api/v1/auth/logout")
    assert resp.status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401


def test_password_change_revokes_all_sessions(
    client: TestClient, admin: dict, make_client
) -> None:  # type: ignore[no-untyped-def]
    second = make_client()
    resp = _login(second, ADMIN_EMAIL, ADMIN_PASSWORD)
    assert resp.status_code == 200

    change = auth_post(
        client,
        "/api/v1/auth/password/change",
        json={"current_password": ADMIN_PASSWORD, "new_password": "Brand-new-pass-99"},
    )
    assert change.status_code == 204

    # 全部会话失效（含发起改密的会话）
    assert client.get("/api/v1/auth/me").status_code == 401
    assert second.get("/api/v1/auth/me").status_code == 401

    assert _login(client, ADMIN_EMAIL, ADMIN_PASSWORD).status_code == 401
    assert _login(client, ADMIN_EMAIL, "Brand-new-pass-99").status_code == 200


def test_disabled_user_cannot_login(
    client: TestClient, admin: dict, make_user, make_client  # type: ignore[no-untyped-def]
) -> None:
    user = make_user("victim@test.local")
    second = make_client()
    assert _login(second, user["email"], USER_PASSWORD).status_code == 200

    from app.tests.integration.conftest import auth_patch

    patch = auth_patch(client, f"/api/v1/users/{user['id']}", json={"status": "disabled"})
    assert patch.status_code == 200

    assert second.get("/api/v1/auth/me").status_code == 401
    denied = _login(second, user["email"], USER_PASSWORD)
    assert denied.status_code == 401
    assert "禁用" in denied.json()["error"]["message"]


def test_bootstrap_admin_rejected_when_exists(client: TestClient, admin: dict) -> None:
    with session_scope() as db:
        try:
            bootstrap_admin(
                db, email="root2@test.local", password="Another-pass-99", display_name="x"
            )
        except AppError as exc:
            assert exc.code == ErrorCode.CONFLICT
        else:
            raise AssertionError("应拒绝重复初始化")


def test_csrf_cookie_signature_invalid_value_rejected(client: TestClient, admin: dict) -> None:
    # 只替换 CSRF cookie（会话 cookie 不动）：签名无效 → 服务端必须拒绝
    client.cookies.delete(CSRF_COOKIE)
    client.cookies.set(CSRF_COOKIE, "tampered-value.nosig", domain="testserver", path="/")
    resp = auth_post(client, "/api/v1/projects", json={"name": "x"})
    assert resp.status_code == 403


def test_login_success_audit_includes_user_agent(client: TestClient, admin: dict) -> None:
    client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
        headers={"User-Agent": "LogMind-Test-UA/1.0"},
    )
    audit = client.get("/api/v1/audit-logs", params={"action": "auth.login"}).json()
    assert audit["total"] >= 1
    assert any(
        (item.get("metadata_json") or {}).get("user_agent") == "LogMind-Test-UA/1.0"
        for item in audit["items"]
    )
