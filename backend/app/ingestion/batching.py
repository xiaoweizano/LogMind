"""稳定 event_id 与批量缓冲（ARCHITECTURE.md §5.2，纯函数可测）。"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Protocol

from app.ingestion.pipeline import NormalizedEvent


def make_event_id(
    *, source_id: str, file_generation: str, byte_start: int, byte_end: int, parser_version: str
) -> str:
    """稳定幂等键：同 字节范围+代次+解析器版本 重投产生相同 ID。"""
    payload = f"{source_id}|{file_generation}|{byte_start}|{byte_end}|{parser_version}"
    return hashlib.sha256(payload.encode()).hexdigest()


class CancelledError(Exception):
    """取消信号：批次边界抛出，已提交批次保持一致。"""


class EventsSink(Protocol):
    """事件写入端（ClickHouse 实现 / 测试 Fake / 未来其他存储）。"""

    def write(self, rows: list[dict], batch_seq: int) -> None:
        """写入一批；失败抛异常（调用方据此标记批次失败/重试）。"""
        ...

    def close(self) -> None:
        ...


@dataclass
class BatchBuffer:
    """有界批量缓冲：按条数或字节阈值切批（CLAUDE.md §3.3 背压基础）。"""

    max_events: int = 5000
    max_bytes: int = 8 * 1024 * 1024
    rows: list[dict] = field(default_factory=list)
    bytes_size: int = 0

    def add(self, row: dict) -> bool:
        """加入一条；返回是否达到切批阈值。"""
        self.rows.append(row)
        self.bytes_size += len(str(row.get("message", ""))) + 256  # 粗估行开销
        return len(self.rows) >= self.max_events or self.bytes_size >= self.max_bytes

    def take(self) -> list[dict]:
        rows, self.rows, self.bytes_size = self.rows, [], 0
        return rows

    def __len__(self) -> int:
        return len(self.rows)


def event_to_row(
    event: NormalizedEvent,
    *,
    event_id: str,
    project_id: str,
    source_id: str,
    file_id: str,
    file_generation_id: str,
) -> dict:
    ev = event.event
    return {
        "event_id": event_id,
        "project_id": project_id,
        "source_id": source_id,
        "file_id": file_id,
        "file_generation_id": file_generation_id,
        "byte_start": event.byte_start,
        "byte_end": event.byte_end,
        "line_start": event.line_start,
        "line_end": event.line_end,
        "event_time": ev.event_time,
        "ingest_time": None,  # 由 sink 侧填充（CH now64）
        "level": ev.level,
        "service": ev.service or "",
        "host": ev.host or "",
        "logger": ev.logger or "",
        "thread": ev.thread or "",
        "process_id": ev.process_id or "",
        "trace_id": ev.trace_id or "",
        "span_id": ev.span_id or "",
        "message": ev.message,
        "exception_type": ev.exception_type or "",
        "exception_text": ev.exception_text or "",
        "parser_name": ev.parser_name,
        "parser_version": ev.parser_version,
        "parse_status": ev.parse_status,
        "raw_preview": ev.attributes.get("raw_preview", ""),
        "attributes": ev.attributes,
    }
