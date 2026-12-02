"""配置校验测试：生产环境必须显式设置随机 SECRET_KEY（ADR-0004）。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import get_settings


def test_prod_requires_random_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOGMIND_APP_ENV", "prod")
    monkeypatch.setenv("LOGMIND_SECRET_KEY", "")
    with pytest.raises(ValidationError):
        get_settings()


def test_prod_rejects_placeholder_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOGMIND_APP_ENV", "prod")
    monkeypatch.setenv("LOGMIND_SECRET_KEY", "change-me-to-a-random-32-byte-value")
    with pytest.raises(ValidationError):
        get_settings()


def test_dev_gets_fallback_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LOGMIND_SECRET_KEY", raising=False)
    monkeypatch.setenv("LOGMIND_APP_ENV", "dev")
    settings = get_settings()
    assert settings.secret_key
