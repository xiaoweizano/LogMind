"""Scheduler 进程：周期任务。

已注册任务：
- queued 摄取任务兜底重投（broker 短暂不可用/重启期间积压的 queued 任务）
Phase 9 起再注册：目录扫描、保留策略、reconciliation 对账、清理与健康任务。
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

logger = logging.getLogger(__name__)

HEARTBEAT_INTERVAL_SECONDS = 30.0
TAIL_INTERVAL_SECONDS = 5.0
SWEEP_MAX_AGE_SECONDS = 60
SWEEP_LIMIT = 100


def get_tail_interval() -> float:
    from app.core.config import get_settings

    return max(1.0, get_settings().file_tail_poll_seconds)


def sweep_queued_ingestion(*, max_age_seconds: int = SWEEP_MAX_AGE_SECONDS,
                           limit: int = SWEEP_LIMIT) -> int:
    """把长时间滞留 queued 的摄取任务重新投递（幂等：worker 侧按状态跳过）。"""
    from app.db.postgres import session_scope
    from app.models import IngestionTask
    from app.models.enums import TaskStatus
    from app.services.tasks.service import dispatch_ingestion

    cutoff = datetime.now(UTC) - timedelta(seconds=max_age_seconds)
    dispatched = 0
    with session_scope() as db:
        tasks = db.execute(
            select(IngestionTask)
            .where(IngestionTask.status == TaskStatus.QUEUED, IngestionTask.created_at <= cutoff)
            .limit(limit)
        ).scalars().all()
        ids = [t.id for t in tasks]
    for task_id in ids:
        with session_scope() as db:
            task = db.get(IngestionTask, task_id)
            if task is not None and task.status == TaskStatus.QUEUED:
                if dispatch_ingestion(task):
                    dispatched += 1
    if dispatched:
        logger.info("sweep re-dispatched %s queued ingestion tasks", dispatched)
    return dispatched


def sweep_collection(*, source_types: tuple[str, ...] | None = None) -> int:
    """对启用的采集类数据源做一轮增量采集（directory/docker/tail）。

    source_types 非空时只处理指定类型（用于 tail 的独立快轮询）。
    """
    from sqlalchemy import select

    from app.db.postgres import session_scope
    from app.ingestion.directory import sweep_collection_sources
    from app.models import ScanAllowlist
    from app.storage.clickhouse_events import ClickHouseEventsSink

    with session_scope() as db:
        allowlist = [
            r.path
            for r in db.execute(
                select(ScanAllowlist).where(ScanAllowlist.enabled == 1)
            ).scalars().all()
        ]
    return sweep_collection_sources(
        sink=ClickHouseEventsSink(), allowlist=allowlist, source_types=source_types
    )


def sweep_directory_collection() -> int:
    """采集类数据源（directory/docker）——30s 心跳。"""
    return sweep_collection()


def sweep_tail_collection() -> int:
    """单文件 tail 快轮询（默认 5s，见 file_tail_poll_seconds）。"""
    return sweep_collection(source_types=("file_tail",))


def sweep_event_retention() -> int:
    """CH 可用时删除过期事件分区（event_retention_days>0 才启用）。"""
    from app.core.config import get_settings
    from app.services.retention.service import execute_event_retention

    days = get_settings().event_retention_days
    if days <= 0:
        return 0
    return execute_event_retention(retention_days=days)


def sweep_retention() -> dict[str, int]:
    from app.core.config import get_settings
    from app.db.postgres import session_scope
    from app.services.retention.service import run_retention

    settings = get_settings()
    with session_scope() as db:
        stats = run_retention(db, settings=settings, reports_root=settings.data_dir / "reports")
    if any(stats.values()):
        logger.info("retention purge: %s", stats)
    return stats


def ensure_search_retention() -> None:
    """确保 OpenSearch 索引 ISM 保留策略已安装（可用时；幂等）。"""
    from app.core.config import get_settings
    from app.storage.opensearch_index import apply_ism_policy

    settings = get_settings()
    if settings.event_retention_days > 0:
        # 热态保留期取事件保留期的一半，删除期等于事件保留期
        hot = max(1, settings.event_retention_days // 2)
        apply_ism_policy(hot_days=hot, delete_days=settings.event_retention_days)


def sweep_notifications() -> int:
    """重投到期未送达的通知（broker 丢失/worker 崩溃兜底）。"""
    from app.services.notifications.service import sweep_pending_notifications

    return sweep_pending_notifications()


def sweep_reconciliation() -> int:
    """补偿 OpenSearch 降级期间遗漏的批次（CH/OS 任一不可用时自动跳过本轮）。"""
    from app.db.postgres import session_scope
    from app.services.reconciliation.service import reconcile_os_skipped
    from app.storage.opensearch_index import OpenSearchIndexer

    with session_scope() as db:
        return reconcile_os_skipped(
            db,
            store=_log_store(),
            index_sink=OpenSearchIndexer(),
        )


def _log_store() -> Any:
    from app.storage.clickhouse_logs import ClickHouseLogStore

    return ClickHouseLogStore()


def run_forever(interval_seconds: float = HEARTBEAT_INTERVAL_SECONDS) -> None:
    logger.info("scheduler started")
    from app.core.config import get_settings
    from app.scheduler.heartbeat import write_heartbeat

    data_dir = get_settings().data_dir
    next_tail = 0.0
    while True:
        write_heartbeat(data_dir)  # 心跳：供 /admin/metrics 判断调度器是否停摆
        try:
            sweep_queued_ingestion()
        except Exception:
            logger.exception("scheduler sweep failed")
        try:
            sweep_directory_collection()
        except Exception:
            logger.exception("directory collection sweep failed")
        try:
            sweep_reconciliation()
        except Exception:
            logger.exception("reconciliation sweep failed")
        try:
            sweep_notifications()
        except Exception:
            logger.exception("notification sweep failed")
        try:
            sweep_retention()
        except Exception:
            logger.exception("retention sweep failed")
        try:
            sweep_event_retention()
        except Exception:
            logger.exception("event retention sweep failed")
        try:
            ensure_search_retention()
        except Exception:
            logger.exception("opensearch ISM retention ensure failed")
        # 睡眠切分：主心跳 interval_seconds 一次，期间按 tail 间隔轮询单文件 tail
        next_heartbeat = time.time() + interval_seconds
        next_tail = time.time() + get_tail_interval()
        while time.time() < next_heartbeat:
            time.sleep(max(0.2, min(1.0, next_heartbeat - time.time())))
            if time.time() >= next_tail:
                next_tail = time.time() + get_tail_interval()
                try:
                    sweep_tail_collection()
                except Exception:
                    logger.exception("tail collection sweep failed")


if __name__ == "__main__":
    logging.basicConfig(level="INFO")
    run_forever()
