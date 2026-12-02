"""导入任务服务：状态机、取消、重试（重试幂等由 Phase 5 写入层保证）。"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode
from app.models import IngestionTask, LogFile, User
from app.models.enums import FileStatus, TaskStatus
from app.services.audit.service import write_audit

logger = logging.getLogger(__name__)


def create_ingestion_task(
    db: Session, *, log_file: LogFile, user: User
) -> IngestionTask:
    task = IngestionTask(
        project_id=log_file.project_id,
        source_id=log_file.source_id,
        log_file_id=log_file.id,
        status=TaskStatus.QUEUED,
        bytes_total=log_file.size_bytes,
        created_by=user.id,
    )
    db.add(task)
    db.flush()
    return task


def dispatch_ingestion(task: IngestionTask) -> bool:
    """投递到 Celery 队列；broker 不可用或派发关闭时任务保持 queued
    （scheduler 兜底重投，worker 侧按状态幂等跳过）。"""
    import logging

    from app.core.config import get_settings

    logger = logging.getLogger(__name__)
    if not get_settings().dispatch_enabled:
        return False
    try:
        from app.tasks.ingestion_tasks import run_ingestion

        run_ingestion.delay(str(task.id))
        return True
    except Exception as exc:  # broker 不可达/未部署：不阻塞上传主流程
        logger.warning("dispatch ingestion task %s failed: %s", task.id, exc)
        return False


def cancel_task(db: Session, *, task: IngestionTask, user: User, ip: str | None) -> IngestionTask:
    """queued → cancelled（立即可取消）；running → cancel_requested（Phase 5 worker 响应）。"""
    if task.status == TaskStatus.QUEUED:
        task.status = TaskStatus.CANCELLED
        task.finished_at = datetime.now(UTC)
    elif task.status == TaskStatus.RUNNING:
        task.status = TaskStatus.CANCEL_REQUESTED
    else:
        raise AppError(
            ErrorCode.CONFLICT, f"当前状态 {task.status.value} 不允许取消"
        )
    write_audit(
        db,
        action="task.cancelled",
        actor_user_id=user.id,
        project_id=task.project_id,
        resource_type="ingestion_task",
        resource_id=str(task.id),
        ip_address=ip,
    )
    db.commit()
    return task


def retry_task(db: Session, *, task: IngestionTask, user: User, ip: str | None) -> IngestionTask:
    """失败/取消的任务创建新任务重跑；原任务保留作为历史。"""
    if task.status not in (TaskStatus.FAILED, TaskStatus.CANCELLED, TaskStatus.PARTIAL):
        raise AppError(ErrorCode.CONFLICT, f"当前状态 {task.status.value} 不允许重试")
    log_file = db.get(LogFile, task.log_file_id)
    if log_file is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "原文件已不存在")
    new_task = create_ingestion_task(db, log_file=log_file, user=user)
    write_audit(
        db,
        action="task.retried",
        actor_user_id=user.id,
        project_id=task.project_id,
        resource_type="ingestion_task",
        resource_id=str(new_task.id),
        ip_address=ip,
        metadata={"retried_from": str(task.id)},
    )
    db.commit()
    return new_task


def mark_file_status(db: Session, *, task: IngestionTask, status: FileStatus) -> None:
    """任务终态时同步文件状态（worker 在 Phase 5 使用）。"""
    log_file = db.get(LogFile, task.log_file_id)
    if log_file is not None and log_file.status != FileStatus.ARCHIVED:
        log_file.status = status


def list_tasks(
    db: Session,
    project_id: UUID,
    *,
    status: TaskStatus | None = None,
    limit: int,
    offset: int,
) -> tuple[list[IngestionTask], int]:
    conditions = [IngestionTask.project_id == project_id]
    if status is not None:
        conditions.append(IngestionTask.status == status)
    total = db.execute(
        select(func.count()).select_from(IngestionTask).where(*conditions)
    ).scalar_one()
    stmt = (
        select(IngestionTask)
        .where(*conditions)
        .order_by(IngestionTask.created_at.desc(), IngestionTask.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(db.execute(stmt).scalars()), total


def get_task(db: Session, task_id: UUID) -> IngestionTask | None:
    return db.get(IngestionTask, task_id)


def project_usage_bytes(db: Session, project_id: UUID) -> int:
    """项目当前占用存储（按 log_files.size_bytes 求和）。"""
    from app.models import LogFile

    return db.execute(
        select(func.coalesce(func.sum(LogFile.size_bytes), 0)).where(
            LogFile.project_id == project_id,
            LogFile.status != FileStatus.FAILED,
        )
    ).scalar_one()
