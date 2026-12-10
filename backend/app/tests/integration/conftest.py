"""集成测试夹具：真实 PostgreSQL（本机便携实例，默认端口 5433）。

说明：
- 环境变量在收集阶段设置，对 unit 用例同样可见——unit 用例的就绪检查断言是
  自洽式的（由组件状态推导状态码），PG 在线与否不会造成假结果。
- schema 通过 Alembic 迁移建立（同时验证迁移可用）；每个用例前清空业务表，
  workspaces 保留（迁移播种的默认工作区供项目使用）。
- 启动方式：本机先运行便携 PG（F:/dev-cache/setup-pg.sh，端口 TEST_PG_PORT）。
"""

from __future__ import annotations

import os

os.environ.setdefault("LOGMIND_APP_ENV", "test")
os.environ.setdefault("LOGMIND_HEALTH_TIMEOUT_SECONDS", "0.5")
os.environ.setdefault("LOGMIND_DATA_DIR", "./.data-test")
os.environ.setdefault("LOGMIND_DISPATCH_ENABLED", "false")  # 无 broker 测试环境不投递
# 全量测试同源（127.0.0.1）大量登录：放开 IP 维度限速（用例显式注入小阈值验证逻辑）
os.environ.setdefault("LOGMIND_LOGIN_IP_RATE_PER_MIN", "1000000")
# 登录限速确定性：3 次失败锁定 120 秒
os.environ.setdefault("LOGMIND_LOGIN_MAX_FAILED_ATTEMPTS", "3")
os.environ.setdefault("LOGMIND_LOGIN_LOCKOUT_SECONDS", "120")
os.environ.setdefault("LOGMIND_POSTGRES_HOST", "127.0.0.1")
os.environ.setdefault("LOGMIND_POSTGRES_PORT", os.environ.get("TEST_PG_PORT", "5433"))
os.environ.setdefault("LOGMIND_POSTGRES_USER", "logmind")
os.environ.setdefault("LOGMIND_POSTGRES_PASSWORD", "")
os.environ.setdefault("LOGMIND_POSTGRES_DB", "logmind")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.core.config import get_settings
from app.main import create_app

ADMIN_EMAIL = "admin@test.local"
ADMIN_PASSWORD = "Admin-pass-1234"
USER_PASSWORD = "User-pass-1234"

CSRF_COOKIE = "logmind_csrf"
SESSION_COOKIE = "logmind_session"


@pytest.fixture(scope="session")
def pg_engine() -> Engine:
    get_settings.cache_clear()
    from alembic import command
    from alembic.config import Config

    alembic_cfg = Config("alembic.ini")
    command.upgrade(alembic_cfg, "head")
    from app.db.postgres import get_engine

    return get_engine()


DEFAULT_RULES = [
    ("error-level", "level", "ERROR", "high"),
    ("fatal-level", "level", "FATAL", "critical"),
    ("timeout", "keyword", "Timeout", "high"),
    ("connection-refused", "keyword", "Connection refused", "high"),
    ("oom", "keyword", "OOM", "critical"),
    ("disk-full", "keyword", "Disk full", "high"),
    ("exception", "exception", "Exception", "medium"),
]


@pytest.fixture(autouse=True)
def _clean_tables(pg_engine: Engine) -> None:
    with pg_engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE sessions, audit_logs, project_members, projects, users,"
                " task_batches, task_checkpoints, ingestion_tasks, file_generations,"
                " log_files, upload_sessions, data_sources, incident_events, incidents,"
                " anomaly_groups, detection_rules, ai_analyses, ai_provider_configs,"
                " collection_pending_blocks, notification_outbox, notification_channels,"
                " dashboard_layouts"
                " RESTART IDENTITY CASCADE"
            )
        )
        # 重新播种全局默认检测规则（迁移 0005 的种子数据）
        for name, match_type, pattern, severity in DEFAULT_RULES:
            conn.execute(
                text(
                    "INSERT INTO detection_rules (id, project_id, name, match_type,"
                    " pattern, severity, enabled, version, created_at, updated_at)"
                    " VALUES (gen_random_uuid(), NULL, :name, :match_type, :pattern,"
                    " :severity, 1, 1, now(), now())"
                ),
                {"name": name, "match_type": match_type, "pattern": pattern,
                 "severity": severity},
            )


@pytest.fixture()
def client() -> TestClient:
    with TestClient(create_app()) as test_client:
        yield test_client


def csrf_header(client: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get(CSRF_COOKIE, "")}


def auth_get(client: TestClient, url: str) -> object:
    return client.get(url)


def auth_post(client: TestClient, url: str, json: dict | None = None) -> object:
    return client.post(url, json=json, headers=csrf_header(client))


def auth_patch(client: TestClient, url: str, json: dict | None = None) -> object:
    return client.patch(url, json=json, headers=csrf_header(client))


def auth_delete(client: TestClient, url: str) -> object:
    return client.delete(url, headers=csrf_header(client))


def auth_put(client: TestClient, url: str, content: bytes) -> object:
    return client.put(
        url,
        content=content,
        headers={"Content-Type": "application/octet-stream", **csrf_header(client)},
    )


def auth_put_json(client: TestClient, url: str, json: dict | None = None) -> object:
    return client.put(url, json=json, headers=csrf_header(client))


@pytest.fixture()
def admin(client: TestClient) -> dict:
    """bootstrap 管理员、创建默认项目并登录，cookies 停留在 client 上。"""
    from sqlalchemy import select

    from app.db.postgres import session_scope
    from app.models import User
    from app.schemas.project import ProjectCreate
    from app.services.auth.service import bootstrap_admin
    from app.services.projects.service import create_project

    with session_scope() as db:
        bootstrap_admin(db, email=ADMIN_EMAIL, password=ADMIN_PASSWORD, display_name="系统管理员")
        admin_user = db.execute(select(User).where(User.email == ADMIN_EMAIL)).scalar_one()
        create_project(
            db,
            data=ProjectCreate(name="默认项目", description="测试默认项目"),
            actor=admin_user,
            ip=None,
        )
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return {"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}


@pytest.fixture()
def make_user(client: TestClient, admin: dict):
    created: list[dict] = []

    def _make(email: str, *, role: str = "user") -> dict:
        resp = auth_post(
            client,
            "/api/v1/users",
            json={
                "email": email,
                "display_name": email.split("@")[0],
                "password": USER_PASSWORD,
                "global_role": role,
            },
        )
        assert resp.status_code == 201, resp.text
        user = resp.json()
        created.append(user)
        return user

    return _make


@pytest.fixture()
def make_project(client: TestClient, admin: dict):
    created: list[dict] = []

    def _make(name: str = "演示项目") -> dict:
        resp = auth_post(client, "/api/v1/projects", json={"name": name})
        assert resp.status_code == 201, resp.text
        project = resp.json()
        created.append(project)
        return project

    return _make


@pytest.fixture()
def make_member(client: TestClient, admin: dict):
    def _make(project_id: str, email: str, *, role: str = "viewer") -> dict:
        resp = auth_post(
            client,
            f"/api/v1/projects/{project_id}/members",
            json={"email": email, "role": role},
        )
        assert resp.status_code == 201, resp.text
        return resp.json()

    return _make


@pytest.fixture()
def make_client():
    """额外的独立客户端（独立 cookie jar，用于多会话场景）。"""

    def _make() -> TestClient:
        return TestClient(create_app())

    return _make
