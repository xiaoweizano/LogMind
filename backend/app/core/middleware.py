"""请求级上下文：request_id 生成、回传与日志关联。"""

from __future__ import annotations

import uuid
from contextvars import ContextVar

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """为每个请求分配 request_id（透传上游 X-Request-ID），写入响应头与日志上下文。"""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        request.state.request_id = rid
        token = request_id_var.set(rid)
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["X-Request-ID"] = rid
        return response


class MetricsMiddleware(BaseHTTPMiddleware):
    """请求耗时与状态计数（ARCHITECTURE.md §8）。

    排除健康检查（被编排器高频轮询，会淹没真实指标）。
    """

    async def dispatch(self, request: Request, call_next):  # type: ignore[no-untyped-def]
        import time

        from app.core.metrics import request_metrics

        if request.url.path.endswith("/health") or request.url.path.endswith("/health/live"):
            return await call_next(request)
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000
        request_metrics.record(response.status_code, elapsed_ms)
        return response
