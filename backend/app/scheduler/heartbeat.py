"""调度器心跳：scheduler 每轮循环写一个时间戳文件，API 侧读它判断调度器是否停摆。

选择文件而不是 Redis/PG：
- Redis 不是事实来源，且 scheduler 容器在 dev 编排里没有 Redis 配置；
- scheduler 与 api 共享持久化数据卷（rawdata），文件足够表达「最近一次循环时间」，
  无需新增表或迁移。
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path

logger = logging.getLogger(__name__)

HEARTBEAT_FILENAME = "scheduler.heartbeat"
# 判定停摆的阈值 = 心跳间隔 × 2.5（调度器默认 30s 一轮）
STALE_MULTIPLIER = 2.5


def heartbeat_path(data_dir: Path) -> Path:
    return Path(data_dir) / HEARTBEAT_FILENAME


def write_heartbeat(data_dir: Path) -> None:
    """写入当前 UTC 时间（ISO 8601）。失败不应中断调度循环。"""
    path = heartbeat_path(data_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(datetime.now(UTC).isoformat(), encoding="utf-8")
    except OSError:
        logger.warning("write scheduler heartbeat failed: %s", path, exc_info=True)


def read_heartbeat(data_dir: Path, *, interval_seconds: float) -> dict[str, object]:
    """读取心跳并给出陈旧判定；文件缺失/损坏时返回 stale=True。"""
    path = heartbeat_path(data_dir)
    try:
        raw = path.read_text(encoding="utf-8").strip()
        last = datetime.fromisoformat(raw)
        if last.tzinfo is None:
            last = last.replace(tzinfo=UTC)
    except (OSError, ValueError):
        return {"last_heartbeat_at": None, "age_seconds": None, "stale": True}

    age = (datetime.now(UTC) - last).total_seconds()
    return {
        "last_heartbeat_at": last.isoformat(),
        "age_seconds": round(age, 1),
        "stale": age > interval_seconds * STALE_MULTIPLIER,
    }
