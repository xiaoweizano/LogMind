"""目录采集表：allowlist 与 offset 状态（Phase 9）。

Revision ID: 0007_collection
Revises: 0006_ai
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0007_collection"
down_revision: str | None = "0006_ai"
branch_labels: str | None = None
depends_on: str | None = None

NOW = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "scan_allowlist",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("path", sa.String(length=500), nullable=False, unique=True),
        sa.Column("enabled", sa.Integer(), nullable=False),
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
    )

    op.create_table(
        "collection_offsets",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "source_id",
            UUID(as_uuid=True),
            sa.ForeignKey("data_sources.id"),
            nullable=False,
        ),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("identity_key", sa.String(length=64), nullable=False),
        sa.Column("offset", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
    )
    op.create_index(
        "ix_collection_offsets_source",
        "collection_offsets",
        ["source_id", "file_name"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_table("collection_offsets")
    op.drop_table("scan_allowlist")
