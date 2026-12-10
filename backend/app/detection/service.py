"""检测编排：事件 → 规则/模板/统计 → 异常组 → 启发式关联成 Incident。

幂等：组按 (project, fingerprint) 更新计数与样本；重复导入不会无限制造新组
（ACCEPTANCE §2 异常检测）。关联是启发式推断，relation 标注原因与置信。
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.detection.rules import SimpleRule, evaluate_rules, max_severity
from app.detection.statistics import detect_spikes
from app.detection.template_mining import MaskingTemplateClusterer
from app.models import (
    AnomalyGroup,
    DetectionRule,
    Incident,
    IncidentEvent,
    Project,
)
from app.models.detection import (
    AnomalyStatus,
    DetectorType,
    IncidentStatus,
    Severity,
)

logger = logging.getLogger(__name__)

DETECTOR_VERSION = "1"
CORRELATION_WINDOW = timedelta(minutes=5)
MAX_SAMPLES = 5


def load_rules(db: Session, project_id: UUID) -> list[SimpleRule]:
    rows = db.execute(
        select(DetectionRule).where(
            DetectionRule.enabled == 1,
            (DetectionRule.project_id == project_id) | (DetectionRule.project_id.is_(None)),
        )
    ).scalars().all()
    return [
        SimpleRule(
            rule_id=str(r.id),
            name=r.name,
            match_type=r.match_type.value,
            pattern=r.pattern,
            severity=r.severity.value,
            version=r.version,
        )
        for r in rows
    ]


def analyze_events(
    db: Session,
    *,
    project_id: UUID,
    source_id: UUID | None,
    events: list[dict],
    rules: list[SimpleRule] | None = None,
) -> dict[str, int]:
    """对一批已入库事件执行检测并持久化异常组/关联。返回统计摘要。"""
    if rules is None:
        rules = load_rules(db, project_id)
    now = datetime.now(UTC)
    new_group_ids: list[UUID] = []

    # 1) 规则匹配 → 按规则聚组
    rule_hits: dict[str, dict] = {}
    remaining: list[dict] = []
    for event in events:
        hits = evaluate_rules(event, rules)
        if hits:
            top = max(hits, key=lambda r: list(Severity).index(Severity(r.severity)))
            bucket = rule_hits.setdefault(
                top.rule_id,
                {"rule": top, "events": []},
            )
            bucket["events"].append(event)
        else:
            remaining.append(event)

    # 2) 其余事件 → 模板聚类
    clusterer = MaskingTemplateClusterer()
    for event in remaining:
        clusterer.add(event)

    # 3) 统计突增（对 ERROR 级事件）
    error_levels = ("ERROR", "CRITICAL", "FATAL")
    error_events = [
        e for e in events
        if str(e.get("level", "")).upper() in error_levels
    ]
    spikes = detect_spikes(error_events)

    stats = {"rule_groups": 0, "template_groups": 0, "spike_groups": 0, "incidents": 0}

    def upsert_group(
        *,
        fingerprint: str,
        title: str,
        severity: str,
        detector_type: DetectorType,
        event_times: list[datetime],
        sample_ids: list[str],
        attributes: dict,
    ) -> AnomalyGroup:
        first_seen = min(event_times) if event_times else now
        last_seen = max(event_times) if event_times else now
        existing = db.execute(
            select(AnomalyGroup).where(
                AnomalyGroup.project_id == project_id,
                AnomalyGroup.fingerprint == fingerprint,
                AnomalyGroup.detector_type == detector_type,
            )
        ).scalar_one_or_none()
        if existing is None:
            group = AnomalyGroup(
                project_id=project_id,
                source_id=source_id,
                fingerprint=fingerprint,
                title=title[:300],
                severity=Severity(severity),
                first_seen_at=first_seen,
                last_seen_at=last_seen,
                occurrence_count=len(event_times),
                detector_type=detector_type,
                detector_version=DETECTOR_VERSION,
                status=AnomalyStatus.OPEN,
                sample_event_ids=sample_ids[:MAX_SAMPLES],
                attributes_json=attributes,
            )
            db.add(group)
            db.flush()
            new_group_ids.append(group.id)
            return group
        existing.last_seen_at = max(existing.last_seen_at, last_seen)
        existing.occurrence_count += len(event_times)
        merged_samples = list(existing.sample_event_ids or [])
        for sid in sample_ids:
            if sid not in merged_samples and len(merged_samples) < MAX_SAMPLES:
                merged_samples.append(sid)
        existing.sample_event_ids = merged_samples
        db.flush()
        return existing

    for _rule_id, bucket in rule_hits.items():
        rule: SimpleRule = bucket["rule"]
        events_in_bucket: list[dict] = bucket["events"]
        event_times = [
            e["event_time"] for e in events_in_bucket
            if isinstance(e.get("event_time"), datetime)
        ]
        fp_input = f"rule:{rule.rule_id}:{rule.pattern}"
        from app.detection.template_mining import fingerprint as _fp

        upsert_group(
            fingerprint=_fp(fp_input),
            title=f"[规则] {rule.name}: {rule.pattern}",
            severity=rule.severity,
            detector_type=DetectorType.RULE,
            event_times=event_times,
            sample_ids=[str(e.get("event_id")) for e in events_in_bucket if e.get("event_id")],
            attributes={"rule_id": rule.rule_id, "match_type": rule.match_type},
        )
        stats["rule_groups"] += 1

    for cluster in clusterer.clusters():
        events_in_cluster: list[dict] = cluster.events
        # 模板组只保留 ERROR/WARN 及以上级别或含异常的事件（正常模板不建组）
        interesting = [
            e for e in events_in_cluster
            if str(e.get("level", "")).upper() in ("ERROR", "CRITICAL", "FATAL", "WARNING")
            or e.get("exception_type")
        ]
        if not interesting:
            continue
        event_times = [
            e["event_time"] for e in interesting
            if isinstance(e.get("event_time"), datetime)
        ]
        severity = "high" if any(
            str(e.get("level", "")).upper() in ("ERROR", "CRITICAL", "FATAL")
            for e in interesting
        ) else "medium"
        upsert_group(
            fingerprint=cluster.fingerprint,
            title=cluster.title,
            severity=severity,
            detector_type=DetectorType.TEMPLATE,
            event_times=event_times,
            sample_ids=[str(e.get("event_id")) for e in interesting if e.get("event_id")],
            attributes={"template": cluster.template[:1000]},
        )
        stats["template_groups"] += 1

    for spike in spikes:
        fp_input = f"spike:{spike.bucket_start.isoformat()}"
        from app.detection.template_mining import fingerprint as _fp

        upsert_group(
            fingerprint=_fp(fp_input),
            title=f"[统计] ERROR 事件突增 @ {spike.bucket_start.isoformat()}"
            f"（{spike.count} 条，基线均值 {spike.baseline_mean}）",
            severity="high",
            detector_type=DetectorType.STATISTICAL,
            event_times=[spike.bucket_start.replace(tzinfo=UTC)],
            sample_ids=[],
            attributes={
                "bucket_start": spike.bucket_start.isoformat(),
                "count": spike.count,
                "baseline_mean": spike.baseline_mean,
                "ratio": spike.ratio,
            },
        )
        stats["spike_groups"] += 1

    db.commit()

    # 4) 启发式关联：窗口内重叠的 open 异常组 → 归并为一个 Incident
    incident_ids = correlate_groups(
        db, project_id=project_id, window=CORRELATION_WINDOW
    )
    stats["incidents"] = len(incident_ids)
    db.commit()

    _queue_notifications(
        db, project_id=project_id, group_ids=new_group_ids, incident_ids=incident_ids
    )
    return stats


def _queue_notifications(
    db: Session,
    *,
    project_id: UUID,
    group_ids: list[UUID],
    incident_ids: list[UUID],
) -> None:
    """检测事务提交后写通知 outbox（独立事务，失败不影响检测结果）。"""
    if not group_ids and not incident_ids:
        return
    try:
        from app.models.notification import NotificationEventType
        from app.services.notifications.service import build_payload, plan_notifications

        project_name = db.execute(
            select(Project.name).where(Project.id == project_id)
        ).scalar_one_or_none() or str(project_id)
        if group_ids:
            groups = db.execute(
                select(AnomalyGroup).where(AnomalyGroup.id.in_(group_ids))
            ).scalars().all()
            for group in groups:
                plan_notifications(
                    db,
                    project_id=project_id,
                    event_type=NotificationEventType.ANOMALY_GROUP_CREATED,
                    resource_id=group.id,
                    severity=group.severity.value,
                    payload=build_payload(
                        event_type=NotificationEventType.ANOMALY_GROUP_CREATED.value,
                        title=group.title,
                        severity=group.severity.value,
                        project_id=project_id,
                        project_name=project_name,
                        occurrence_count=group.occurrence_count,
                        deep_link=f"/anomalies?group={group.id}",
                    ),
                )
        if incident_ids:
            incidents = db.execute(
                select(Incident).where(Incident.id.in_(incident_ids))
            ).scalars().all()
            for incident in incidents:
                plan_notifications(
                    db,
                    project_id=project_id,
                    event_type=NotificationEventType.INCIDENT_CREATED,
                    resource_id=incident.id,
                    severity=incident.severity.value,
                    payload=build_payload(
                        event_type=NotificationEventType.INCIDENT_CREATED.value,
                        title=incident.title,
                        severity=incident.severity.value,
                        project_id=project_id,
                        project_name=project_name,
                        occurrence_count=len(incident_ids),
                        deep_link=f"/anomalies?incident={incident.id}",
                    ),
                )
        db.commit()
    except Exception:
        logger.exception("failed to queue notifications")
        db.rollback()
        return
    try:
        from app.services.notifications.service import enqueue_pending

        enqueue_pending(db)
    except Exception:
        logger.exception("failed to enqueue notifications; scheduler will retry")


def correlate_groups(db: Session, *, project_id: UUID, window: timedelta) -> list[UUID]:
    """把时间窗重叠的 open 异常组归并为 Incident（启发式，relation 标注推断依据）。

    返回本次新建的 Incident ID 列表（供通知 outbox 使用）。
    """
    groups = db.execute(
        select(AnomalyGroup).where(
            AnomalyGroup.project_id == project_id,
            AnomalyGroup.status == AnomalyStatus.OPEN,
            AnomalyGroup.detector_type != DetectorType.STATISTICAL,
        )
    ).scalars().all()
    if len(groups) < 2:
        return []
    # 按时间排序做窗口聚类
    ordered = sorted(groups, key=lambda g: g.first_seen_at)
    clusters: list[list[AnomalyGroup]] = []
    current: list[AnomalyGroup] = [ordered[0]]
    current_end = ordered[0].last_seen_at
    for group in ordered[1:]:
        if group.first_seen_at <= current_end + window:
            current.append(group)
            current_end = max(current_end, group.last_seen_at)
        else:
            clusters.append(current)
            current = [group]
            current_end = group.last_seen_at
    clusters.append(current)

    created: list[UUID] = []
    for cluster in clusters:
        if len(cluster) < 2:
            continue
        # 已被同一 incident 关联过的组跳过
        from sqlalchemy import select as _select

        group_ids = [g.id for g in cluster]
        linked = db.execute(
            _select(IncidentEvent.anomaly_group_id).where(
                IncidentEvent.anomaly_group_id.in_(group_ids)
            )
        ).scalars().all()
        if set(linked):
            continue
        severity = max_severity([g.severity.value for g in cluster])
        incident = Incident(
            project_id=project_id,
            title=f"[推断] {cluster[0].title[:120]} 等 {len(cluster)} 个异常组",
            severity=Severity(severity),
            status=IncidentStatus.OPEN,
            first_seen_at=min(g.first_seen_at for g in cluster),
            last_seen_at=max(g.last_seen_at for g in cluster),
            summary="同一时间窗内出现多个相关异常组；关联为启发式推断，非确定因果。",
        )
        db.add(incident)
        db.flush()
        for group in cluster:
            db.add(
                IncidentEvent(
                    incident_id=incident.id,
                    anomaly_group_id=group.id,
                    relation_type="time_window_overlap",
                    relation_reason=(
                        f"组异常时间 [{group.first_seen_at.isoformat()},"
                        f" {group.last_seen_at.isoformat()}] 与关联窗口重叠"
                    ),
                    confidence_label="low",
                )
            )
        created.append(incident.id)
    return created


def count_open_groups(db: Session, project_id: UUID) -> int:
    return db.execute(
        select(func.count())
        .select_from(AnomalyGroup)
        .where(AnomalyGroup.project_id == project_id,
               AnomalyGroup.status == AnomalyStatus.OPEN)
    ).scalar_one()
