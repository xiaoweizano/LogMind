"""测试夹具。

环境变量必须在导入应用模块之前设置；settings 与存储客户端缓存每用例强制刷新。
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


def _clear_storages() -> None:
    from app.db import clickhouse, opensearch, postgres, redis_client

    postgres.get_engine.cache_clear()
    postgres.get_session_factory.cache_clear()
    redis_client.get_redis.cache_clear()
    clickhouse._build_clickhouse_client.cache_clear()
    opensearch.get_opensearch_client.cache_clear()


@pytest.fixture(autouse=True)
def _fresh_settings() -> None:
    get_settings.cache_clear()
    _clear_storages()
    yield
    _clear_storages()
    get_settings.cache_clear()


@pytest.fixture()
def client() -> TestClient:
    with TestClient(create_app()) as test_client:
        yield test_client
