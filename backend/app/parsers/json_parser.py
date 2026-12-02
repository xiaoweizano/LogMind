"""JSON / JSONL 行解析器。"""

from __future__ import annotations

import json

from app.normalization.event import (
    PARSE_STATUS_PARSED,
    ParsedEvent,
    truncate_text,
)
from app.normalization.timestamp import parse_timestamp

# 已知键 → 标准字段；其余键进 attributes
_KEY_ALIASES = {
    "timestamp": "time", "time": "time", "ts": "time", "@timestamp": "time",
    "datetime": "time", "event_time": "time",
    "level": "level", "severity": "level", "loglevel": "level", "lvl": "level",
    "logger": "logger", "logger_name": "logger",
    "host": "host", "hostname": "host",
    "service": "service", "app": "service", "application": "service",
    "thread": "thread", "process": "process_id", "pid": "process_id",
    "trace_id": "trace_id", "traceid": "trace_id", "trace": "trace_id",
    "span_id": "span_id", "spanid": "span_id",
}

_PARSER_VERSION = "1"


class JsonParser:
    name = "json"

    def parse(self, text: str) -> ParsedEvent | None:
        stripped = text.strip()
        if not stripped.startswith("{"):
            return None
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError:
            return None
        if not isinstance(payload, dict):
            return None
        attrs: dict[str, str] = {}
        known: dict[str, str] = {}
        for key, value in payload.items():
            canonical = _KEY_ALIASES.get(key.lower())
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            value_str = "" if value is None else str(value)
            if canonical == "time":
                known["time_raw"] = value_str
            elif canonical:
                known[canonical] = value_str
            else:
                attrs[key] = truncate_text(value_str, 1024)[0]
        event_time = None
        time_raw = known.pop("time_raw", None)
        if time_raw:
            event_time, time_attrs = parse_timestamp(time_raw)
            attrs.update(time_attrs)
        message = known.pop("message", None)
        if message is None:
            message = payload.get("msg") or payload.get("event") or stripped
        msg, _ = truncate_text(str(message))
        level_raw = known.get("level", "UNKNOWN")
        return ParsedEvent(
            message=msg,
            parser_name=self.name,
            event_time=event_time,
            level=level_raw.upper() if level_raw else "UNKNOWN",
            service=known.get("service"),
            host=known.get("host"),
            logger=known.get("logger"),
            thread=known.get("thread"),
            process_id=known.get("process_id"),
            trace_id=known.get("trace_id"),
            span_id=known.get("span_id"),
            parse_status=PARSE_STATUS_PARSED,
            attributes=attrs,
        )
