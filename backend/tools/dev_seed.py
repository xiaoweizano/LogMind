"""开发/E2E 环境种子：幂等创建管理员与默认项目。

背景：集成测试与本地 dev 共用同一 PostgreSQL（5433/logmind），
`pytest` 每用例 TRUNCATE 会清掉 dev 数据——此脚本供 pytest 之后恢复 E2E 环境。

用法：
    LOGMIND_POSTGRES_PORT=5433 uv run python tools/dev_seed.py
"""

from __future__ import annotations

import os
import sys

os.environ.setdefault("LOGMIND_APP_ENV", "dev")
os.environ.setdefault("LOGMIND_POSTGRES_PORT", os.environ.get("TEST_PG_PORT", "5433"))
os.environ.setdefault("LOGMIND_DISPATCH_ENABLED", "false")

sys.path.insert(0, ".")

from sqlalchemy import select  # noqa: E402

from app.db.postgres import session_scope  # noqa: E402
from app.models import Project  # noqa: E402
from app.schemas.project import ProjectCreate  # noqa: E402
from app.services.auth.service import bootstrap_admin, get_user_by_email  # noqa: E402
from app.services.projects.service import create_project  # noqa: E402

ADMIN_EMAIL = "admin@test.local"
ADMIN_PASSWORD = "Admin-pass-1234"


def main() -> int:
    with session_scope() as db:
        admin = get_user_by_email(db, ADMIN_EMAIL)
        if admin is None:
            admin = bootstrap_admin(
                db,
                email=ADMIN_EMAIL,
                password=ADMIN_PASSWORD,
                display_name="E2E管理员",
            )
            print(f"admin created: {admin.email}")
        else:
            print(f"admin exists: {admin.email}")

        project = db.execute(select(Project).limit(1)).scalars().first()
        if project is None:
            project = create_project(
                db,
                data=ProjectCreate(name="默认项目", description="E2E 默认项目"),
                actor=admin,
                ip=None,
            )
            print(f"project created: {project.name}")
        else:
            print(f"project exists: {project.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())