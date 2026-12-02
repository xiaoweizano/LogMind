"""导入任务 API：列表、详情、取消、重试。"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.api.v1.auth import client_ip
from app.core.errors import AppError, ErrorCode
from app.core.permissions import (
    CurrentUser,
    DbSession,
    ProjectContext,
    check_project_access,
    require_project_role,
)
from app.models import IngestionTask
from app.models.enums import ProjectRole, TaskStatus
from app.schemas.common import Page, clamp_paging
from app.schemas.files import TaskOut
from app.services.tasks import service as tasks_service

router = APIRouter(tags=["tasks"])

ProjectViewerCtx = Annotated[
    ProjectContext, Depends(require_project_role(ProjectRole.VIEWER))
]
ProjectAnalystCtx = Annotated[
    ProjectContext, Depends(require_project_role(ProjectRole.ANALYST))
]


def _task_out(task: IngestionTask) -> TaskOut:
    return TaskOut(
        id=task.id,
        project_id=task.project_id,
        source_id=task.source_id,
        log_file_id=task.log_file_id,
        status=task.status.value,
        bytes_total=task.bytes_total,
        bytes_processed=task.bytes_processed,
        events_parsed=task.events_parsed,
        events_written=task.events_written,
        parse_errors=task.parse_errors,
        current_stage=task.current_stage,
        error_code=task.error_code,
        error_message=task.error_message,
        started_at=task.started_at,
        finished_at=task.finished_at,
        created_at=task.created_at,
    )


def _task_or_404(db: DbSession, task_id: UUID) -> IngestionTask:
    task = tasks_service.get_task(db, task_id)
    if task is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    return task


@router.get("/projects/{project_id}/tasks", response_model=Page[TaskOut])
def list_project_tasks(
    project_id: UUID,
    ctx: ProjectViewerCtx,
    db: DbSession,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> Page[TaskOut]:
    limit_n, offset_n = clamp_paging(limit, offset)
    status_filter = TaskStatus(status) if status else None
    tasks, total = tasks_service.list_tasks(
        db, project_id, status=status_filter, limit=limit_n, offset=offset_n
    )
    return Page(items=[_task_out(t) for t in tasks], total=total, limit=limit_n, offset=offset_n)


@router.get("/tasks/{task_id}", response_model=TaskOut)
def get_task(task_id: UUID, db: DbSession, user: CurrentUser) -> TaskOut:
    task = _task_or_404(db, task_id)
    check_project_access(db, user, task.project_id, ProjectRole.VIEWER)
    return _task_out(task)


@router.post("/tasks/{task_id}/cancel", response_model=TaskOut)
def cancel_task(
    task_id: UUID,
    request: Request,
    db: DbSession,
    user: CurrentUser,
) -> TaskOut:
    task = _task_or_404(db, task_id)
    check_project_access(db, user, task.project_id, ProjectRole.ANALYST)
    updated = tasks_service.cancel_task(db, task=task, user=user, ip=client_ip(request))
    return _task_out(updated)


@router.post("/tasks/{task_id}/retry", response_model=TaskOut, status_code=201)
def retry_task(
    task_id: UUID,
    request: Request,
    db: DbSession,
    user: CurrentUser,
) -> TaskOut:
    task = _task_or_404(db, task_id)
    check_project_access(db, user, task.project_id, ProjectRole.ANALYST)
    new_task = tasks_service.retry_task(db, task=task, user=user, ip=client_ip(request))
    return _task_out(new_task)
