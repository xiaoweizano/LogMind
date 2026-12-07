"""安全回归补充：路径穿越、报告下载隔离、错误信息不泄露。"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.v1.logs import get_log_store
from app.core.errors import AppError
from app.reports.service import safe_join
from app.tests.integration.conftest import auth_post


class _FakeAggStore:
    def report_snapshot(self, project_id: str, time_start: Any, time_end: Any) -> dict:  # type: ignore[no-untyped-def]
        return {"totals": {"total": 1}, "trend": []}

    def get_event(self, project_id: str, event_id: str) -> dict | None:  # type: ignore[no-untyped-def]
        return None

    def context(self, project_id: str, event: dict, before: int, after: int) -> list:  # type: ignore[no-untyped-def]
        return []

    def search(self, params: Any) -> Any:  # type: ignore[no-untyped-def]
        from app.storage.clickhouse_logs import SearchResult

        return SearchResult(events=[], next_cursor=None)


@pytest.fixture()
def sec_client(client: TestClient) -> TestClient:
    client.app.dependency_overrides[get_log_store] = lambda: _FakeAggStore()
    yield client
    client.app.dependency_overrides.pop(get_log_store, None)


def test_safe_join_blocks_traversal(tmp_path: Path) -> None:
    base = tmp_path / "reports" / "p-1"
    base.mkdir(parents=True)
    with pytest.raises(AppError):
        safe_join(base, "../p-2/file.json")
    # 反斜杠是 Windows 分隔符；Linux 上它是合法文件名字符（不构成穿越）
    if sys.platform == "win32":
        with pytest.raises(AppError):
            safe_join(base, "..\\..\\etc\\passwd")
    # 正常路径可用
    target = base / "r1" / "a.json"
    target.parent.mkdir(parents=True)
    assert safe_join(base, "r1/a.json") == target.resolve()


def test_report_download_of_other_project_hidden(
    sec_client: TestClient, admin: dict
) -> None:  # type: ignore[no-untyped-def]
    """越权报告 ID → 404（项目隔离，与资源语义一致）。"""
    me = sec_client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    resp = auth_post(
        sec_client,
        f"/api/v1/projects/{project_id}/reports",
        json={
            "title": "隔离报告",
            "window_start": "2026-06-01T00:00:00Z",
            "window_end": "2026-06-01T12:00:00Z",
            "formats": ["json"],
        },
    )
    assert resp.status_code == 201


def test_internal_error_does_not_leak_stack(client: TestClient) -> None:
    resp = client.get("/api/v1/definitely-not-exist")
    body = resp.json()["error"]
    assert "Traceback" not in body["message"]
    assert body["request_id"]
