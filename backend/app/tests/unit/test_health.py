"""健康检查端点测试。

本机（容器验证延后）通常没有任何基础设施在监听：断言采用与组件状态自洽的
方式，不假设具体哪个服务在线。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

EXPECTED_COMPONENTS = ("postgres", "redis", "clickhouse", "opensearch")


def test_liveness(client: TestClient) -> None:
    resp = client.get("/api/v1/health/live")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_readiness_aggregates_all_components(client: TestClient) -> None:
    resp = client.get("/api/v1/health")
    body = resp.json()
    assert set(EXPECTED_COMPONENTS) <= set(body["components"])
    all_ok = all(c["status"] == "ok" for c in body["components"].values())
    assert body["status"] == ("ok" if all_ok else "degraded")
    assert resp.status_code == (200 if all_ok else 503)
    for component in body["components"].values():
        assert component["status"] in ("ok", "unavailable")
        assert component["latency_ms"] is not None


def test_readiness_request_id_header(client: TestClient) -> None:
    resp = client.get("/api/v1/health")
    assert resp.headers.get("X-Request-ID")
