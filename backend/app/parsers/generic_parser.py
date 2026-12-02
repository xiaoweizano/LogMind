"""通用文本日志解析器：覆盖 log4j / Python logging / Go log / .NET 常见格式。"""

from __future__ import annotations

import re

from app.normalization.event import PARSE_STATUS_PARSED, ParsedEvent, truncate_text
from app.normalization.timestamp import parse_timestamp
from app.parsers.base import extract_exception

# log4j / Python logging: "2026-12-02 10:00:00,123 LEVEL [thread] logger - msg"
_LOG4J_RE = re.compile(
    r"^(?P<time>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}[.,]\d{1,6})\s+"
    r"(?P<level>DEBUG|INFO|WARN|WARNING|ERROR|CRITICAL|FATAL|TRACE)\s+"
    r"(?:\[(?P<thread>[^\]]*)\]\s+)?(?P<logger>\S+)\s+-\s+(?P<msg>.*)$"
)
# 简单前缀时间 + 级别: "2026-12-02 10:00:00.123 [INFO] msg"
_SIMPLE_RE = re.compile(
    r"^(?P<time>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d{1,6})?)\s+"
    r"[\[(](?P<level>DEBUG|INFO|WARN|WARNING|ERROR|CRITICAL|FATAL|TRACE)[\])]\s+(?P<msg>.*)$"
)
# 裸级别词: "2026-12-02 10:00:00 INFO msg"
_TIME_LEVEL_RE = re.compile(
    r"^(?P<time>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d{1,6})?)\s+"
    r"(?P<level>DEBUG|INFO|WARN|WARNING|ERROR|CRITICAL|FATAL|TRACE)\s+(?P<msg>.*)$"
)
# Go: "2026/12/02 10:00:00 msg"
_GO_RE = re.compile(
    r"^(?P<time>\d{4}/\d{2}/\d{2}\s+\d{2}:\d{2}:\d{2})\s+(?P<msg>.*)$"
)
# .NET: "2026-12-02 10:00:00.123 [INFO] Source: msg" / "2026-12-02 10:00:00 INFO [src] msg"
_DOTNET_RE = re.compile(
    r"^(?P<time>\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d{1,6})\s+"
    r"(?P<level>DEBUG|INFO|WARN|WARNING|ERROR|CRITICAL|FATAL)\s+"
    r"\[(?P<src>[^\]]+)\]\s+(?P<msg>.*)$"
)


class GenericTextParser:
    name = "generic_text"

    def parse(self, text: str) -> ParsedEvent | None:
        s = text.rstrip("\n")
        for regex in (_DOTNET_RE, _LOG4J_RE, _SIMPLE_RE, _TIME_LEVEL_RE, _GO_RE):
            m = regex.match(s)
            if not m:
                continue
            data = m.groupdict()
            event_time, time_attrs = parse_timestamp(data["time"])
            if data.get("level"):
                level: str = data["level"].upper()
                if level == "WARN":
                    level = "WARNING"
            else:
                level = "UNKNOWN"
            msg, _ = truncate_text(data["msg"])
            exc_type, exc_text = extract_exception(msg)
            attrs = {**time_attrs}
            if data.get("thread"):
                attrs["thread"] = data["thread"]
            if data.get("src"):
                attrs["source"] = data["src"]
            return ParsedEvent(
                message=msg,
                parser_name=self.name,
                event_time=event_time,
                level=level,
                logger=data.get("logger"),
                thread=data.get("thread"),
                exception_type=exc_type,
                exception_text=exc_text,
                attributes=attrs,
                parse_status=PARSE_STATUS_PARSED,
            )
        return None
