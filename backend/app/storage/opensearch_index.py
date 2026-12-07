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


ISM_POLICY_ID = "logmind-retention"

# 索引生命周期（DATA_MODEL §1：OpenSearch 必须有生命周期/删除策略）
# 分温热/删除两态：N 天后转入 read_only（不再写入，但可检索），再保留超额天数后删除。
ISM_POLICY_BODY: dict[str, Any] = {
    "policy": {
        "description": "LogMind 事件索引保留策略（按索引创建时间）",
        "default_state": "hot",
        "states": [
            {
                "name": "hot",
                "actions": [{"retry": {"count": 3, "backoff": "exponential", "delay": "1m"}}],
                # 时间在 apply 时按配置注入；此处占位 30 天
                "transitions": [{"state": "read_only", "conditions": {"min_index_age": "30d"}}],
            },
            {
                "name": "read_only",
                "actions": [{"read_only": {}}],
                "transitions": [{"state": "delete", "conditions": {"min_index_age": "60d"}}],
            },
            {"name": "delete", "actions": [{"delete": {}}]},
        ],
        "ism_template": [{"index_patterns": [INDEX_PATTERN], "priority": 100}],
    }
}


def ensure_template() -> None:
    client = get_opensearch_client()
    client.transport.perform_request(
        "PUT", f"/_index_template/{INDEX_TEMPLATE}", body=TEMPLATE_BODY
    )


def apply_ism_policy(*, hot_days: int = 30, delete_days: int = 60) -> None:
    """安装 ISM 保留策略（幂等 PUT）。delete_days<=0 时不安装（保留无限期）。

    真实执行需 OpenSearch 的 ISM 插件（自托管镜像默认包含）。
    """
    if delete_days <= 0:
        return
    import copy

    policy = copy.deepcopy(ISM_POLICY_BODY)
    states = policy["policy"]["states"]
    states[0]["transitions"][0]["conditions"]["min_index_age"] = f"{hot_days}d"
    states[1]["transitions"][0]["conditions"]["min_index_age"] = f"{delete_days}d"
    client = get_opensearch_client()
    client.transport.perform_request(
        "PUT", f"/_plugins/_ism/policies/{ISM_POLICY_ID}", body=policy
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
