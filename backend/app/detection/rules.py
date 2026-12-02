"""规则引擎：level / keyword / exception 匹配（确定性，不依赖 AI）。"""

from __future__ import annotations

from dataclasses import dataclass

_SEVERITY_ORDER = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}


@dataclass
class SimpleRule:
    rule_id: str
    name: str
    match_type: str  # level / keyword / exception
    pattern: str
    severity: str
    version: int = 1

    def matches(self, event: dict) -> bool:
        if self.match_type == "level":
            return str(event.get("level", "")).upper() == self.pattern.upper()
        if self.match_type == "keyword":
            return self.pattern.lower() in str(event.get("message", "")).lower()
        if self.match_type == "exception":
            exc_type = str(event.get("exception_type", "") or "")
            return self.pattern.lower() in exc_type.lower()
        return False


def evaluate_rules(event: dict, rules: list[SimpleRule]) -> list[SimpleRule]:
    """返回命中的规则列表（同一事件可命中多条，取最高严重级归组）。"""
    return [rule for rule in rules if rule.matches(event)]


def max_severity(severities: list[str]) -> str:
    return max(severities, key=lambda s: _SEVERITY_ORDER.get(s, 0), default="medium")
