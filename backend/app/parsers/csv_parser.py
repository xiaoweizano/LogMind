"""CSV 行解析器：首行表头映射（pipeline 提供 header），无表头时用列序号。"""

from __future__ import annotations

import csv
import io

from app.normalization.event import PARSE_STATUS_PARSED, ParsedEvent
from app.normalization.timestamp import parse_timestamp

_COLUMN_ALIASES = {
    "time": "time", "timestamp": "time", "date": "time",
    "level": "level", "severity": "level",
    "message": "message", "msg": "message",
    "host": "host", "service": "service", "logger": "logger",
    "trace_id": "trace_id",
}


class CsvParser:
    name = "csv"

    def __init__(self, header: list[str] | None = None) -> None:
        self.header = header

    def parse(self, text: str) -> ParsedEvent | None:
        stripped = text.rstrip("\n")
        if "," not in stripped:
            return None
        try:
            row = next(csv.reader(io.StringIO(stripped)))
        except (csv.Error, StopIteration):
            return None
        if len(row) < 2:
            return None
        attrs: dict[str, str] = {}
        message: str | None = None
        time_raw: str | None = None
        level: str | None = None
        for idx, value in enumerate(row):
            column = self.header[idx] if self.header and idx < len(self.header) else f"col_{idx}"
            canonical = _COLUMN_ALIASES.get(column.lower())
            if canonical == "time" and time_raw is None:
                time_raw = value
            elif canonical == "message" and message is None:
                message = value
            elif canonical == "level" and level is None:
                level = value.upper()
            else:
                attrs[column] = value[:1024]
        event_time = None
        if time_raw:
            event_time, time_attrs = parse_timestamp(time_raw)
            attrs.update(time_attrs)
        if message is None:
            message = stripped
        return ParsedEvent(
            message=message,
            parser_name=self.name,
            event_time=event_time,
            level=level or "UNKNOWN",
            attributes=attrs,
            parse_status=PARSE_STATUS_PARSED,
        )
