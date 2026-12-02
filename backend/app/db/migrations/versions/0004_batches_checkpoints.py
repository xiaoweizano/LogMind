"""任务批次与 checkpoint 表（ADR-0003 幂等与断点恢复）。

Revision ID: 0004_batches_checkpoints
Revises: 0003_files_tasks
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0004_batches_checkpoints"
down_revision: str | None = "0003_files_tasks"
branch_labels: str | None = None
depends_on: str | None = None

NOW = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "task_batches",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "task_id",
            UUID(as_uuid=True),
            sa.ForeignKey("ingestion_tasks.id"),
            nullable=False,
        ),
        sa.Column("batch_seq", sa.BigInteger(), nullable=False),
        sa.Column("byte_start", sa.BigInteger(), nullable=False),
        sa.Column("byte_end", sa.BigInteger(), nullable=False),
        sa.Column("events_count", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
    )
    op.create_index("ix_task_batches_task_id", "task_batches", ["task_id"])
    op.create_index("ix_task_batches_status", "task_batches", ["status"])

    op.create_table(
        "task_checkpoints",
        sa.Column(
            "task_id",
            UUID(as_uuid=True),
            sa.ForeignKey("ingestion_tasks.id"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("file_generation_id", UUID(as_uuid=True), nullable=True),
        sa.Column("committed_offset", sa.BigInteger(), nullable=False),
        sa.Column("committed_batch_seq", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
    )


def downgrade() -> None:
    op.drop_table("task_checkpoints")
    op.drop_table("task_batches")
