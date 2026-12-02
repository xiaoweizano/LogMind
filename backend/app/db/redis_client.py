"""Redis 访问层：Celery broker/backend 与短期缓存。

Redis 不是任务事实来源；任务状态以 PostgreSQL 为准（ARCHITECTURE.md §1）。
"""

from __future__ import annotations

from functools import lru_cache

import redis

from app.core.config import get_settings


@lru_cache(maxsize=1)
def get_redis() -> redis.Redis:
    settings = get_settings()
    return redis.Redis.from_url(
        settings.redis_url,
        socket_connect_timeout=3,
        socket_timeout=3,
        decode_responses=True,
        health_check_interval=30,
    )


def check_redis(timeout_seconds: float) -> str | None:
    try:
        get_redis().ping()
        return None
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"
