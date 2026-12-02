"""时间戳解析 golden samples。"""

from __future__ import annotations

from datetime import UTC, datetime

from app.normalization.timestamp import parse_timestamp


def test_iso_with_z() -> None:
    dt, attrs = parse_timestamp("2026-12-02T10:00:00Z")
    assert dt == datetime(2026, 12, 2, 10, 0, 0, tzinfo=UTC)
    assert attrs["time_raw"] == "2026-12-02T10:00:00Z"


def test_iso_with_offset_converts_utc() -> None:
    dt, _ = parse_timestamp("2026-12-02 18:00:00+08:00")
    assert dt == datetime(2026, 12, 2, 10, 0, 0, tzinfo=UTC)


def test_iso_millis_with_comma() -> None:
    dt, _ = parse_timestamp("2026-12-02 10:00:00,123")
    assert dt is not None
    assert dt.microsecond == 123000


def test_naive_assumed_utc_and_marked() -> None:
    dt, attrs = parse_timestamp("2026-12-02 10:00:00")
    assert dt == datetime(2026, 12, 2, 10, 0, 0, tzinfo=UTC)
    assert attrs["time_tz_assumed"] == "utc"


def test_nginx_offset_time() -> None:
    dt, attrs = parse_timestamp("02/Dec/2026:18:00:00 +0800")
    assert dt == datetime(2026, 12, 2, 10, 0, 0, tzinfo=UTC)
    assert attrs["time_offset"] == "+0800"


def test_syslog_no_year() -> None:
    dt, attrs = parse_timestamp("Dec  2 18:00:00")
    assert dt is not None
    assert dt.month == 12
    assert dt.day == 2
    # naive 时间按 UTC 假设（PRODUCT_SPEC §6），不按本地时区换算
    assert dt.hour == 18
    assert attrs["time_tz_assumed"] == "utc"


def test_go_format_naive() -> None:
    dt, attrs = parse_timestamp("2026/12/02 10:00:00")
    assert dt == datetime(2026, 12, 2, 10, 0, 0, tzinfo=UTC)
    assert attrs["time_tz_assumed"] == "utc"


def test_garbage_returns_none() -> None:
    dt, attrs = parse_timestamp("not-a-time")
    assert dt is None
    assert attrs["time_raw"] == "not-a-time"


def test_offset_arithmetic_correctness() -> None:
    # -0530 时区：18:00 -0530 → 23:30 UTC
    dt, _ = parse_timestamp("02/Dec/2026:18:00:00 -0530")
    assert dt == datetime(2026, 12, 2, 23, 30, 0, tzinfo=UTC)
