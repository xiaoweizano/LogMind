"""多行日志合并：起始行识别 + 续行规则 + 最大字节/行数上限。

续行（堆栈）特征：前导空白、`at ...`、`Caused by:`、`... N more`、
`Traceback (most recent call last)`、`During handling`、`raise ...`、`}`。
起始识别可配置（regex 字符串）；默认自动：时间戳前缀 / JSON 起始 /
syslog / 日志级别词起始。超限截断并保留定位信息。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.normalization.event import PARSER_VERSION
from app.normalization.line_splitter import RawLine

_DEFAULT_START_RE = re.compile(
    r"^("
    r"\d{4}[-/]\d{2}[-/]\d{2}[T ]"          # ISO / Go 前缀
    r"|[A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:"    # syslog
    r"|\{"                                    # JSON
    r"|<\d{1,3}>"                             # syslog PRI
    r"|\[?\d{2}/[A-Z][a-z]{2}/\d{4}:"        # nginx
    r"|(DEBUG|INFO|WARN|ERROR|CRITICAL|FATAL|TRACE|NOTICE)\b"
    r")"
)
_CONTINUATION_RE = re.compile(
    r"^("
    r"\s+"
    r"|at\s+[\w.$~/<>[\]]"
    r"|Caused by:"
    r"|\.\.\.\s*\d+\s+more"
    r"|Traceback \(most recent call last\)"
    r"|During handling of the above exception"
    r"|raise\s+\w"
    r"|}\s*$"
    r"|[\w.$]+(?:Exception|Error|Fault|Warning|Critical)\s*[:：]"  # 堆栈首行（异常声明）
    r")"
)


@dataclass
class MergedBlock:
    lines: list[RawLine]
    byte_start: int
    byte_end: int
    line_start: int
    line_end: int
    truncated: bool


class MultilineAssembler:
    def __init__(
        self,
        *,
        start_regex: re.Pattern[str] | None = None,
        max_event_bytes: int = 64 * 1024,
        max_event_lines: int = 200,
        parser_version: str = PARSER_VERSION,
    ) -> None:
        self._start = start_regex or _DEFAULT_START_RE
        self._continuation = _CONTINUATION_RE
        self._max_bytes = max_event_bytes
        self._max_lines = max_event_lines
        self._version = parser_version
        self._current: list[RawLine] = []
        self._truncated = False

    def add(self, line: RawLine) -> list[MergedBlock]:
        completed: list[MergedBlock] = []
        is_start = bool(self._start.match(line.text)) if line.text else False
        if not self._current:
            self._current = [line]
            self._truncated = line.truncated
            return completed
        if is_start or not self._continuation.match(line.text):
            # 新事件开始（或不像续行）：结束当前块
            completed.append(self._close())
            self._current = [line]
            self._truncated = line.truncated
            return completed
        # 续行
        self._current.append(line)
        if line.truncated:
            self._truncated = True
        total_bytes = self._current[-1].byte_end - self._current[0].byte_start
        if len(self._current) >= self._max_lines or total_bytes >= self._max_bytes:
            completed.append(self._close())
        return completed

    def flush(self) -> list[MergedBlock]:
        if not self._current:
            return []
        block = self._close()
        return [block]

    def _close(self) -> MergedBlock:
        lines = self._current
        self._current = []
        truncated = self._truncated
        self._truncated = False
        return MergedBlock(
            lines=lines,
            byte_start=lines[0].byte_start,
            byte_end=lines[-1].byte_end,
            line_start=lines[0].line_no,
            line_end=lines[-1].line_no,
            truncated=truncated,
        )

    @property
    def version(self) -> str:
        return self._version

    def snapshot_open(self) -> list[dict[str, Any]]:
        """导出未闭合事件的行（跨批次采集续接用）。"""
        return [
            {
                "line_no": line.line_no,
                "byte_start": line.byte_start,
                "byte_end": line.byte_end,
                "text": line.text,
                "truncated": line.truncated,
            }
            for line in self._current
        ]

    def restore_open(self, rows: list[dict[str, Any]]) -> None:
        """恢复上一批次遗留的未闭合事件行（续接堆栈）。"""
        self._current = [
            RawLine(
                line_no=int(str(r["line_no"])),
                byte_start=int(str(r["byte_start"])),
                byte_end=int(str(r["byte_end"])),
                text=str(r["text"]),
                truncated=bool(r.get("truncated", False)),
                raw_bytes=b"",
            )
            for r in rows
        ]
        self._truncated = any(line.truncated for line in self._current)
