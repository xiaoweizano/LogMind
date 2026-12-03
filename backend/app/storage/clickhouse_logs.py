"""日志检索存储层接口与 ClickHouse 实现（游标分页、超时、上限）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from app.core.errors import AppError, ErrorCode
from app.db.circuit_breaker import CircuitBreaker
from app.search.query import Cursor, ParsedQuery, build_ch_where

# CH 不可用时熔断：首失败后冷却期内即时 503，避免每请求 8s 连接超时
ch_breaker = CircuitBreaker(cooldown_seconds=30.0)


def _guarded_client() -> Any:
    if not ch_breaker.allow():
        raise AppError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "ClickHouse 暂不可用（熔断中），请稍后重试",
        )
    return None

SEARCH_COLUMNS = [
    "event_id", "event_time", "level", "service", "host", "logger",
    "trace_id", "message", "parser_name", "parse_status", "raw_preview",
    "file_id", "byte_start", "byte_end", "line_start", "line_end",
]

MAX_SEARCH_LIMIT = 100


@dataclass
class SearchParams:
    project_id: str
    time_start: Any
    time_end: Any
    filters: dict[str, str | None]
    parsed: ParsedQuery
    cursor: Cursor | None
    limit: int


@dataclass
class SearchResult:
    events: list[dict[str, Any]]
    next_cursor: Cursor | None


class LogStore(Protocol):
    def search(self, params: SearchParams) -> SearchResult: ...

    def get_event(self, project_id: str, event_id: str) -> dict[str, Any] | None: ...

    def context(
        self, project_id: str, event: dict[str, Any], before: int, after: int
    ) -> list[dict[str, Any]]: ...

    def get_events_by_file_range(
        self,
        project_id: str,
        file_id: str,
        byte_start: int,
        byte_end: int,
        *,
        limit: int = 10_000,
    ) -> list[dict[str, Any]]:
        """按文件字节区间取事件（reconciliation 重索引用）。"""
        ...

    def report_snapshot(
        self, project_id: str, time_start: Any, time_end: Any
    ) -> dict[str, Any]:
        """聚合快照：totals / trend（小时桶）。"""


class ClickHouseLogStore:
    """游标 keyset 分页（(event_time, event_id) DESC）；查询超时由连接设置。"""

    def __init__(self, client: Any | None = None) -> None:
        self._client = client

    def _ensure_client(self) -> Any:
        if self._client is None:
            from app.db.clickhouse import get_clickhouse_client

            self._client = get_clickhouse_client()
        return self._client

    def search(self, params: SearchParams) -> SearchResult:
        _guarded_client()
        where, bind = build_ch_where(
            project_id=params.project_id,
            time_start=params.time_start,
            time_end=params.time_end,
            filters=params.filters,
            parsed=params.parsed,
            cursor=params.cursor,
        )
        query = (
            f"SELECT {', '.join(SEARCH_COLUMNS)} FROM events FINAL WHERE {where} "
            f"ORDER BY (event_time, event_id) DESC LIMIT {int(params.limit)}"
        )
        try:
            result = self._ensure_client().query(
                query,
                parameters=bind,
                settings={"max_execution_time": 15},
            )
            ch_breaker.record_success()
        except AppError:
            raise
        except Exception as exc:
            ch_breaker.record_failure()
            raise exc
        rows = [dict(zip(SEARCH_COLUMNS, row, strict=True)) for row in result.result_rows]
        next_cursor = None
        if len(rows) == params.limit:
            last = rows[-1]
            next_cursor = Cursor(
                event_time=last["event_time"], event_id=str(last["event_id"])
            )
        return SearchResult(events=rows, next_cursor=next_cursor)

    def get_event(self, project_id: str, event_id: str) -> dict[str, Any] | None:
        cols = ", ".join(SEARCH_COLUMNS)
        result = self._ensure_client().query(
            f"SELECT {cols} FROM events FINAL "
            "WHERE project_id = {p:String} AND event_id = {e:String} LIMIT 1",
            parameters={"p": project_id, "e": event_id},
        )
        if not result.result_rows:
            return None
        return dict(zip(SEARCH_COLUMNS, result.result_rows[0], strict=True))

    def get_events_by_file_range(
        self,
        project_id: str,
        file_id: str,
        byte_start: int,
        byte_end: int,
        *,
        limit: int = 10_000,
    ) -> list[dict[str, Any]]:
        cols = ", ".join(SEARCH_COLUMNS)
        result = self._ensure_client().query(
            f"SELECT {cols} FROM events FINAL "
            "WHERE project_id = {p:String} AND file_id = {f:String} "
            "AND byte_start >= {s:UInt64} AND byte_end <= {e:UInt64} "
            "ORDER BY byte_start ASC LIMIT {l:UInt64}",
            parameters={"p": project_id, "f": file_id,
                        "s": byte_start, "e": byte_end, "l": limit},
        )
        return [dict(zip(SEARCH_COLUMNS, r, strict=True)) for r in result.result_rows]

    def report_snapshot(
        self, project_id: str, time_start: Any, time_end: Any
    ) -> dict[str, Any]:
        if not ch_breaker.allow():
            raise AppError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "ClickHouse 暂不可用（熔断中），请稍后重试",
            )
        client = self._ensure_client()
        base_where = (
            "project_id = {p:String} AND event_time >= {s:DateTime64(3)} "
            "AND event_time <= {e:DateTime64(3)}"
        )
        bind = {
            "p": project_id,
            "s": time_start.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
            "e": time_end.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
        }
        try:
            levels_result = client.query(
                f"SELECT level, count() FROM events FINAL WHERE {base_where} GROUP BY level",
                parameters=bind,
            )
            ch_breaker.record_success()
        except Exception as exc:
            ch_breaker.record_failure()
            raise exc
        totals = {str(row[0]).upper(): int(row[1]) for row in levels_result.result_rows}
        total = sum(totals.values())
        try:
            trend_result = client.query(
                f"SELECT toStartOfHour(event_time) AS bucket, count() FROM events FINAL "
                f"WHERE {base_where} GROUP BY bucket ORDER BY bucket",
                parameters=bind,
            )
            ch_breaker.record_success()
        except Exception as exc:
            ch_breaker.record_failure()
            raise exc
        trend = [
            {"bucket": row[0].isoformat() if hasattr(row[0], "isoformat") else str(row[0]),
             "count": int(row[1])}
            for row in trend_result.result_rows
        ]
        totals_out = {"total": total, "error": totals.get("ERROR", 0) + totals.get("CRITICAL", 0)
                      + totals.get("FATAL", 0), "warning": totals.get("WARNING", 0)}
        return {"totals": totals_out, "trend": trend}

    def context(
        self, project_id: str, event: dict[str, Any], before: int, after: int
    ) -> list[dict[str, Any]]:
        cols = ", ".join(SEARCH_COLUMNS)
        result = self._ensure_client().query(
            f"SELECT {cols} FROM events FINAL "
            "WHERE project_id = {p:String} AND file_id = {f:String} "
            "AND byte_start < {s:UInt64} "
            "ORDER BY byte_start DESC LIMIT {b:UInt64}",
            parameters={"p": project_id, "f": str(event["file_id"]),
                        "s": int(event["byte_start"]), "b": int(before)},
        )
        before_rows = [dict(zip(SEARCH_COLUMNS, r, strict=True)) for r in result.result_rows]
        result2 = self._ensure_client().query(
            f"SELECT {cols} FROM events FINAL "
            "WHERE project_id = {p:String} AND file_id = {f:String} "
            "AND byte_start > {s:UInt64} "
            "ORDER BY byte_start ASC LIMIT {a:UInt64}",
            parameters={"p": project_id, "f": str(event["file_id"]),
                        "s": int(event["byte_start"]), "a": int(after)},
        )
        after_rows = [dict(zip(SEARCH_COLUMNS, r, strict=True)) for r in result2.result_rows]
        before_rows.reverse()
        return before_rows + [event] + after_rows
