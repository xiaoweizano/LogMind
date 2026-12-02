"""数据源（目录采集）与扫描 allowlist API（Phase 9）。"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.api.v1.auth import client_ip
from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorCode
from app.core.permissions import (
    CurrentUser,
    DbSession,
    ProjectContext,
    SystemAdmin,
    check_project_access,
    require_project_role,
)
from app.ingestion.directory import PathNotAllowedError, assert_path_allowed
from app.models import DataSource, ScanAllowlist
from app.models.enums import DataSourceType, ProjectRole, SourceStatus
from app.schemas.common import clamp_paging
from app.services.audit.service import write_audit
from app.storage.clickhouse_events import ClickHouseEventsSink

router = APIRouter(tags=["sources"])

ProjectAnalystCtx = Annotated[
    ProjectContext, Depends(require_project_role(ProjectRole.ANALYST))
]
ProjectViewerCtx = Annotated[
    ProjectContext, Depends(require_project_role(ProjectRole.VIEWER))
]


class DirectorySourceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    path: str = Field(min_length=1, max_length=500)
    pattern: str = Field(default="*.log", max_length=200)


class AllowlistRequest(BaseModel):
    path: str = Field(min_length=1, max_length=500)


def _load_allowlist(db: DbSession) -> list[str]:
    from sqlalchemy import select

    rows = db.execute(select(ScanAllowlist).where(ScanAllowlist.enabled == 1)).scalars().all()
    return [r.path for r in rows]


def _source_or_404(db: DbSession, source_id: UUID) -> DataSource:
    source = db.get(DataSource, source_id)
    if source is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    return source


@router.post("/admin/scan-allowlist", status_code=201)
def add_allowlist_entry(
    payload: AllowlistRequest,
    admin: SystemAdmin,
    db: DbSession,
    request: Request,
) -> dict[str, Any]:
    path = Path(payload.path)
    if not path.is_absolute():
        raise AppError(ErrorCode.VALIDATION_ERROR, "必须是绝对路径")
    if not path.is_dir():
        raise AppError(ErrorCode.VALIDATION_ERROR, "目录不存在")
    resolved = str(path.resolve())
    from sqlalchemy import select

    existing = db.execute(
        select(ScanAllowlist).where(ScanAllowlist.path == resolved)
    ).scalar_one_or_none()
    if existing is not None:
        raise AppError(ErrorCode.CONFLICT, "路径已登记")
    entry = ScanAllowlist(path=resolved, created_by=admin.id)
    db.add(entry)
    write_audit(
        db,
        action="scan_allowlist.added",
        actor_user_id=admin.id,
        resource_type="scan_allowlist",
        resource_id=str(entry.id),
        ip_address=client_ip(request),
        metadata={"path": resolved},
    )
    db.commit()
    return {"id": str(entry.id), "path": entry.path}


@router.get("/admin/scan-allowlist")
def list_allowlist(admin: SystemAdmin, db: DbSession) -> list[dict[str, Any]]:
    from sqlalchemy import select

    rows = db.execute(select(ScanAllowlist)).scalars().all()
    return [
        {"id": str(r.id), "path": r.path, "enabled": bool(r.enabled)} for r in rows
    ]


@router.delete("/admin/scan-allowlist/{entry_id}", status_code=204)
def delete_allowlist_entry(
    entry_id: UUID,
    admin: SystemAdmin,
    db: DbSession,
    request: Request,
) -> None:
    entry = db.get(ScanAllowlist, entry_id)
    if entry is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    db.delete(entry)
    write_audit(
        db,
        action="scan_allowlist.removed",
        actor_user_id=admin.id,
        resource_type="scan_allowlist",
        resource_id=str(entry_id),
        ip_address=client_ip(request),
        metadata={"path": entry.path},
    )
    db.commit()


@router.post("/projects/{project_id}/sources", status_code=201)
def create_directory_source(
    project_id: UUID,
    payload: DirectorySourceRequest,
    ctx: ProjectAnalystCtx,
    db: DbSession,
    request: Request,
) -> dict[str, Any]:
    allowlist = _load_allowlist(db)
    try:
        assert_path_allowed(Path(payload.path), allowlist)
    except PathNotAllowedError as exc:
        raise AppError(ErrorCode.PERMISSION_DENIED, str(exc)) from exc
    import json as json_mod

    source = DataSource(
        project_id=project_id,
        name=payload.name,
        source_type=DataSourceType.DIRECTORY,
        config_json=json_mod.dumps({"path": payload.path, "pattern": payload.pattern}),
        status=SourceStatus.ACTIVE,
        created_by=ctx.user.id,
    )
    db.add(source)
    db.flush()
    write_audit(
        db,
        action="source.created",
        actor_user_id=ctx.user.id,
        project_id=project_id,
        resource_type="data_source",
        resource_id=str(source.id),
        ip_address=client_ip(request),
        metadata={"name": payload.name, "path": payload.path},
    )
    db.commit()
    return {
        "id": str(source.id),
        "name": source.name,
        "source_type": source.source_type.value,
        "config": json_mod.loads(str(source.config_json)),
    }


@router.get("/projects/{project_id}/sources")
def list_sources(
    project_id: UUID,
    ctx: ProjectViewerCtx,
    db: DbSession,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    import json as json_mod

    from sqlalchemy import select

    limit_n, offset_n = clamp_paging(limit, offset)
    rows = db.execute(
        select(DataSource)
        .where(DataSource.project_id == project_id)
        .limit(limit_n)
        .offset(offset_n)
    ).scalars().all()
    return [
        {
            "id": str(s.id),
            "name": s.name,
            "source_type": s.source_type.value,
            "config": json_mod.loads(str(s.config_json or "{}")),
            "status": s.status.value,
        }
        for s in rows
    ]


@router.post("/sources/{source_id}/scan")
def trigger_scan(
    source_id: UUID,
    ctx: ProjectViewerCtx,
    request: Request,
    db: DbSession,
    user: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """手动触发一次扫描（analyst+；校验成员资格与 allowlist）。"""
    del ctx  # 仅用于路由文档；实际校验在下方
    source = _source_or_404(db, source_id)
    check = check_project_access(db, user, source.project_id, ProjectRole.ANALYST)
    del check
    if source.source_type != DataSourceType.DIRECTORY:
        raise AppError(ErrorCode.VALIDATION_ERROR, "仅目录数据源支持扫描")
    allowlist = _load_allowlist(db)
    from app.ingestion.directory import DirectoryCollector

    collector = DirectoryCollector(
        db, source=source, sink=ClickHouseEventsSink(), allowlist=allowlist
    )
    try:
        results = collector.collect()
    except PathNotAllowedError as exc:
        raise AppError(ErrorCode.PERMISSION_DENIED, str(exc)) from exc
    write_audit(
        db,
        action="source.scanned",
        actor_user_id=user.id,
        project_id=source.project_id,
        resource_type="data_source",
        resource_id=str(source.id),
        ip_address=client_ip(request),
        metadata={"files": len(results)},
    )
    db.commit()
    return {
        "files": [
            {
                "file_name": r.file_name,
                "generation": r.generation,
                "events_emitted": r.events_emitted,
                "new_offset": r.new_offset,
                "rotated": r.rotated,
            }
            for r in results
        ]
    }
