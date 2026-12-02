"""审计日志服务：所有权限变更与安全敏感操作必须落审计（CLAUDE.md §2）。"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditLog

logger = logging.getLogger(__name__)


def write_audit(
    db: Session,
    *,
    action: str,
    outcome: str = "success",
    actor_user_id: UUID | None = None,
    project_id: UUID | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    ip_address: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    """在同一事务内追加审计记录；由调用方统一 commit。

    metadata 禁止包含密码、Token 等秘密（CLAUDE.md §2/§4）。
    """
    entry = AuditLog(
        actor_user_id=actor_user_id,
        project_id=project_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        ip_address=ip_address,
        metadata_json=metadata or {},
    )
    db.add(entry)
    logger.info(
        "audit %s outcome=%s actor=%s project=%s resource=%s/%s",
        action,
        outcome,
        actor_user_id,
        project_id,
        resource_type,
        resource_id,
    )


def query_audit(
    db: Session,
    *,
    project_id: UUID | None = None,
    actor_user_id: UUID | None = None,
    action_prefix: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[AuditLog], int]:
    """系统级查询：project_id 传入时限定范围。"""
    conditions = []
    if project_id is not None:
        conditions.append(AuditLog.project_id == project_id)
    if actor_user_id is not None:
        conditions.append(AuditLog.actor_user_id == actor_user_id)
    if action_prefix:
        conditions.append(AuditLog.action.startswith(action_prefix))
    total = db.execute(select(func.count()).select_from(AuditLog).where(*conditions)).scalar_one()
    stmt = (
        select(AuditLog)
        .where(*conditions)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(db.execute(stmt).scalars()), total
