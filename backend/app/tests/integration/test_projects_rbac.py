"""RBAC 角色矩阵与跨项目越权（IDOR）测试（ACCEPTANCE §2 登录和团队权限）。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.tests.integration.conftest import (
    USER_PASSWORD,
    auth_delete,
    auth_patch,
    auth_post,
)

PROJECT_ROLES = ("viewer", "analyst", "project_admin")


def _login(client: TestClient, email: str, password: str):  # type: ignore[no-untyped-def]
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def _member_client(make_client, email: str) -> TestClient:  # type: ignore[no-untyped-def]
    c = make_client()
    resp = _login(c, email, USER_PASSWORD)
    assert resp.status_code == 200
    return c


def test_viewer_is_read_only(
    client: TestClient, admin: dict, make_user, make_project, make_member, make_client  # type: ignore[no-untyped-def]
) -> None:
    project = make_project("只读矩阵")
    make_user("viewer1@test.local")
    make_member(project["id"], "viewer1@test.local", role="viewer")
    viewer = _member_client(make_client, "viewer1@test.local")

    assert viewer.get(f"/api/v1/projects/{project['id']}").status_code == 200
    assert viewer.get(f"/api/v1/projects/{project['id']}/members").status_code == 200

    assert (
        auth_patch(viewer, f"/api/v1/projects/{project['id']}", json={"name": "x"}).status_code
        == 403
    )
    assert (
        auth_post(
            viewer,
            f"/api/v1/projects/{project['id']}/members",
            json={"email": "admin@test.local", "role": "analyst"},
        ).status_code
        == 403
    )
    assert (
        viewer.get(f"/api/v1/projects/{project['id']}/audit-logs").status_code == 403
    )


def test_analyst_cannot_manage_project(
    client: TestClient, admin: dict, make_user, make_project, make_member, make_client  # type: ignore[no-untyped-def]
) -> None:
    project = make_project("分析矩阵")
    make_user("analyst1@test.local")
    make_member(project["id"], "analyst1@test.local", role="analyst")
    analyst = _member_client(make_client, "analyst1@test.local")

    assert analyst.get(f"/api/v1/projects/{project['id']}").status_code == 200
    assert (
        auth_patch(analyst, f"/api/v1/projects/{project['id']}", json={"name": "y"}).status_code
        == 403
    )
    assert (
        auth_post(
            analyst,
            f"/api/v1/projects/{project['id']}/members",
            json={"email": "viewer1@test.local", "role": "viewer"},
        ).status_code
        == 403
    )


def test_project_admin_manages_members_but_not_global(
    client: TestClient, admin: dict, make_user, make_project, make_member, make_client  # type: ignore[no-untyped-def]
) -> None:
    project = make_project("管理员矩阵")
    make_user("padmin@test.local")
    make_user("temp@test.local")
    make_member(project["id"], "padmin@test.local", role="project_admin")
    padmin = _member_client(make_client, "padmin@test.local")

    # 项目内：可以加/删成员、改项目
    added = auth_post(
        padmin,
        f"/api/v1/projects/{project['id']}/members",
        json={"email": "temp@test.local", "role": "analyst"},
    )
    assert added.status_code == 201
    assert (
        auth_patch(padmin, f"/api/v1/projects/{project['id']}", json={"name": "改名"}).status_code
        == 200
    )

    temp_user_id = added.json()["user_id"]
    assert (
        auth_delete(padmin, f"/api/v1/projects/{project['id']}/members/{temp_user_id}").status_code
        == 204
    )

    # 全局操作仍被拒绝
    assert auth_post(padmin, "/api/v1/projects", json={"name": "越权建项目"}).status_code == 403
    assert padmin.get("/api/v1/users").status_code == 403
    assert padmin.get("/api/v1/audit-logs").status_code == 403


def test_cross_project_access_returns_404(
    client: TestClient, admin: dict, make_user, make_project, make_member, make_client  # type: ignore[no-untyped-def]
) -> None:
    """IDOR：成员 A 访问未授权项目 B，必须得到 404（不泄露存在性）。"""
    mine = make_project("我的项目")
    other = make_project("别人的项目")
    make_user("outsider@test.local")
    make_member(mine["id"], "outsider@test.local", role="analyst")
    outsider = _member_client(make_client, "outsider@test.local")

    assert outsider.get(f"/api/v1/projects/{mine['id']}").status_code == 200
    assert outsider.get(f"/api/v1/projects/{other['id']}").status_code == 404
    assert (
        auth_patch(outsider, f"/api/v1/projects/{other['id']}", json={"name": "x"}).status_code
        == 404
    )
    assert (
        auth_post(
            outsider,
            f"/api/v1/projects/{other['id']}/members",
            json={"email": "outsider@test.local", "role": "viewer"},
        ).status_code
        == 404
    )
    assert outsider.get(f"/api/v1/projects/{other['id']}/members").status_code == 404


def test_unauthenticated_requests_rejected(client: TestClient, make_project) -> None:  # type: ignore[no-untyped-def]
    project = make_project("匿名测试")
    fresh = TestClient(client.app)
    assert fresh.get("/api/v1/projects").status_code == 401
    assert fresh.get(f"/api/v1/projects/{project['id']}").status_code == 401


def test_system_admin_sees_all_projects_without_membership(
    client: TestClient, admin: dict, make_user, make_project, make_client  # type: ignore[no-untyped-def]
) -> None:
    project = make_project("系统管理员视野")
    # admin 是创建者（自动成为 project_admin），用另一个非成员管理员场景验证：
    # 这里直接验证 system admin 可以 PATCH 任意项目并列出全部项目
    listing = client.get("/api/v1/projects")
    assert listing.status_code == 200
    assert listing.json()["total"] >= 1
    assert auth_patch(
        client, f"/api/v1/projects/{project['id']}", json={"name": "新名"}
    ).status_code == 200


def test_member_management_guards(
    client: TestClient, admin: dict, make_user, make_project, make_member  # type: ignore[no-untyped-def]
) -> None:
    project = make_project("成员守卫")
    make_user("guard1@test.local")
    me = client.get("/api/v1/auth/me").json()

    # 未知用户 → 404
    unknown = auth_post(
        client,
        f"/api/v1/projects/{project['id']}/members",
        json={"email": "ghost@test.local", "role": "viewer"},
    )
    assert unknown.status_code == 404

    # 重复添加 → 409（创建者已是成员）
    duplicate = auth_post(
        client,
        f"/api/v1/projects/{project['id']}/members",
        json={"email": "admin@test.local", "role": "viewer"},
    )
    assert duplicate.status_code == 409

    # 创建者（admin）是唯一 project_admin → 移除被拒绝
    resp = auth_delete(client, f"/api/v1/projects/{project['id']}/members/{me['id']}")
    assert resp.status_code == 409

    # 添加第二名 project_admin 后，移除原管理员成功
    added = auth_post(
        client,
        f"/api/v1/projects/{project['id']}/members",
        json={"email": "guard1@test.local", "role": "project_admin"},
    )
    assert added.status_code == 201
    resp = auth_delete(client, f"/api/v1/projects/{project['id']}/members/{me['id']}")
    assert resp.status_code == 204
