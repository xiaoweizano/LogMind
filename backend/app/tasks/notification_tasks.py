"""Celery 通知投递任务：薄壳；状态机在 services.notifications.service。"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.tasks.celery_app import celery_app


@celery_app.task(
    bind=True,
    name="notifications.deliver",
    acks_late=True,
    max_retries=0,  # 重试由 outbox 状态机 + scheduler 清扫负责（可观测、可审计）
)
def deliver_notification(self: Any, outbox_id: str) -> str:
    from app.db.postgres import session_scope
    from app.services.notifications.service import deliver_one

    with session_scope() as db:
        return deliver_one(db, UUID(outbox_id))
