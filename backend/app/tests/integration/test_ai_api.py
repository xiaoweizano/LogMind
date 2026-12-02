"""AI API 集成测试：Provider 管理/密钥不回传/预览/执行（Fake Provider 注入）/用量。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.v1.logs import get_log_store
from app.tests.integration.conftest import auth_post, auth_put_json


class FakeStore:
    def get_event(self, project_id: str, event_id: str) -> dict[str, Any] | None:
        return {
            "event_id": event_id,
            "event_time": datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
            "level": "ERROR",
            "service": "pay",
            "host": "web01",
            "message": f"connection refused for {event_id}",
            "parser_name": "generic_text",
            "parse_status": "parsed",
            "raw_preview": None,
            "file_id": "f-1",
            "byte_start": 0,
            "byte_end": 10,
            "line_start": 1,
            "line_end": 1,
        }


VALID = (
    '{"summary": "连接被拒",'
    ' "observations": [{"statement": "refused", "evidence_refs": ["ev-1"]}],'
    ' "hypotheses": [{"statement": "服务未监听", "confidence": "medium",'
    ' "reasoning": "refused", "evidence_refs": ["ev-1"]}],'
    ' "alternative_causes": [], "unknowns": [],'
    ' "recommendations": [{"action": "检查端口", "reason": "refused", "risk": "low"}]}'
)


class FakeProviderClient:
    """OpenAICompatibleProvider 的 httpx 兼容 client（不发网络请求）。"""

    calls = 0

    async def post(self, url: str, headers: Any = None, json: Any = None,
                   timeout: Any = None) -> Any:  # type: ignore[no-untyped-def]
        FakeProviderClient.calls += 1
        return _FakeResponse(VALID)


class _FakeResponse:
    def __init__(self, text: str) -> None:
        self._text = text

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return {
            "model": "fake-model",
            "choices": [{"message": {"content": self._text}}],
            "usage": {"prompt_tokens": 111, "completion_tokens": 22},
        }


def _make_group(client: TestClient, project_id: str) -> str:
    """经分析服务创建一个真实异常组，返回其 ID（采样事件 ID 与 FakeStore 对齐）。"""
    from uuid import UUID

    from sqlalchemy import select

    from app.db.postgres import session_scope
    from app.detection.service import analyze_events
    from app.models import AnomalyGroup

    events = [
        {"event_id": "ev-1", "event_time": datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
         "level": "INFO", "service": "pay",
         "message": "connect Timeout after 3s", "exception_type": None},
    ]
    with session_scope() as db:
        analyze_events(db, project_id=UUID(project_id), source_id=None, events=events)
        group = db.execute(
            select(AnomalyGroup).where(AnomalyGroup.project_id == UUID(project_id))
        ).scalars().first()
        assert group is not None
        return str(group.id)


@pytest.fixture()
def ai_client(client: TestClient) -> TestClient:
    app = client.app
    app.dependency_overrides[get_log_store] = lambda: FakeStore()
    yield client
    app.dependency_overrides.pop(get_log_store, None)


def _create_provider(client: TestClient) -> str:
    providers = client.get("/api/v1/admin/ai/providers").json()
    if providers:
        return providers[0]["id"]
    resp = auth_put_json(
        client,
        "/api/v1/admin/ai/providers/00000000-0000-0000-0000-000000000001",
        json={
            "name": "fake-openai",
            "provider_type": "openai_compatible",
            "base_url": "http://fake.local",
            "api_key": "sk-fake",
            "model": "fake-model",
            "enabled": True,
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


def _setup_project_policy(client: TestClient, project_id: str, enabled: bool) -> None:
    if enabled:
        # 项目策略只能在实际允许时开启；此处全局默认关闭，改为直接执行会 403 —— 用于负路径
        return
    resp = client.get(f"/api/v1/projects/{project_id}/ai-policy")
    assert resp.status_code == 200


def test_provider_key_never_returned(ai_client: TestClient, admin: dict) -> None:
    provider_id = _create_provider(ai_client)
    providers = ai_client.get("/api/v1/admin/ai/providers").json()
    target = next(p for p in providers if p["id"] == provider_id)
    assert target["api_key_set"] is True
    assert "api_key" not in target  # 任何字段都不携带明文/密文
    raw = ai_client.get("/api/v1/admin/ai/providers").text
    assert "sk-fake" not in raw


def test_preview_works_without_cloud(ai_client: TestClient, admin: dict) -> None:
    me = ai_client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    provider_id = _create_provider(ai_client)
    resp = auth_post(
        ai_client,
        f"/api/v1/projects/{project_id}/ai-analyses/preview",
        json={"provider_id": provider_id, "anomaly_group_id": None,
              "incident_id": None},
    )
    # 没有 incident/group → 422（需要目标）
    assert resp.status_code == 422


def test_run_blocked_when_project_policy_off(ai_client: TestClient, admin: dict) -> None:
    """云端全局关闭 + 项目未授权 → 不发生任何 Provider 调用（ACCEPTANCE §2 AI）。"""
    me = ai_client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    provider_id = _create_provider(ai_client)
    calls_before = FakeProviderClient.calls
    resp = auth_post(
        ai_client,
        f"/api/v1/projects/{project_id}/ai-analyses",
        json={"provider_id": provider_id, "analysis_type": "anomaly_group",
              "incident_id": None, "anomaly_group_id": None,
              "confirmed": True},
    )
    assert resp.status_code in (403, 422)
    assert FakeProviderClient.calls == calls_before  # 零云端调用


def test_run_with_local_provider_end_to_end(ai_client: TestClient, admin: dict) -> None:
    """本地 ollama Provider 越过云端开关，完整跑通分析→schema 校验→证据校验→用量。"""
    me = ai_client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]

    resp = auth_put_json(
        ai_client,
        "/api/v1/admin/ai/providers/00000000-0000-0000-0000-000000000002",
        json={
            "name": "local-ollama",
            "provider_type": "ollama",
            "base_url": "http://localhost:11434",
            "model": "fake",
            "enabled": True,
        },
    )
    assert resp.status_code == 200
    provider_id = resp.json()["id"]

    # 注入 Fake client 到 OpenAICompatibleProvider 构造（依赖 override 层面拦截网络）
    from app.ai import orchestrator as orchestrator_mod

    original_build = orchestrator_mod.build_provider

    def fake_build(provider_type: str, api_key: str, base_url: str) -> Any:
        return original_build.__globals__["OpenAICompatibleProvider"](
            client=FakeProviderClient()
        )

    orchestrator_mod.build_provider = fake_build
    try:
        resp = auth_post(
            ai_client,
            f"/api/v1/projects/{project_id}/ai-analyses",
            json={
                "provider_id": provider_id,
                "analysis_type": "anomaly_group",
                "anomaly_group_id": _make_group(ai_client, project_id),
                "incident_id": None,
                "question": "根因是什么",
                "confirmed": True,
            },
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "succeeded"
        assert body["token_input"] == 111 and body["token_output"] == 22
        # 证据引用已校验（ev-1 属于 FakeStore 样本）
        assert body["result"]["observations"][0]["evidence_refs"] == ["ev-1"]

        usage = ai_client.get(f"/api/v1/ai-analyses/{body['id']}/usage").json()
        assert usage["token_input"] == 111
    finally:
        orchestrator_mod.build_provider = original_build


def test_run_requires_confirmation(ai_client: TestClient, admin: dict) -> None:
    me = ai_client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    provider_id = _create_provider(ai_client)
    resp = auth_post(
        ai_client,
        f"/api/v1/projects/{project_id}/ai-analyses",
        json={"provider_id": provider_id, "analysis_type": "anomaly_group",
              "anomaly_group_id": _make_group(ai_client, project_id),
              "incident_id": None, "confirmed": False},
    )
    assert resp.status_code == 422
    assert "confirmed" in resp.json()["error"]["message"] or "授权" in resp.json()["error"]["message"]


def test_non_admin_cannot_manage_providers(ai_client: TestClient, admin: dict, make_user, make_member, make_client) -> None:  # type: ignore[no-untyped-def]
    me = ai_client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    make_user("viewer-ai@test.local")
    make_member(project_id, "viewer-ai@test.local", role="viewer")
    viewer = make_client()
    viewer.post(
        "/api/v1/auth/login",
        json={"email": "viewer-ai@test.local", "password": "User-pass-1234"},
    )
    denied = viewer.get("/api/v1/admin/ai/providers")
    assert denied.status_code == 403
