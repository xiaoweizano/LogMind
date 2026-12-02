"""AI 上下文构建：证据去重、排序、Token/字符预算与证据索引表（API_AI_SPEC.md §6）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

MAX_CONTEXT_CHARS = 24_000  # ~6k tokens 预算（保守估算 4 chars/token）
MAX_EVIDENCE_EVENTS = 30


@dataclass
class EvidenceContext:
    events: list[dict[str, Any]]
    evidence_index: dict[str, str] = field(default_factory=dict)  # event_id → 摘要
    total_chars: int = 0
    omitted_count: int = 0
    omitted_summary: str = ""


def _sort_key(event: dict[str, Any]) -> datetime:
    value = event.get("event_time")
    if isinstance(value, datetime):
        return value
    return datetime.min


def build_evidence_context(events: list[dict[str, Any]]) -> EvidenceContext:
    """按时间排序、event_id 去重、字符预算裁剪；被省略的内容做摘要。"""
    seen: set[str] = set()
    deduped: list[dict[str, Any]] = []
    for event in events:
        event_id = str(event.get("event_id", ""))
        if not event_id or event_id in seen:
            continue
        seen.add(event_id)
        deduped.append(event)
    deduped.sort(key=_sort_key)

    kept: list[dict[str, Any]] = []
    index: dict[str, str] = {}
    total = 0
    omitted = 0
    for event in deduped:
        excerpt = str(event.get("message", ""))[:400]
        cost = len(excerpt) + 40
        if total + cost > MAX_CONTEXT_CHARS or len(kept) >= MAX_EVIDENCE_EVENTS:
            omitted += 1
            continue
        kept.append(event)
        event_id = str(event["event_id"])
        index[event_id] = excerpt
        total += cost

    omitted_summary = ""
    if omitted:
        omitted_summary = f"另有 {omitted} 条证据因上下文预算被省略（保留样本见 evidence_index）"
    return EvidenceContext(
        events=kept, evidence_index=index, total_chars=total,
        omitted_count=omitted, omitted_summary=omitted_summary,
    )


def render_context_block(context: EvidenceContext) -> str:
    """渲染为提示词中的证据文本块（含证据 ID 便于模型引用）。"""
    lines = []
    for event in context.events:
        event_time = event.get("event_time")
        time_str = (
            event_time.isoformat()
            if isinstance(event_time, datetime)
            else str(event_time or "")
        )
        lines.append(
            f"[{event['event_id']}] {time_str} [{event.get('level', '?')}]"
            f" {str(event.get('message', ''))[:400]}"
        )
    if context.omitted_summary:
        lines.append(f"({context.omitted_summary})")
    return "\n".join(lines)
