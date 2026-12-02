"""Scheduler 进程：周期任务注册表。

Phase 9 起在此注册：目录扫描、保留策略、reconciliation 对账、清理与健康任务
（ARCHITECTURE.md §3）。当前为进程骨架，仅做心跳，不注册任何业务任务。
"""

from __future__ import annotations

import logging
import time

logger = logging.getLogger(__name__)

_HEARTBEAT_INTERVAL_SECONDS = 30.0


def run_forever(interval_seconds: float = _HEARTBEAT_INTERVAL_SECONDS) -> None:
    logger.info("scheduler started")
    while True:
        # 周期任务在后续阶段注册到 jobs 注册表后于此统一调度
        time.sleep(interval_seconds)


if __name__ == "__main__":
    logging.basicConfig(level="INFO")
    run_forever()
