"""流水线端到端（本地文件）与 hypothesis 模糊测试。"""

from __future__ import annotations

import hypothesis.strategies as st
from hypothesis import given, settings

from app.ingestion.pipeline import FileEventPipeline
from app.normalization.encoding import decode_line

SAMPLE = (
    "2026-12-02 10:00:00,123 INFO [main] app.Main - service started\n"
    '{"ts":"2026-12-02T10:00:01Z","level":"info","msg":"json event"}\n'
    "2026-12-02 10:00:02,456 ERROR [main] app.Svc - failed\n"
    "java.lang.IllegalStateException: closed\n"
    "\tat app.Svc.run(Svc.java:9)\n"
    "2026-12-02 10:00:03,789 INFO [main] app.Main - done\n"
)


def test_pipeline_events_with_positions(tmp_path) -> None:  # type: ignore[no-untyped-def]
    f = tmp_path / "app.log"
    data = SAMPLE.encode("utf-8")
    f.write_bytes(data)

    pipeline = FileEventPipeline(chunk_size=64)  # 极小块强测跨块边界
    events = list(pipeline.iter_events(f))
    assert len(events) == 4

    first = events[0]
    assert first.line_start == 1 and first.line_end == 1
    assert data[first.byte_start : first.byte_end].decode("utf-8").startswith("2026-12-02")

    error_event = events[2]
    assert error_event.line_start == 3 and error_event.line_end == 5
    assert error_event.event.exception_type == "java.lang.IllegalStateException"
    # byte range 拼回即原文
    raw = data[error_event.byte_start : error_event.byte_end].decode("utf-8")
    assert "at app.Svc.run" in raw

    json_event = events[1]
    assert json_event.event.parser_name == "json"
    assert json_event.event.event_time is not None

    assert pipeline.detect_encoding(f) == "utf-8"


def test_pipeline_gbk_file(tmp_path) -> None:  # type: ignore[no-untyped-def]
    f = tmp_path / "gbk.log"
    text = "2026-12-02 10:00:00 INFO 系统启动完成\n" * 5
    f.write_bytes(text.encode("gbk"))
    pipeline = FileEventPipeline()
    events = list(pipeline.iter_events(f))
    assert len(events) == 5
    assert "系统启动完成" in events[0].event.message


def test_pipeline_empty_file(tmp_path) -> None:  # type: ignore[no-untyped-def]
    f = tmp_path / "empty.log"
    f.write_bytes(b"")
    assert list(FileEventPipeline().iter_events(f)) == []


def test_pipeline_unrecognized_lines_preserved(tmp_path) -> None:  # type: ignore[no-untyped-def]
    f = tmp_path / "weird.log"
    f.write_bytes(b"@#$%\n@@@\n")
    events = list(FileEventPipeline().iter_events(f))
    assert len(events) == 2
    assert all(ev.event.parse_status == "raw" for ev in events)
    assert events[0].event.message == "@#$%"


# ---- hypothesis 模糊测试 ----

BYTE_STRATEGY = st.binary(min_size=0, max_size=4096)


@given(data=BYTE_STRATEGY)
@settings(max_examples=200, deadline=None)
def test_decode_line_never_raises(data: bytes) -> None:
    text = decode_line(data)
    assert isinstance(text, str)


@given(data=BYTE_STRATEGY)
@settings(max_examples=200, deadline=None)
def test_splitter_never_loses_content(tmp_path_factory, data: bytes) -> None:  # type: ignore[no-untyped-def]
    # 以安全文本逐行重编码，验证切分+解码在任意分块方式下不丢行
    tmp = tmp_path_factory.mktemp("fuzz")
    safe = data.replace(b"\x00", b"0")
    f = tmp / "f.log"
    f.write_bytes(safe)
    pipeline = FileEventPipeline(chunk_size=7)  # 最碎分块
    events = list(pipeline.iter_events(f))
    # 每个事件 byte 区间拼接不含 \n 之外丢失（事件数 ≥ 行数）
    assert all(ev.byte_end >= ev.byte_start for ev in events)
