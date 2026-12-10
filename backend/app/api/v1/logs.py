"""日志检索 API：搜索（游标分页/限流/审计/时间跨度上限）、事件详情、上下文、结果导出。"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse

from app.api.v1.auth import client_ip
from app.core.config import Settings, get_settings
from app.core.csv_export import csv_header_line, csv_row_line
from app.core.errors import AppError, ErrorCode
from app.core.permissions import (
    CurrentUser,
    DbSession,
    ProjectContext,
    check_project_access,
    require_project_role,
)
from app.models.enums import ProjectRole
from app.schemas.logs import ExportRequest, SearchRequest
from app.search.query import QueryRateLimiter, decode_cursor, encode_cursor, parse_query
from app.services.audit.service import write_audit
from app.storage.clickhouse_logs import MAX_SEARCH_LIMIT, ClickHouseLogStore, SearchParams

router = APIRouter(tags=["logs"])

ProjectViewerCtx = Annotated[
    ProjectContext, Depends(require_project_role(ProjectRole.VIEWER))
]

_limiter = QueryRateLimiter(per_minute=120)

# 导出列集：与 _serialize_event 保持一致（表头为服务端常量，前端可据此解析）
EXPORT_COLUMNS = (
    "event_id",
    "event_time",
    "level",
    "service",
    "host",
    "logger",
    "trace_id",
    "message",
    "parser_name",
    "parse_status",
    "raw_preview",
    "file_id",
    "byte_start",
    "byte_end",
    "line_start",
    "line_end",
)


def get_log_store() -> Any:
    """LogStore 依赖（测试可 override 注入 Fake）。"""
    return ClickHouseLogStore()


LogStoreDep = Annotated[Any, Depends(get_log_store)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _serialize_event(event: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": str(event["event_id"]).rstrip("\x00"),
        "event_time": _iso(event.get("event_time")),
        "level": event.get("level"),
        "service": event.get("service"),
        "host": event.get("host"),
        "logger": event.get("logger"),
        "trace_id": event.get("trace_id") or None,
        "message": event.get("message"),
        "parser_name": event.get("parser_name"),
        "parse_status": event.get("parse_status"),
        "raw_preview": event.get("raw_preview") or None,
        "file_id": str(event["file_id"]),
        "byte_start": event.get("byte_start"),
        "byte_end": event.get("byte_end"),
        "line_start": event.get("line_start"),
        "line_end": event.get("line_end"),
    }


@router.post("/projects/{project_id}/logs/search")
def search_logs(
    project_id: UUID,
    payload: SearchRequest,
    ctx: ProjectViewerCtx,
    db: DbSession,
    store: LogStoreDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    time_start = payload.time_start.astimezone(UTC)
    time_end = payload.time_end.astimezone(UTC)
    _validate_search_window(time_start, time_end, settings)
    if not _limiter.allow(str(project_id)):
        raise AppError(ErrorCode.RATE_LIMITED, "查询过于频繁，请稍后重试")

    parsed = parse_query(payload.query)
    cursor = decode_cursor(payload.cursor) if payload.cursor else None
    limit = min(payload.limit, MAX_SEARCH_LIMIT)

    filters = _search_filters(payload)
    result = store.search(
        SearchParams(
            project_id=str(project_id),
            time_start=time_start,
            time_end=time_end,
            filters=filters,
            parsed=parsed,
            cursor=cursor,
            limit=limit,
        )
    )
    write_audit(
        db,
        action="search.executed",
        actor_user_id=ctx.user.id,
        project_id=project_id,
        resource_type="search",
        metadata={"q": payload.query[:200], "hits": len(result.events)},
    )
    db.commit()
    return {
        "events": [_serialize_event(e) for e in result.events],
        "next_cursor": encode_cursor(result.next_cursor) if result.next_cursor else None,
    }


def _validate_search_window(time_start: Any, time_end: Any, settings: Settings) -> None:
    """时间范围与跨度校验（搜索与导出共用）。"""
    if time_end < time_start:
        raise AppError(ErrorCode.VALIDATION_ERROR, "时间范围无效")
    max_span = timedelta(days=settings.search_max_timespan_days)
    if time_end - time_start > max_span:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            f"查询时间跨度超过上限（{settings.search_max_timespan_days} 天）",
        )


def _search_filters(payload: SearchRequest | ExportRequest) -> dict[str, str | None]:
    return {
        "level": payload.level.upper() if payload.level else None,
        "service": payload.service,
        "host": payload.host,
        "logger": payload.logger,
        "trace_id": payload.trace_id,
        "source_id": str(payload.source_id) if payload.source_id else None,
        "file_id": str(payload.file_id) if payload.file_id else None,
    }


def _export_pages(
    store: Any,
    project_id: UUID,
    payload: ExportRequest,
    *,
    page_size: int,
    max_rows: int,
) -> Iterator[list[dict[str, Any]]]:
    """按 keyset 游标逐页取数，直到无下一页或达到行数上限。"""
    parsed = parse_query(payload.query)
    cursor = None
    yielded = 0
    while True:
        page_limit = min(page_size, max_rows - yielded)
        if page_limit <= 0:
            return
        result = store.search(
            SearchParams(
                project_id=str(project_id),
                time_start=payload.time_start.astimezone(UTC),
                time_end=payload.time_end.astimezone(UTC),
                filters=_search_filters(payload),
                parsed=parsed,
                cursor=cursor,
                limit=page_limit,
            )
        )
        events = list(result.events)
        if events:
            yielded += len(events)
            yield events
        if not events or result.next_cursor is None or yielded >= max_rows:
            return
        cursor = result.next_cursor


def _export_stream(
    store: Any,
    project_id: UUID,
    payload: ExportRequest,
    *,
    max_rows: int,
    counter: list[int],
) -> Iterator[bytes]:
    fmt = payload.format
    if fmt == "csv":
        yield csv_header_line(EXPORT_COLUMNS).encode("utf-8")
    for events in _export_pages(store, project_id, payload, page_size=MAX_SEARCH_LIMIT,
                                max_rows=max_rows):
        for event in events:
            row = _serialize_event(event)
            counter[0] += 1
            if fmt == "csv":
                yield csv_row_line([row.get(c) for c in EXPORT_COLUMNS]).encode("utf-8")
            else:
                yield (json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8")


@router.post("/projects/{project_id}/logs/export")
def export_logs(
    project_id: UUID,
    payload: ExportRequest,
    request: Request,
    ctx: ProjectViewerCtx,
    db: DbSession,
    store: LogStoreDep,
    settings: SettingsDep,
) -> StreamingResponse:
    """检索结果导出（CSV/JSONL）：服务端分页循环直至上限，流式写出。"""
    time_start = payload.time_start.astimezone(UTC)
    time_end = payload.time_end.astimezone(UTC)
    _validate_search_window(time_start, time_end, settings)
    if not _limiter.allow(str(project_id)):
        raise AppError(ErrorCode.RATE_LIMITED, "查询过于频繁，请稍后重试")
    parse_query(payload.query)  # 语法错误在开始流式输出前暴露（422）

    max_rows = settings.search_export_max_rows
    counter = [0]
    suffix = "csv" if payload.format == "csv" else "jsonl"
    filename = f"logmind-export-{datetime.now(UTC):%Y%m%d-%H%M%S}.{suffix}"
    audit_meta = {"q": payload.query[:200], "format": payload.format}

    def finalize() -> None:
        write_audit(
            db,
            action="export.downloaded",
            actor_user_id=ctx.user.id,
            project_id=project_id,
            resource_type="export",
            resource_id=None,
            ip_address=client_ip(request),
            metadata={**audit_meta, "rows": counter[0]},
        )
        db.commit()

    def body() -> Iterator[bytes]:
        try:
            yield from _export_stream(
                store, project_id, payload, max_rows=max_rows, counter=counter
            )
        finally:
            finalize()

    return StreamingResponse(
        body(),
        media_type=_export_media(payload.format),
        headers=_export_headers(filename, max_rows),
    )


def _export_media(fmt: str) -> str:
    return "text/csv; charset=utf-8" if fmt == "csv" else "application/x-ndjson"


def _export_headers(filename: str, max_rows: int) -> dict[str, str]:
    # rows=实际行数在 Content-Length 未知时不可靠，用自定义头告知上限供前端提示
    return {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Export-Max-Rows": str(max_rows),
        "Cache-Control": "no-store",
    }


def _event_or_404(
    store: LogStoreDep, db: DbSession, user: CurrentUser,
    project_id: UUID, event_id: str,
) -> ProjectContext:
    """权限与事件查询合一：非成员 404；事件不存在 404（不泄露存在性）。"""
    ctx = check_project_access(db, user, project_id, ProjectRole.VIEWER)
    event = store.get_event(str(project_id), event_id)
    if event is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    ctx.event = event
    return ctx


@router.get("/events/{event_id}")
def get_event_detail(
    event_id: str,
    db: DbSession,
    user: CurrentUser,
    store: LogStoreDep,
    request_project_id: Annotated[UUID, Query(alias="project_id")],
) -> dict[str, Any]:
    ctx = _event_or_404(store, db, user, request_project_id, event_id)
    event = ctx.event
    assert event is not None
    return _serialize_event(event)


@router.get("/events/{event_id}/context")
def get_event_context(
    event_id: str,
    db: DbSession,
    user: CurrentUser,
    store: LogStoreDep,
    before: int = Query(default=10, ge=1, le=50),
    after: int = Query(default=10, ge=1, le=50),
    request_project_id: Annotated[UUID, Query(alias="project_id")] = None,  # type: ignore[assignment]
) -> dict[str, Any]:
    ctx = _event_or_404(store, db, user, request_project_id, event_id)
    event = ctx.event
    assert event is not None
    rows = store.context(str(request_project_id), event, before, after)
    return {
        "events": [_serialize_event(r) for r in rows],
        "anchor_event_id": event_id,
    }
