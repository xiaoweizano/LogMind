"""Syslog（RFC3164，含 PRI 剥离）解析器。"""

from __future__ import annotations

import re

from app.normalization.event import PARSE_STATUS_PARSED, ParsedEvent
from app.normalization.timestamp import parse_timestamp

_WITH_PRI_RE = re.compile(r"^<(?P<pri>\d{1,3})>(?P<body>.*)$")
_BODY_RE = re.compile(
    r"^(?P<time>[A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2})\s+"
    r"(?P<host>\S+)\s+(?P<tag>[^\[:]+)(?:\[(?P<pid>\d+)\])?:?\s*(?P<msg>.*)$"
)

_FACILITIES = [
    "kernel", "user", "mail", "daemon", "auth", "syslog", "lpr", "news",
    "uucp", "clock", "authpriv", "ftp", "ntp", "audit", "alert", "local",
]


class SyslogParser:
    name = "syslog"

    def parse(self, text: str) -> ParsedEvent | None:
        s = text.strip()
        pri = None
        m = _WITH_PRI_RE.match(s)
        if m:
            pri = int(m.group("pri"))
            s = m.group("body")
        m = _BODY_RE.match(s)
        if not m:
            return None
        data = m.groupdict()
        event_time, time_attrs = parse_timestamp(data["time"])
        attrs = {**time_attrs}
        if pri is not None:
            attrs["syslog_pri"] = str(pri)
            attrs["syslog_facility"] = _FACILITIES[min(pri // 8, len(_FACILITIES) - 1)]
            severity = pri % 8
            attrs["syslog_severity"] = str(severity)
            level = {0: "CRITICAL", 1: "CRITICAL", 2: "CRITICAL", 3: "ERROR",
                     4: "WARNING", 5: "INFO", 6: "INFO", 7: "DEBUG"}.get(severity, "INFO")
        else:
            level = "INFO"
        if data.get("pid"):
            attrs["process_id"] = data["pid"]
        return ParsedEvent(
            message=data["msg"] or data["tag"],
            parser_name=self.name,
            event_time=event_time,
            level=level,
            host=data["host"],
            logger=data["tag"],
            attributes=attrs,
            parse_status=PARSE_STATUS_PARSED,
        )
