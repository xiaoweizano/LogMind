"""初始基线迁移：无业务表。

用户/项目/任务等业务表自 Phase 2 起按 docs/DATA_MODEL.md 增加。

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-02
"""

from __future__ import annotations

revision: str = "0001_baseline"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
