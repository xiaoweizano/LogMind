"""数据源管理补齐：详情/更新/删除 + 采集启停端点（API_AI_SPEC §2）。

watch/start|stop：切换数据源 status（active=参与 scheduler 采集；
disabled=暂停采集）。scan 端点在 sources.py（Phase 9）。
"""

from __future__ import annotations

import json as json_mod
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete

from app.api.v1.auth import client_ip
from app.core.errors import AppError, ErrorCode
from app.core.permissions import (
    CurrentUser,
    DbSession,
    check_project_access,
)
from app.models import CollectionOffset, DataSource, UploadSession
from app.models.enums import (
    COLLECTIBLE_SOURCE_TYPES,
    ProjectRole,
    SourceStatus,
)
from app.services.audit.service import write_audit

router = APIRouter(prefix="/sources", tags=["sources-management"])


def _source_or_404(db: DbSession, source_id: UUID) -> DataSource:
    source = db.get(DataSource, source_id)
    if source is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    return source


def _source_view(source: DataSource) -> dict[str, Any]:
    return {
        "id": str(source.id),
        "project_id": str(source.project_id),
        "name": source.name,
        "source_type": source.source_type.value,
        "config": json_mod.loads(str(source.config_json or "{}")),
        "status": source.status.value,
    }


class SourceUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    pattern: str | None = Field(default=None, max_length=200)
    status: str | None = Field(default=None, pattern="^(active|disabled)$")


class WatchRequest(BaseModel):
    enabled: bool


@router.get("/{source_id}")
def get_source(
    source_id: UUID,
    db: DbSession,
    user: CurrentUser,
) -> dict[str, Any]:
    source = _source_or_404(db, source_id)
    check_project_access(db, user, source.project_id, ProjectRole.VIEWER)
    return _source_view(source)


@router.patch("/{source_id}")
def update_source(
    source_id: UUID,
    payload: SourceUpdateRequest,
    request: Request,
    db: DbSession,
    user: CurrentUser,
) -> dict[str, Any]:
    source = _source_or_404(db, source_id)
    check_project_access(db, user, source.project_id, ProjectRole.PROJECT_ADMIN)
    changed: list[str] = []
    if payload.name is not None and payload.name != source.name:
        source.name = payload.name
        changed.append("name")
    if payload.pattern is not None:
        config: dict[str, Any] = json_mod.loads(str(source.config_json or "{}"))
        if config.get("pattern") != payload.pattern:
            config["pattern"] = payload.pattern
            source.config_json = json_mod.dumps(config)
            changed.append("pattern")
    if payload.status is not None and payload.status != source.status.value:
        source.status = SourceStatus(payload.status)
        changed.append("status")
    if not changed:
        raise AppError(ErrorCode.VALIDATION_ERROR, "没有需要更新的字段")
    write_audit(
        db,
        action="source.updated",
        actor_user_id=user.id,
        project_id=source.project_id,
        resource_type="data_source",
        resource_id=str(source.id),
        ip_address=client_ip(request),
        metadata={"changed": changed},
    )
    db.commit()
    return _source_view(source)


@router.delete("/{source_id}", status_code=204)
def delete_source(
    source_id: UUID,
    request: Request,
    db: DbSession,
    user: CurrentUser,
) -> None:
    from sqlalchemy import func, select

    from app.models import LogFile

    source = _source_or_404(db, source_id)
    check_project_access(db, user, source.project_id, ProjectRole.PROJECT_ADMIN)
    # 原始证据不可隐式删除：源下仍有日志文件时拒绝（须先删文件）
    file_count = db.execute(
        select(func.count()).select_from(LogFile).where(LogFile.source_id == source.id)
    ).scalar_one()
    if file_count:
        raise AppError(
            ErrorCode.CONFLICT,
            f"该数据源下仍有 {file_count} 个日志文件，请先删除文件",
        )
    db.execute(delete(CollectionOffset).where(CollectionOffset.source_id == source.id))
    db.execute(delete(UploadSession).where(UploadSession.source_id == source.id))
    db.delete(source)
    write_audit(
        db,
        action="source.deleted",
        actor_user_id=user.id,
        project_id=source.project_id,
        resource_type="data_source",
        resource_id=str(source.id),
        ip_address=client_ip(request),
        metadata={"name": source.name},
    )
    db.commit()


@router.post("/{source_id}/watch/start")
def watch_start(
    source_id: UUID,
    request: Request,
    db: DbSession,
    user: CurrentUser,
) -> dict[str, str]:
    source = _source_or_404(db, source_id)
    check_project_access(db, user, source.project_id, ProjectRole.PROJECT_ADMIN)
    if source.source_type not in COLLECTIBLE_SOURCE_TYPES:
        raise AppError(ErrorCode.VALIDATION_ERROR, "仅采集类数据源支持采集启停")
    source.status = SourceStatus.ACTIVE
    write_audit(
        db,
        action="source.watch_started",
        actor_user_id=user.id,
        project_id=source.project_id,
        resource_type="data_source",
        resource_id=str(source.id),
        ip_address=client_ip(request),
    )
    db.commit()
    return {"source_id": str(source.id), "status": "active"}


@router.post("/{source_id}/watch/stop")
def watch_stop(
    source_id: UUID,
    request: Request,
    db: DbSession,
    user: CurrentUser,
) -> dict[str, str]:
    source = _source_or_404(db, source_id)
    check_project_access(db, user, source.project_id, ProjectRole.PROJECT_ADMIN)
    if source.source_type not in COLLECTIBLE_SOURCE_TYPES:
        raise AppError(ErrorCode.VALIDATION_ERROR, "仅采集类数据源支持采集启停")
    source.status = SourceStatus.DISABLED
    write_audit(
        db,
        action="source.watch_stopped",
        actor_user_id=user.id,
        project_id=source.project_id,
        resource_type="data_source",
        resource_id=str(source.id),
        ip_address=client_ip(request),
    )
    db.commit()
    return {"source_id": str(source.id), "status": "disabled"}
