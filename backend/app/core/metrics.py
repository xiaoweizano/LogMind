"""进程内指标收集（ARCHITECTURE.md §8 可观测性）。

单机部署（V1 冻结架构）下以进程内聚合满足规格要求；
未来多实例部署可替换为 Prometheus 客户端 + push gateway。

分层：
- RequestMetrics：API 请求计数与耗时桶（中间件写入）
- collect_metrics()：聚合 PG 任务状态 / Redis 队列深度 / 进程资源 / 磁盘占用
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

_LATENCY_BUCKETS_MS = [10, 50, 200, 1000, 5000]


@dataclass
class RequestMetrics:
    started_at: float = field(default_factory=time.time)
    total: int = 0
    by_status: dict[str, int] = field(
        default_factory=lambda: {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0}
    )
    latency_total_ms: float = 0.0
    latency_max_ms: float = 0.0
    # 桶边界：<=10ms, <=50ms, <=200ms, <=1s, <=5s, >5s
    latency_buckets: list[int] = field(default_factory=lambda: [0] * (len(_LATENCY_BUCKETS_MS) + 1))
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(self, status_code: int, elapsed_ms: float) -> None:
        with self._lock:
            self.total += 1
            bucket_key = f"{status_code // 100}xx"
            if bucket_key in self.by_status:
                self.by_status[bucket_key] += 1
            self.latency_total_ms += elapsed_ms
            self.latency_max_ms = max(self.latency_max_ms, elapsed_ms)
            for idx, bound in enumerate(_LATENCY_BUCKETS_MS):
                if elapsed_ms <= bound:
                    self.latency_buckets[idx] += 1
                    break
            else:
                self.latency_buckets[-1] += 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            total = self.total
            avg = round(self.latency_total_ms / total, 2) if total else 0.0
            errors = self.by_status["4xx"] + self.by_status["5xx"]
            return {
                "uptime_seconds": int(time.time() - self.started_at),
                "total": total,
                "by_status": dict(self.by_status),
                "error_rate": round(errors / total, 4) if total else 0.0,
                "latency_avg_ms": avg,
                "latency_max_ms": round(self.latency_max_ms, 2),
                "latency_buckets": {
                    "le_10ms": self.latency_buckets[0],
                    "le_50ms": self.latency_buckets[1],
                    "le_200ms": self.latency_buckets[2],
                    "le_1000ms": self.latency_buckets[3],
                    "le_5000ms": self.latency_buckets[4],
                    "gt_5000ms": self.latency_buckets[5],
                },
            }

    def reset(self) -> None:
        with self._lock:
            self.total = 0
            self.by_status = {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0}
            self.latency_total_ms = 0.0
            self.latency_max_ms = 0.0
            self.latency_buckets = [0] * (len(_LATENCY_BUCKETS_MS) + 1)
            self.started_at = time.time()


request_metrics = RequestMetrics()


def collect_metrics(db: Any, *, data_dir: Any) -> dict[str, Any]:
    """聚合依赖与资源指标；任一依赖不可用时该字段标记 error 而不抛异常。"""
    result: dict[str, Any] = {"requests": request_metrics.snapshot()}

    # 导入任务状态分布（PG = 任务事实来源）
    try:
        from sqlalchemy import func, select

        from app.models import IngestionTask

        rows = db.execute(
            select(IngestionTask.status, func.count()).group_by(IngestionTask.status)
        ).all()
        result["ingestion_tasks"] = {str(r[0]): int(r[1]) for r in rows}
    except Exception as exc:  # noqa: BLE001 — 指标采集不阻断主流程
        result["ingestion_tasks"] = {"error": type(exc).__name__}

    # Celery 队列深度（Redis 仅作 broker；不可用时标记）
    try:
        from app.db.redis_client import get_redis

        result["celery_queue_depth"] = int(get_redis().llen("celery"))
    except Exception as exc:  # noqa: BLE001
        result["celery_queue_depth"] = {"error": type(exc).__name__}

    # 进程资源（API 进程；Worker 资源在容器内由 docker stats 观测）
    try:
        import psutil

        proc = psutil.Process()
        result["process"] = {
            "rss_mb": round(proc.memory_info().rss / 1024**2, 1),
            "cpu_percent": proc.cpu_percent(interval=None),
        }
    except Exception as exc:  # noqa: BLE001
        result["process"] = {"error": type(exc).__name__}

    # 数据盘占用
    try:
        import shutil

        usage = shutil.disk_usage(str(data_dir))
        result["disk"] = {
            "path": str(data_dir),
            "total_gb": round(usage.total / 1024**3, 2),
            "used_gb": round(usage.used / 1024**3, 2),
            "free_gb": round(usage.free / 1024**3, 2),
        }
    except Exception as exc:  # noqa: BLE001
        result["disk"] = {"error": type(exc).__name__}

    # 调度器心跳（V1.1）：文件缺失/过期 → stale=True；不阻断其余指标
    try:
        from app.scheduler.heartbeat import read_heartbeat
        from app.scheduler.main import HEARTBEAT_INTERVAL_SECONDS

        result["scheduler"] = read_heartbeat(
            data_dir, interval_seconds=HEARTBEAT_INTERVAL_SECONDS
        )
    except Exception as exc:  # noqa: BLE001
        result["scheduler"] = {"error": type(exc).__name__}

    # 采集类数据源状态（active/disabled 计数）与最近错误（V1.1）
    try:
        from sqlalchemy import func, select

        from app.models import DataSource

        rows = db.execute(
            select(DataSource.source_type, DataSource.status, func.count())
            .group_by(DataSource.source_type, DataSource.status)
        ).all()
        result["data_sources"] = {
            f"{str(row[0])}:{str(row[1])}": int(row[2]) for row in rows
        }
    except Exception as exc:  # noqa: BLE001
        result["data_sources"] = {"error": type(exc).__name__}

    # 告警通知投递积压（pending / gave_up）
    try:
        from sqlalchemy import func, select

        from app.models import NotificationOutbox

        rows = db.execute(
            select(NotificationOutbox.status, func.count()).group_by(
                NotificationOutbox.status
            )
        ).all()
        result["notifications"] = {str(row[0]): int(row[1]) for row in rows}
    except Exception as exc:  # noqa: BLE001
        result["notifications"] = {"error": type(exc).__name__}

    # AI 用量（近 24h）
    try:
        from datetime import UTC, datetime, timedelta

        from sqlalchemy import func, select

        from app.models import AiAnalysis

        since = datetime.now(UTC) - timedelta(hours=24)
        row = db.execute(
            select(
                func.count(),
                func.coalesce(func.sum(AiAnalysis.token_input), 0),
                func.coalesce(func.sum(AiAnalysis.token_output), 0),
            ).where(AiAnalysis.created_at >= since)
        ).one()
        result["ai_24h"] = {
            "analyses": int(row[0]),
            "tokens_input": int(row[1]),
            "tokens_output": int(row[2]),
        }
    except Exception as exc:  # noqa: BLE001
        result["ai_24h"] = {"error": type(exc).__name__}

    return result