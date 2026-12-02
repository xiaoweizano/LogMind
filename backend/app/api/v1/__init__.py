"""API v1 路由聚合。各资源路由自 Phase 2 起在此挂载。"""

from fastapi import APIRouter

from app.api.v1 import health

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(health.router)
