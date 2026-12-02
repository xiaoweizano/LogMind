"""Phase 5 集成测试：摄取执行、checkpoint 恢复、取消、幂等（真 PG + FakeSink）。"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from fastapi.testclient import TestClient

from app.db.postgres import session_scope
from app.services.ingestion.service import (
    IngestionRetryableError,
    execute_ingestion,
)
from app.tests.integration.conftest import auth_post

CONTENT = (
    "2026-12-02 10:00:00,001 INFO [main] app.Main - service started\n"
    '{"ts":"2026-12-02T10:00:01Z","level":"info","msg":"json event"}\n'
    "2026-12-02 10:00:02,002 ERROR [main] app.Svc - failed badly\n"
    "java.lang.IllegalStateException: closed\n"
    "\tat app.Svc.run(Svc.java:9)\n"
    "2026-12-02 10:00:03,003 INFO [main] app.Main - done\n"
)


@dataclass
class FakeSink:
    """记录批次写入；可配置在第 N 批失败。"""

    batches: list[list[dict]] = field(default_factory=list)
    fail_at_batch: int | None = None

    def write(self, rows: list[dict], batch_seq: int) -> None:
        if self.fail_at_batch is not None and batch_seq >= self.fail_at_batch:
            raise RuntimeError("simulated sink failure")
        self.batches.append(rows)

    def close(self) -> None:
        return None

    @property
    def all_rows(self) -> list[dict]:
        return [row for batch in self.batches for row in batch]


def _upload_one(client: TestClient, admin: dict, name: str, data: bytes) -> str:
    """上传并返回 queued 任务 ID（不再触发真实派发）。"""
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    init = auth_post(
        client,
        f"/api/v1/projects/{project_id}/uploads/init",
        json={"original_name": name, "total_size": len(data)},
    )
    upload_id = init.json()["upload_id"]
    put = client.put(
        f"/api/v1/uploads/{upload_id}/parts/1",
        content=data,
        headers={"Content-Type": "application/octet-stream", "X-CSRF-Token": "skip"},
    )
    # CSRF 由 admin client 的 cookie 携带
    if put.status_code != 204:
        from app.tests.integration.conftest import csrf_header

        put = client.put(
            f"/api/v1/uploads/{upload_id}/parts/1",
            content=data,
            headers={"Content-Type": "application/octet-stream", **csrf_header(client)},
        )
        assert put.status_code == 204, put.text
    complete = auth_post(client, f"/api/v1/uploads/{upload_id}/complete", json={"parts": [1]})
    assert complete.status_code == 201, complete.text
    file_id = complete.json()["files"][0]["id"]
    tasks = client.get(f"/api/v1/projects/{project_id}/tasks").json()["items"]
    return next(t["id"] for t in tasks if t["log_file_id"] == file_id)


def test_event_id_deterministic_and_position_sensitive() -> None:
    from app.ingestion.batching import make_event_id

    base = dict(
        source_id="s1", file_generation="0", byte_start=0, byte_end=10, parser_version="1"
    )
    a = make_event_id(**base)
    assert a == make_event_id(**base)
    assert a != make_event_id(**{**base, "byte_start": 1})
    assert a != make_event_id(**{**base, "parser_version": "2"})
    assert len(a) == 64


def test_batch_buffer_thresholds() -> None:
    from app.ingestion.batching import BatchBuffer

    buffer = BatchBuffer(max_events=3, max_bytes=10**9)
    assert buffer.add({"message": "a"}) is False
    assert buffer.add({"message": "b"}) is False
    assert buffer.add({"message": "c"}) is True
    rows = buffer.take()
    assert len(rows) == 3 and len(buffer) == 0


def test_execute_ingestion_writes_events_and_checkpoint(
    client: TestClient, admin: dict
) -> None:
    from uuid import UUID

    from sqlalchemy import select

    from app.models import TaskCheckpoint

    task_id = _upload_one(client, admin, "run.log", CONTENT.encode())
    sink = FakeSink()
    summary = execute_ingestion(task_id, sink=sink, max_batch_events=2)
    assert summary["status"] == "succeeded"
    assert summary["events_written"] == 4
    assert summary["parse_errors"] == 0

    rows = sink.all_rows
    assert len({r["event_id"] for r in rows}) == 4  # 事件 ID 唯一
    # 多行堆栈合并为一个事件（line 3-5）
    stack_rows = [r for r in rows if "IllegalStateException" in r["message"]]
    assert len(stack_rows) == 1
    assert stack_rows[0]["exception_type"] == "java.lang.IllegalStateException"

    with session_scope() as db:
        checkpoint = db.execute(
            select(TaskCheckpoint).where(TaskCheckpoint.task_id == UUID(task_id))
        ).scalar_one()
        assert checkpoint.committed_offset > 0

    # 文件与任务状态（经 API 验证更贴近真实路径）
    detail = client.get(f"/api/v1/tasks/{task_id}").json()
    assert detail["status"] == "succeeded"
    # 末尾换行不属于任何事件，bytes_processed 停在最后一个事件结尾
    encoded = CONTENT.encode()
    expected_offset = len(encoded) - (1 if encoded.endswith(b"\n") else 0)
    assert detail["bytes_processed"] == expected_offset


def test_resume_from_checkpoint_without_duplicates(client: TestClient, admin: dict) -> None:
    task_id = _upload_one(client, admin, "resume.log", CONTENT.encode())

    failing = FakeSink(fail_at_batch=2)
    try:
        execute_ingestion(task_id, sink=failing, max_batch_events=2)
    except IngestionRetryableError:
        pass
    else:
        raise AssertionError("应触发可重试失败")

    # 任务回退 queued，checkpoint 保留第一批
    detail = client.get(f"/api/v1/tasks/{task_id}").json()
    assert detail["status"] == "queued"
    first_batch_rows = failing.all_rows
    assert len(first_batch_rows) == 2

    resumed = FakeSink()
    summary = execute_ingestion(task_id, sink=resumed, max_batch_events=2)
    assert summary["status"] == "succeeded"
    # 重放前缀不重写：第一批内容不会再次出现在新 sink
    resumed_ids = {r["event_id"] for r in resumed.all_rows}
    first_ids = {r["event_id"] for r in first_batch_rows}
    assert resumed_ids.isdisjoint(first_ids)
    # 合计恰好覆盖全部事件
    assert len(first_ids | resumed_ids) == 4


def test_cancel_midway_keeps_partial(client: TestClient, admin: dict) -> None:
    task_id = _upload_one(client, admin, "cancel.log", CONTENT.encode())
    sink = FakeSink()

    calls = {"n": 0}

    def cancel_after_first_batch() -> bool:
        calls["n"] += 1
        return calls["n"] > 1  # 第一批写入后取消

    summary = execute_ingestion(
        task_id, sink=sink, max_batch_events=2, cancel_check=cancel_after_first_batch
    )
    assert summary["status"] == "cancelled"
    detail = client.get(f"/api/v1/tasks/{task_id}").json()
    assert detail["status"] == "cancelled"
    assert detail["bytes_processed"] < len(CONTENT.encode())

    # 取消后可重试跑完
    resumed = FakeSink()
    final = execute_ingestion(task_id, sink=resumed, max_batch_events=2)
    assert final["status"] == "succeeded"


def test_terminal_task_skipped(client: TestClient, admin: dict) -> None:
    task_id = _upload_one(client, admin, "done.log", CONTENT.encode())
    sink = FakeSink()
    execute_ingestion(task_id, sink=sink)
    summary = execute_ingestion(task_id, sink=sink)
    assert summary.get("skipped") is True


def test_sse_progress_stream_terminal(client: TestClient, admin: dict) -> None:
    task_id = _upload_one(client, admin, "sse.log", CONTENT.encode())
    execute_ingestion(task_id, sink=FakeSink())
    with client.stream("GET", f"/api/v1/tasks/{task_id}/events") as resp:
        assert resp.status_code == 200
        body = b"".join(resp.iter_bytes())
    text = body.decode("utf-8")
    assert "event: progress" in text
    compact = text.replace(" ", "")
    assert '"status":"succeeded"' in compact
    # 终态后立即关闭：只有一个 progress 事件
    assert text.count("event: progress") == 1


def test_gen_testdata_deterministic(tmp_path) -> None:  # type: ignore[no-untyped-def]
    import subprocess
    import sys

    out1 = tmp_path / "a.log"
    out2 = tmp_path / "b.log"
    for out in (out1, out2):
        subprocess.run(
            [sys.executable, "tools/gen_testdata.py", "--size-mb", "1", "--output", str(out),
             "--seed", "7"],
            check=True,
            capture_output=True,
            cwd=".",
        )
    h1 = hashlib.sha256(out1.read_bytes()).hexdigest()
    h2 = hashlib.sha256(out2.read_bytes()).hexdigest()
    assert h1 == h2
    assert out1.stat().st_size >= 1024 * 1024

    # 生成内容可被流水线解析
    from app.ingestion.pipeline import FileEventPipeline

    events = list(FileEventPipeline(chunk_size=64 * 1024).iter_events(out1))
    assert len(events) > 50
    parsed = sum(1 for e in events if e.event.parse_status == "parsed")
    assert parsed / len(events) > 0.9
