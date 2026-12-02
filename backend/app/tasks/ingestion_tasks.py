"""Celery 摄取任务：薄壳；核心逻辑在 services.ingestion.service。"""

from __future__ import annotations

from typing import Any

from app.services.ingestion.service import IngestionRetryableError
from app.tasks.celery_app import celery_app


@celery_app.task(
    bind=True,
    name="ingestion.run",
    acks_late=True,
    autoretry_for=(IngestionRetryableError,),
    retry_backoff=True,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=5,
)
def run_ingestion(self: Any, task_id: str) -> dict[str, object]:
    from app.services.ingestion.service import build_cancel_check, execute_ingestion
    from app.storage.clickhouse_events import ClickHouseEventsSink, ensure_schema
    from app.storage.opensearch_index import OpenSearchIndexer

    ensure_schema()
    sink = ClickHouseEventsSink()
    try:
        index_sink: Any = OpenSearchIndexer()
    except Exception:
        index_sink = None  # OS 不可用：批次降级 os_skipped
    summary = execute_ingestion(
        task_id,
        sink=sink,
        index_sink=index_sink,
        cancel_check=build_cancel_check(task_id),
    )
    if summary.get("status") == "succeeded":
        try:
            from app.tasks.analysis_tasks import run_analysis_for_task

            run_analysis_for_task.delay(task_id)
        except Exception:  # broker 抖动：scheduler 兜底（分析可由后续任务补跑）
            pass
    return summary
