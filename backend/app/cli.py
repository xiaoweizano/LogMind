"""运维 CLI：`uv run python -m app.cli <command>`。

bootstrap-admin：一次性交互式创建首个 System Admin（ADR-0004 / SECURITY_DEPLOYMENT.md §1）。
"""

from __future__ import annotations

import argparse
import getpass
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


def _cmd_bootstrap_admin() -> int:
    """交互式创建首个 System Admin；已存在管理员时拒绝。"""
    from app.core.errors import AppError
    from app.db.postgres import session_scope
    from app.services.auth.service import bootstrap_admin

    print("== LogMind 管理员初始化 ==")
    email = input("管理员邮箱: ").strip()
    display_name = input("显示名称: ").strip()
    if not email or not display_name:
        print("邮箱与显示名称不能为空", file=sys.stderr)
        return 2
    password = getpass.getpass("密码（至少 10 位）: ")
    confirm = getpass.getpass("确认密码: ")
    if password != confirm:
        print("两次输入的密码不一致", file=sys.stderr)
        return 2
    try:
        with session_scope() as db:
            user = bootstrap_admin(db, email=email, password=password, display_name=display_name)
    except AppError as exc:
        print(f"初始化失败: [{exc.code.value}] {exc.message}", file=sys.stderr)
        return 1
    print(f"管理员已创建: {user.email}（id={user.id}）")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="logmind", description="LogMind 运维 CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("version", help="输出版本")
    sub.add_parser("check", help="检查各依赖服务可达性")
    sub.add_parser("bootstrap-admin", help="交互式创建首个系统管理员")
    args = parser.parse_args(argv)
    if args.command == "version":
        return _cmd_version()
    if args.command == "check":
        return _cmd_check()
    if args.command == "bootstrap-admin":
        return _cmd_bootstrap_admin()
    parser.error(f"未知命令: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
