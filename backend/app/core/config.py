"""应用配置：唯一入口 get_settings()，启动时校验必填项。

约定：环境变量统一前缀 LOGMIND_；生产环境必须显式设置随机
LOGMIND_SECRET_KEY（用于会话与密钥加密派生，ADR-0004）。
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_FALLBACK_SECRET = "dev-only-insecure-secret"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="LOGMIND_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["dev", "test", "prod"] = "dev"
    log_level: str = "INFO"
    secret_key: str = ""
    request_timeout_seconds: float = 30.0
    health_timeout_seconds: float = 2.0

    # 会话（ADR-0004）：滑动过期 + 绝对过期上限
    session_sliding_seconds: int = 24 * 3600
    session_absolute_seconds: int = 7 * 24 * 3600
    # 登录限速：连续失败 N 次锁定 M 秒
    login_max_failed_attempts: int = 5
    login_lockout_seconds: int = 900

    # PostgreSQL（控制面：用户/项目/任务/元数据）
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_user: str = "logmind"
    postgres_password: str = ""
    postgres_db: str = "logmind"
    postgres_pool_size: int = 10

    # Redis（Celery broker/backend + 短期缓存；非任务事实来源）
    redis_url: str = "redis://localhost:6379/0"

    # ClickHouse（标准化事件主存储）
    clickhouse_host: str = "localhost"
    clickhouse_port: int = 8123
    clickhouse_user: str = "default"
    clickhouse_password: str = ""
    clickhouse_database: str = "logmind"

    # OpenSearch（可重建全文索引；逗号分隔多节点）
    opensearch_hosts: str = "http://localhost:9200"
    opensearch_user: str = ""
    opensearch_password: str = ""
    opensearch_verify_certs: bool = False

    # 数据目录（原始日志/暂存/报告；生产为持久化卷）
    data_dir: Path = Path("./.data")
    read_chunk_bytes: int = 8 * 1024 * 1024
    max_line_bytes: int = 1024 * 1024

    # 上传与配额（Phase 3）
    upload_part_size_bytes: int = 8 * 1024 * 1024
    max_upload_size_bytes: int = 16 * 1024 * 1024 * 1024  # 16 GiB（10GB 专项测试目标之上留余量）
    project_storage_quota_bytes: int = 100 * 1024 * 1024 * 1024  # 100 GiB
    max_archive_members: int = 500
    max_archive_total_bytes: int = 16 * 1024 * 1024 * 1024
    max_archive_member_bytes: int = 16 * 1024 * 1024 * 1024
    max_archive_ratio: int = 200  # 解压总量/压缩包大小上限，防 Zip Bomb

    # 任务派发：测试环境可关闭（无 broker 时避免连接重试拖慢）
    dispatch_enabled: bool = True

    # 搜索（Phase 6）
    search_max_timespan_days: float = 30.0
    search_rate_limit_per_min: int = 120
    # 检索结果导出：单次导出最大行数（服务端按页循环直到该上限）
    search_export_max_rows: int = 100_000

    # AI（Phase 8）：云端外发全局开关，默认关闭（SECURITY_DEPLOYMENT.md §1）
    ai_cloud_enabled: bool = False

    # 保留策略（DATA_MODEL.md §3；0 = 不启用）
    audit_retention_days: int = 365
    report_retention_days: int = 0
    event_retention_days: int = 0

    # 登录 IP 维度限速（次/分钟/IP）
    login_ip_rate_per_min: int = 60

    # 告警通知（Webhook 投递）
    notification_max_attempts: int = 5
    notification_timeout_seconds: float = 10.0

    # 采集扩展（V1.1）：Docker 容器日志目录（容器内挂载点）与 tail 轮询间隔
    docker_log_dir: Path = Path("/host/docker/containers")
    file_tail_poll_seconds: float = 5.0
    # 跨采集批次的多行堆栈续接：默认关（EOF 即 flush 防悬挂）；对"持续写入"的
    # 数据源可开启，未闭合块写入 collection_pending_blocks 供下一轮接续
    collection_cross_batch_multiline: bool = False
    # Docker 容器发现（可选）：挂载 docker.sock（:ro）后自动枚举容器的 json-file
    # 日志路径；不挂载时仅能按目录扫描。显式开启以缩小权限面。
    docker_discovery_enabled: bool = False
    docker_socket_path: str = "/var/run/docker.sock"

    # 磁盘水位保护（ACCEPTANCE §4：磁盘接近满时暂停接收）：剩余空间低于该值拒绝新上传
    min_free_disk_bytes: int = 2 * 1024 * 1024 * 1024  # 2 GiB

    @property
    def database_url(self) -> str:
        return (
            "postgresql+psycopg://"
            f"{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def opensearch_host_list(self) -> list[str]:
        return [h.strip() for h in self.opensearch_hosts.split(",") if h.strip()]

    @model_validator(mode="after")
    def _validate_secret(self) -> Settings:
        if self.app_env == "prod" and (
            not self.secret_key or self.secret_key.startswith("change-me")
        ):
            raise ValueError("LOGMIND_SECRET_KEY 必须在生产环境显式设置为随机值")
        if self.app_env in ("dev", "test") and not self.secret_key:
            self.secret_key = _DEV_FALLBACK_SECRET
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
