"""检索结果导出集成测试：权限、分页完整性、CSV/JSONL 格式与公式注入防护。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.v1.logs import get_log_store
from app.tests.integration.conftest import auth_post

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def _event(i: int, message: str | None = None) -> dict[str, Any]:
    from datetime import timedelta

    return {
        "event_id": f"event-{i:04d}",
        "event_time": NOW - timedelta(minutes=i),
        "level": "ERROR" if i % 2 == 0 else "INFO",
        "service": "pay",
        "host": "web01",
        "logger": "c.app.Svc",
        "trace_id": None,
        "message": message if message is not None else f"something failed {i}",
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
    def __init__(self, events: list[dict[str, Any]]) -> None:
        self.events = events

    def search(self, params: Any) -> Any:  # type: ignore[no-untyped-def]
        from app.storage.clickhouse_logs import Cursor, SearchResult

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


@pytest.fixture()
def export_client(client: TestClient) -> TestClient:
    app = client.app
    fake = FakeLogStore([_event(i) for i in range(250)])
    app.dependency_overrides[get_log_store] = lambda: fake
    yield client
    app.dependency_overrides.pop(get_log_store, None)


def _project_id(client: TestClient) -> str:
    me = client.get("/api/v1/auth/me").json()
    return str(me["memberships"][0]["project_id"])


def _export(client: TestClient, project_id: str, fmt: str = "csv", **overrides: Any) -> Any:  # type: ignore[no-untyped-def]
    payload: dict[str, Any] = {
        "query": "something",
        "time_start": "2026-05-15T00:00:00Z",
        "time_end": "2026-06-01T23:59:59Z",
        "format": fmt,
    }
    payload.update(overrides)
    return auth_post(client, f"/api/v1/projects/{project_id}/logs/export", json=payload)


def test_export_csv_paginates_all_rows(export_client: TestClient, admin: dict) -> None:
    project_id = _project_id(export_client)
    resp = _export(export_client, project_id, "csv")
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in resp.headers["content-disposition"]
    lines = [ln for ln in resp.text.splitlines() if ln]
    assert lines[0].startswith("event_id,event_time,level,")
    assert len(lines) == 1 + 250  # 表头 + 全部事件（跨多页）
    assert "event-0249" in lines[-1]


def test_export_jsonl_paginates_all_rows(export_client: TestClient, admin: dict) -> None:
    project_id = _project_id(export_client)
    resp = _export(export_client, project_id, "jsonl")
    assert resp.status_code == 200, resp.text
    rows = [json.loads(ln) for ln in resp.text.splitlines() if ln]
    assert len(rows) == 250
    assert rows[0]["event_id"] == "event-0000"
    assert rows[-1]["event_id"] == "event-0249"


def test_export_respects_row_cap(export_client: TestClient, admin: dict, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "search_export_max_rows", 120)
    project_id = _project_id(export_client)
    resp = _export(export_client, project_id, "csv")
    assert resp.status_code == 200
    assert len([ln for ln in resp.text.splitlines() if ln]) == 1 + 120
    assert resp.headers["x-export-max-rows"] == "120"


def test_export_escapes_formula_cells(client: TestClient, admin: dict) -> None:
    app = client.app
    app.dependency_overrides[get_log_store] = lambda: FakeLogStore(
        [_event(0, message="=HYPERLINK(\"http://evil\")")]
    )
    try:
        project_id = _project_id(client)
        resp = _export(client, project_id, "csv")
        assert resp.status_code == 200
        assert "'=HYPERLINK(" in resp.text
        assert "\n=HYPERLINK" not in resp.text and ",=HYPERLINK" not in resp.text
    finally:
        app.dependency_overrides.pop(get_log_store, None)


def test_export_audited(export_client: TestClient, admin: dict) -> None:
    project_id = _project_id(export_client)
    _export(export_client, project_id, "jsonl")
    audit = export_client.get("/api/v1/audit-logs", params={"action": "export.downloaded"})
    body = audit.json()
    assert body["total"] >= 1
    assert body["items"][0]["metadata_json"]["format"] == "jsonl"


def test_export_rejects_bad_query(export_client: TestClient, admin: dict) -> None:
    project_id = _project_id(export_client)
    resp = _export(export_client, project_id, query="hacker:1")
    assert resp.status_code == 422


def test_export_rejects_bad_format(export_client: TestClient, admin: dict) -> None:
    project_id = _project_id(export_client)
    resp = _export(export_client, project_id, "pdf")
    assert resp.status_code == 422


def test_export_requires_project_membership(
    export_client: TestClient, admin: dict, make_user, make_client
) -> None:  # type: ignore[no-untyped-def]
    make_user("outsider-export@test.local")
    outsider = make_client()
    auth_post(outsider, "/api/v1/auth/login", json={
        "email": "outsider-export@test.local", "password": "User-pass-1234",
    })
    project_id = _project_id(export_client)
    resp = auth_post(
        outsider,
        f"/api/v1/projects/{project_id}/logs/export",
        json={
            "query": "",
            "time_start": "2026-05-15T00:00:00Z",
            "time_end": "2026-06-01T23:59:59Z",
            "format": "csv",
        },
    )
    assert resp.status_code == 404
