"""测试夹具。

环境变量必须在导入应用模块之前设置；settings 缓存每用例强制刷新。
"""

from __future__ import annotations

import os

os.environ.setdefault("LOGMIND_APP_ENV", "test")
os.environ.setdefault("LOGMIND_HEALTH_TIMEOUT_SECONDS", "0.5")
os.environ.setdefault("LOGMIND_DATA_DIR", "./.data-test")

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import create_app


@pytest.fixture(autouse=True)
def _fresh_settings() -> None:
    get_settings.cache_clear()


@pytest.fixture()
def client() -> TestClient:
    with TestClient(create_app()) as test_client:
        yield test_client
