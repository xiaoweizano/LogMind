"""检测规则管理 API（PRODUCT_SPEC §5.5：规则配置和版本）。

- 项目级规则：项目管理员管理；
- 全局规则（project_id=NULL，含默认种子规则）：仅 System Admin 可增删改；
- 修改 pattern/severity 时 version+1（检测结果的规则版本可追溯）。
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request

from app.api.v1.auth import client_ip
from app.core.errors import AppError, ErrorCode
from app.core.permissions import (
    CurrentUser,
    DbSession,
    SystemAdmin,
    check_project_access,
)
from app.models import DetectionRule
from app.models.enums import GlobalRole, ProjectRole
from app.schemas.detection import RuleCreate, RuleOut, RuleUpdate
from app.services.detection import rules_crud as detection_rules_crud

router = APIRouter(prefix="/detection-rules", tags=["detection-rules"])


def _rule_out(r: DetectionRule) -> RuleOut:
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


def _load_rule(rule_id: UUID, db: DbSession, user: CurrentUser, *, manage: bool) -> DetectionRule:
    rule = db.get(DetectionRule, rule_id)
    if rule is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    if rule.project_id is None:
        # 全局规则仅 System Admin 可访问/管理
        if user.global_role != GlobalRole.SYSTEM_ADMIN:
            raise AppError(ErrorCode.PERMISSION_DENIED, "全局规则仅系统管理员可访问")
        return rule

    check_project_access(
        db, user, rule.project_id,
        ProjectRole.PROJECT_ADMIN if manage else ProjectRole.VIEWER,
    )
    return rule


@router.get("", response_model=list[RuleOut])
def list_rules(
    db: DbSession,
    admin: SystemAdmin,
    project_id: UUID | None = None,
) -> list[RuleOut]:
    """System Admin 查看全部规则（含全局与项目级）；可按项目过滤。"""
    return [_rule_out(r) for r in detection_rules_crud.list_rules(
        db, project_id=project_id, include_global=True
    )]


@router.post("", response_model=RuleOut, status_code=201)
def create_global_rule(
    payload: RuleCreate,
    admin: SystemAdmin,
    db: DbSession,
    request: Request,
) -> RuleOut:
    return _rule_out(
        detection_rules_crud.create_rule(
            db, project_id=None, data=payload, actor=admin, ip=client_ip(request)
        )
    )


@router.get("/{rule_id}", response_model=RuleOut)
def get_rule_detail(rule_id: UUID, db: DbSession, admin: SystemAdmin) -> RuleOut:
    return _rule_out(_load_rule(rule_id, db, admin, manage=False))


@router.patch("/{rule_id}", response_model=RuleOut)
def update_rule(
    rule_id: UUID,
    payload: RuleUpdate,
    request: Request,
    db: DbSession,
    admin: SystemAdmin,
) -> RuleOut:
    return _rule_out(
        detection_rules_crud.update_rule(
            db, rule=_load_rule(rule_id, db, admin, manage=True),
            data=payload, actor=admin, ip=client_ip(request),
        )
    )


@router.delete("/{rule_id}", status_code=204)
def delete_rule(
    rule_id: UUID,
    request: Request,
    db: DbSession,
    admin: SystemAdmin,
) -> None:
    detection_rules_crud.delete_rule(
        db, rule=_load_rule(rule_id, db, admin, manage=True),
        actor=admin, ip=client_ip(request),
    )
