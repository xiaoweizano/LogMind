"""Celery 应用。

队列拓扑与任务注册自 Phase 5 实现（ingestion/analysis/report）；
本文件只锁定基础配置。任务真相在 PostgreSQL，Redis 仅作 broker/backend。
"""

from __future__ import annotations

from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "logmind",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=[
        "app.tasks.ingestion_tasks",
        "app.tasks.analysis_tasks",
        "app.tasks.notification_tasks",
    ],
)

celery_app.conf.update(
    # 批次完成后才 ack，配合 PostgreSQL checkpoint 实现中断恢复
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    result_expires=24 * 3600,
    broker_transport_options={"visibility_timeout": 3600},
    # 快速失败：broker 不可用时不长时间阻塞 API 请求线程
    broker_connection_timeout=1.0,
    task_publish_retry_policy={"max_retries": 2, "interval_start": 0.2, "interval_step": 0.5},
)
