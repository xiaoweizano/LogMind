"""保留策略（DATA_MODEL.md §3）：审计/报告清理 + ClickHouse 分区 DROP 构建。

默认值来自配置（不在代码中写死生产值）；事件分区只构建 SQL（dry-run 可测），
实际 DROP 需 CH 连接；审计/报告清理在真 PG 上执行。
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import AuditLog, Report

logger = logging.getLogger(__name__)


def build_event_partition_drops(
    *, retention_days: int, now: datetime | None = None
) -> list[str]:
    """构建过期月份分区的 DROP PARTITION 语句列表（纯函数，dry-run 可测）。

    分区表达式为 toYYYYMM(event_time)，分区名形如 '202605'。
    retention_days <= 0 表示未启用。
    """
    if retention_days <= 0:
        return []
    now_dt = now or datetime.now(UTC)
    cutoff = now_dt - timedelta(days=retention_days)
    cutoff_month = (cutoff.year, cutoff.month)
    statements: list[str] = []
    # 从最早合理起点（2024）枚举到 cutoff 前一个月
    year, month = 2024, 1
    while (year, month) < cutoff_month:
        statements.append(f"ALTER TABLE events DROP PARTITION '{year}{month:02d}'")
        month += 1
        if month > 12:
            year, month = year + 1, 1
    return statements


def purge_expired_audit_logs(db: Session, *, retention_days: int) -> int:
    if retention_days <= 0:
        return 0
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    ids = list(
        db.execute(
            select(AuditLog.id).where(AuditLog.created_at < cutoff)
        ).scalars().all()
    )
    if ids:
        db.execute(delete(AuditLog).where(AuditLog.id.in_(ids)))
        db.commit()
        logger.info("purged %s expired audit logs", len(ids))
    return len(ids)


def purge_expired_reports(
    db: Session, *, retention_days: int, reports_root: Path
) -> int:
    """删除过期报告行与文件；文件按 safe_join 校验后删除。"""
    from app.reports.service import safe_join

    if retention_days <= 0:
        return 0
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    rows = db.execute(
        select(Report).where(Report.created_at < cutoff)
    ).scalars().all()
    deleted = 0
    for report in rows:
        for rel in (report.file_paths or {}).values():
            try:
                project_dir = reports_root / str(report.project_id)
                path = safe_join(project_dir, rel)
                if path.exists():
                    path.unlink()
            except Exception:
                logger.warning("report file cleanup skipped: %s", rel)
        db.delete(report)
        deleted += 1
    if deleted:
        db.commit()
        logger.info("purged %s expired reports", deleted)
    return deleted


def run_retention(db: Session, *, settings: Settings, reports_root: Path) -> dict[str, int]:
    """scheduler 周期任务入口。"""
    return {
        "audit_purged": purge_expired_audit_logs(
            db, retention_days=settings.audit_retention_days
        ),
        "reports_purged": purge_expired_reports(
            db, retention_days=settings.report_retention_days, reports_root=reports_root
        ),
    }
