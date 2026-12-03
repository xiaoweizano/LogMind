"""解析器注册表：按顺序探测，未识别行保留 raw 与定位信息（不丢弃）。"""

from __future__ import annotations

from app.normalization.event import (
    PARSE_STATUS_RAW,
    ParsedEvent,
    truncate_text,
)
from app.parsers.access_parser import AccessLogParser, WebServerErrorLogParser
from app.parsers.base import ParserProtocol, detect_level, extract_exception
from app.parsers.csv_parser import CsvParser
from app.parsers.generic_parser import GenericTextParser
from app.parsers.json_parser import JsonParser
from app.parsers.syslog_parser import SyslogParser


class ParserRegistry:
    """顺序探测；首个返回非 None 的解析器生效。"""

    def __init__(self, csv_header: list[str] | None = None) -> None:
        self._parsers: list[ParserProtocol] = [
            JsonParser(),
            AccessLogParser(),
            WebServerErrorLogParser(),
            SyslogParser(),
            GenericTextParser(),
            CsvParser(header=csv_header),
        ]
        self._raw_name = "raw"

    @property
    def parser_names(self) -> list[str]:
        return [p.name for p in self._parsers]

    def parse(self, text: str, forced_parser: str | None = None) -> ParsedEvent:
        """解析一行；forced_parser 指定时绕过自动识别（PRODUCT_SPEC §5.2 人工覆盖）。

        指定的 parser 不存在或不适用时回落到自动识别，不丢行。
        """
        if forced_parser:
            for parser in self._parsers:
                if parser.name == forced_parser:
                    event = parser.parse(text)
                    if event is not None:
                        if event.trace_id is None:
                            event.trace_id = _extract_trace_id(text)
                        if event.exception_type is None:
                            event.exception_type, event.exception_text = extract_exception(text)
                        return event
                    break
        for parser in self._parsers:
            event = parser.parse(text)
            if event is not None:
                if event.trace_id is None:
                    event.trace_id = _extract_trace_id(text)
                if event.exception_type is None:
                    event.exception_type, event.exception_text = extract_exception(text)
                return event
        return self._raw_event(text)

    def _raw_event(self, text: str) -> ParsedEvent:
        raw, _ = truncate_text(text, 64 * 1024)
        preview, _ = truncate_text(text, 4 * 1024)
        exc_type, exc_text = extract_exception(text)
        return ParsedEvent(
            message=raw,
            parser_name=self._raw_name,
            level=detect_level(text),
            trace_id=_extract_trace_id(text),
            exception_type=exc_type,
            exception_text=exc_text,
            parse_status=PARSE_STATUS_RAW,
            attributes={"raw_preview": preview},
        )


_TRACE_RE = None


def _extract_trace_id(text: str) -> str | None:
    """从文本中提取 32/16 位十六进制 trace id。"""
    global _TRACE_RE
    if _TRACE_RE is None:
        import re

        _TRACE_RE = re.compile(
            r"\b(?:trace[_-]?id[=:]\s*)?([0-9a-f]{32}|[0-9a-f]{16})\b", re.IGNORECASE
        )
    m = _TRACE_RE.search(text)
    return m.group(1) if m else None
