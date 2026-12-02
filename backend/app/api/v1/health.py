"""健康检查。

- liveness（`/health/live`）：仅证明进程存活。
- readiness（`/health`）：聚合 PostgreSQL / Redis / ClickHouse / OpenSearch
  状态，任一不可用整体返回 503 + degraded（SECURITY_DEPLOYMENT.md §4）。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import __version__
from app.core.config import Settings, get_settings
from app.db import clickhouse as ch_db
from app.db import opensearch as os_db
from app.db import postgres as pg_db
from app.db import redis_client as redis_db

router = APIRouter(prefix="/health", tags=["health"])

Checker = Callable[[float], str | None]


class ComponentHealth(BaseModel):
    status: Literal["ok", "unavailable"]
    error: str | None = None
    latency_ms: int | None = None


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    app_env: str
    version: str
    components: dict[str, ComponentHealth]


def _run_check(name: str, checker: Checker, timeout_seconds: float) -> tuple[str, ComponentHealth]:
    start = time.monotonic()
    error = checker(timeout_seconds)
    latency_ms = int((time.monotonic() - start) * 1000)
    return name, ComponentHealth(
        status="ok" if error is None else "unavailable",
        error=error,
        latency_ms=latency_ms,
    )


@router.get("/live")
def liveness() -> dict[str, str]:
    return {"status": "ok"}


@router.get("", response_model=HealthResponse)
def readiness(
    settings: Annotated[Settings, Depends(get_settings)],
) -> HealthResponse | JSONResponse:
    components = dict(
        _run_check(name, checker, settings.health_timeout_seconds)
        for name, checker in (
            ("postgres", pg_db.check_postgres),
            ("redis", redis_db.check_redis),
            ("clickhouse", ch_db.check_clickhouse),
            ("opensearch", os_db.check_opensearch),
        )
    )
    overall: Literal["ok", "degraded"] = (
        "ok" if all(c.status == "ok" for c in components.values()) else "degraded"
    )
    payload = HealthResponse(
        status=overall,
        app_env=settings.app_env,
        version=__version__,
        components=components,
    )
    if overall == "degraded":
        # 任一依赖不可用：503 + 组件明细（编排器据此判定 not ready）
        return JSONResponse(status_code=503, content=payload.model_dump(mode="json"))
    return payload
