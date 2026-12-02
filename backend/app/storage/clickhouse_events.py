"""ClickHouse 事件写入端（ADR-0003：ReplacingMergeTree + 稳定 event_id）。

真实写入仅在有 ClickHouse 服务时执行；schema 建表语句幂等（CREATE IF NOT EXISTS）。
写入会话显式 async_insert=0（26.3+ 默认开启，见 ADR-0001 兼容性要点）。
"""

from __future__ import annotations

import logging
from typing import Any

from app.db.clickhouse import get_clickhouse_client

logger = logging.getLogger(__name__)

DDL = """
CREATE TABLE IF NOT EXISTS events
(
    event_id        FixedString(64),
    project_id      UUID,
    source_id       UUID,
    file_id         UUID,
    file_generation UUID,
    byte_start      UInt64,
    byte_end        UInt64,
    line_start      UInt64,
    line_end        UInt64,
    event_time      DateTime64(3, 'UTC'),
    ingest_time     DateTime64(3, 'UTC') DEFAULT now64(3, 'UTC'),
    level           LowCardinality(String),
    service         LowCardinality(String),
    host            LowCardinality(String),
    logger          String,
    thread          String,
    process_id      String,
    trace_id        String,
    span_id         String,
    message         String,
    exception_type  String,
    exception_text  String,
    parser_name     LowCardinality(String),
    parser_version  LowCardinality(String),
    parse_status    LowCardinality(String),
    raw_preview     String,
    attributes      Map(String, String)
)
ENGINE = ReplacingMergeTree(ingest_time)
PARTITION BY toYYYYMM(event_time)
ORDER BY (project_id, event_time, source_id, event_id)
"""

_COLUMNS = [
    "event_id", "project_id", "source_id", "file_id", "file_generation",
    "byte_start", "byte_end", "line_start", "line_end",
    "event_time", "ingest_time", "level", "service", "host",
    "logger", "thread", "process_id", "trace_id", "span_id",
    "message", "exception_type", "exception_text",
    "parser_name", "parser_version", "parse_status", "raw_preview", "attributes",
]


def ensure_schema() -> None:
    get_clickhouse_client().command(DDL)


class ClickHouseEventsSink:
    """批量同步写入（async_insert=0）：批次确认后 checkpoint 才可推进。"""

    def __init__(self, client: Any | None = None) -> None:
        self._client = client

    def _ensure_client(self) -> Any:
        if self._client is None:
            self._client = get_clickhouse_client()
        return self._client

    def write(self, rows: list[dict], batch_seq: int) -> None:
        if not rows:
            return
        client = self._ensure_client()
        prepared = []
        for row in rows:
            prepared.append([row.get(col) for col in _COLUMNS])
        client.insert(
            "events",
            prepared,
            columnnames=_COLUMNS,
            settings={"async_insert": "0", "insert_quorum": "1"},
        )
        logger.debug("ch batch %s written rows=%s", batch_seq, len(rows))

    def close(self) -> None:
        return None
