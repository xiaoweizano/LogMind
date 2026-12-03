"""解析流水线（纯函数组合）：分块读取 → 行切分 → 多行合并 → 解析 → 定位回填。

Phase 5 的 Celery 任务与 Phase 9 的采集器复用本模块；本模块不触碰任何存储。
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from app.normalization.encoding import detect_file_encoding
from app.normalization.event import PARSER_VERSION, ParsedEvent
from app.normalization.line_splitter import ByteLineSplitter, RawLine
from app.normalization.multiline import MergedBlock, MultilineAssembler
from app.parsers.registry import ParserRegistry

DEFAULT_CHUNK_SIZE = 8 * 1024 * 1024
DEFAULT_MAX_LINE_BYTES = 1024 * 1024
DEFAULT_MAX_EVENT_BYTES = 64 * 1024
DEFAULT_MAX_EVENT_LINES = 200


def read_chunks(path: Path, chunk_size: int = DEFAULT_CHUNK_SIZE) -> Iterator[tuple[bytes, int]]:
    """二进制分块读取；yield (chunk, 绝对起始偏移)。禁止一次性读入。"""
    offset = 0
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            yield chunk, offset
            offset += len(chunk)


@dataclass
class NormalizedEvent:
    event: ParsedEvent
    byte_start: int
    byte_end: int
    line_start: int
    line_end: int
    truncated: bool


class FileEventPipeline:
    """单文件事件流水线。用法：for ev in pipeline.iter_events(path): ..."""

    def __init__(
        self,
        *,
        max_line_bytes: int = DEFAULT_MAX_LINE_BYTES,
        max_event_bytes: int = DEFAULT_MAX_EVENT_BYTES,
        max_event_lines: int = DEFAULT_MAX_EVENT_LINES,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        start_regex: str | None = None,
        csv_header: list[str] | None = None,
        auto_csv_header: bool = True,
        forced_parser: str | None = None,
    ) -> None:
        self._max_line_bytes = max_line_bytes
        self._max_event_bytes = max_event_bytes
        self._max_event_lines = max_event_lines
        self._chunk_size = chunk_size
        self._start_regex = re.compile(start_regex) if start_regex else None
        self._registry = ParserRegistry(csv_header=csv_header)
        self._auto_csv_header = auto_csv_header and csv_header is None
        self._forced_parser = forced_parser

    def detect_encoding(self, path: Path) -> str:
        for chunk, _ in read_chunks(path, min(self._chunk_size, 256 * 1024)):
            return detect_file_encoding(chunk)
        return "utf-8"

    @staticmethod
    def detect_csv_header(path: Path, *, sample_bytes: int = 4096) -> list[str] | None:
        """CSV 表头自动识别（PRODUCT_SPEC §5.3 自动识别）：首行若为纯标识符
        列（逗号分隔、无数字/路径特征）则视为表头。"""
        import csv as csv_mod
        import io as io_mod

        with open(path, "rb") as f:
            head = f.read(sample_bytes)
        if not head:
            return None
        newline = b"\n"
        first_line = head.split(newline, 1)[0]
        if b"," not in first_line:
            return None
        try:
            text = first_line.decode("utf-8")
        except UnicodeDecodeError:
            return None
        try:
            row = next(csv_mod.reader(io_mod.StringIO(text)))
        except (csv_mod.Error, StopIteration):
            return None
        if len(row) < 2:
            return None
        # 表头特征：全部为标识符样式（字母/下划线开头，无数字开头、无空白）
        if all(
            re.fullmatch(r"[A-Za-z_][A-Za-z0-9_ .-]{0,60}", cell.strip()) and cell.strip()
            for cell in row
        ):
            return [cell.strip() for cell in row]
        return None

    def iter_events(self, path: Path) -> Iterator[NormalizedEvent]:
        codec_hint = self.detect_encoding(path)
        codec = codec_hint if not codec_hint.startswith("utf-8") else "utf-8"
        csv_header = self.detect_csv_header(path) if self._auto_csv_header else None
        if csv_header:
            # 探测到表头：CSV 解析按表头映射字段（PRODUCT_SPEC §5.3 自动识别）
            self._registry = ParserRegistry(csv_header=csv_header)
        splitter = ByteLineSplitter(self._max_line_bytes, codec_hint=codec)
        assembler = MultilineAssembler(
            start_regex=self._start_regex,
            max_event_bytes=self._max_event_bytes,
            max_event_lines=self._max_event_lines,
        )
        for chunk, offset in read_chunks(path, self._chunk_size):
            for raw_line in splitter.feed(chunk, offset):
                yield from self._blocks(assembler.add(raw_line))
        for raw_line in splitter.flush():
            yield from self._blocks(assembler.add(raw_line))
        for block in assembler.flush():
            yield self._build(block)

    def _blocks(self, blocks: list[MergedBlock]) -> Iterator[NormalizedEvent]:
        for block in blocks:
            yield self._build(block)

    def _build(self, block: MergedBlock) -> NormalizedEvent:
        text = "\n".join(line.text for line in block.lines)
        event = self._registry.parse(text)
        event.parser_version = PARSER_VERSION
        if block.truncated:
            event.attributes["event_truncated"] = "true"
        return NormalizedEvent(
            event=event,
            byte_start=block.byte_start,
            byte_end=block.byte_end,
            line_start=block.line_start,
            line_end=block.line_end,
            truncated=block.truncated,
        )


def parse_lines_simple(lines: list[str]) -> list[NormalizedEvent]:
    """测试辅助：从文本行快速构建事件（不校验偏移）。"""
    pipeline = FileEventPipeline()
    raw_lines = [
        RawLine(line_no=i + 1, byte_start=0, byte_end=0, text=text, truncated=False, raw_bytes=b"")
        for i, text in enumerate(lines)
    ]
    assembler = MultilineAssembler()
    out: list[NormalizedEvent] = []
    for rl in raw_lines:
        out.extend(pipeline._blocks(assembler.add(rl)))  # noqa: SLF001 — 测试辅助
    out.extend(pipeline._blocks(assembler.flush()))
    return out


PARSER_VERSION_STR = PARSER_VERSION
