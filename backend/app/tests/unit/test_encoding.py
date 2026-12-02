"""编码识别与解码测试：UTF-8 / BOM / GBK / 跨块多字节 / 非法字节。"""

from __future__ import annotations

import codecs

from app.normalization.encoding import (
    decode_line,
    detect_bom,
    detect_file_encoding,
    looks_like_utf8,
)
from app.normalization.line_splitter import ByteLineSplitter

GBK_TEXT = "这是一条 GBK 编码的中文日志，包含路径 C:\\日志\\app.log"


def test_utf8_bom_detected() -> None:
    data = codecs.BOM_UTF8 + b"hello\n"
    enc, bom_len = detect_bom(data)
    assert enc == "utf-8-sig"
    assert bom_len == 3
    assert detect_file_encoding(data) == "utf-8-sig"


def test_gbk_detected_and_decoded() -> None:
    raw = GBK_TEXT.encode("gbk")
    assert not looks_like_utf8(raw)
    assert decode_line(raw) == GBK_TEXT
    assert detect_file_encoding(raw) == "gbk"


def test_multibyte_split_across_feed_is_safe_per_line() -> None:
    """多字节字符不会被 \n 切断（按行解码天然安全）。"""
    line = "中文日志 line-1\n中文日志 line-2\n".encode()
    splitter = ByteLineSplitter(max_line_bytes=1024, codec_hint="utf-8")
    # 人为按字节切成两半喂入
    lines = splitter.feed(line[: len(line) // 2], 0)
    lines += splitter.feed(line[len(line) // 2 :], len(line) // 2)
    lines += splitter.flush()
    assert [line.text for line in lines] == ["中文日志 line-1", "中文日志 line-2"]


def test_invalid_bytes_replaced_not_raised() -> None:
    raw = b"\xff\xfe bad bytes then text\n"
    text = decode_line(raw, codec_hint="utf-8")
    assert "bad bytes" in text  # 非法字节被替换，不抛异常


def test_offsets_recorded_across_chunks() -> None:
    data = b"first line\nsecond line\nthird"
    splitter = ByteLineSplitter(max_line_bytes=1024, codec_hint="utf-8")
    lines = splitter.feed(data[:11], 0)  # 含 "first line\nse"
    lines += splitter.feed(data[11:], 11)
    lines += splitter.flush()
    assert lines[0].byte_start == 0 and lines[0].byte_end == 10
    assert lines[1].byte_start == 11 and lines[1].byte_end == 22
    assert lines[2].byte_start == 23 and lines[2].byte_end == 28
    assert [line.line_no for line in lines] == [1, 2, 3]


def test_long_line_truncated_with_flag() -> None:
    splitter = ByteLineSplitter(max_line_bytes=16, codec_hint="utf-8")
    lines = splitter.feed(b"x" * 100 + b"\n" + b"ok\n", 0)
    lines += splitter.flush()
    assert lines[0].truncated is True
    assert len(lines[0].raw_bytes) == 16
    assert lines[1].truncated is False
