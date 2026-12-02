"""脱敏引擎（API_AI_SPEC.md §5）：同一秘密在一次分析内一致替换，不保留原值。"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

REDACTION_POLICY_VERSION = "1"

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("password", re.compile(r"(?i)(pass(word|wd)?|pwd)\s*[=:：]\s*\S+")),
    ("token", re.compile(
        r"(?i)(access[_-]?token|refresh[_-]?token|id[_-]?token|token)\s*[=:：]\s*\S+"
    )),
    ("api_key", re.compile(
        r"(?i)(api[_-]?key|apikey|secret[_-]?key|access[_-]?key)\s*[=:：]\s*\S+"
    )),
    ("authorization", re.compile(r"(?i)authorization\s*[=:：]\s*(bearer\s+)?\S+")),
    ("bearer", re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}")),
    ("db_url", re.compile(r"(?i)\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)://[^\s:@]+:[^\s@]+@[^\s]+")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("phone", re.compile(r"\b1[3-9]\d{9}\b")),
]


@dataclass
class RedactionResult:
    text: str
    mapping: dict[str, str] = field(default_factory=dict)  # 占位符 → 摘要指纹（不含原值）


class RedactionEngine:
    """对文本执行脱敏；同一原值在整次分析中映射到同一占位符。

    占位符形如 `«PASSWORD#3»`（类别+稳定序号），可保留关联性但不泄露原值。
    """

    def __init__(self) -> None:
        self._seen: dict[str, str] = {}  # 原值哈希 → 占位符

    def _placeholder(self, category: str, original: str) -> str:
        digest = hashlib.sha256(original.encode("utf-8")).hexdigest()[:8]
        key = f"{category}:{digest}"
        if key not in self._seen:
            self._seen[key] = f"«{category.upper()}#{len(self._seen) + 1}»"
        return self._seen[key]

    def redact(self, text: str) -> RedactionResult:
        result = text
        mapping: dict[str, str] = {}

        def make_replacer(category: str) -> Any:
            def _replace(match: re.Match[str], *, _category: str = category) -> str:
                original = match.group(0)
                placeholder = self._placeholder(_category, original)
                mapping[placeholder] = (
                    f"{_category}:{hashlib.sha256(original.encode()).hexdigest()[:8]}"
                )
                return placeholder

            return _replace

        for category, pattern in _PATTERNS:
            result = pattern.sub(make_replacer(category), result)
        return RedactionResult(text=result, mapping=mapping)

    @property
    def policy_version(self) -> str:
        return REDACTION_POLICY_VERSION
