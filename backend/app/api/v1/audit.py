"""审计日志 API：系统级查询仅 System Admin；项目级见 projects 路由。"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from app.core.permissions import DbSession, SystemAdmin
from app.schemas.audit import AuditOut
from app.schemas.common import Page, clamp_paging
from app.services.audit.service import query_audit

router = APIRouter(prefix="/audit-logs", tags=["audit"])


@router.get("", response_model=Page[AuditOut])
def list_audit_logs(
    db: DbSession,
    admin: SystemAdmin,
    action: str | None = None,
    actor_user_id: UUID | None = None,
    project_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> Page[AuditOut]:
    limit_n, offset_n = clamp_paging(limit, offset)
    entries, total = query_audit(
        db,
        project_id=project_id,
        actor_user_id=actor_user_id,
        action_prefix=action,
        limit=limit_n,
        offset=offset_n,
    )
    return Page(
        items=[AuditOut.model_validate(e, from_attributes=True) for e in entries],
        total=total,
        limit=limit_n,
        offset=offset_n,
    )
