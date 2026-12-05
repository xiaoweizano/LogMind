"""FastAPI 应用工厂（模块化单体入口）。"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import __version__
from app.api.v1 import api_v1_router
from app.core.config import get_settings
from app.core.errors import install_error_handlers
from app.core.logging import setup_logging
from app.core.middleware import MetricsMiddleware, RequestContextMiddleware

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    logger.info("api starting", extra={"app_env": settings.app_env, "version": __version__})
    yield
    # 释放连接池，避免优雅停机时悬挂连接
    from app.db.postgres import get_engine

    get_engine().dispose()
    logger.info("api stopped")


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level)
    app = FastAPI(
        title="LogMind API",
        version=__version__,
        lifespan=_lifespan,
    )
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(MetricsMiddleware)
    install_error_handlers(app)
    app.include_router(api_v1_router)

    @app.get("/", include_in_schema=False)
    def root() -> dict[str, str]:
        return {"service": "logmind-api", "version": __version__}

    return app


app = create_app()
