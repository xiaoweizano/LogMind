"""调度器心跳单测：落盘、缺失/过期/新鲜三态判定，以及 metrics 集成。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path


def test_write_and_read_fresh_heartbeat(tmp_path: Path) -> None:
    from app.scheduler.heartbeat import read_heartbeat, write_heartbeat

    write_heartbeat(tmp_path)
    data = read_heartbeat(tmp_path, interval_seconds=30)
    assert data["stale"] is False
    assert data["last_heartbeat_at"] is not None
    assert data["age_seconds"] is not None


def test_missing_heartbeat_is_stale(tmp_path: Path) -> None:
    from app.scheduler.heartbeat import read_heartbeat

    data = read_heartbeat(tmp_path, interval_seconds=30)
    assert data["stale"] is True
    assert data["last_heartbeat_at"] is None


def test_old_heartbeat_is_stale(tmp_path: Path) -> None:
    from app.scheduler.heartbeat import heartbeat_path, read_heartbeat

    path = heartbeat_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        (datetime.now(UTC) - timedelta(seconds=200)).isoformat(), encoding="utf-8"
    )
    data = read_heartbeat(tmp_path, interval_seconds=30)
    assert data["stale"] is True
    assert data["age_seconds"] is not None and data["age_seconds"] > 90


def test_corrupt_heartbeat_is_stale(tmp_path: Path) -> None:
    from app.scheduler.heartbeat import heartbeat_path, read_heartbeat

    path = heartbeat_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not-a-timestamp", encoding="utf-8")
    assert read_heartbeat(tmp_path, interval_seconds=30)["stale"] is True


def test_metrics_include_scheduler_section(tmp_path: Path) -> None:
    from app.core.metrics import collect_metrics
    from app.scheduler.heartbeat import write_heartbeat

    write_heartbeat(tmp_path)
    # FakeDb 只需无入参即可：scheduler 区段不访问数据库
    result = collect_metrics(None, data_dir=tmp_path)
    assert "scheduler" in result
    assert result["scheduler"]["stale"] is False
