"""字节级行切分：跨块行边界、超长行保护、原始 byte 偏移记录。

按字节在 b"\n" 处切分（多字节编码不包含 \n 字节，见 encoding.py 说明），
每行记录绝对 byte_start/byte_end 与行号；超长行截断并标注。

性能约束：绝不能每行切片缓冲（O(n²) 拷贝，8 MiB 块 + 短行场景下会造成
数百 GB 的累积 memcpy）。用索引扫描定位行，feed 结束后一次性删除已消费前缀；
buf_start 的推进只发生在 feed/flush 的收尾处（单一职责，避免双计）。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.normalization.encoding import decode_line

_MAX_LINE_HARD_LIMIT = 16 * 1024 * 1024


@dataclass
class RawLine:
    line_no: int  # 文件内 1 起始
    byte_start: int
    byte_end: int  # 不含换行符
    text: str
    truncated: bool  # 超过 max_line_bytes 被截断
    raw_bytes: bytes  # 截断前的完整字节（供需要时使用，随事件生命周期释放）


class ByteLineSplitter:
    """feed(chunk, chunk_start) 累积字节；按 \n 切行；flush() 收尾。"""

    def __init__(self, max_line_bytes: int, codec_hint: str | None = None) -> None:
        self._max = min(max(max_line_bytes, 1), _MAX_LINE_HARD_LIMIT)
        self._codec_hint = codec_hint
        self._buf = bytearray()
        self._buf_start = 0  # buf[0] 对应的绝对偏移
        self._next_line_no = 1

    def feed(self, chunk: bytes, chunk_start: int) -> list[RawLine]:
        if not self._buf and self._next_line_no == 1:
            self._buf_start = chunk_start
        self._buf.extend(chunk)
        lines: list[RawLine] = []
        search_from = 0
        consumed = 0
        while True:
            idx = self._buf.find(b"\n", search_from)
            if idx < 0:
                break
            raw = bytes(self._buf[consumed:idx])
            consumed = idx + 1
            search_from = idx + 1
            line = self._emit(raw, byte_start=self._buf_start + consumed - 1 - len(raw))
            if line is not None:
                lines.append(line)
        if consumed:
            del self._buf[:consumed]
            self._buf_start += consumed
        return lines

    def flush(self) -> list[RawLine]:
        lines: list[RawLine] = []
        if self._buf:
            raw = bytes(self._buf)
            byte_start = self._buf_start
            self._buf.clear()
            self._buf_start += len(raw)
            line = self._emit(raw, byte_start=byte_start)
            if line is not None:
                lines.append(line)
        return lines

    def _emit(self, raw: bytes, byte_start: int) -> RawLine | None:
        byte_end = byte_start + len(raw)
        line_no = self._next_line_no
        self._next_line_no += 1
        truncated = len(raw) > self._max
        if truncated:
            raw = raw[: self._max]
        text = decode_line(raw, codec_hint=self._codec_hint)
        if text.endswith("\r"):
            text = text[:-1]
        return RawLine(
            line_no=line_no,
            byte_start=byte_start,
            byte_end=byte_end,
            text=text,
            truncated=truncated,
            raw_bytes=raw,
        )
