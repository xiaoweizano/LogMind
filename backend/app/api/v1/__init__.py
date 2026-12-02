"""API v1 路由聚合。"""

from fastapi import APIRouter

from app.api.v1 import (
    ai,
    anomalies,
    audit,
    auth,
    health,
    logs,
    projects,
    reports,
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
api_v1_router.include_router(anomalies.router)
api_v1_router.include_router(ai.router)
api_v1_router.include_router(reports.router)
api_v1_router.include_router(sources.router)
api_v1_router.include_router(audit.router)
api_v1_router.include_router(health.router)
