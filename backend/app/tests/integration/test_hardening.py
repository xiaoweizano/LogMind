"""加固补丁测试：SSRF、reconciliation、保留策略、登录 IP 限速。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient

from app.ai.ssrf import validate_provider_base_url
from app.core.errors import AppError
from app.db.postgres import session_scope
from app.models import AuditLog, IngestionTask, LogFile, Project, TaskBatch
from app.models.ingestion import BatchStatus
from app.services.auth.service import set_ip_limit_for_test
from app.services.reconciliation.service import reconcile_os_skipped
from app.services.retention.service import (
    build_event_partition_drops,
    purge_expired_audit_logs,
)

# ---- SSRF（unit 级已覆盖主要分支；这里补错误码断言） ----

def test_ssrf_error_code() -> None:
    import pytest

    from app.core.errors import ErrorCode

    with pytest.raises(AppError) as exc:
        validate_provider_base_url(
            "https://10.0.0.9/x",
            is_local=False,
            resolver=lambda host: ["10.0.0.9"],
        )
    assert exc.value.code == ErrorCode.VALIDATION_ERROR


# ---- Reconciliation ----

class _FakeRangeStore:
    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows

    def get_events_by_file_range(
        self, project_id: str, file_id: str, byte_start: int, byte_end: int, *, limit: int = 100
    ) -> list[dict[str, Any]]:
        return [
            r for r in self.rows
            if byte_start <= r["byte_start"] and r["byte_end"] <= byte_end
        ]


class _FakeIndex:
    def __init__(self, fail: bool = False) -> None:
        self.written: list[dict] = []
        self.fail = fail

    def write(self, rows: list[dict], batch_seq: int) -> None:
        if self.fail:
            raise RuntimeError("os still down")
        self.written.extend(rows)

    def close(self) -> None:
        return None


def _make_skipped_batch() -> tuple[str, str]:
    from sqlalchemy import select

    from app.models import User
    from app.tests.integration.conftest import ADMIN_EMAIL

    with session_scope() as db:
        user = db.execute(
            select(User).where(User.email == ADMIN_EMAIL)
        ).scalar_one()
        project = db.execute(select(Project)).scalars().first()
        assert project is not None
        from app.models import DataSource

        source = DataSource(
            project_id=project.id,
            name="recon-src",
            source_type="upload",
            created_by=user.id,
        )
        db.add(source)
        db.flush()
        log_file = LogFile(
            project_id=project.id,
            source_id=source.id,
            original_name="recon.log",
            storage_key="recon/stub",
            size_bytes=100,
            sha256="0" * 64,
            status="ready",
            created_by=user.id,
        )
        db.add(log_file)
        db.flush()
        task = IngestionTask(
            project_id=project.id,
            source_id=source.id,
            log_file_id=log_file.id,
            status="succeeded",
            created_by=user.id,
        )
        db.add(task)
        db.flush()
        batch = TaskBatch(
            task_id=task.id,
            batch_seq=1,
            byte_start=0,
            byte_end=100,
            events_count=1,
            status=BatchStatus.OS_SKIPPED.value,
        )
        db.add(batch)
        db.commit()
        return str(batch.id), str(project.id)


def test_reconciliation_repairs_skipped_batch(client: TestClient, admin: dict) -> None:
    batch_id, _project_id = _make_skipped_batch()
    rows = [{"event_id": "ev-r1", "byte_start": 0, "byte_end": 50}]
    index = _FakeIndex()
    with session_scope() as db:
        repaired = reconcile_os_skipped(
            db, store=_FakeRangeStore(rows), index_sink=index, older_than_minutes=0
        )
    assert repaired == 1
    assert index.written == rows
    with session_scope() as db:
        batch = db.get(TaskBatch, __import__("uuid").UUID(batch_id))
        assert batch is not None
        assert batch.status == BatchStatus.OS_COMMITTED.value


def test_reconciliation_keeps_skipped_when_index_fails(client: TestClient, admin: dict) -> None:
    batch_id, _project_id = _make_skipped_batch()
    index = _FakeIndex(fail=True)
    with session_scope() as db:
        repaired = reconcile_os_skipped(
            db, store=_FakeRangeStore([{"event_id": "x", "byte_start": 0, "byte_end": 1}]),
            index_sink=index, older_than_minutes=0
        )
    assert repaired == 0
    with session_scope() as db:
        batch = db.get(TaskBatch, __import__("uuid").UUID(batch_id))
        assert batch is not None
        assert batch.status == BatchStatus.OS_SKIPPED.value


# ---- 保留策略 ----

def test_partition_drop_builder() -> None:

    now = datetime(2026, 12, 2, tzinfo=UTC)
    drops = build_event_partition_drops(retention_days=400, now=now)
    # 2026-12-02 往前 400 天 ≈ 2025-10 → 应含 2024、2025 全部与 2026-09 之前
    assert any("'202401'" in d for d in drops)
    assert any("'202506'" in d for d in drops)
    assert not any("'202612'" in d for d in drops)
    assert build_event_partition_drops(retention_days=0, now=now) == []


def test_audit_retention_purge(client: TestClient, admin: dict) -> None:
    from app.db.postgres import session_scope

    with session_scope() as db:
        db.add(
            AuditLog(
                action="old.event",
                resource_type="test",
                outcome="success",
                created_at=datetime.now(UTC) - timedelta(days=400),
            )
        )
        db.add(
            AuditLog(
                action="new.event",
                resource_type="test",
                outcome="success",
            )
        )
        db.commit()

    with session_scope() as db:
        purged = purge_expired_audit_logs(db, retention_days=30)
    assert purged == 1
    from sqlalchemy import func, select

    with session_scope() as db:
        remaining = db.execute(
            select(func.count()).select_from(AuditLog).where(
                AuditLog.action == "old.event"
            )
        ).scalar_one()
    assert remaining == 0


def test_audit_retention_disabled(client: TestClient, admin: dict) -> None:
    from app.db.postgres import session_scope

    with session_scope() as db:
        db.add(AuditLog(action="keep.me", resource_type="t", outcome="success"))
        db.commit()
        purged = purge_expired_audit_logs(db, retention_days=0)
    assert purged == 0


# ---- 登录 IP 限速 ----

def test_login_ip_rate_limit(client: TestClient, admin: dict) -> None:
    set_ip_limit_for_test(2)
    try:
        responses = [
            client.post(
                "/api/v1/auth/login",
                json={"email": "nobody@test.local", "password": "Wrong-pass-1"},
            )
            for _ in range(3)
        ]
        assert responses[0].status_code == 401
        assert responses[1].status_code == 401
        assert responses[2].status_code == 429  # IP 维度触发
    finally:
        set_ip_limit_for_test(None)  # 恢复按配置值


def _login(client: TestClient, email: str, password: str):  # type: ignore[no-untyped-def]
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})
