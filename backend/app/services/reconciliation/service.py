"""Reconciliation：补偿 OpenSearch 降级期间遗漏的 os_skipped 批次（ADR-0003 §4）。

原理：os_skipped 批次记录了 file_id + byte 区间；从事件主存储（ClickHouse）
按区间重取事件，重新批量索引（_id=event_id upsert 幂等）。scheduler 周期执行。
事件主存储只读，不受补偿影响。
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import IngestionTask, LogFile, TaskBatch
from app.models.ingestion import BatchStatus

logger = logging.getLogger(__name__)


def reconcile_os_skipped(
    db: Session,
    *,
    store: Any,
    index_sink: Any,
    older_than_minutes: int = 10,
    limit: int = 100,
) -> int:
    """重索引 os_skipped 批次；成功置 OS_COMMITTED，仍失败保持 os_skipped 待下轮。

    返回补偿批次数。
    """
    cutoff = datetime.now(UTC) - timedelta(minutes=older_than_minutes)
    batches = db.execute(
        select(TaskBatch)
        .where(
            TaskBatch.status == BatchStatus.OS_SKIPPED.value,
            TaskBatch.updated_at <= cutoff,
        )
        .limit(limit)
    ).scalars().all()
    repaired = 0
    for batch in batches:
        task = db.get(IngestionTask, batch.task_id)
        if task is None:
            continue
        log_file = db.get(LogFile, task.log_file_id)
        if log_file is None:
            continue
        rows = store.get_events_by_file_range(
            str(task.project_id),
            str(log_file.id),
            int(batch.byte_start),
            int(batch.byte_end),
            limit=10_000,
        )
        try:
            index_sink.write(rows, batch.batch_seq)
            batch.status = BatchStatus.OS_COMMITTED
            repaired += 1
        except Exception:
            logger.warning("reconcile batch %s still failing; kept os_skipped", batch.id)
    db.commit()
    return repaired


def pending_os_skipped_count(db: Session) -> int:
    return len(
        db.execute(
            select(TaskBatch.id).where(TaskBatch.status == BatchStatus.OS_SKIPPED.value)
        ).scalars().all()
    )

