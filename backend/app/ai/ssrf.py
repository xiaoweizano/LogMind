"""Provider endpoint SSRF 防护（API_AI_SPEC.md §4）。

规则：
- 协议仅允许 http/https；云端 Provider 必须 https，且端口仅 80/443。
- 云端 Provider：解析后的 IP 不得为 loopback/link-local/私网/保留段。
- 本地 Provider（ollama 等）：仅允许管理员 allowlist 中的主机名/网段
  （默认含 loopback 与私网段，可被项目部署收紧）。
- 重定向：Provider 调用一律 follow_redirects=False。
DNS 解析函数可注入（测试不触网）。
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Any
from urllib.parse import urlparse

from app.core.errors import AppError, ErrorCode

DEFAULT_LOCAL_ALLOWLIST = [
    "127.0.0.0/8",
    "::1/128",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "localhost",
]

_CLOUD_ALLOWED_PORTS = {443, 80}


def resolve_host(host: str) -> list[str]:
    """DNS 解析（可注入测试替身）。"""
    try:
        results = socket.getaddrinfo(host, None)
        return [str(r[4][0]) for r in results]
    except socket.gaierror as exc:
        raise AppError(ErrorCode.VALIDATION_ERROR, f"主机解析失败: {host}") from exc


def _is_forbidden_ip(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    return (
        addr.is_loopback
        or addr.is_link_local
        or addr.is_private
        or addr.is_reserved
        or addr.is_multicast
        or addr.is_unspecified
    )


def _host_in_allowlist(host: str, allowlist: list[str]) -> bool:
    lowered = host.lower()
    for entry in allowlist:
        entry_l = entry.lower()
        if entry_l in ("localhost",) and lowered in ("localhost",):
            return True
        try:
            network = ipaddress.ip_network(entry_l, strict=False)
        except ValueError:
            if lowered == entry_l or lowered.endswith("." + entry_l):
                return True
            continue
        try:
            if ipaddress.ip_address(lowered) in network:
                return True
        except ValueError:
            continue
    return False


def validate_provider_base_url(
    base_url: str,
    *,
    is_local: bool,
    allowlist: tuple[str, ...] = tuple(DEFAULT_LOCAL_ALLOWLIST),
    resolver: Any = None,  # type: ignore[valid-type]  # 测试注入
) -> str:
    """校验 Provider base_url；返回规范化 URL，不合规抛 422。

    resolver 注入：接收 host 返回 IP 列表（默认 socket 解析）。
    """
    parsed = urlparse(base_url)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise AppError(ErrorCode.VALIDATION_ERROR, "Provider URL 协议仅允许 http/https")
    if not parsed.hostname:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Provider URL 缺少主机名")
    if parsed.username or parsed.password:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Provider URL 不应包含凭据")

    if is_local:
        if not _host_in_allowlist(parsed.hostname, list(allowlist)):
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                f"本地 Provider 主机不在 allowlist 内: {parsed.hostname}",
            )
        return base_url

    # 云端：https + 端口限制 + 解析 IP 全局性检查
    if scheme != "https":
        raise AppError(ErrorCode.VALIDATION_ERROR, "云端 Provider 必须使用 https")
    port = parsed.port
    if port is not None and port not in _CLOUD_ALLOWED_PORTS:
        raise AppError(ErrorCode.VALIDATION_ERROR, "云端 Provider 端口仅允许 80/443")

    host = parsed.hostname
    resolve = resolver or resolve_host
    for ip in resolve(host):
        if _is_forbidden_ip(ip):
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                "云端 Provider 解析到内网/保留地址，已拒绝（SSRF 防护）",
            )
    return base_url
