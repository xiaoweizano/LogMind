"""摄取执行服务：批次写入 → checkpoint 推进 → 取消/恢复（ADR-0003 状态机）。

本模块是 Phase 5 的核心：Celery 任务是它的薄壳；测试直接调用并注入 FakeSink。
幂等保证：stable event_id（batching.make_event_id）+ ReplacingMergeTree 合并去重；
恢复：重放 task_checkpoints.committed_offset 之后的事件（前缀重新解析但不重写）。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.postgres import session_scope
from app.ingestion.batching import (
    BatchBuffer,
    CancelledError,
    EventsSink,
    event_to_row,
    make_event_id,
)
from app.ingestion.pipeline import FileEventPipeline
from app.models import FileGeneration, IngestionTask, LogFile, TaskBatch, TaskCheckpoint
from app.models.enums import FileStatus, TaskStatus
from app.models.ingestion import BatchStatus

logger = logging.getLogger(__name__)

PROGRESS_INTERVAL_SECONDS = 2.0


class IngestionRetryableError(Exception):
    """可重试错误（下游存储瞬时不可用）：任务回退 queued，由 Celery 重试。"""


def _terminal(status: TaskStatus) -> bool:
    # cancelled 不算终态：可从 checkpoint 恢复续跑（ADR-0003）
    return status in (
        TaskStatus.SUCCEEDED,
        TaskStatus.FAILED,
        TaskStatus.PARTIAL,
    )


def build_cancel_check(task_id: str) -> Callable[[], bool]:
    """worker 使用的取消检查：每批次重读任务状态（fresh session）。"""

    def check() -> bool:
        with session_scope() as db:
            task = db.get(IngestionTask, UUID(task_id))
            return task is not None and task.status == TaskStatus.CANCEL_REQUESTED

    return check


def execute_ingestion(
    task_id: str,
    *,
    sink: EventsSink,
    index_sink: EventsSink | None = None,
    cancel_check: Callable[[], bool] | None = None,
    max_batch_events: int = 5000,
    max_batch_bytes: int = 8 * 1024 * 1024,
) -> dict[str, object]:
    """执行/恢复一次导入任务。sink 必须由调用方注入（worker 注入 CH sink）。"""
    settings = get_settings()

    with session_scope() as db:
        task = db.get(IngestionTask, UUID(task_id))
        if task is None:
            raise ValueError(f"ingestion task not found: {task_id}")
        if _terminal(task.status):
            return {"skipped": True, "reason": f"task already {task.status.value}"}
        if task.status == TaskStatus.CANCEL_REQUESTED:
            task.status = TaskStatus.CANCELLED
            task.finished_at = datetime.now(UTC)
            db.commit()
            return {"skipped": True, "reason": "cancelled before start"}

        log_file = db.get(LogFile, task.log_file_id)
        generation = (
            db.execute(
                select(FileGeneration)
                .where(FileGeneration.log_file_id == task.log_file_id)
                .order_by(FileGeneration.generation.desc())
            )
            .scalars()
            .first()
        )
        if log_file is None or generation is None:
            task.status = TaskStatus.FAILED
            task.error_code = "FILE_NOT_FOUND"
            task.error_message = "原始文件或 generation 缺失"
            task.finished_at = datetime.now(UTC)
            db.commit()
            raise ValueError("log file or generation missing")

        task.status = TaskStatus.RUNNING
        task.started_at = task.started_at or datetime.now(UTC)
        task.current_stage = "parsing"
        db.commit()

        checkpoint = db.execute(
            select(TaskCheckpoint).where(TaskCheckpoint.task_id == task.id)
        ).scalar_one_or_none()
        committed_offset = checkpoint.committed_offset if checkpoint else 0
        batch_seq = (checkpoint.committed_batch_seq if checkpoint else 0) + 1

    file_path = settings.data_dir / log_file.storage_key
    pipeline = FileEventPipeline(
        max_line_bytes=settings.max_line_bytes,
        chunk_size=settings.read_chunk_bytes,
    )

    buffer = BatchBuffer(max_events=max_batch_events, max_bytes=max_batch_bytes)
    generation_key = str(generation.generation)
    source_key = str(log_file.source_id)
    events_written = 0
    parse_errors = 0
    bytes_seen = committed_offset
    batch_start_offset = committed_offset
    result_status = TaskStatus.SUCCEEDED

    def flush_batch(db: Session, byte_end: int) -> None:
        nonlocal batch_seq, events_written, batch_start_offset
        rows = buffer.take()
        if not rows:
            return
        batch = TaskBatch(
            task_id=task.id,
            batch_seq=batch_seq,
            byte_start=batch_start_offset,
            byte_end=byte_end,
            events_count=len(rows),
            status=BatchStatus.PENDING.value,
        )
        db.add(batch)
        db.flush()
        try:
            sink.write(rows, batch_seq)
        except Exception as exc:
            batch.status = BatchStatus.FAILED
            raise IngestionRetryableError(
                f"sink write failed at batch {batch_seq}: {exc}"
            ) from exc
        batch.status = BatchStatus.COMMITTED
        # 可选二级索引（OpenSearch）：失败降级 os_skipped，不影响事件主存储（ACCEPTANCE §4）
        if index_sink is not None:
            try:
                index_sink.write(rows, batch_seq)
                batch.status = BatchStatus.OS_COMMITTED
            except Exception:
                logger.exception("index sink failed; batch %s marked os_skipped", batch_seq)
                batch.status = BatchStatus.OS_SKIPPED
        _upsert_checkpoint(db, task.id, generation.id, byte_end, batch_seq)
        events_written += len(rows)
        batch_seq += 1
        batch_start_offset = byte_end
        db.commit()

    try:
        with session_scope() as progress_db:
            last_progress = datetime.now(UTC)
            for event in pipeline.iter_events(file_path):
                if event.byte_end <= committed_offset:
                    continue  # 恢复：跳过已提交前缀
                if event.truncated or event.event.parse_status == "error":
                    parse_errors += 1
                event_id = make_event_id(
                    source_id=source_key,
                    file_generation=generation_key,
                    byte_start=event.byte_start,
                    byte_end=event.byte_end,
                    parser_version=event.event.parser_version,
                )
                row = event_to_row(
                    event,
                    event_id=event_id,
                    project_id=str(log_file.project_id),
                    source_id=source_key,
                    file_id=str(log_file.id),
                    file_generation_id=str(generation.id),
                )
                if buffer.add(row):
                    flush_batch(progress_db, event.byte_end)
                bytes_seen = event.byte_end
                now = datetime.now(UTC)
                if (now - last_progress).total_seconds() >= PROGRESS_INTERVAL_SECONDS:
                    last_progress = now
                    _update_progress(progress_db, task.id, bytes_seen)
                if cancel_check is not None and cancel_check():
                    raise CancelledError("task cancel_requested")
            flush_batch(progress_db, bytes_seen)
            _update_progress(progress_db, task.id, bytes_seen)
    except CancelledError:
        result_status = TaskStatus.CANCELLED
    except IngestionRetryableError as exc:
        # 回退 queued：Celery 重试会重新进入本函数并从 checkpoint 恢复
        with session_scope() as err_db:
            failed = err_db.get(IngestionTask, task.id)
            assert failed is not None
            failed.status = TaskStatus.QUEUED
            failed.error_code = "SINK_WRITE_FAILED"
            failed.error_message = str(exc)[:500]
            err_db.commit()
        raise

    with session_scope() as final_db:
        finished = final_db.get(IngestionTask, task.id)
        assert finished is not None
        finished.status = result_status
        finished.bytes_processed = bytes_seen
        finished.events_written = (finished.events_written or 0) + events_written
        finished.parse_errors = (finished.parse_errors or 0) + parse_errors
        finished.current_stage = "done"
        finished.finished_at = datetime.now(UTC)
        if result_status == TaskStatus.SUCCEEDED and log_file.status == FileStatus.IMPORTING:
            log_file.status = FileStatus.READY
            final_db.add(log_file)
        final_db.commit()

    return {
        "task_id": task_id,
        "status": result_status.value,
        "events_written": events_written,
        "parse_errors": parse_errors,
        "bytes_processed": bytes_seen,
        "last_batch_seq": batch_seq - 1,
    }


def _upsert_checkpoint(
    db: Session, task_id: UUID, generation_id: UUID, offset: int, batch_seq: int
) -> None:
    checkpoint = db.execute(
        select(TaskCheckpoint).where(TaskCheckpoint.task_id == task_id)
    ).scalar_one_or_none()
    if checkpoint is None:
        db.add(
            TaskCheckpoint(
                task_id=task_id,
                file_generation_id=generation_id,
                committed_offset=offset,
                committed_batch_seq=batch_seq,
            )
        )
    else:
        checkpoint.committed_offset = offset
        checkpoint.committed_batch_seq = batch_seq
    db.flush()


def _update_progress(db: Session, task_id: UUID, bytes_seen: int) -> None:
    db.execute(
        update(IngestionTask).where(IngestionTask.id == task_id).values(
            bytes_processed=bytes_seen
        )
    )
    db.commit()
