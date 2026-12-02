"""统一标准事件模型（ARCHITECTURE.md §5 / DATA_MODEL.md ClickHouse 字段）。

所有时间以 UTC 存储；无法确定时区的时间按 UTC 假设并在 attributes 标注。
message/raw 文本有长度上限，截断必须标注。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

MESSAGE_MAX_BYTES = 64 * 1024
RAW_PREVIEW_MAX_BYTES = 4 * 1024

PARSE_STATUS_PARSED = "parsed"
PARSE_STATUS_RAW = "raw"
PARSE_STATUS_ERROR = "error"

PARSER_VERSION = "1"


@dataclass
class ParsedEvent:
    """解析器输出；byte/line 定位由 pipeline 填充。"""

    message: str
    parser_name: str
    parser_version: str = PARSER_VERSION
    event_time: datetime | None = None
    level: str = "UNKNOWN"
    service: str | None = None
    host: str | None = None
    logger: str | None = None
    thread: str | None = None
    process_id: str | None = None
    trace_id: str | None = None
    span_id: str | None = None
    exception_type: str | None = None
    exception_text: str | None = None
    parse_status: str = PARSE_STATUS_PARSED
    attributes: dict[str, str] = field(default_factory=dict)


def truncate_text(text: str, max_bytes: int = MESSAGE_MAX_BYTES) -> tuple[str, bool]:
    """按字节上限截断字符串（UTF-8 边界安全），返回 (文本, 是否截断)。"""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text, False
    cut = encoded[:max_bytes]
    # 去掉可能被截断的多字节尾部
    while cut:
        try:
            return cut.decode("utf-8", errors="strict") + "…", True
        except UnicodeDecodeError:
            cut = cut[:-1]
    return "…", True
