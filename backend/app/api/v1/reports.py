"""报告 API：创建（快照+渲染）、列表、详情、下载（权限+审计）、删除。"""

from __future__ import annotations

from datetime import UTC
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.api.v1.auth import client_ip
from app.api.v1.logs import LogStoreDep
from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorCode
from app.core.permissions import (
    CurrentUser,
    DbSession,
    ProjectContext,
    check_project_access,
    require_project_role,
)
from app.models import Report
from app.models.enums import ProjectRole
from app.reports.service import ReportSnapshot, render_report_files, safe_join
from app.services.audit.service import write_audit
from app.storage.raw_files import RawFileStore

router = APIRouter(tags=["reports"])

ProjectViewerCtx = Annotated[
    ProjectContext, Depends(require_project_role(ProjectRole.VIEWER))
]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def get_report_store(settings: SettingsDep) -> RawFileStore:
    store = RawFileStore(settings.data_dir)
    store.ensure_layout()
    return store


ReportStoreDep = Annotated[RawFileStore, Depends(get_report_store)]


class ReportCreateRequest(BaseModel):
    title: str = Field(default="", max_length=200)
    window_start: str
    window_end: str
    formats: list[str] = Field(default_factory=lambda: ["html", "json", "csv"])


@router.get("/projects/{project_id}/dashboard")
def project_dashboard(
    project_id: UUID,
    ctx: ProjectViewerCtx,
    db: DbSession,
    store: LogStoreDep,
) -> dict[str, Any]:
    """工作台聚合：近 24h 统计 + 趋势 + open 异常/问题数 + 最近任务。"""
    from datetime import datetime, timedelta

    from sqlalchemy import func, select

    from app.models import AnomalyGroup, Incident, IngestionTask
    from app.models.detection import AnomalyStatus, IncidentStatus
    from app.models.enums import TaskStatus

    now = datetime.now(UTC)
    window_start = now - timedelta(hours=24)
    snapshot = store.report_snapshot(str(project_id), window_start, now)
    open_anomalies = db.execute(
        select(func.count())
        .select_from(AnomalyGroup)
        .where(AnomalyGroup.project_id == project_id,
               AnomalyGroup.status == AnomalyStatus.OPEN)
    ).scalar_one()
    open_incidents = db.execute(
        select(func.count())
        .select_from(Incident)
        .where(Incident.project_id == project_id,
               Incident.status == IncidentStatus.OPEN)
    ).scalar_one()
    recent_tasks = db.execute(
        select(IngestionTask)
        .where(IngestionTask.project_id == project_id)
        .order_by(IngestionTask.created_at.desc())
        .limit(5)
    ).scalars().all()
    queued_tasks = db.execute(
        select(func.count())
        .select_from(IngestionTask)
        .where(IngestionTask.project_id == project_id,
               IngestionTask.status == TaskStatus.QUEUED)
    ).scalar_one()
    return {
        "window": {"start": window_start.isoformat(), "end": now.isoformat()},
        "totals": snapshot.get("totals", {}),
        "trend": snapshot.get("trend", []),
        "open_anomalies": open_anomalies,
        "open_incidents": open_incidents,
        "queued_tasks": queued_tasks,
        "recent_tasks": [
            {"id": str(t.id), "status": t.status.value,
             "bytes_processed": t.bytes_processed, "events_written": t.events_written}
            for t in recent_tasks
        ],
    }


@router.post("/projects/{project_id}/reports", status_code=201)
def create_report(
    project_id: UUID,
    payload: ReportCreateRequest,
    ctx: ProjectViewerCtx,
    db: DbSession,
    store: LogStoreDep,
    request: Request,
    settings: SettingsDep,
    report_store: ReportStoreDep,
) -> dict[str, Any]:
    from datetime import datetime

    try:
        time_start = datetime.fromisoformat(payload.window_start.replace("Z", "+00:00"))
        time_end = datetime.fromisoformat(payload.window_end.replace("Z", "+00:00"))
    except ValueError as exc:
        raise AppError(ErrorCode.VALIDATION_ERROR, "时间格式无效") from exc
    if time_end <= time_start:
        raise AppError(ErrorCode.VALIDATION_ERROR, "时间范围无效")

    snapshot_data = store.report_snapshot(str(project_id), time_start, time_end)
    from sqlalchemy import desc, select

    from app.models import AnomalyGroup

    top_groups = db.execute(
        select(AnomalyGroup)
        .where(AnomalyGroup.project_id == project_id)
        .order_by(desc(AnomalyGroup.occurrence_count))
        .limit(10)
    ).scalars().all()
    snapshot_data["top_anomalies"] = [
        {"title": g.title, "severity": g.severity.value,
         "occurrence_count": g.occurrence_count}
        for g in top_groups
    ]
    snapshot = ReportSnapshot(
        project_id=str(project_id),
        window_start=time_start.isoformat(),
        window_end=time_end.isoformat(),
        generated_at=datetime.now(UTC).isoformat(),
        totals=snapshot_data.get("totals", {}),
        trend=snapshot_data.get("trend", []),
        top_anomalies=snapshot_data.get("top_anomalies", []),
    )
    target_dir = report_store.reports_dir / str(project_id) / "staging"
    file_paths = render_report_files(snapshot, target_dir, payload.formats)

    # 渲染完成 → 移入最终目录（随机名已由 render 生成）
    report = Report(
        project_id=project_id,
        title=payload.title or f"报告 {time_start:%Y-%m-%d} ~ {time_end:%Y-%m-%d}",
        window_start=time_start,
        window_end=time_end,
        params_json={"formats": payload.formats},
        data_json=snapshot_data,
        file_paths=file_paths,
        status="ready",
        created_by=ctx.user.id,
    )
    db.add(report)
    db.flush()
    # 重命名目录为报告 ID（随机文件名 + 服务端目录，用户输入不入路径）
    final_dir = report_store.reports_dir / str(project_id) / str(report.id)
    target_dir.rename(final_dir)
    report.file_paths = {
        fmt: f"{str(report.id)}/{Path(rel).name}" for fmt, rel in file_paths.items()
    }
    write_audit(
        db,
        action="report.created",
        actor_user_id=ctx.user.id,
        project_id=project_id,
        resource_type="report",
        resource_id=str(report.id),
        ip_address=client_ip(request),
        metadata={"formats": payload.formats},
    )
    db.commit()
    return _report_out(report)


def _report_out(r: Report) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "project_id": str(r.project_id),
        "title": r.title,
        "window_start": r.window_start.isoformat(),
        "window_end": r.window_end.isoformat(),
        "formats": list((r.file_paths or {}).keys()),
        "status": r.status,
        "created_at": r.created_at.isoformat(),
    }


def _report_or_404(db: DbSession, user: CurrentUser, report_id: UUID) -> Report:
    report = db.get(Report, report_id)
    if report is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    check_project_access(db, user, report.project_id, ProjectRole.VIEWER)
    return report


@router.get("/projects/{project_id}/reports")
def list_reports(
    project_id: UUID,
    ctx: ProjectViewerCtx,
    db: DbSession,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    from sqlalchemy import select

    rows = db.execute(
        select(Report)
        .where(Report.project_id == project_id)
        .order_by(Report.created_at.desc())
        .limit(min(limit, 100))
        .offset(max(offset, 0))
    ).scalars().all()
    return [_report_out(r) for r in rows]


@router.get("/reports/{report_id}")
def get_report(report_id: UUID, db: DbSession, user: CurrentUser) -> dict[str, Any]:
    report = _report_or_404(db, user, report_id)
    return {**_report_out(report), "data": report.data_json}


@router.get("/reports/{report_id}/download")
def download_report(
    report_id: UUID,
    fmt: str,
    db: DbSession,
    user: CurrentUser,
    settings: SettingsDep,
    report_store: ReportStoreDep,
    request: Request,
) -> FileResponse:
    report = _report_or_404(db, user, report_id)
    rel = (report.file_paths or {}).get(fmt)
    if not rel:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "该格式不存在")
    path = safe_join(report_store.reports_dir / str(report.project_id), rel)
    write_audit(
        db,
        action="report.downloaded",
        actor_user_id=user.id,
        project_id=report.project_id,
        resource_type="report",
        resource_id=str(report.id),
        ip_address=client_ip(request),
        metadata={"fmt": fmt},
    )
    db.commit()
    media = {
        "html": "text/html",
        "pdf": "application/pdf",
        "json": "application/json",
        "csv": "text/csv",
    }.get(fmt, "application/octet-stream")
    return FileResponse(path, media_type=media, filename=f"report-{report.id}.{fmt}")


@router.delete("/reports/{report_id}", status_code=204)
def delete_report(
    report_id: UUID,
    request: Request,
    db: DbSession,
    user: CurrentUser,
    settings: SettingsDep,
    report_store: ReportStoreDep,
) -> None:
    report = _report_or_404(db, user, report_id)
    check_project_access(db, user, report.project_id, ProjectRole.PROJECT_ADMIN)
    for rel in (report.file_paths or {}).values():
        try:
            path = safe_join(report_store.reports_dir / str(report.project_id), rel)
            if path.exists():
                path.unlink()
        except AppError:
            pass
    db.delete(report)
    write_audit(
        db,
        action="report.deleted",
        actor_user_id=user.id,
        project_id=report.project_id,
        resource_type="report",
        resource_id=str(report.id),
        ip_address=client_ip(request),
    )
    db.commit()



# ---- 仪表盘自定义面板（V1.1 扩展：按用户 × 项目保存布局） ----

PANEL_KINDS = ("totals", "trend", "counts", "tasks", "health", "custom_query")
PANEL_SIZES = ("sm", "md", "lg")

DEFAULT_DASHBOARD_PANELS: list[dict[str, Any]] = [
    {"panel": "totals", "size": "sm"},
    {"panel": "trend", "size": "lg"},
    {"panel": "counts", "size": "sm"},
    {"panel": "tasks", "size": "md"},
]


class PanelSpec(BaseModel):
    panel: str
    size: str = "md"
    title: str | None = Field(default=None, max_length=100)
    query: str | None = Field(default=None, max_length=1024)


class DashboardLayoutRequest(BaseModel):
    panels: list[PanelSpec] = Field(max_length=20)


def _validate_panels(panels: list[PanelSpec]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for spec in panels:
        if spec.panel not in PANEL_KINDS:
            raise AppError(ErrorCode.VALIDATION_ERROR, f"未知面板类型: {spec.panel}")
        if spec.size not in PANEL_SIZES:
            raise AppError(ErrorCode.VALIDATION_ERROR, f"面板尺寸无效: {spec.size}")
        if spec.panel == "custom_query":
            if not spec.query:
                raise AppError(ErrorCode.VALIDATION_ERROR, "自定义查询面板需填写查询条件")
            from app.search.query import parse_query

            parse_query(spec.query)  # 语法错误 → 422
            key = f"custom_query:{spec.query}"
        else:
            key = spec.panel
        if key in seen:
            raise AppError(ErrorCode.VALIDATION_ERROR, f"面板重复: {spec.panel}")
        seen.add(key)
        out.append(
            {"panel": spec.panel, "size": spec.size, "title": spec.title, "query": spec.query}
        )
    return out


def _user_dashboard_layout(
    db: DbSession, user_id: UUID, project_id: UUID
) -> list[dict[str, Any]]:
    from sqlalchemy import select

    from app.models import DashboardLayout

    row = db.execute(
        select(DashboardLayout).where(
            DashboardLayout.user_id == user_id,
            DashboardLayout.project_id == project_id,
        )
    ).scalar_one_or_none()
    if row is None or not isinstance(row.layout_json, dict):
        return list(DEFAULT_DASHBOARD_PANELS)
    panels = row.layout_json.get("panels")
    return panels if isinstance(panels, list) else list(DEFAULT_DASHBOARD_PANELS)


@router.get("/projects/{project_id}/dashboard-layout")
def get_dashboard_layout(
    project_id: UUID, ctx: ProjectViewerCtx, db: DbSession
) -> dict[str, Any]:
    return {
        "panels": _user_dashboard_layout(db, ctx.user.id, project_id),
        "available": list(PANEL_KINDS),
        "sizes": list(PANEL_SIZES),
        "is_default": _is_default_layout(db, ctx.user.id, project_id),
    }


def _is_default_layout(db: DbSession, user_id: UUID, project_id: UUID) -> bool:
    from sqlalchemy import select

    from app.models import DashboardLayout

    row = db.execute(
        select(DashboardLayout.id).where(
            DashboardLayout.user_id == user_id,
            DashboardLayout.project_id == project_id,
        )
    ).scalar_one_or_none()
    return row is None


@router.put("/projects/{project_id}/dashboard-layout")
def put_dashboard_layout(
    project_id: UUID,
    payload: DashboardLayoutRequest,
    ctx: ProjectViewerCtx,
    db: DbSession,
    request: Request,
) -> dict[str, Any]:
    from sqlalchemy import select

    from app.models import DashboardLayout

    if not payload.panels:
        raise AppError(ErrorCode.VALIDATION_ERROR, "至少保留一个面板")
    panels = _validate_panels(payload.panels)
    row = db.execute(
        select(DashboardLayout).where(
            DashboardLayout.user_id == ctx.user.id,
            DashboardLayout.project_id == project_id,
        )
    ).scalar_one_or_none()
    if row is None:
        row = DashboardLayout(
            user_id=ctx.user.id, project_id=project_id, layout_json={"panels": panels}
        )
        db.add(row)
    else:
        row.layout_json = {"panels": panels}
    write_audit(
        db,
        action="dashboard.panels_updated",
        actor_user_id=ctx.user.id,
        project_id=project_id,
        resource_type="dashboard_layout",
        ip_address=client_ip(request),
        metadata={"panels": [p["panel"] for p in panels]},
    )
    db.commit()
    return {"panels": panels}


class PanelQueryRequest(BaseModel):
    query: str = Field(default="", max_length=1024)
    hours: int = Field(default=24, ge=1, le=168)


@router.post("/projects/{project_id}/dashboard/panel-data")
def query_panel(
    project_id: UUID,
    payload: PanelQueryRequest,
    ctx: ProjectViewerCtx,
    db: DbSession,
    store: LogStoreDep,
    request: Request,
) -> dict[str, Any]:
    """自定义查询面板取数：时间窗/条数有上限，审计每次取数。"""
    from datetime import datetime, timedelta

    from app.search.query import parse_query
    from app.storage.clickhouse_logs import SearchParams

    parsed = parse_query(payload.query)
    now = datetime.now(UTC)
    result = store.search(
        SearchParams(
            project_id=str(project_id),
            time_start=now - timedelta(hours=payload.hours),
            time_end=now,
            filters={},
            parsed=parsed,
            cursor=None,
            limit=5,
        )
    )
    write_audit(
        db,
        action="dashboard.panel_queried",
        actor_user_id=ctx.user.id,
        project_id=project_id,
        resource_type="dashboard_panel",
        ip_address=client_ip(request),
        metadata={"q": payload.query[:200], "hours": payload.hours},
    )
    db.commit()
    from app.api.v1.logs import _serialize_event

    return {
        "events": [_serialize_event(e) for e in result.events],
        "has_more": result.next_cursor is not None,
    }
