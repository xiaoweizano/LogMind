"""常见时间戳解析：ISO 8601 / syslog / nginx/apache / log4j / Go 等。

naive 时间按 UTC 假设并在返回的 attributes 中标注（PRODUCT_SPEC §6：
UTC 存储、保留原始解析信息）。
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

# (regex, 解析函数名) 形式的常见格式表；按顺序尝试
_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

_ISO_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2})?(?:[.,]\d{1,6})?)"
    r"(Z|[+-]\d{2}:?\d{2})?$"
)
_SYSLOG_RE = re.compile(
    r"^([A-Z][a-z]{2})\s+(\d{1,2})\s+(\d{2}:\d{2}:\d{2})$"
)
_NGINX_RE = re.compile(
    r"^(\d{2})/([A-Z][a-z]{2})/(\d{4}):(\d{2}:\d{2}:\d{2})\s+([+-]\d{4})$"
)
_GO_RE = re.compile(r"^(\d{4})/(\d{2})/(\d{2})\s+(\d{2}:\d{2}:\d{2})$")


def _to_utc(dt: datetime, attrs: dict[str, str]) -> datetime:
    if dt.tzinfo is None:
        attrs["time_tz_assumed"] = "utc"
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def parse_timestamp(text: str) -> tuple[datetime | None, dict[str, str]]:
    """解析时间戳；返回 (UTC datetime|None, 解析信息 attributes)。"""
    attrs: dict[str, str] = {"time_raw": text}
    s = text.strip()
    if not s:
        return None, {}

    m = _ISO_RE.match(s)
    if m:
        date_part, time_part, tz = m.groups()
        time_norm = time_part.replace(",", ".")
        iso = f"{date_part}T{time_norm}"
        if tz:
            if tz == "Z":
                iso += "+00:00"
            elif ":" not in tz:
                iso += f"{tz[:3]}:{tz[3:]}"
            else:
                iso += tz
        try:
            return _to_utc(datetime.fromisoformat(iso), attrs), attrs
        except ValueError:
            return None, attrs

    m = _NGINX_RE.match(s)
    if m:
        day, mon, year, clock, offset = m.groups()
        month = _MONTHS.get(mon.lower())
        if month:
            try:
                dt = datetime.strptime(
                    f"{year}-{month:02d}-{int(day):02d} {clock}", "%Y-%m-%d %H:%M:%S"
                ).replace(tzinfo=UTC)
                sign = 1 if offset[0] == "+" else -1
                minutes = int(offset[1:3]) * 60 + int(offset[3:5])
                from datetime import timedelta

                dt = dt - sign * timedelta(minutes=minutes)
                attrs["time_offset"] = offset
                return dt.astimezone(UTC), attrs
            except ValueError:
                return None, attrs

    m = _SYSLOG_RE.match(s)
    if m:
        mon, day, clock = m.groups()
        month = _MONTHS.get(mon.lower())
        if month:
            # RFC3164 无年份：取当前年份（1 月边界由后续年份校正策略处理）
            current_year = datetime.now(UTC).year
            try:
                dt = datetime.strptime(
                    f"{current_year}-{month:02d}-{int(day):02d} {clock}",
                    "%Y-%m-%d %H:%M:%S",
                )
                return _to_utc(dt, attrs), attrs
            except ValueError:
                return None, attrs

    m = _GO_RE.match(s)
    if m:
        go_year, go_month, go_day, go_clock = m.groups()
        try:
            dt = datetime.strptime(
                f"{go_year}-{go_month}-{go_day} {go_clock}", "%Y-%m-%d %H:%M:%S"
            )
            return _to_utc(dt, attrs), attrs
        except ValueError:
            return None, attrs

    return None, attrs
