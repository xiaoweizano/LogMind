"""解析器基类与公共工具。"""

from __future__ import annotations

import re
from typing import Protocol

from app.normalization.event import ParsedEvent

# 异常类型提取：`SomeError: msg` / `SomeError`（首行堆栈）
EXCEPTION_RE = re.compile(
    r"^(?:Caused by:\s*)?([\w.$]+(?:Exception|Error|Fault|Warning|Critical)"
    r"|\w*(?:Exception|Error))\s*[:：]\s*(.+)$",
    re.MULTILINE,
)


class ParserProtocol(Protocol):
    name: str

    def parse(self, text: str) -> ParsedEvent | None: ...


def extract_exception(text: str) -> tuple[str | None, str | None]:
    """从多行文本提取异常类型与正文（截取首个匹配块）。"""
    match = EXCEPTION_RE.search(text)
    if not match:
        return None, None
    exc_type = match.group(1)
    # 正文：从匹配行到文本末尾（不含后续独立事件）
    start = match.start()
    return exc_type, text[start:][:8192]


def detect_level(text: str, default: str = "UNKNOWN") -> str:
    upper = text.upper()
    for token in ("CRITICAL", "FATAL", "ERROR", "WARN", "WARNING", "INFO", "DEBUG", "TRACE"):
        if token in upper:
            if token == "WARN":
                return "WARNING"
            return token
    return default
