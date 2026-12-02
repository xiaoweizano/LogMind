"""检测与关联表 + 默认规则播种（Phase 7）。

Revision ID: 0005_detection
Revises: 0004_batches_checkpoints
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0005_detection"
down_revision: str | None = "0004_batches_checkpoints"
branch_labels: str | None = None
depends_on: str | None = None

NOW = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "detection_rules",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("project_id", UUID(as_uuid=True), nullable=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("match_type", sa.String(length=32), nullable=False),
        sa.Column("pattern", sa.String(length=500), nullable=False),
        sa.Column("severity", sa.String(length=32), nullable=False),
        sa.Column("enabled", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
    )
    op.create_index("ix_detection_rules_project_id", "detection_rules", ["project_id"])

    op.create_table(
        "anomaly_groups",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("project_id", UUID(as_uuid=True), nullable=False),
        sa.Column("source_id", UUID(as_uuid=True), nullable=True),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("severity", sa.String(length=32), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("occurrence_count", sa.BigInteger(), nullable=False),
        sa.Column("detector_type", sa.String(length=32), nullable=False),
        sa.Column("detector_version", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("sample_event_ids", JSONB(), nullable=False),
        sa.Column("attributes_json", JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
    )
    op.create_index("ix_anomaly_groups_project_id", "anomaly_groups", ["project_id"])
    op.create_index("ix_anomaly_groups_fingerprint", "anomaly_groups", ["fingerprint"])

    op.create_table(
        "incidents",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("project_id", UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("severity", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
    )
    op.create_index("ix_incidents_project_id", "incidents", ["project_id"])

    op.create_table(
        "incident_events",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "incident_id", UUID(as_uuid=True), sa.ForeignKey("incidents.id"), nullable=False
        ),
        sa.Column(
            "anomaly_group_id",
            UUID(as_uuid=True),
            sa.ForeignKey("anomaly_groups.id"),
            nullable=False,
        ),
        sa.Column("relation_type", sa.String(length=50), nullable=False),
        sa.Column("relation_reason", sa.Text(), nullable=False),
        sa.Column("confidence_label", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
    )
    op.create_index("ix_incident_events_incident_id", "incident_events", ["incident_id"])

    # 默认全局规则（project_id 为 NULL）
    rules = [
        ("error-level", "level", "ERROR", "high"),
        ("fatal-level", "level", "FATAL", "critical"),
        ("timeout", "keyword", "Timeout", "high"),
        ("connection-refused", "keyword", "Connection refused", "high"),
        ("oom", "keyword", "OOM", "critical"),
        ("disk-full", "keyword", "Disk full", "high"),
        ("exception", "exception", "Exception", "medium"),
    ]
    for name, match_type, pattern, severity in rules:
        op.execute(
            sa.text(
                "INSERT INTO detection_rules (id, project_id, name, match_type, pattern,"
                " severity, enabled, version, created_at, updated_at)"
                " VALUES (gen_random_uuid(), NULL, :name, :match_type, :pattern,"
                " :severity, 1, 1, now(), now())"
            ).bindparams(
                name=name, match_type=match_type, pattern=pattern, severity=severity
            )
        )


def downgrade() -> None:
    op.drop_table("incident_events")
    op.drop_table("incidents")
    op.drop_table("anomaly_groups")
    op.drop_table("detection_rules")
