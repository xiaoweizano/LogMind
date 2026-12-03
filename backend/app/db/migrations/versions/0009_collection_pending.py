"""采集未闭合事件跨批次暂存表（V1.1 堆栈续接）。

Revision ID: 0009_collection_pending
Revises: 0008_reports
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0009_collection_pending"
down_revision: str | None = "0008_reports"
branch_labels: str | None = None
depends_on: str | None = None

NOW = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "collection_pending_blocks",
        sa.Column(
            "source_id", UUID(as_uuid=True), sa.ForeignKey("data_sources.id"), primary_key=True
        ),
        sa.Column("file_name", sa.String(length=255), primary_key=True),
        sa.Column("generation", sa.Integer(), primary_key=True),
        sa.Column("lines_json", JSONB(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
    )


def downgrade() -> None:
    op.drop_table("collection_pending_blocks")
