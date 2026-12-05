"""可观测性测试：请求指标桶、指标端点权限与结构、events 分区保留执行器。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.metrics import RequestMetrics, request_metrics
from app.services.retention.service import (
    build_event_partition_drops,
    execute_event_retention,
)

# ---- RequestMetrics 单元 ----


def test_metrics_buckets_and_error_rate() -> None:
    m = RequestMetrics()
    m.record(200, 5.0)    # le_10ms
    m.record(200, 120.0)  # le_200ms
    m.record(404, 9000.0)  # gt_5000ms
    snap = m.snapshot()
    assert snap["total"] == 3
    assert snap["by_status"]["2xx"] == 2
    assert snap["by_status"]["4xx"] == 1
    assert snap["latency_buckets"]["le_10ms"] == 1
    assert snap["latency_buckets"]["le_200ms"] == 1
    assert snap["latency_buckets"]["gt_5000ms"] == 1
    assert abs(snap["error_rate"] - 1 / 3) < 1e-3
    assert snap["latency_max_ms"] == 9000.0


def test_metrics_reset() -> None:
    m = RequestMetrics()
    m.record(500, 1.0)
    m.reset()
    snap = m.snapshot()
    assert snap["total"] == 0
    assert snap["by_status"]["5xx"] == 0


# ---- 指标端点 ----


def test_metrics_endpoint_requires_admin(
    client: TestClient, admin: dict, make_user, make_client  # type: ignore[no-untyped-def]
) -> None:
    make_user("metrics-viewer@test.local")
    viewer = make_client()
    viewer.post(
        "/api/v1/auth/login",
        json={"email": "metrics-viewer@test.local", "password": "User-pass-1234"},
    )
    assert viewer.get("/api/v1/admin/metrics").status_code == 403


def test_metrics_endpoint_structure(client: TestClient, admin: dict) -> None:
    request_metrics.reset()
    client.get("/api/v1/projects")  # 产生一条被记录的请求
    resp = client.get("/api/v1/admin/metrics")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) >= {
        "requests",
        "ingestion_tasks",
        "celery_queue_depth",
        "process",
        "disk",
        "ai_24h",
    }
    assert body["requests"]["total"] >= 1
    assert "rss_mb" in body["process"]
    assert "free_gb" in body["disk"]
    assert "analyses" in body["ai_24h"]


def test_metrics_excludes_health_checks(client: TestClient, admin: dict) -> None:
    request_metrics.reset()
    client.get("/api/v1/health/live")
    client.get("/api/v1/health")
    resp = client.get("/api/v1/admin/metrics")
    assert resp.json()["requests"]["total"] == 0  # 健康轮询不计数


# ---- events 分区保留执行器 ----


class FakeCH:
    def __init__(self) -> None:
        self.commands: list[str] = []

    def command(self, sql: str) -> None:
        self.commands.append(sql)


def test_partition_drops_use_if_exists() -> None:
    from datetime import UTC, datetime

    drops = build_event_partition_drops(
        retention_days=400, now=datetime(2026, 12, 2, tzinfo=UTC)
    )
    assert drops
    assert all("DROP PARTITION IF EXISTS" in d for d in drops)


def test_execute_event_retention_drops_partitions() -> None:
    from datetime import UTC, datetime

    fake = FakeCH()
    executed = execute_event_retention(
        retention_days=400, client=fake, now=datetime(2026, 12, 2, tzinfo=UTC)
    )
    assert executed == len(fake.commands)
    assert executed > 0
    assert fake.commands[0].startswith("ALTER TABLE events DROP PARTITION IF EXISTS")


def test_execute_event_retention_disabled() -> None:
    fake = FakeCH()
    assert execute_event_retention(retention_days=0, client=fake) == 0
    assert fake.commands == []


def test_execute_event_retention_propagates_errors() -> None:
    class Broken:
        def command(self, sql: str) -> None:
            raise RuntimeError("ch down")

    with pytest.raises(RuntimeError):
        execute_event_retention(retention_days=400, client=Broken())


