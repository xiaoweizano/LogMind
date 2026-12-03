"""storage 层单元测试：CH LogStore SQL 构建/行映射 + OpenSearchIndexer bulk 行为。

不触真实服务：client 用 fake 对象注入。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.search.query import ParsedQuery
from app.storage.clickhouse_logs import ClickHouseLogStore, SearchParams
from app.storage.opensearch_index import OpenSearchIndexer


class FakeCHClient:
    """模拟 clickhouse-connect client：记录 query 参数，返回预设行。"""

    def __init__(self, result_rows: list[tuple]) -> None:
        self.result_rows = result_rows
        self.queries: list[dict] = []

    def query(self, query: str, *, parameters: Any = None, settings: Any = None) -> Any:
        self.queries.append({"query": query, "parameters": parameters})
        return type("R", (), {"result_rows": self.result_rows})()

    def command(self, op: str) -> str:
        return "ok"


def _params(**overrides: Any) -> SearchParams:

    base = dict(
        project_id="p-1",
        time_start=datetime(2026, 1, 1, tzinfo=UTC),
        time_end=datetime(2026, 1, 31, tzinfo=UTC),
        filters={"level": "ERROR"},
        parsed=ParsedQuery(),
        cursor=None,
        limit=10,
    )
    base.update(overrides)
    return SearchParams(**base)


def test_logstore_search_maps_rows() -> None:
    from app.db.clickhouse import ch_breaker

    ch_breaker.record_success()  # 关闭熔断
    rows = [("a" * 64, datetime(2026, 1, 1, tzinfo=UTC), "ERROR", "pay", "h1",
             "logger", "t1", "boom", "generic_text", "parsed", "preview",
             "f-1", 0, 10, 1, 1)]
    client = FakeCHClient(rows)
    store = ClickHouseLogStore(client=client)
    result = store.search(_params())
    assert len(result.events) == 1
    assert result.events[0]["event_id"] == "a" * 64
    assert result.events[0]["level"] == "ERROR"


def test_logstore_blocks_when_breaker_open() -> None:
    """熔断打开时：快速失败（503 语义），不触达 CH。"""
    import pytest

    from app.core.errors import AppError
    from app.db.clickhouse import ch_breaker

    client = FakeCHClient([])
    store = ClickHouseLogStore(client=client)
    ch_breaker.record_failure()
    with pytest.raises(AppError):
        store.search(_params())
    assert client.queries == []  # 未触达 CH
    ch_breaker.record_success()


def test_logstore_query_contains_where_and_limit() -> None:
    from app.db.clickhouse import ch_breaker

    ch_breaker.record_success()  # 确保熔断关闭
    client = FakeCHClient([])
    store = ClickHouseLogStore(client=client)
    params = _params(parsed=ParsedQuery(), filters={})
    store.search(params)
    q = client.queries[0]["query"]
    assert "SELECT" in q
    assert "ORDER BY (event_time, event_id) DESC" in q
    assert "LIMIT 10" in q


def test_report_snapshot_aggregates_levels_and_trend() -> None:
    from datetime import datetime as dt

    from app.db.clickhouse import ch_breaker

    ch_breaker.record_success()  # 确保熔断关闭
    class SnapClient:
        def query(self, query: str, *, parameters: Any = None, settings: Any = None) -> Any:
            if "GROUP BY level" in query:
                return type("R", (), {"result_rows": [("ERROR", 5), ("INFO", 7)]})()
            return type("R", (), {"result_rows": [(dt(2026, 1, 1, 10, tzinfo=UTC), 12)]})()

    store = ClickHouseLogStore(client=SnapClient())
    snap = store.report_snapshot(
        "p-1", datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, tzinfo=UTC)
    )
    assert snap["totals"]["total"] == 12
    assert snap["totals"]["error"] == 5
    assert snap["trend"][0]["count"] == 12
    assert snap["trend"][0]["bucket"].startswith("2026-01-01T")


# ---- OpenSearchIndexer ----

class FakeOSClient:
    def __init__(self, fail: bool = False) -> None:
        self.bodies: list[dict] = []
        self.fail = fail

    def bulk(self, *, body: dict) -> dict:
        if self.fail:
            return {"errors": True, "items": [{"index": {"error": "boom"}}]}
        self.bodies.append(body)
        return {"errors": False, "items": []}


def test_indexer_builds_bulk_with_event_id_as_doc_id() -> None:

    indexer = OpenSearchIndexer(client=FakeOSClient())
    rows = [
        {
            "event_id": "a" * 64,
            "project_id": "p-1",
            "event_time": datetime(2026, 6, 1, tzinfo=UTC),
            "level": "ERROR",
            "message": "boom",
            "byte_start": 0,
            "byte_end": 10,
        }
    ]
    indexer.write(rows, batch_seq=1)
    fake = indexer._client  # noqa: SLF001 — 测试访问
    assert fake.bodies, "bulk 未调用"
    body = fake.bodies[0]
    # _id = event_id（幂等 upsert）
    index_action = body[0]["index"]
    assert index_action["_id"] == "a" * 64
    assert index_action["_index"] == "logmind-events-2026.06"


def test_indexer_partial_failure_raises() -> None:
    from datetime import datetime as dt

    indexer = OpenSearchIndexer(client=FakeOSClient(fail=True))
    rows = [
        {
            "event_id": "b" * 64,
            "project_id": "p-1",
            "event_time": dt(2026, 6, 1, tzinfo=UTC),
            "level": "ERROR",
            "message": "x",
            "byte_start": 0,
            "byte_end": 1,
        }
    ]
    try:
        indexer.write(rows, batch_seq=1)
    except RuntimeError:
        pass
    else:
        raise AssertionError("部分失败应抛出 RuntimeError")


def test_indexer_event_time_serialized() -> None:
    """event_time 需序列化为 ISO 字符串供 OS date 类型索引。"""
    from datetime import UTC, datetime

    class BodyClient:
        def __init__(self) -> None:
            self.doc: dict | None = None

        def bulk(self, *, body: dict) -> dict:
            self.doc = body[1]
            return {"errors": False, "items": []}

    client = BodyClient()
    indexer = OpenSearchIndexer(client=client)
    rows = [
        {
            "event_id": "c" * 64,
            "event_time": datetime(2026, 6, 1, tzinfo=UTC),
            "level": "INFO",
            "message": "m",
        }
    ]
    indexer.write(rows, batch_seq=1)
    assert isinstance(client.doc["event_time"], str)
    assert client.doc["event_time"].startswith("2026-06-01T")
