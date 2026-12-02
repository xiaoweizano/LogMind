"""流式编码识别与增量解码（UTF-8 / UTF-8 BOM / GBK）。

策略：按行独立解码。行边界按字节切分（\n 不会出现在 UTF-8 多字节序列或
GBK 双字节的后续字节中），因此逐行解码是安全的；探测顺序：BOM → UTF-8
严格解码 → GBK（errors=replace）。解码失败不丢行，以 U+FFFD 替换。
"""

from __future__ import annotations

import codecs

PROBE_LIMIT = 256 * 1024


def detect_bom(data: bytes) -> tuple[str | None, int]:
    """返回 (编码名, BOM 长度)。"""
    if data.startswith(codecs.BOM_UTF8):
        return "utf-8-sig", len(codecs.BOM_UTF8)
    if data.startswith(codecs.BOM_UTF16_LE) or data.startswith(codecs.BOM_UTF16_BE):
        return "utf-16", 2
    return None, 0


def looks_like_utf8(data: bytes) -> bool:
    """严格 UTF-8 校验（探测用，上限 PROBE_LIMIT）。"""
    sample = data[:PROBE_LIMIT]
    try:
        sample.decode("utf-8", errors="strict")
        return True
    except UnicodeDecodeError:
        return False


def decode_line(raw: bytes, codec_hint: str | None = None) -> str:
    """解码单行字节；hint 来自文件级探测（首块）。失败逐级降级，不抛出。"""
    if codec_hint:
        try:
            return raw.decode(codec_hint, errors="replace")
        except LookupError:
            pass
    if looks_like_utf8(raw):
        return raw.decode("utf-8", errors="replace")
    return raw.decode("gbk", errors="replace")


def detect_file_encoding(first_chunk: bytes) -> str:
    """文件级编码探测（元数据展示用）：BOM / utf-8 / gbk。"""
    enc, _ = detect_bom(first_chunk)
    if enc:
        return enc
    if looks_like_utf8(first_chunk):
        return "utf-8"
    return "gbk"
