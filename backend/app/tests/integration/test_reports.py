"""Phase 10 测试：报告快照/渲染/下载权限/删除级联（真 PG + FakeLogStore）。"""

from __future__ import annotations

import sys
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.v1.logs import get_log_store
from app.core.errors import AppError
from app.reports.service import ReportSnapshot, render_report_files
from app.tests.integration.conftest import auth_delete, auth_post


class FakeAggStore:
    def report_snapshot(
        self, project_id: str, time_start: Any, time_end: Any
    ) -> dict[str, Any]:
        return {
            "totals": {"total": 120, "error": 18, "warning": 9},
            "trend": [
                {"bucket": "2026-06-01T10:00:00+00:00", "count": 80},
                {"bucket": "2026-06-01T11:00:00+00:00", "count": 40},
            ],
        }

    def get_event(self, project_id: str, event_id: str) -> dict[str, Any] | None:
        return None

    def context(self, project_id: str, event: dict, before: int, after: int) -> list:  # type: ignore[no-untyped-def]
        return []

    def search(self, params: Any) -> Any:  # type: ignore[no-untyped-def]
        from app.storage.clickhouse_logs import SearchResult

        return SearchResult(events=[], next_cursor=None)


@pytest.fixture()
def report_client(client: TestClient) -> TestClient:
    client.app.dependency_overrides[get_log_store] = lambda: FakeAggStore()
    yield client
    client.app.dependency_overrides.pop(get_log_store, None)


def _create(report_client: TestClient, project_id: str, formats: list[str]) -> Any:  # type: ignore[no-untyped-def]
    return auth_post(
        report_client,
        f"/api/v1/projects/{project_id}/reports",
        json={
            "title": "窗口报告",
            "window_start": "2026-06-01T00:00:00Z",
            "window_end": "2026-06-01T12:00:00Z",
            "formats": formats,
        },
    )


def test_report_create_render_and_download(report_client: TestClient, admin: dict) -> None:
    me = report_client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    resp = _create(report_client, project_id, ["html", "json", "csv"])
    assert resp.status_code == 201, resp.text
    report_id = resp.json()["id"]

    detail = report_client.get(f"/api/v1/reports/{report_id}").json()
    assert detail["data"]["totals"]["total"] == 120

    downloaded = report_client.get(
        f"/api/v1/reports/{report_id}/download", params={"fmt": "json"}
    )
    assert downloaded.status_code == 200
    assert b'"total": 120' in downloaded.content

    html = report_client.get(f"/api/v1/reports/{report_id}/download", params={"fmt": "html"})
    assert html.status_code == 200
    assert "LogMind 分析报告".encode() in html.content

    csv = report_client.get(f"/api/v1/reports/{report_id}/download", params={"fmt": "csv"})
    assert csv.status_code == 200
    assert b"totals,total,120" in csv.content

    listing = report_client.get(f"/api/v1/projects/{project_id}/reports").json()
    assert listing[0]["id"] == report_id


def test_report_download_missing_format_404(report_client: TestClient, admin: dict) -> None:
    me = report_client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    resp = _create(report_client, project_id, ["json"])
    report_id = resp.json()["id"]
    missing = report_client.get(
        f"/api/v1/reports/{report_id}/download", params={"fmt": "pdf"}
    )
    assert missing.status_code == 404


@pytest.mark.skipif(
    sys.platform == "linux",
    reason="容器镜像内置 pango，PDF 正常渲染；该用例验证 Windows 缺库场景",
)
def test_pdf_unavailable_outside_container(report_client: TestClient, admin: dict) -> None:
    """Windows 开发机缺 pango：明确 DEPENDENCY_UNAVAILABLE 而非静默降级。"""
    snapshot = ReportSnapshot(
        project_id="p",
        window_start="2026",
        window_end="2026",
        generated_at="2026",
        totals={},
        trend=[],
        top_anomalies=[],
    )
    from pathlib import Path

    tmp = Path("./.data-test/report-pdf-check")
    with pytest.raises(AppError) as exc:
        render_report_files(snapshot, tmp, ["pdf"])
    assert exc.value.code.value == "DEPENDENCY_UNAVAILABLE"


def test_report_delete_requires_project_admin(
    report_client: TestClient, admin: dict, make_user, make_member, make_client  # type: ignore[no-untyped-def]
) -> None:
    me = report_client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    resp = _create(report_client, project_id, ["json"])
    report_id = resp.json()["id"]

    make_user("viewer-del@test.local")
    make_member(project_id, "viewer-del@test.local", role="viewer")
    viewer = make_client()
    viewer.post(
        "/api/v1/auth/login",
        json={"email": "viewer-del@test.local", "password": "User-pass-1234"},
    )
    denied = viewer.delete(
        f"/api/v1/reports/{report_id}", headers={"X-CSRF-Token": "x"}
    )
    assert denied.status_code == 403

    ok = auth_delete(report_client, f"/api/v1/reports/{report_id}")
    assert ok.status_code == 204
    assert report_client.get(f"/api/v1/reports/{report_id}").status_code == 404


def test_dashboard_aggregates(report_client: TestClient, admin: dict) -> None:
    me = report_client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    resp = report_client.get(f"/api/v1/projects/{project_id}/dashboard")
    assert resp.status_code == 200
    body = resp.json()
    assert body["totals"]["total"] == 120
    assert len(body["trend"]) == 2
    assert body["open_anomalies"] == 0
