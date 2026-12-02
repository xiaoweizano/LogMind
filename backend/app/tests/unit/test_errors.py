"""统一错误信封测试（API_AI_SPEC.md §1）。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.main import create_app


def test_unknown_path_returns_envelope(client: TestClient) -> None:
    resp = client.get("/api/v1/definitely-not-exist")
    assert resp.status_code == 404
    error = resp.json()["error"]
    assert error["code"] == "RESOURCE_NOT_FOUND"
    assert error["request_id"]
    assert error["message"]


def test_app_error_uses_envelope() -> None:
    get_settings.cache_clear()
    app = create_app()

    @app.get("/boom")
    def boom() -> None:
        raise AppError(ErrorCode.CONFLICT, "boom")

    with TestClient(app) as test_client:
        resp = test_client.get("/boom")
    assert resp.status_code == 409
    error = resp.json()["error"]
    assert error["code"] == "CONFLICT"
    assert error["message"] == "boom"


def test_unhandled_error_is_masked() -> None:
    get_settings.cache_clear()
    app = create_app()

    @app.get("/crash")
    def crash() -> None:
        raise RuntimeError("internal-secret-detail")

    # raise_server_exceptions=False 模拟生产错误处理路径
    with TestClient(app, raise_server_exceptions=False) as test_client:
        resp = test_client.get("/crash")
    assert resp.status_code == 500
    error = resp.json()["error"]
    assert error["code"] == "INTERNAL_ERROR"
    assert "internal-secret-detail" not in resp.text
