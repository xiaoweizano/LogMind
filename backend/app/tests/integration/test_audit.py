"""审计日志测试：操作留痕、范围隔离（ACCEPTANCE §2 / PRODUCT_SPEC §3.2）。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.tests.integration.conftest import (
    ADMIN_EMAIL,
    USER_PASSWORD,
    auth_post,
)


def _login(client: TestClient, email: str, password: str):  # type: ignore[no-untyped-def]
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def test_sensitive_actions_are_audited(
    client: TestClient, admin: dict, make_user, make_project, make_member  # type: ignore[no-untyped-def]
) -> None:
    project = make_project("审计留痕")
    make_user("audited@test.local")
    auth_post(
        client,
        f"/api/v1/projects/{project['id']}/members",
        json={"email": "audited@test.local", "role": "analyst"},
    )

    resp = client.get("/api/v1/audit-logs", params={"limit": 100})
    assert resp.status_code == 200
    actions = {item["action"] for item in resp.json()["items"]}
    assert "bootstrap.admin_created" in actions
    assert "auth.login" in actions
    assert "user.created" in actions
    assert "project.created" in actions
    assert "member.added" in actions


def test_denied_logins_are_audited(client: TestClient, admin: dict) -> None:
    _login(client, ADMIN_EMAIL, "Wrong-pass-9999")
    resp = client.get("/api/v1/audit-logs", params={"action": "auth.login_failed"})
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["outcome"] == "denied"


def test_project_audit_isolated_by_role(
    client: TestClient, admin: dict, make_user, make_project, make_member, make_client  # type: ignore[no-untyped-def]
) -> None:
    project_a = make_project("审计-A")
    make_user("padmin-a@test.local")
    make_member(project_a["id"], "padmin-a@test.local", role="project_admin")

    padmin = make_client()
    assert _login(padmin, "padmin-a@test.local", USER_PASSWORD).status_code == 200

    # 项目管理员只看得到自己项目的审计
    resp = padmin.get(f"/api/v1/projects/{project_a['id']}/audit-logs")
    assert resp.status_code == 200
    for item in resp.json()["items"]:
        assert item["project_id"] == project_a["id"]

    # system admin 全局可见，且能看到该项目范围内的条目
    resp = client.get("/api/v1/audit-logs", params={"project_id": project_a["id"]})
    assert resp.status_code == 200
    assert resp.json()["total"] >= 1
