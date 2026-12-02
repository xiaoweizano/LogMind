"""OpenSearch 索引：模板/mapping、批量索引、降级与重建（ADR-0003 §3）。

索引可从 ClickHouse 重建；OS 不可用时写入降级为 os_skipped（不丢事件主存储）。
"""

from __future__ import annotations

import logging
from typing import Any

from app.db.opensearch import get_opensearch_client

logger = logging.getLogger(__name__)

INDEX_TEMPLATE = "logmind-events"
INDEX_PATTERN = "logmind-events-*"

TEMPLATE_BODY: dict[str, Any] = {
    "index_patterns": [INDEX_PATTERN],
    "template": {
        "settings": {
            "number_of_shards": 1,  # 单机；分片数经容量测试后调整（ARCHITECTURE.md §7）
            "number_of_replicas": 0,
            "refresh_interval": "5s",
        },
        "mappings": {
            "dynamic": "strict",
            "properties": {
                "event_id": {"type": "keyword"},
                "project_id": {"type": "keyword"},
                "source_id": {"type": "keyword"},
                "file_id": {"type": "keyword"},
                "byte_start": {"type": "unsigned_long"},
                "byte_end": {"type": "unsigned_long"},
                "line_start": {"type": "unsigned_long"},
                "line_end": {"type": "unsigned_long"},
                "event_time": {"type": "date"},
                "level": {"type": "keyword"},
                "service": {"type": "keyword"},
                "host": {"type": "keyword"},
                "logger": {"type": "text"},
                "trace_id": {"type": "keyword"},
                "span_id": {"type": "keyword"},
                "message": {"type": "text"},
                "exception_type": {"type": "keyword"},
                "parser_name": {"type": "keyword"},
                "parser_version": {"type": "keyword"},
                "parse_status": {"type": "keyword"},
                "raw_preview": {"type": "text", "index": False},
            },
        },
    },
}

_DOC_COLUMNS = [
    "event_id", "project_id", "source_id", "file_id", "byte_start", "byte_end",
    "line_start", "line_end", "event_time", "level", "service", "host",
    "logger", "trace_id", "span_id", "message", "exception_type",
    "parser_name", "parser_version", "parse_status", "raw_preview",
]


def ensure_template() -> None:
    client = get_opensearch_client()
    client.transport.perform_request(
        "PUT", f"/_index_template/{INDEX_TEMPLATE}", body=TEMPLATE_BODY
    )


def index_name_for(event_time: Any) -> str:
    return f"logmind-events-{event_time.strftime('%Y.%m')}"


class OpenSearchIndexer:
    """批量索引（_id = event_id，upsert 幂等）；失败由调用方降级为 os_skipped。"""

    def __init__(self, client: Any | None = None) -> None:
        self._client = client

    def _ensure_client(self) -> Any:
        if self._client is None:
            self._client = get_opensearch_client()
        return self._client

    def write(self, rows: list[dict], batch_seq: int) -> None:
        if not rows:
            return
        client = self._ensure_client()
        actions: list[dict[str, Any]] = []
        for row in rows:
            doc: dict[str, Any] = {k: row.get(k) for k in _DOC_COLUMNS}
            event_time = doc["event_time"]
            if event_time is not None and hasattr(event_time, "isoformat"):
                doc["event_time"] = event_time.isoformat()
            actions.append(
                {"index": {"_index": index_name_for(row.get("event_time")),
                           "_id": str(row["event_id"])}}
            )
            actions.append(doc)
        response = client.bulk(body=actions)
        if response.get("errors"):
            failed = [i for i, item in enumerate(response["items"]) if item["index"].get("error")]
            logger.warning("os bulk partial failures batch=%s count=%s", batch_seq, len(failed))
            raise RuntimeError(f"opensearch bulk failed for {len(failed)} docs")

    def close(self) -> None:
        return None
