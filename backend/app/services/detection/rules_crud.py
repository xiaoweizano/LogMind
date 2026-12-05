"""检测规则管理服务（PRODUCT_SPEC §5.5：规则配置和版本）。

- 全局规则（project_id=NULL）仅 System Admin 可增删改；
- 项目级规则由项目管理员管理（不得影响其他项目）；
- 修改 pattern/severity 时 version+1（检测结果记录规则版本，可追溯）；
- 删除规则不影响已产生的异常组（历史证据保留）。
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode
from app.models import DetectionRule, User
from app.models.detection import RuleMatchType, Severity
from app.schemas.detection import RuleCreate, RuleUpdate
from app.services.audit.service import write_audit


def _to_enum_match(value: str) -> RuleMatchType:
    return RuleMatchType(value)


def _to_enum_severity(value: str) -> Severity:
    return Severity(value)


def list_rules(
    db: Session, *, project_id: UUID | None, include_global: bool = True
) -> list[DetectionRule]:
    """项目规则（含全局规则）；include_global=False 仅项目级。"""
    conditions: list[Any] = []
    if project_id is not None:
        if include_global:
            # 不能用 IN (project_id, NULL)——SQL 三值逻辑下 NULL 永不匹配，
            # 会静默丢掉全部全局规则（E2E 实测抓到）。必须显式 IS NULL。
            conditions.append(
                (DetectionRule.project_id == project_id)
                | DetectionRule.project_id.is_(None)
            )
        else:
            conditions.append(DetectionRule.project_id == project_id)
    elif not include_global:
        conditions.append(DetectionRule.project_id.is_(None))
    return list(
        db.execute(
            select(DetectionRule)
            .where(*conditions)
            .order_by(DetectionRule.project_id.is_(None), DetectionRule.name)
        ).scalars().all()
    )


def get_rule(db: Session, rule_id: UUID) -> DetectionRule | None:
    return db.get(DetectionRule, rule_id)


def create_rule(
    db: Session,
    *,
    project_id: UUID | None,
    data: RuleCreate,
    actor: User,
    ip: str | None,
) -> DetectionRule:
    duplicate = db.execute(
        select(DetectionRule).where(
            DetectionRule.name == data.name,
            DetectionRule.project_id == project_id,
        )
    ).scalar_one_or_none()
    if duplicate is not None:
        raise AppError(ErrorCode.CONFLICT, "同名规则已存在")
    rule = DetectionRule(
        project_id=project_id,
        name=data.name,
        match_type=_to_enum_match(data.match_type),
        pattern=data.pattern,
        severity=_to_enum_severity(data.severity),
        enabled=1,
        version=1,
    )
    db.add(rule)
    db.flush()
    write_audit(
        db,
        action="detection_rule.created",
        actor_user_id=actor.id,
        project_id=project_id,
        resource_type="detection_rule",
        resource_id=str(rule.id),
        ip_address=ip,
        metadata={"name": rule.name, "match_type": rule.match_type.value},
    )
    db.commit()
    return rule


def update_rule(
    db: Session,
    *,
    rule: DetectionRule,
    data: RuleUpdate,
    actor: User,
    ip: str | None,
) -> DetectionRule:
    """修改 pattern/severity 时 version+1（历史检测结果的规则版本可追溯）。"""
    if data.name is not None and data.name != rule.name:
        rule.name = data.name
    if data.pattern is not None and data.pattern != rule.pattern:
        rule.pattern = data.pattern
        rule.version += 1
    if data.severity is not None and data.severity != rule.severity.value:
        rule.severity = _to_enum_severity(data.severity)
    if data.enabled is not None and data.enabled != bool(rule.enabled):
        rule.enabled = int(data.enabled)
    write_audit(
        db,
        action="detection_rule.updated",
        actor_user_id=actor.id,
        project_id=rule.project_id,
        resource_type="detection_rule",
        resource_id=str(rule.id),
        ip_address=ip,
        metadata={"version": rule.version, "enabled": bool(rule.enabled)},
    )
    db.commit()
    return rule


def delete_rule(
    db: Session, *, rule: DetectionRule, actor: User, ip: str | None
) -> None:
    db.delete(rule)
    write_audit(
        db,
        action="detection_rule.deleted",
        actor_user_id=actor.id,
        project_id=rule.project_id,
        resource_type="detection_rule",
        resource_id=str(rule.id),
        ip_address=ip,
        metadata={"name": rule.name},
    )
    db.commit()
