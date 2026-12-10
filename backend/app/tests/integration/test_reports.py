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


# ---- CSV 公式注入防护 ----


def test_csv_safe_prefixes_formula_chars() -> None:
    from app.reports.service import csv_safe

    assert csv_safe("=cmd|'/c calc'!A1") == "'=cmd|'/c calc'!A1"
    assert csv_safe("+1234567890") == "'+1234567890"
    assert csv_safe("-2+3") == "'-2+3"
    assert csv_safe("@SUM(A1)") == "'@SUM(A1)"
    assert csv_safe("\t=1+1") == "'\t=1+1"
    assert csv_safe("\r=1+1") == "'\r=1+1"


def test_csv_safe_leaves_normal_text() -> None:
    from app.reports.service import csv_safe

    assert csv_safe("order timeout after 3s") == "order timeout after 3s"
    assert csv_safe(42) == "42"
    assert csv_safe(None) == ""


def test_rendered_csv_escapes_injected_title() -> None:
    """报告中的异常组标题来自日志（不可信输入），导出 CSV 时必须转义公式。"""
    from pathlib import Path

    from app.reports.service import ReportSnapshot, render_report_files

    snapshot = ReportSnapshot(
        project_id="p-1",
        window_start="2026-06-01T00:00:00Z",
        window_end="2026-06-02T00:00:00Z",
        generated_at="2026-06-02T00:00:00Z",
        totals={"total": 10, "error": 1},
        trend=[{"bucket": "2026-06-01T10:00:00Z", "count": 10}],
        top_anomalies=[
            {"title": "=HYPERLINK(\"http://evil\")", "severity": "high", "occurrence_count": 3}
        ],
    )
    import tempfile

    tmp = Path(tempfile.mkdtemp())
    files = render_report_files(snapshot, tmp, ["csv"])
    csv_text = (tmp / Path(files["csv"]).name).read_text(encoding="utf-8")
    # 注入的公式单元格必须以单引号开头（未被当作可执行公式）
    assert "'=HYPERLINK(" in csv_text
    assert "\n=HYPERLINK" not in csv_text


# ---- 仪表盘布局（V1.1 扩展） ----

def test_dashboard_layout_defaults(client: TestClient, admin: dict) -> None:
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    resp = client.get(f"/api/v1/projects/{project_id}/dashboard-layout")
    assert resp.status_code == 200
    body = resp.json()
    assert body["is_default"] is True
    assert [p["panel"] for p in body["panels"]][:2] == ["totals", "trend"]
    assert "custom_query" in body["available"]


def test_dashboard_layout_roundtrip(client: TestClient, admin: dict) -> None:
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    panels = [
        {"panel": "counts", "size": "sm"},
        {"panel": "trend", "size": "lg"},
        {"panel": "custom_query", "size": "md", "title": "支付错误", "query": "level:ERROR"},
    ]
    resp = client.put(
        f"/api/v1/projects/{project_id}/dashboard-layout",
        json={"panels": panels},
        headers={"X-CSRF-Token": client.cookies.get("logmind_csrf", "")},
    )
    assert resp.status_code == 200, resp.text
    body = client.get(f"/api/v1/projects/{project_id}/dashboard-layout").json()
    assert body["is_default"] is False
    assert [p["panel"] for p in body["panels"]] == ["counts", "trend", "custom_query"]
    assert body["panels"][2]["query"] == "level:ERROR"


def test_dashboard_layout_validation(client: TestClient, admin: dict) -> None:
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    headers = {"X-CSRF-Token": client.cookies.get("logmind_csrf", "")}
    bad_panel = client.put(
        f"/api/v1/projects/{project_id}/dashboard-layout",
        json={"panels": [{"panel": "nope"}]}, headers=headers,
    )
    assert bad_panel.status_code == 422
    empty = client.put(
        f"/api/v1/projects/{project_id}/dashboard-layout",
        json={"panels": []}, headers=headers,
    )
    assert empty.status_code == 422
    bad_query = client.put(
        f"/api/v1/projects/{project_id}/dashboard-layout",
        json={"panels": [{"panel": "custom_query", "query": "hacker:1"}]}, headers=headers,
    )
    assert bad_query.status_code == 422


def test_dashboard_layout_per_user(
    client: TestClient, admin: dict, make_user, make_member, make_client
) -> None:  # type: ignore[no-untyped-def]
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    headers = {"X-CSRF-Token": client.cookies.get("logmind_csrf", "")}
    client.put(
        f"/api/v1/projects/{project_id}/dashboard-layout",
        json={"panels": [{"panel": "counts"}]}, headers=headers,
    )
    make_user("viewer-dash@test.local")
    make_member(project_id, "viewer-dash@test.local", role="viewer")
    other = make_client()
    auth_post(other, "/api/v1/auth/login", json={
        "email": "viewer-dash@test.local", "password": "User-pass-1234",
    })
    # 另一用户看到的是自己的默认布局，而不是管理员保存的
    other_layout = other.get(f"/api/v1/projects/{project_id}/dashboard-layout").json()
    assert other_layout["is_default"] is True
    assert [p["panel"] for p in other_layout["panels"]][:2] == ["totals", "trend"]
