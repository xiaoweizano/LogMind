"""系统设置 API：运行时设置快照查看（System Admin，只读）。

设计说明：设置以环境变量为唯一事实来源（12-factor）；运行时不提供修改端点，
变更走部署配置（.env/编排变量）并重启生效。只读快照便于运维核对生效值。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.core.config import get_settings
from app.core.permissions import SystemAdmin

router = APIRouter(prefix="/admin/settings", tags=["settings"])


@router.get("")
def get_settings_view(admin: SystemAdmin) -> dict[str, Any]:
    settings = get_settings()
    return {
        "audit_retention_days": settings.audit_retention_days,
        "report_retention_days": settings.report_retention_days,
        "event_retention_days": settings.event_retention_days,
        "login_ip_rate_per_min": settings.login_ip_rate_per_min,
        "ai_cloud_enabled": settings.ai_cloud_enabled,
        "upload_part_size_bytes": settings.upload_part_size_bytes,
        "max_upload_size_bytes": settings.max_upload_size_bytes,
        "project_storage_quota_bytes": settings.project_storage_quota_bytes,
    }
