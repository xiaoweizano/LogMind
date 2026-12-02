"""查询语法解析与构建器测试（Phase 6）。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.core.errors import AppError
from app.search.query import (
    Cursor,
    QueryRateLimiter,
    build_ch_where,
    build_os_query,
    decode_cursor,
    encode_cursor,
    escape_like,
    parse_query,
)


def test_parse_field_and_free_terms() -> None:
    parsed = parse_query('level:ERROR service:payment "connection timeout" disk')
    assert parsed.field_terms == {"level": ["ERROR"], "service": ["payment"]}
    assert parsed.message_terms == ["connection timeout", "disk"]
    quoted = {t.value for t in parsed.terms if t.quoted}
    assert quoted == {"connection timeout"}


def test_parse_unknown_field_rejected() -> None:
    with pytest.raises(AppError):
        parse_query("evil_field:whatever")


def test_parse_injection_shapes_are_plain_terms() -> None:
    parsed = parse_query("level:ERROR OR 1=1; DROP table users--")
    # 全部当作普通词处理，无任何操作符语义
    assert parsed.message_terms == ["OR", "1=1;", "DROP", "table", "users--"]


def test_parse_query_too_long() -> None:
    with pytest.raises(AppError):
        parse_query("a" * 2000)


def test_escape_like() -> None:
    assert escape_like("100%_done\\d") == "100\\%\\_done\\\\d"


def test_build_ch_where_parameterized() -> None:
    parsed = parse_query('level:ERROR "connection %refused"')
    where, params = build_ch_where(
        project_id="p-1",
        time_start=datetime(2026, 1, 1, tzinfo=UTC),
        time_end=datetime(2026, 1, 2, tzinfo=UTC),
        filters={"service": "pay"},
        parsed=parsed,
    )
    assert "project_id = {project_id:String}" in where
    assert "level = {term_level_0:String}" in where
    assert "positionCaseInsensitive(message, {msg_0:String}) > 0" in where
    # LIKE 通配符被转义
    assert params["msg_0"] == "%connection \\%refused%"
    assert "{project_id:String}" in where and "'p-1'" not in where  # 全参数绑定


def test_build_ch_where_cursor_keyset() -> None:
    parsed = parse_query("")
    cursor = Cursor(event_time=datetime(2026, 1, 1, 12, 0, tzinfo=UTC), event_id="e1")
    where, params = build_ch_where(
        project_id="p-1",
        time_start=datetime(2026, 1, 1, tzinfo=UTC),
        time_end=datetime(2026, 1, 2, tzinfo=UTC),
        filters={},
        parsed=parsed,
        cursor=cursor,
    )
    assert "(event_time, event_id) < ({cursor_time:DateTime64(3)}, {cursor_id:String})" in where
    assert params["cursor_id"] == "e1"


def test_build_os_query() -> None:
    parsed = parse_query('level:ERROR "exact phrase" free')
    q = build_os_query(
        project_id="p-1",
        time_start=datetime(2026, 1, 1, tzinfo=UTC),
        time_end=datetime(2026, 1, 2, tzinfo=UTC),
        filters={"host": "web01"},
        parsed=parsed,
    )
    must = q["query"]["bool"]["must"]
    assert {"term": {"project_id": "p-1"}} in must
    assert {"term": {"level": "ERROR"}} in must
    assert {"match_phrase": {"message": "exact phrase"}} in must
    assert {"match": {"message": "free"}} in must


def test_cursor_roundtrip_and_tamper() -> None:
    cursor = Cursor(event_time=datetime(2026, 1, 1, 12, 0, tzinfo=UTC), event_id="abc")
    token = encode_cursor(cursor)
    decoded = decode_cursor(token)
    assert decoded.event_id == "abc"
    assert decoded.event_time == cursor.event_time

    raw, _, sig = token.rpartition(".")
    tampered = f"{raw}{'0' if sig[-1] != '0' else '1'}.{sig}"
    with pytest.raises(AppError):
        decode_cursor(tampered)
    with pytest.raises(AppError):
        decode_cursor("garbage")


def test_rate_limiter_window() -> None:
    limiter = QueryRateLimiter(per_minute=3)
    assert limiter.allow("p1")
    assert limiter.allow("p1")
    assert limiter.allow("p1")
    assert not limiter.allow("p1")
    assert limiter.allow("p2")  # 其他项目独立
