"""OpenSearch 访问层：可重建全文检索索引（ARCHITECTURE.md §3.2）。

mapping/模板/重建工具自 Phase 6 落地；索引不能成为唯一数据来源。
"""

from __future__ import annotations

from functools import lru_cache

from opensearchpy import OpenSearch

from app.core.config import get_settings


@lru_cache(maxsize=1)
def get_opensearch_client() -> OpenSearch:
    settings = get_settings()
    use_ssl = all(h.startswith("https://") for h in settings.opensearch_host_list)
    return OpenSearch(
        hosts=settings.opensearch_host_list,
        http_auth=(settings.opensearch_user, settings.opensearch_password)
        if settings.opensearch_user
        else None,
        use_ssl=use_ssl,
        verify_certs=settings.opensearch_verify_certs,
        timeout=3,
        # 健康检查要求快速失败；写路径的重试由服务层策略控制
        max_retries=0,
        retry_on_timeout=False,
    )


def check_opensearch(timeout_seconds: float) -> str | None:
    try:
        get_opensearch_client().info()
        return None
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"
