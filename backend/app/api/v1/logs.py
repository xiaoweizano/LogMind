"""日志检索 API：搜索（游标分页/限流/审计/时间跨度上限）、事件详情、上下文。"""

from __future__ import annotations

from datetime import UTC, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorCode
from app.core.permissions import (
    CurrentUser,
    DbSession,
    ProjectContext,
    check_project_access,
    require_project_role,
)
from app.models.enums import ProjectRole
from app.schemas.logs import SearchRequest
from app.search.query import QueryRateLimiter, decode_cursor, encode_cursor, parse_query
from app.services.audit.service import write_audit
from app.storage.clickhouse_logs import MAX_SEARCH_LIMIT, ClickHouseLogStore, SearchParams

router = APIRouter(tags=["logs"])

ProjectViewerCtx = Annotated[
    ProjectContext, Depends(require_project_role(ProjectRole.VIEWER))
]

_limiter = QueryRateLimiter(per_minute=120)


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
    if time_end < time_start:
        raise AppError(ErrorCode.VALIDATION_ERROR, "时间范围无效")
    max_span = timedelta(days=settings.search_max_timespan_days)
    if time_end - time_start > max_span:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            f"查询时间跨度超过上限（{settings.search_max_timespan_days} 天）",
        )
    if not _limiter.allow(str(project_id)):
        raise AppError(ErrorCode.RATE_LIMITED, "查询过于频繁，请稍后重试")

    parsed = parse_query(payload.query)
    cursor = decode_cursor(payload.cursor) if payload.cursor else None
    limit = min(payload.limit, MAX_SEARCH_LIMIT)

    filters: dict[str, str | None] = {
        "level": payload.level.upper() if payload.level else None,
        "service": payload.service,
        "host": payload.host,
        "logger": payload.logger,
        "trace_id": payload.trace_id,
        "source_id": str(payload.source_id) if payload.source_id else None,
        "file_id": str(payload.file_id) if payload.file_id else None,
    }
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
