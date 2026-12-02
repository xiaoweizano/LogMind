"""ClickHouse 访问层：标准化事件与聚合统计的主存储（ARCHITECTURE.md §3.2）。

表结构与幂等策略见 docs/adr/ADR-0003（Phase 5 落地）。
"""

from __future__ import annotations

from functools import lru_cache

import clickhouse_connect
from clickhouse_connect.driver import httputil

from app.core.config import get_settings

# 健康检查要求快速失败；导入/查询重试由服务层策略控制（Phase 5/6）
_pool_manager = httputil.get_pool_manager(max_retries=0)


@lru_cache(maxsize=1)
def get_clickhouse_client() -> clickhouse_connect.driver.Client:  # type: ignore[name-defined]
    settings = get_settings()
    return clickhouse_connect.get_client(
        host=settings.clickhouse_host,
        port=settings.clickhouse_port,
        username=settings.clickhouse_user,
        password=settings.clickhouse_password,
        database=settings.clickhouse_database,
        connect_timeout=3,
        send_receive_timeout=15,
        pool_mgr=_pool_manager,
        # 行数上限由服务层强制（CLAUDE.md §4：分页必须有上限），不禁用客户端限制
    )


def check_clickhouse(timeout_seconds: float) -> str | None:
    try:
        get_clickhouse_client().command("SELECT 1")
        return None
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"
