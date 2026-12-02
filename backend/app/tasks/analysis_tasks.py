"""分析任务：导入完成后对任务覆盖的事件执行检测。"""

from __future__ import annotations

from typing import Any

from app.tasks.celery_app import celery_app


@celery_app.task(name="analysis.run_for_task", acks_late=True, max_retries=3)
def run_analysis_for_task(task_id: str) -> dict[str, Any]:
    from datetime import timedelta

    from sqlalchemy import select

    from app.core.config import get_settings
    from app.db.postgres import session_scope
    from app.detection.service import analyze_events
    from app.ingestion.batching import CancelledError  # noqa: F401 — 语义占位无引用
    from app.models import FileGeneration, IngestionTask, LogFile
    from app.search.query import ParsedQuery
    from app.storage.clickhouse_logs import ClickHouseLogStore, SearchParams

    settings = get_settings()
    with session_scope() as db:
        task = db.get(IngestionTask, task_id)
        if task is None:
            return {"skipped": True, "reason": "task not found"}
        log_file = db.get(LogFile, task.log_file_id)
        db.execute(
            select(FileGeneration).where(FileGeneration.log_file_id == task.log_file_id)
        ).scalars().first()

    if log_file is None:
        return {"skipped": True, "reason": "log file missing"}

    store = ClickHouseLogStore()
    time_start = (task.started_at or task.created_at) - timedelta(hours=1)
    time_end = task.finished_at or task.created_at
    result = store.search(
        SearchParams(
            project_id=str(task.project_id),
            time_start=time_start,
            time_end=time_end,
            filters={"file_id": str(log_file.id)},
            parsed=ParsedQuery(),
            cursor=None,
            limit=settings.search_rate_limit_per_min,  # 复用上限配置语义
        )
    )
    with session_scope() as db:
        stats = analyze_events(
            db,
            project_id=log_file.project_id,
            source_id=log_file.source_id,
            events=result.events,
        )
    return {"task_id": task_id, "stats": stats}
