"""Docker 容器发现（可选，V1.1）：经 docker.sock 只读枚举容器 json-file 日志路径。

仅当 LOGMIND_DOCKER_DISCOVERY_ENABLED=1 且 scheduler 挂载了 docker.sock(:ro)
时启用；否则只按已登记的容器日志目录扫描（不需要 socket，权限面更小）。
"""

from __future__ import annotations

import http.client
import json
import logging
import socket
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

DOCKER_API_PREFIX = "/v1.41"


@dataclass
class DockerContainer:
    id: str
    name: str
    log_path: Path


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, socket_path: str, timeout: float = 3.0) -> None:
        super().__init__("localhost", timeout=timeout)
        self._socket_path = socket_path

    def connect(self) -> None:
        # Windows 类型存根未声明 AF_UNIX（运行期存在，且本模块仅在 Linux 容器内用）
        af_unix = getattr(socket, "AF_UNIX", None)
        if af_unix is None:
            raise OSError("AF_UNIX 不可用（仅 Linux 容器内支持 docker.sock）")
        sock = socket.socket(af_unix, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._socket_path)
        self.sock = sock


def _api_get(socket_path: str, path: str) -> list[dict]:
    conn = _UnixHTTPConnection(socket_path)
    try:
        conn.request("GET", f"{DOCKER_API_PREFIX}{path}")
        resp = conn.getresponse()
        body = resp.read()
        if resp.status >= 400:
            raise RuntimeError(f"docker API {resp.status}: {body[:200]!r}")
        return json.loads(body)
    finally:
        conn.close()


def list_containers(
    *,
    socket_path: str,
    log_dir: Path,
    timeout: float = 3.0,
) -> list[DockerContainer]:
    """枚举运行中容器的 json-file 日志路径（以挂载后的 log_dir 为根）。"""
    containers = _api_get(socket_path, "/containers/json")
    out: list[DockerContainer] = []
    for item in containers:
        cid = str(item.get("Id", ""))
        if not cid:
            continue
        names = item.get("Names") or []
        name = names[0].lstrip("/") if names else cid[:12]
        log_path = log_dir / cid / f"{cid}-json.log"
        out.append(DockerContainer(id=cid, name=name, log_path=log_path))
    return out


def discover_available(*, enabled: bool, socket_path: str) -> bool:
    """发现是否可用（socket 存在且 API 应答）；不抛异常。"""
    if not enabled:
        return False
    try:
        _api_get(socket_path, "/_ping")
        return True
    except Exception:
        logger.info("docker discovery unavailable (%s)", socket_path)
        return False
