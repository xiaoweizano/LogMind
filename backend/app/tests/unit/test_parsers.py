"""解析器 golden samples：JSON / access / syslog / generic / CSV / raw 兜底。"""

from __future__ import annotations

from app.parsers.registry import ParserRegistry

NGINX_LINE = (
    '10.0.0.5 - alice [02/Dec/2026:18:00:00 +0800] "GET /api/orders HTTP/1.1" '
    '502 123 "https://x.example/" "Mozilla/5.0"'
)
SYSLOG_LINE = "<34>Dec  2 10:00:00 web01 sshd[1234]: Failed password for root"
LOG4J_LINE = (
    "2026-12-02 10:00:00,123 ERROR [http-nio-8080-exec-1] c.a.PaymentSvc - "
    "Connection refused"
)
GO_LINE = "2026/12/02 10:00:00 server started on :8080"
DOTNET_LINE = "2026-12-02 10:00:00.123 [ERROR] Payment.Source: Charge failed"
JSON_LINE = (
    '{"timestamp":"2026-12-02T10:00:00Z","level":"error","service":"pay",'
    '"trace_id":"a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6","msg":"timeout",'
    '"order_id":"A-1001"}'
)
STACK_BLOCK = (
    "2026-12-02 10:00:00.123 ERROR [main] c.app.Svc - boom\n"
    "java.lang.NullPointerException: order is null\n"
    "\tat com.app.Service.handle(Service.java:42)"
)


def test_json_line() -> None:
    event = ParserRegistry().parse(JSON_LINE)
    assert event.parser_name == "json"
    assert event.level == "ERROR"
    assert event.service == "pay"
    assert event.trace_id == "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6"
    assert event.event_time is not None
    assert event.attributes["order_id"] == "A-1001"


def test_malformed_json_falls_through() -> None:
    event = ParserRegistry().parse("{not valid json")
    assert event.parser_name != "json"


def test_nginx_combined() -> None:
    event = ParserRegistry().parse(NGINX_LINE)
    assert event.parser_name == "access_combined"
    assert event.level == "ERROR"  # 502 → ERROR
    assert event.host == "10.0.0.5"
    assert event.attributes["http_status"] == "502"
    assert event.attributes["http_method"] == "GET"
    assert event.event_time is not None


def test_syslog_with_pri() -> None:
    event = ParserRegistry().parse(SYSLOG_LINE)
    assert event.parser_name == "syslog"
    assert event.host == "web01"
    assert event.logger == "sshd"
    assert event.attributes["syslog_facility"] == "auth"
    assert event.attributes["process_id"] == "1234"
    assert "Failed password" in event.message


def test_log4j_line() -> None:
    event = ParserRegistry().parse(LOG4J_LINE)
    assert event.parser_name == "generic_text"
    assert event.level == "ERROR"
    assert event.thread == "http-nio-8080-exec-1"
    assert event.logger == "c.a.PaymentSvc"
    assert "Connection refused" in event.message


def test_go_line() -> None:
    event = ParserRegistry().parse(GO_LINE)
    assert event.parser_name == "generic_text"
    assert event.level == "UNKNOWN"
    assert event.event_time is not None


def test_dotnet_line() -> None:
    # [ERROR] 括号级别由 _SIMPLE_RE 命中
    event = ParserRegistry().parse(DOTNET_LINE)
    assert event.parser_name == "generic_text"
    assert event.level == "ERROR"
    assert "Charge failed" in event.message


def test_exception_extracted_from_stack_block() -> None:
    from app.ingestion.pipeline import parse_lines_simple

    events = parse_lines_simple(STACK_BLOCK.split("\n"))
    assert len(events) == 1
    assert events[0].event.exception_type == "java.lang.NullPointerException"
    assert events[0].event.exception_text is not None
    assert "Service.java" in (events[0].event.exception_text or "")
    assert events[0].line_start == 1 and events[0].line_end == 3


def test_unknown_line_kept_raw() -> None:
    weird = "@#$% totally unstructured gibberish !!"
    event = ParserRegistry().parse(weird)
    assert event.parse_status == "raw"
    assert event.parser_name == "raw"
    assert event.message == weird  # 不丢弃


def test_csv_with_header_mapping() -> None:
    registry = ParserRegistry(csv_header=["timestamp", "level", "message", "host"])
    event = registry.parse("2026-12-02 10:00:00,ERROR,db timeout,db01")
    assert event.parser_name == "csv"
    assert event.level == "ERROR"
    assert event.message == "db timeout"
    assert event.attributes["host"] == "db01"


def test_csv_without_header_uses_column_names() -> None:
    event = ParserRegistry().parse("a,b,c")
    assert event.parser_name == "csv"
    assert event.attributes["col_0"] == "a"


def test_trace_id_extracted_from_plain_text() -> None:
    event = ParserRegistry().parse(
        "request failed id=1234abcd1234abcd1234abcd1234abcd see logs"
    )
    assert event.trace_id == "1234abcd1234abcd1234abcd1234abcd"
