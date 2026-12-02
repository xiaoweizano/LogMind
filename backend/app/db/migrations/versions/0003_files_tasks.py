"""数据源、上传会话、文件与导入任务表（DATA_MODEL.md，Phase 3）。

Revision ID: 0003_files_tasks
Revises: 0002_auth_projects
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0003_files_tasks"
down_revision: str | None = "0002_auth_projects"
branch_labels: str | None = None
depends_on: str | None = None

NOW = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "data_sources",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "project_id", UUID(as_uuid=True), sa.ForeignKey("projects.id"), nullable=False
        ),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("config_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
    )
    op.create_index("ix_data_sources_project_id", "data_sources", ["project_id"])

    op.create_table(
        "upload_sessions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "project_id", UUID(as_uuid=True), sa.ForeignKey("projects.id"), nullable=False
        ),
        sa.Column(
            "source_id", UUID(as_uuid=True), sa.ForeignKey("data_sources.id"), nullable=False
        ),
        sa.Column("original_name", sa.String(length=255), nullable=False),
        sa.Column("total_size", sa.BigInteger(), nullable=False),
        sa.Column("part_size", sa.BigInteger(), nullable=False),
        sa.Column("received_parts", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_upload_sessions_project_id", "upload_sessions", ["project_id"])

    op.create_table(
        "log_files",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "project_id", UUID(as_uuid=True), sa.ForeignKey("projects.id"), nullable=False
        ),
        sa.Column(
            "source_id", UUID(as_uuid=True), sa.ForeignKey("data_sources.id"), nullable=False
        ),
        sa.Column("original_name", sa.String(length=255), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("detected_format", sa.String(length=50), nullable=True),
        sa.Column("encoding", sa.String(length=50), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
    )
    op.create_index("ix_log_files_project_id", "log_files", ["project_id"])
    op.create_index("ix_log_files_source_id", "log_files", ["source_id"])
    op.create_index("ix_log_files_sha256", "log_files", ["sha256"])

    op.create_table(
        "file_generations",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "log_file_id", UUID(as_uuid=True), sa.ForeignKey("log_files.id"), nullable=False
        ),
        sa.Column("identity_key", sa.String(length=64), nullable=False),
        sa.Column("device_id", sa.String(length=64), nullable=True),
        sa.Column("inode", sa.String(length=64), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("mtime_ns", sa.BigInteger(), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
    )
    op.create_index("ix_file_generations_log_file_id", "file_generations", ["log_file_id"])

    op.create_table(
        "ingestion_tasks",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "project_id", UUID(as_uuid=True), sa.ForeignKey("projects.id"), nullable=False
        ),
        sa.Column(
            "source_id", UUID(as_uuid=True), sa.ForeignKey("data_sources.id"), nullable=False
        ),
        sa.Column(
            "log_file_id", UUID(as_uuid=True), sa.ForeignKey("log_files.id"), nullable=False
        ),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("bytes_total", sa.BigInteger(), nullable=False),
        sa.Column("bytes_processed", sa.BigInteger(), nullable=False),
        sa.Column("events_parsed", sa.BigInteger(), nullable=False),
        sa.Column("events_written", sa.BigInteger(), nullable=False),
        sa.Column("parse_errors", sa.BigInteger(), nullable=False),
        sa.Column("current_stage", sa.String(length=50), nullable=True),
        sa.Column("error_code", sa.String(length=50), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
    )
    op.create_index("ix_ingestion_tasks_project_id", "ingestion_tasks", ["project_id"])
    op.create_index("ix_ingestion_tasks_source_id", "ingestion_tasks", ["source_id"])
    op.create_index("ix_ingestion_tasks_log_file_id", "ingestion_tasks", ["log_file_id"])
    op.create_index("ix_ingestion_tasks_status", "ingestion_tasks", ["status"])


def downgrade() -> None:
    op.drop_table("ingestion_tasks")
    op.drop_table("file_generations")
    op.drop_table("log_files")
    op.drop_table("upload_sessions")
    op.drop_table("data_sources")
