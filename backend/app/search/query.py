"""安全查询语法：解析 → AST → ClickHouse SQL / OpenSearch DSL（禁止字符串拼接用户输入）。

语法：
    level:ERROR service:payment "connection timeout" free words
- key:value 形式的字段过滤（白名单字段）
- 引号短语（message 精确短语）
- 裸词（message 分词匹配）
限制：查询长度、字段白名单、LIKE 转义；游标带 HMAC 签名防篡改。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.core.errors import AppError, ErrorCode

ALLOWED_FIELDS = frozenset(
    {"level", "service", "host", "logger", "trace_id", "span_id", "parser_name"}
)
MAX_QUERY_LENGTH = 1024

_TOKEN_RE = re.compile(r'(\w+):(?:"([^"]*)"|(\S+))|("([^"]*)")|(\S+)')


@dataclass
class Term:
    field: str | None  # None → message 自由词/短语
    value: str
    quoted: bool


@dataclass
class ParsedQuery:
    terms: list[Term] = field(default_factory=list)

    @property
    def field_terms(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for term in self.terms:
            if term.field:
                out.setdefault(term.field, []).append(term.value)
        return out

    @property
    def message_terms(self) -> list[str]:
        return [t.value for t in self.terms if not t.field]


def parse_query(query: str) -> ParsedQuery:
    """解析查询字符串；语法错误/未知字段 → 422。"""
    if len(query) > MAX_QUERY_LENGTH:
        raise AppError(ErrorCode.VALIDATION_ERROR, "查询过长")
    parsed = ParsedQuery()
    for match in _TOKEN_RE.finditer(query):
        field_name, quoted_field_val, plain_field_val, quoted_raw, quoted_inner, bare = (
            match.groups()
        )
        if field_name:
            key = field_name.lower()
            if key not in ALLOWED_FIELDS:
                raise AppError(ErrorCode.VALIDATION_ERROR, f"不支持的过滤字段: {field_name}")
            value = quoted_field_val if quoted_field_val is not None else plain_field_val
            parsed.terms.append(
                Term(field=key, value=value or "", quoted=quoted_field_val is not None)
            )
        elif quoted_raw is not None:
            if quoted_inner:
                parsed.terms.append(Term(field=None, value=quoted_inner, quoted=True))
        elif bare:
            parsed.terms.append(Term(field=None, value=bare, quoted=False))
    return parsed


def escape_like(value: str) -> str:
    """LIKE 模式转义（\\ % _），防通配注入。"""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def build_ch_where(
    *,
    project_id: str,
    time_start: datetime,
    time_end: datetime,
    filters: dict[str, str | None],
    parsed: ParsedQuery,
    cursor: Cursor | None = None,
) -> tuple[str, dict[str, Any]]:
    """构建参数化 WHERE；返回 (sql_fragment, params)。全部经参数绑定。"""
    conditions = ["project_id = {project_id:String}",
                  "event_time >= {time_start:DateTime64(3)}",
                  "event_time <= {time_end:DateTime64(3)}"]
    params: dict[str, Any] = {
        "project_id": project_id,
        "time_start": time_start.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
        "time_end": time_end.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
    }
    for key in ("level", "service", "host", "logger", "trace_id", "span_id", "parser_name"):
        value = filters.get(key)
        if value:
            conditions.append(f"{key} = {{{key}:String}}")
            params[key] = value
    for field_name, values in parsed.field_terms.items():
        for i, v in enumerate(values):
            name = f"term_{field_name}_{i}"
            conditions.append(f"{field_name} = {{{name}:String}}")
            params[name] = v
    message_terms = parsed.message_terms
    if message_terms:
        quoted_phrases = {t.value for t in parsed.terms if t.quoted and not t.field}
        likes = []
        for i, term in enumerate(message_terms):
            name = f"msg_{i}"
            params[name] = f"%{escape_like(term)}%"
            if term in quoted_phrases:
                likes.append(f"positionCaseInsensitive(message, {{{name}:String}}) > 0")
            else:
                likes.append(f"message ILIKE {{{name}:String}}")
        conditions.append("(" + " AND ".join(likes) + ")")
    if cursor is not None:
        conditions.append(
            "(event_time, event_id) < ({cursor_time:DateTime64(3)}, {cursor_id:String})"
        )
        params["cursor_time"] = cursor.event_time.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        params["cursor_id"] = cursor.event_id
    return " AND ".join(conditions), params


def build_os_query(
    *,
    project_id: str,
    time_start: datetime,
    time_end: datetime,
    filters: dict[str, str | None],
    parsed: ParsedQuery,
) -> dict[str, Any]:
    must: list[dict[str, Any]] = [
        {"term": {"project_id": project_id}},
        {"range": {"event_time": {"gte": time_start.isoformat(), "lte": time_end.isoformat()}}},
    ]
    for key in ("level", "service", "host", "logger", "trace_id", "span_id", "parser_name"):
        value = filters.get(key)
        if value:
            must.append({"term": {key: value}})
    for field_name, values in parsed.field_terms.items():
        for v in values:
            must.append({"term": {field_name: v}})
    for term in parsed.message_terms:
        if any(t.quoted and t.value == term and not t.field for t in parsed.terms):
            must.append({"match_phrase": {"message": term}})
        else:
            must.append({"match": {"message": term}})
    return {"query": {"bool": {"must": must}}}


# ---- 游标（keyset 分页，HMAC 签名防篡改） ----

@dataclass
class Cursor:
    event_time: datetime
    event_id: str


def _sign(payload: str) -> str:
    from app.core.config import get_settings

    key = get_settings().secret_key.encode()
    return hmac.new(key, f"cursor:{payload}".encode(), hashlib.sha256).hexdigest()[:32]


def encode_cursor(cursor: Cursor) -> str:
    payload = json.dumps(
        {"t": cursor.event_time.isoformat(), "id": cursor.event_id}, ensure_ascii=False
    )
    raw = base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")
    return f"{raw}.{_sign(raw)}"


def decode_cursor(token: str) -> Cursor:
    if "." not in token:
        raise AppError(ErrorCode.VALIDATION_ERROR, "游标格式无效")
    raw, _, signature = token.rpartition(".")
    if not hmac.compare_digest(signature, _sign(raw)):
        raise AppError(ErrorCode.VALIDATION_ERROR, "游标签名无效")
    try:
        padded = raw + "=" * (-len(raw) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode()).decode())
        return Cursor(
            event_time=datetime.fromisoformat(payload["t"]), event_id=payload["id"]
        )
    except (ValueError, KeyError, UnicodeDecodeError) as exc:
        raise AppError(ErrorCode.VALIDATION_ERROR, "游标解析失败") from exc


# ---- 简单速率限制（每项目令牌桶，进程内；多进程部署时可迁 Redis） ----

class QueryRateLimiter:
    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self._buckets: dict[str, list[float]] = {}

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        window = self._buckets.setdefault(key, [])
        cutoff = now - 60.0
        while window and window[0] < cutoff:
            window.pop(0)
        if len(window) >= self.per_minute:
            return False
        window.append(now)
        return True
