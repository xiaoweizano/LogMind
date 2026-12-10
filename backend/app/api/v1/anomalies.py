"""异常中心与 Incident API：列表、详情、确认/忽略/解决（带审计）、时间线。"""

from __future__ import annotations

import logging
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select

from app.api.v1.auth import client_ip
from app.api.v1.logs import get_log_store
from app.core.errors import AppError, ErrorCode
from app.core.permissions import (
    CurrentUser,
    DbSession,
    ProjectContext,
    check_project_access,
    require_project_role,
)
from app.models import AnomalyGroup, DetectionRule, Incident, IncidentEvent
from app.models.detection import AnomalyStatus, IncidentStatus
from app.models.enums import ProjectRole
from app.schemas.common import Page, clamp_paging
from app.schemas.detection import (
    AnomalyGroupOut,
    IncidentEventOut,
    IncidentOut,
    RuleCreate,
    RuleOut,
    RuleUpdate,
    StatusUpdateRequest,
)
from app.search.query import parse_query
from app.services.audit.service import write_audit
from app.services.detection import rules_crud as detection_rules_crud
from app.storage.clickhouse_logs import SearchParams

logger = logging.getLogger(__name__)

router = APIRouter(tags=["anomalies"])


def _rule_out(r) -> RuleOut:  # type: ignore[no-untyped-def]
    return RuleOut(
        id=r.id,
        project_id=r.project_id,
        name=r.name,
        match_type=r.match_type.value,
        pattern=r.pattern,
        severity=r.severity.value,
        enabled=bool(r.enabled),
        version=r.version,
    )

ProjectViewerCtx = Annotated[
    ProjectContext, Depends(require_project_role(ProjectRole.VIEWER))
]
ProjectAdminCtx = Annotated[
    ProjectContext, Depends(require_project_role(ProjectRole.PROJECT_ADMIN))
]

ALLOWED_GROUP_STATUSES = {"acknowledged", "resolved", "ignored"}
ALLOWED_INCIDENT_STATUSES = {"open", "acknowledged", "resolved", "ignored"}


def _group_out(g: AnomalyGroup) -> AnomalyGroupOut:
    return AnomalyGroupOut(
        id=g.id,
        project_id=g.project_id,
        fingerprint=g.fingerprint,
        title=g.title,
        severity=g.severity.value,
        status=g.status.value,
        first_seen_at=g.first_seen_at,
        last_seen_at=g.last_seen_at,
        occurrence_count=g.occurrence_count,
        detector_type=g.detector_type.value,
        sample_event_ids=list(g.sample_event_ids or []),
    )


def _incident_out(i: Incident) -> IncidentOut:
    return IncidentOut(
        id=i.id,
        project_id=i.project_id,
        title=i.title,
        severity=i.severity.value,
        status=i.status.value,
        first_seen_at=i.first_seen_at,
        last_seen_at=i.last_seen_at,
        summary=i.summary,
    )


@router.get("/projects/{project_id}/anomaly-groups", response_model=Page[AnomalyGroupOut])
def list_anomaly_groups(
    project_id: UUID,
    ctx: ProjectViewerCtx,
    db: DbSession,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> Page[AnomalyGroupOut]:
    conditions = [AnomalyGroup.project_id == project_id]
    if status:
        conditions.append(AnomalyGroup.status == AnomalyStatus(status))
    total = db.execute(
        select(func.count()).select_from(AnomalyGroup).where(*conditions)
    ).scalar_one()
    stmt = (
        select(AnomalyGroup)
        .where(*conditions)
        .order_by(AnomalyGroup.last_seen_at.desc())
        .limit(clamp_paging(limit, offset)[0])
        .offset(clamp_paging(limit, offset)[1])
    )
    groups = db.execute(stmt).scalars().all()
    return Page(
        items=[_group_out(g) for g in groups],
        total=total,
        limit=clamp_paging(limit, offset)[0],
        offset=clamp_paging(limit, offset)[1],
    )


def _group_or_404(
    db: DbSession, user: CurrentUser, group_id: UUID, min_role: ProjectRole = ProjectRole.VIEWER
) -> AnomalyGroup:
    group = db.get(AnomalyGroup, group_id)
    if group is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    check_project_access(db, user, group.project_id, min_role)
    return group


@router.get("/anomaly-groups/{group_id}", response_model=AnomalyGroupOut)
def get_anomaly_group(group_id: UUID, db: DbSession, user: CurrentUser) -> AnomalyGroupOut:
    return _group_out(_group_or_404(db, user, group_id))


@router.post("/anomaly-groups/{group_id}/status", response_model=AnomalyGroupOut)
def update_group_status(
    group_id: UUID,
    payload: StatusUpdateRequest,
    request: Request,
    db: DbSession,
    user: CurrentUser,
) -> AnomalyGroupOut:
    group = _group_or_404(db, user, group_id, ProjectRole.ANALYST)
    if payload.status not in ALLOWED_GROUP_STATUSES:
        raise AppError(ErrorCode.VALIDATION_ERROR, "不支持的状态")
    group.status = AnomalyStatus(payload.status)
    write_audit(
        db,
        action="anomaly_group.status_changed",
        actor_user_id=user.id,
        project_id=group.project_id,
        resource_type="anomaly_group",
        resource_id=str(group.id),
        ip_address=client_ip(request),
        metadata={"status": payload.status},
    )
    db.commit()
    return _group_out(group)


@router.get("/projects/{project_id}/incidents", response_model=Page[IncidentOut])
def list_incidents(
    project_id: UUID,
    ctx: ProjectViewerCtx,
    db: DbSession,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> Page[IncidentOut]:
    conditions = [Incident.project_id == project_id]
    if status:
        conditions.append(Incident.status == IncidentStatus(status))
    limit_n, offset_n = clamp_paging(limit, offset)
    total = db.execute(
        select(func.count()).select_from(Incident).where(*conditions)
    ).scalar_one()
    stmt = (
        select(Incident)
        .where(*conditions)
        .order_by(Incident.last_seen_at.desc())
        .limit(limit_n)
        .offset(offset_n)
    )
    incidents = db.execute(stmt).scalars().all()
    return Page(
        items=[_incident_out(i) for i in incidents], total=total, limit=limit_n, offset=offset_n
    )


def _incident_or_404(
    db: DbSession, user: CurrentUser, incident_id: UUID, min_role: ProjectRole = ProjectRole.VIEWER
) -> Incident:
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    check_project_access(db, user, incident.project_id, min_role)
    return incident


@router.get("/incidents/{incident_id}", response_model=IncidentOut)
def get_incident(incident_id: UUID, db: DbSession, user: CurrentUser) -> IncidentOut:
    return _incident_out(_incident_or_404(db, user, incident_id))


@router.get("/incidents/{incident_id}/events", response_model=list[IncidentEventOut])
def get_incident_events(
    incident_id: UUID, db: DbSession, user: CurrentUser
) -> list[IncidentEventOut]:
    incident = _incident_or_404(db, user, incident_id)
    rows = db.execute(
        select(IncidentEvent).where(IncidentEvent.incident_id == incident.id)
    ).scalars().all()
    return [
        IncidentEventOut(
            anomaly_group_id=r.anomaly_group_id,
            relation_type=r.relation_type,
            relation_reason=r.relation_reason,
            confidence_label=r.confidence_label,
        )
        for r in rows
    ]


@router.post("/incidents/{incident_id}/status", response_model=IncidentOut)
def update_incident_status(
    incident_id: UUID,
    payload: StatusUpdateRequest,
    request: Request,
    db: DbSession,
    user: CurrentUser,
) -> IncidentOut:
    incident = _incident_or_404(db, user, incident_id, ProjectRole.ANALYST)
    if payload.status not in ALLOWED_INCIDENT_STATUSES:
        raise AppError(ErrorCode.VALIDATION_ERROR, "不支持的状态")
    previous = incident.status.value
    incident.status = IncidentStatus(payload.status)
    write_audit(
        db,
        action="incident.status_changed",
        actor_user_id=user.id,
        project_id=incident.project_id,
        resource_type="incident",
        resource_id=str(incident.id),
        ip_address=client_ip(request),
        metadata={"status": payload.status},
    )
    if previous != payload.status:
        _queue_incident_status_notification(
            db, incident=incident, new_status=payload.status
        )
    db.commit()
    try:
        from app.services.notifications.service import enqueue_pending

        enqueue_pending(db)
    except Exception:
        pass  # broker 不可用时由 scheduler 兜底
    return _incident_out(incident)


def _queue_incident_status_notification(
    db: DbSession, *, incident: Any, new_status: str
) -> None:
    """问题状态变更 → 通知 outbox（同事务写；失败不影响状态更新）。"""
    try:
        from sqlalchemy import select

        from app.models import Project
        from app.models.notification import NotificationEventType
        from app.services.notifications.service import build_payload, plan_notifications

        project_name = db.execute(
            select(Project.name).where(Project.id == incident.project_id)
        ).scalar_one_or_none() or str(incident.project_id)
        plan_notifications(
            db,
            project_id=incident.project_id,
            event_type=NotificationEventType.INCIDENT_STATUS_CHANGED,
            resource_id=incident.id,
            severity=incident.severity.value,
            payload=build_payload(
                event_type=NotificationEventType.INCIDENT_STATUS_CHANGED.value,
                title=incident.title,
                severity=incident.severity.value,
                project_id=incident.project_id,
                project_name=project_name,
                occurrence_count=0,
                deep_link=f"/anomalies?incident={incident.id}",
                status=new_status,
            ),
            dedup_suffix=new_status,
        )
    except Exception:
        logger.exception("failed to queue incident status notification")


@router.get("/incidents/{incident_id}/timeline")
def incident_timeline(
    incident_id: UUID,
    db: DbSession,
    user: CurrentUser,
    store: Annotated[Any, Depends(get_log_store)],
) -> dict[str, Any]:
    """时间线：关联窗口内的日志事件（各异常组成员采样窗口扩展检索）。"""
    from datetime import timedelta

    incident = _incident_or_404(db, user, incident_id)
    events = db.execute(
        select(IncidentEvent).where(IncidentEvent.incident_id == incident.id)
    ).scalars().all()
    group_ids = [e.anomaly_group_id for e in events]
    if not group_ids:
        return {"events": []}
    groups = db.execute(
        select(AnomalyGroup).where(AnomalyGroup.id.in_(group_ids))
    ).scalars().all()
    time_start = min(g.first_seen_at for g in groups) - timedelta(minutes=5)
    time_end = max(g.last_seen_at for g in groups) + timedelta(minutes=5)
    trace_ids: list[str] = []
    for g in groups:
        for sid in g.sample_event_ids or []:
            if isinstance(sid, str) and len(sid) in (16, 32):
                trace_ids.append(sid)
    result = store.search(
        SearchParams(
            project_id=str(incident.project_id),
            time_start=time_start,
            time_end=time_end,
            filters={},
            parsed=parse_query(""),
            cursor=None,
            limit=200,
        )
    )
    return {
        "window": {
            "start": time_start.isoformat(),
            "end": time_end.isoformat(),
        },
        "anomaly_groups": [_group_out(g).model_dump(mode="json") for g in groups],
        "events": [
            {"event_id": str(e["event_id"]).rstrip("\x00"),
             "event_time": e["event_time"].isoformat() if e.get("event_time") else None,
             "level": e["level"], "message": e["message"]}
            for e in result.events
        ],
    }


# ---- 项目级检测规则（全局规则管理在 /detection-rules，System Admin） ----


@router.get("/projects/{project_id}/detection-rules", response_model=list[RuleOut])
def list_project_rules(
    project_id: UUID,
    ctx: ProjectViewerCtx,
    db: DbSession,
    include_global: bool = True,
) -> list[RuleOut]:
    rules = detection_rules_crud.list_rules(
        db, project_id=project_id, include_global=include_global
    )
    return [
        r for r in (_rule_out(x) for x in rules)
        if include_global or r.project_id is not None
    ]


@router.post("/projects/{project_id}/detection-rules", response_model=RuleOut, status_code=201)
def create_project_rule(
    project_id: UUID,
    payload: RuleCreate,
    ctx: ProjectAdminCtx,
    db: DbSession,
    request: Request,
) -> RuleOut:
    from app.api.v1.auth import client_ip

    rule = detection_rules_crud.create_rule(
        db, project_id=project_id, data=payload, actor=ctx.user, ip=client_ip(request)
    )
    return _rule_out(rule)


@router.patch("/projects/{project_id}/detection-rules/{rule_id}", response_model=RuleOut)
def update_project_rule(
    project_id: UUID,
    rule_id: UUID,
    payload: RuleUpdate,
    ctx: ProjectAdminCtx,
    db: DbSession,
    request: Request,
) -> RuleOut:
    from app.api.v1.auth import client_ip

    rule = db.get(DetectionRule, rule_id)
    if rule is None or rule.project_id != project_id:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    updated = detection_rules_crud.update_rule(
        db, rule=rule, data=payload, actor=ctx.user, ip=client_ip(request)
    )
    return _rule_out(updated)


@router.delete("/projects/{project_id}/detection-rules/{rule_id}", status_code=204)
def delete_project_rule(
    project_id: UUID,
    rule_id: UUID,
    ctx: ProjectAdminCtx,
    db: DbSession,
    request: Request,
) -> None:
    from app.api.v1.auth import client_ip

    rule = db.get(DetectionRule, rule_id)
    if rule is None or rule.project_id != project_id:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    detection_rules_crud.delete_rule(
        db, rule=rule, actor=ctx.user, ip=client_ip(request)
    )
