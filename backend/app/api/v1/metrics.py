"""系统指标端点（ARCHITECTURE.md §8，System Admin 专用）。

返回：请求耗时/错误率、导入任务状态分布、Celery 队列深度、
进程 RSS/CPU、数据盘占用、近 24h AI 用量。
任一依赖不可用不影响其余指标（字段内标记 error）。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.core.config import get_settings
from app.core.metrics import collect_metrics
from app.core.permissions import DbSession, SystemAdmin

router = APIRouter(prefix="/admin/metrics", tags=["metrics"])


@router.get("")
def get_metrics(admin: SystemAdmin, db: DbSession) -> dict[str, Any]:
    settings = get_settings()
    return collect_metrics(db, data_dir=settings.data_dir)