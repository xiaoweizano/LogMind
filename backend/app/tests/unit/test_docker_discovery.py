"""Docker 容器发现单测：API 解析、路径映射、禁用/不可用时安全降级。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


class _FakeResponse:
    def __init__(self, status: int, payload: object) -> None:
        self.status = status
        self._body = json.dumps(payload).encode()

    def read(self) -> bytes:
        return self._body


class _FakeConn:
    last_path = ""

    def __init__(self, socket_path: str, timeout: float = 3.0) -> None:
        self.socket_path = socket_path

    def request(self, method: str, path: str) -> None:
        type(self).last_path = path

    def getresponse(self) -> _FakeResponse:
        if self.last_path.endswith("/_ping"):
            return _FakeResponse(200, {"ok": True})
        return _FakeResponse(
            200,
            [
                {"Id": "abc", "Names": ["/web"]},
                {"Id": "def", "Names": ["/db"]},
                {"Id": "", "Names": ["/skip"]},
            ],
        )

    def close(self) -> None:
        pass


def test_list_containers_maps_log_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.ingestion import docker_discovery

    monkeypatch.setattr(docker_discovery, "_UnixHTTPConnection", _FakeConn)
    containers = docker_discovery.list_containers(
        socket_path="/var/run/docker.sock", log_dir=tmp_path
    )
    assert [(c.id, c.name) for c in containers] == [("abc", "web"), ("def", "db")]
    assert containers[0].log_path == tmp_path / "abc" / "abc-json.log"
    assert _FakeConn.last_path.endswith("/containers/json")


def test_discovery_available_probes_ping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.ingestion import docker_discovery

    monkeypatch.setattr(docker_discovery, "_UnixHTTPConnection", _FakeConn)
    assert docker_discovery.discover_available(
        enabled=True, socket_path="/var/run/docker.sock"
    ) is True
    assert docker_discovery.discover_available(
        enabled=False, socket_path="/var/run/docker.sock"
    ) is False


def test_discover_available_degrades_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.ingestion import docker_discovery

    def _boom(*args: object, **kwargs: object) -> None:
        raise OSError("no socket")

    monkeypatch.setattr(docker_discovery, "_UnixHTTPConnection", _boom)
    assert docker_discovery.discover_available(
        enabled=True, socket_path="/nonexistent.sock"
    ) is False


def test_collector_skips_discovery_when_disabled(tmp_path: Path) -> None:
    import uuid

    from app.ingestion.docker_json import DockerJsonCollector
    from app.models import DataSource
    from app.models.enums import DataSourceType, SourceStatus

    source = DataSource(
        project_id=uuid.uuid4(),
        name="d",
        source_type=DataSourceType.DOCKER_JSON_FILE,
        config_json=json.dumps({"container_log_dir": str(tmp_path)}),
        status=SourceStatus.ACTIVE,
        created_by=uuid.uuid4(),
    )
    source.id = uuid.uuid4()  # type: ignore[attr-defined]
    collector = DockerJsonCollector(
        None, source=source, sink=None, allowlist=[str(tmp_path)]  # type: ignore[arg-type]
    )
    # 默认关闭：不触碰 socket，直接返回原候选
    assert collector._with_discovered(tmp_path, []) == []
