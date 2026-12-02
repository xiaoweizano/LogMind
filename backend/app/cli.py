"""运维 CLI：`uv run python -m app.cli <command>`。

Phase 2 增加 `bootstrap-admin`（一次性管理员初始化，ADR-0004）。
"""

from __future__ import annotations

import argparse
import json
import sys

from app import __version__


def _cmd_version() -> int:
    print(json.dumps({"version": __version__}))
    return 0


def _cmd_check() -> int:
    """依赖健康检查（`logmind doctor` 的前身，SECURITY_DEPLOYMENT.md §7）。"""
    from app.core.config import get_settings
    from app.db import clickhouse as ch_db
    from app.db import opensearch as os_db
    from app.db import postgres as pg_db
    from app.db import redis_client as redis_db

    settings = get_settings()
    results = {
        "postgres": pg_db.check_postgres(settings.health_timeout_seconds),
        "redis": redis_db.check_redis(settings.health_timeout_seconds),
        "clickhouse": ch_db.check_clickhouse(settings.health_timeout_seconds),
        "opensearch": os_db.check_opensearch(settings.health_timeout_seconds),
    }
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0 if all(v is None for v in results.values()) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="logmind", description="LogMind 运维 CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("version", help="输出版本")
    sub.add_parser("check", help="检查各依赖服务可达性")
    args = parser.parse_args(argv)
    if args.command == "version":
        return _cmd_version()
    if args.command == "check":
        return _cmd_check()
    parser.error(f"未知命令: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
