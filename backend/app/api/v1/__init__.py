"""API v1 路由聚合。"""

from fastapi import APIRouter

from app.api.v1 import (
    ai,
    anomalies,
    audit,
    auth,
    detection_rules,
    health,
    logs,
    metrics,
    notifications,
    projects,
    reports,
    settings_api,
    source_detail,
    sources,
    tasks,
    uploads,
    users,
)

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(auth.router)
api_v1_router.include_router(users.router)
api_v1_router.include_router(projects.router)
api_v1_router.include_router(uploads.router)
api_v1_router.include_router(tasks.router)
api_v1_router.include_router(logs.router)
api_v1_router.include_router(notifications.router)
api_v1_router.include_router(anomalies.router)
api_v1_router.include_router(detection_rules.router)
api_v1_router.include_router(ai.router)
api_v1_router.include_router(reports.router)
api_v1_router.include_router(sources.router)
api_v1_router.include_router(source_detail.router)
api_v1_router.include_router(settings_api.router)
api_v1_router.include_router(metrics.router)
api_v1_router.include_router(audit.router)
api_v1_router.include_router(health.router)
