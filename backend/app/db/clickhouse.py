"""ClickHouse 访问层：标准化事件与聚合统计的主存储（ARCHITECTURE.md §3.2）。

表结构与幂等策略见 docs/adr/ADR-0003（Phase 5 落地）。
CH 不可用时经熔断器快速失败，避免每次调用经历完整连接超时（本机实测
IPv6/IPv4 双栈 + 内部重试合计 4~8 秒/次）。
"""

from __future__ import annotations

from functools import lru_cache

import clickhouse_connect
import urllib3

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.db.circuit_breaker import CircuitBreaker

ch_breaker = CircuitBreaker(cooldown_seconds=30.0)


@lru_cache(maxsize=1)
def _build_clickhouse_client() -> clickhouse_connect.driver.Client:  # type: ignore[name-defined]
    settings = get_settings()
    pool_manager = urllib3.PoolManager(num_pools=12, maxsize=8, retries=0)
    return clickhouse_connect.get_client(
        host=settings.clickhouse_host,
        port=settings.clickhouse_port,
        username=settings.clickhouse_user,
        password=settings.clickhouse_password,
        database=settings.clickhouse_database,
        connect_timeout=2,
        send_receive_timeout=15,
        pool_mgr=pool_manager,
        # 注：不用 httputil.get_pool_manager（clickhouse-connect 自带），其
        # max_retries 与新版 urllib3 PoolKey 不兼容（本机实测）；
        # 行数上限由服务层强制（CLAUDE.md §4：分页必须有上限）
    )


def get_clickhouse_client() -> clickhouse_connect.driver.Client:  # type: ignore[name-defined]
    """获取 client（带熔断）。

    clickhouse_connect.get_client 会**立即连接**获取 server info；连接失败
    异常不被 lru_cache 缓存，若不做熔断会每次重新经历完整超时。
    """
    if not ch_breaker.allow():
        raise AppError(ErrorCode.DEPENDENCY_UNAVAILABLE, "ClickHouse 暂不可用（熔断中）")
    try:
        client = _build_clickhouse_client()
    except Exception:
        ch_breaker.record_failure()
        raise
    ch_breaker.record_success()
    return client


def check_clickhouse(timeout_seconds: float) -> str | None:
    """健康检查：熔断打开时即时返回失败，不经历完整连接超时。"""
    try:
        get_clickhouse_client().command("SELECT 1")
        ch_breaker.record_success()
        return None
    except AppError:
        return "circuit breaker open (recent failures)"
    except Exception as exc:
        ch_breaker.record_failure()
        return f"{type(exc).__name__}: {exc}"
