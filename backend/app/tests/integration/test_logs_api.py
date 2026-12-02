"""搜索 API 集成测试：依赖注入 FakeLogStore，覆盖权限/校验/游标/限流/审计。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.v1.logs import get_log_store
from app.tests.integration.conftest import auth_post

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def _event(i: int) -> dict[str, Any]:
    from datetime import timedelta

    return {
        "event_id": f"event-{i:04d}",
        "event_time": NOW - timedelta(minutes=i),
        "level": "ERROR" if i % 2 == 0 else "INFO",
        "service": "pay",
        "host": "web01",
        "logger": "c.app.Svc",
        "trace_id": None,
        "message": f"something failed {i}",
        "parser_name": "generic_text",
        "parse_status": "parsed",
        "raw_preview": None,
        "file_id": "f-1",
        "byte_start": i * 100,
        "byte_end": i * 100 + 90,
        "line_start": i + 1,
        "line_end": i + 1,
    }


class FakeLogStore:
    def __init__(self) -> None:
        self.events = [_event(i) for i in range(25)]
        self.last_params: Any = None

    def search(self, params: Any) -> Any:  # type: ignore[no-untyped-def]
        from app.storage.clickhouse_logs import Cursor, SearchResult

        self.last_params = params
        start = 0
        if params.cursor is not None:
            start = next(
                i for i, e in enumerate(self.events) if e["event_id"] == params.cursor.event_id
            ) + 1
        page = self.events[start : start + params.limit]
        next_cursor = None
        if len(page) == params.limit and start + params.limit < len(self.events):
            last = page[-1]
            next_cursor = Cursor(event_time=last["event_time"], event_id=last["event_id"])
        return SearchResult(events=page, next_cursor=next_cursor)

    def get_event(self, project_id: str, event_id: str) -> dict[str, Any] | None:
        return next((e for e in self.events if e["event_id"] == event_id), None)

    def context(
        self, project_id: str, event: dict[str, Any], before: int, after: int
    ) -> list[dict[str, Any]]:
        anchor = next(
            i for i, e in enumerate(self.events) if e["event_id"] == event["event_id"]
        )
        lo = max(0, anchor - before)
        hi = min(len(self.events), anchor + after + 1)
        return self.events[lo:hi]


@pytest.fixture()
def search_client(client: TestClient) -> TestClient:
    app = client.app
    fake = FakeLogStore()
    app.dependency_overrides[get_log_store] = lambda: fake
    yield client
    app.dependency_overrides.pop(get_log_store, None)


def _search(client: TestClient, project_id: str, **overrides: Any) -> Any:  # type: ignore[no-untyped-def]
    payload: dict[str, Any] = {
        "query": 'level:ERROR "something failed"',
        "time_start": "2026-05-15T00:00:00Z",
        "time_end": "2026-06-01T23:59:59Z",
        "limit": 10,
    }
    payload.update(overrides)
    return auth_post(client, f"/api/v1/projects/{project_id}/logs/search", json=payload)


def test_search_returns_page_and_cursor(search_client: TestClient, admin: dict) -> None:
    me = search_client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    resp = _search(search_client, project_id)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["events"]) == 10
    assert body["next_cursor"]
    assert body["events"][0]["event_id"] == "event-0000"

    page2 = _search(search_client, project_id, cursor=body["next_cursor"])
    ids = [e["event_id"] for e in page2.json()["events"]]
    assert "event-0000" not in ids  # 游标翻页不重复


def test_search_requires_time_range(search_client: TestClient, admin: dict) -> None:
    me = search_client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    payload = {"query": "x", "limit": 10}
    resp = auth_post(
        search_client, f"/api/v1/projects/{project_id}/logs/search", json=payload
    )
    assert resp.status_code == 422


def test_search_timespan_limit(search_client: TestClient, admin: dict) -> None:
    me = search_client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    resp = _search(
        search_client,
        project_id,
        time_start="2020-01-01T00:00:00Z",
        time_end="2026-06-01T00:00:00Z",
    )
    assert resp.status_code == 422
    assert "跨度" in resp.json()["error"]["message"]


def test_search_limit_clamped(search_client: TestClient, admin: dict) -> None:
    me = search_client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    resp = _search(search_client, project_id, limit=500)
    assert resp.status_code == 200
    # 服务端 clamp 到 MAX_SEARCH_LIMIT
    store = search_client.app.dependency_overrides[get_log_store]()
    assert store.last_params.limit == 100


def test_search_bad_query_rejected(search_client: TestClient, admin: dict) -> None:
    me = search_client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    resp = _search(search_client, project_id, query="hacker:1 OR 1=1")
    assert resp.status_code == 422


def test_search_query_audited(search_client: TestClient, admin: dict) -> None:
    me = search_client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    _search(search_client, project_id)
    audit = search_client.get("/api/v1/audit-logs", params={"action": "search.executed"})
    assert audit.json()["total"] >= 1


def test_event_detail_and_context(search_client: TestClient, admin: dict) -> None:
    me = search_client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    detail = search_client.get(
        "/api/v1/events/event-0003", params={"project_id": project_id}
    )
    assert detail.status_code == 200
    assert detail.json()["event_id"] == "event-0003"

    context = search_client.get(
        "/api/v1/events/event-0003/context",
        params={"project_id": project_id, "before": 2, "after": 2},
    )
    assert context.status_code == 200
    ids = [e["event_id"] for e in context.json()["events"]]
    assert ids == ["event-0001", "event-0002", "event-0003", "event-0004", "event-0005"]

    # 不存在的事件 → 404，不泄露
    missing = search_client.get(
        "/api/v1/events/nope", params={"project_id": project_id}
    )
    assert missing.status_code == 404


def test_rate_limit_per_project(search_client: TestClient, admin: dict, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from app.api.v1 import logs as logs_api
    from app.search.query import QueryRateLimiter

    logs_api._limiter = QueryRateLimiter(per_minute=2)
    me = search_client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    assert _search(search_client, project_id).status_code == 200
    assert _search(search_client, project_id).status_code == 200
    limited = _search(search_client, project_id)
    assert limited.status_code == 429
    logs_api._limiter = QueryRateLimiter(per_minute=120)
