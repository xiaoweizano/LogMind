"""Nginx/Apache combined access log 与 error log 解析器。"""

from __future__ import annotations

import re

from app.normalization.event import PARSE_STATUS_PARSED, ParsedEvent
from app.normalization.timestamp import parse_timestamp

# combined: 'ip - user [time] "METHOD path HTTP/x" status bytes "ref" "ua"'
_ACCESS_RE = re.compile(
    r'^(?P<host>\S+)\s+\S+\s+(?P<user>\S+)\s+\[(?P<time>[^\]]+)\]\s+'
    r'"(?P<request>[^"]*)"\s+(?P<status>\d{3})\s+(?P<bytes>\d+|-)'
    r'(?:\s+"(?P<referer>[^"]*)"\s+"(?P<ua>[^"]*)")?'
)
# nginx/apache error log: '2026/12/02 10:00:00 [error] 1234#0: *56 message, client: 1.2.3.4'
_ERROR_RE = re.compile(
    r"^(?P<time>\d{4}/\d{2}/\d{2}\s+\d{2}:\d{2}:\d{2})\s+"
    r"\[(?P<level>\w+)\]\s+(?P<pid>\d+)#\d+:\s+(?P<msg>.*)$"
)


class AccessLogParser:
    """nginx/apache combined access log（两者格式一致，共用实现）。"""

    name = "access_combined"

    def parse(self, text: str) -> ParsedEvent | None:
        m = _ACCESS_RE.match(text.strip())
        if not m:
            return None
        data = m.groupdict()
        event_time, time_attrs = parse_timestamp(data["time"] or "")
        status = data["status"]
        request = data["request"] or "-"
        attrs = {
            **time_attrs,
            "http_method": request.split(" ")[0] if " " in request else "-",
            "http_path": request.split(" ")[1] if request.count(" ") >= 1 else request,
            "http_status": status,
            "http_bytes": data["bytes"] or "0",
        }
        if data.get("user") and data["user"] != "-":
            attrs["http_user"] = data["user"]
        if data.get("referer") and data["referer"] != "-":
            attrs["http_referer"] = data["referer"]
        if data.get("ua") and data["ua"] != "-":
            attrs["http_user_agent"] = data["ua"][:512]
        level = "ERROR" if status.startswith("5") else (
            "WARNING" if status.startswith("4") else "INFO"
        )
        return ParsedEvent(
            message=request,
            parser_name=self.name,
            event_time=event_time,
            level=level,
            host=data["host"],
            attributes=attrs,
            parse_status=PARSE_STATUS_PARSED,
        )


class WebServerErrorLogParser:
    name = "webserver_error"

    def parse(self, text: str) -> ParsedEvent | None:
        m = _ERROR_RE.match(text.strip())
        if not m:
            return None
        data = m.groupdict()
        event_time, time_attrs = parse_timestamp(data["time"])
        level = data["level"].upper()
        if level == "CRIT":
            level = "CRITICAL"
        if level == "WARN":
            level = "WARNING"
        return ParsedEvent(
            message=data["msg"],
            parser_name=self.name,
            event_time=event_time,
            level=level,
            process_id=data["pid"],
            attributes={**time_attrs},
            parse_status=PARSE_STATUS_PARSED,
        )
