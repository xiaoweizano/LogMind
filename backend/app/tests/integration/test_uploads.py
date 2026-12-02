"""上传、文件与导入任务集成测试（Phase 3 / ACCEPTANCE §2 文件导入）。"""

from __future__ import annotations

import gzip
import hashlib
import io
import zipfile

from fastapi.testclient import TestClient

from app.tests.integration.conftest import (
    auth_delete,
    auth_post,
    auth_put,
)

PART_SIZE = 8 * 1024 * 1024


def _upload_bytes(
    client: TestClient,
    project_id: str,
    name: str,
    data: bytes,
    *,
    part_size: int = PART_SIZE,
) -> tuple[object, bytes]:
    """完整上传流程：init → parts → complete。返回 (complete 响应, 数据)。"""
    init = auth_post(
        client,
        f"/api/v1/projects/{project_id}/uploads/init",
        json={"original_name": name, "total_size": len(data)},
    )
    assert init.status_code == 201, init.text
    session = init.json()
    upload_id = session["upload_id"]
    parts = [data[i : i + part_size] for i in range(0, len(data), part_size)] or [b""]
    for idx, chunk in enumerate(parts, start=1):
        put = auth_put(client, f"/api/v1/uploads/{upload_id}/parts/{idx}", chunk)
        assert put.status_code == 204, put.text
    complete = auth_post(
        client,
        f"/api/v1/uploads/{upload_id}/complete",
        json={"parts": list(range(1, len(parts) + 1))},
    )
    return complete, data


def test_upload_full_flow_creates_file_and_task(client: TestClient, admin: dict) -> None:
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    data = b"2026-12-02 INFO hello world\n" * 1000

    complete, data = _upload_bytes(client, project_id, "app-run-01.log", data)
    assert complete.status_code == 201, complete.text
    body = complete.json()
    assert body["duplicate"] is False
    assert len(body["files"]) == 1
    log_file = body["files"][0]
    assert log_file["status"] == "importing"
    assert log_file["sha256"] == hashlib.sha256(data).hexdigest()

    listing = client.get(f"/api/v1/projects/{project_id}/files")
    assert listing.status_code == 200
    assert listing.json()["total"] == 1

    tasks = client.get(f"/api/v1/projects/{project_id}/tasks")
    assert tasks.status_code == 200
    assert tasks.json()["total"] == 1
    assert tasks.json()["items"][0]["status"] == "queued"
    assert tasks.json()["items"][0]["bytes_total"] == len(data)


def test_duplicate_upload_is_deduplicated(client: TestClient, admin: dict) -> None:
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    data = b"same content line\n" * 500

    first, _ = _upload_bytes(client, project_id, "first.log", data)
    assert first.status_code == 201
    second, _ = _upload_bytes(client, project_id, "second.log", data)
    assert second.status_code == 201
    assert second.json()["duplicate"] is True

    listing = client.get(f"/api/v1/projects/{project_id}/files")
    # 去重策略：复用已有文件，不新增记录
    assert listing.json()["total"] == 1


def test_special_filename_is_sanitized_and_safe(client: TestClient, admin: dict) -> None:
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    complete, _ = _upload_bytes(client, project_id, "..\\..\\evil name<>|.log", b"x\n")
    assert complete.status_code == 201
    stored_name = complete.json()["files"][0]["original_name"]
    assert ".." not in stored_name
    assert "\\" not in stored_name


def test_part_missing_and_size_mismatch_rejected(client: TestClient, admin: dict) -> None:
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    init = auth_post(
        client,
        f"/api/v1/projects/{project_id}/uploads/init",
        json={"original_name": "a.log", "total_size": 100},
    )
    upload_id = init.json()["upload_id"]
    put = auth_put(client, f"/api/v1/uploads/{upload_id}/parts/1", b"only 11 bytes")
    assert put.status_code == 204
    complete = auth_post(
        client, f"/api/v1/uploads/{upload_id}/complete", json={"parts": [1]}
    )
    assert complete.status_code == 409  # 大小与声明不一致


def test_viewer_cannot_upload_but_can_list(
    client: TestClient, admin: dict, make_user, make_member, make_client  # type: ignore[no-untyped-def]
) -> None:
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    make_user("v-upload@test.local")
    make_member(project_id, "v-upload@test.local", role="viewer")
    viewer = make_client()
    assert (
        viewer.post(
            "/api/v1/auth/login",
            json={"email": "v-upload@test.local", "password": "User-pass-1234"},
        ).status_code
        == 200
    )
    denied = viewer.post(
        f"/api/v1/projects/{project_id}/uploads/init",
        json={"original_name": "x.log", "total_size": 1},
    )
    assert denied.status_code == 403
    assert viewer.get(f"/api/v1/projects/{project_id}/files").status_code == 200


def test_cross_project_upload_session_hidden(
    client: TestClient, admin: dict, make_project, make_client  # type: ignore[no-untyped-def]
) -> None:
    project_id = make_project("上传隔离")["id"]
    init = auth_post(
        client,
        f"/api/v1/projects/{project_id}/uploads/init",
        json={"original_name": "secret.log", "total_size": 5},
    )
    upload_id = init.json()["upload_id"]

    # 另一个项目的成员视角
    other = make_client()
    other.post(
        "/api/v1/auth/login", json={"email": "x@test.local", "password": "Whatever-pass-1"}
    )
    # 未授权用户直接访问上传会话 → 404
    fresh = make_client()
    resp = fresh.get(f"/api/v1/uploads/{upload_id}")
    assert resp.status_code in (401, 404)


def _make_zip(entries: dict[str, bytes], compress=zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compress) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_zip_upload_extracts_members(client: TestClient, admin: dict) -> None:
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    payload = _make_zip({"logs/a.log": b"line-a\n" * 10, "logs/b.txt": b"line-b\n" * 10})
    complete, _ = _upload_bytes(client, project_id, "bundle.zip", payload)
    assert complete.status_code == 201
    files = complete.json()["files"]
    # 归档本体（archived）+ 2 个成员（importing）
    assert len(files) == 3
    statuses = {f["status"] for f in files}
    assert statuses == {"archived", "importing"}
    tasks = client.get(f"/api/v1/projects/{project_id}/tasks")
    assert tasks.json()["total"] == 2


def test_zip_slip_rejected(client: TestClient, admin: dict) -> None:
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    evil = _make_zip({"../escape.txt": b"boom\n"})
    complete, _ = _upload_bytes(client, project_id, "evil.zip", evil)
    assert complete.status_code == 422
    assert "不安全" in complete.json()["error"]["message"]


def test_zip_absolute_path_rejected(client: TestClient, admin: dict) -> None:
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    evil = _make_zip({"/etc/passwd.log": b"boom\n"})
    complete, _ = _upload_bytes(client, project_id, "evil2.zip", evil)
    assert complete.status_code == 422


def test_zip_bomb_ratio_rejected(client: TestClient, admin: dict) -> None:
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    # 高可压缩内容 → 压缩比远超 max_archive_ratio(200)
    bomb = _make_zip({"zero.log": b"0" * (2 * 1024 * 1024)})
    complete, _ = _upload_bytes(client, project_id, "bomb.zip", bomb)
    assert complete.status_code == 422
    assert "压缩比" in complete.json()["error"]["message"]


def test_gzip_upload_decompresses(client: TestClient, admin: dict) -> None:
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    inner = b"2026-12-02 ERROR gzip test\n" * 100
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb") as gz:
        gz.write(inner)
    complete, _ = _upload_bytes(client, project_id, "app.log.gz", buf.getvalue())
    assert complete.status_code == 201
    files = complete.json()["files"]
    assert len(files) == 2  # 归档 + 解压产物
    decompressed = next(f for f in files if f["status"] == "importing")
    assert decompressed["original_name"].endswith(".log")


def test_task_cancel_and_retry(client: TestClient, admin: dict) -> None:
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    complete, _ = _upload_bytes(client, project_id, "cancel-me.log", b"line\n" * 10)
    file_id = complete.json()["files"][0]["id"]
    tasks = client.get(f"/api/v1/projects/{project_id}/tasks").json()["items"]
    task_id = next(t["id"] for t in tasks if t["log_file_id"] == file_id)

    cancelled = auth_post(client, f"/api/v1/tasks/{task_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    # 取消后允许重试 → 生成新的 queued 任务
    retried = auth_post(client, f"/api/v1/tasks/{task_id}/retry")
    assert retried.status_code == 201
    assert retried.json()["status"] == "queued"
    assert retried.json()["id"] != task_id

    # 成功状态不允许取消
    detail = retried.json()["id"]
    from sqlalchemy import update

    from app.db.postgres import session_scope
    from app.models import IngestionTask
    from app.models.enums import TaskStatus as TS

    with session_scope() as db:
        db.execute(
            update(IngestionTask)
            .where(IngestionTask.id == detail)
            .values(status=TS.SUCCEEDED)
        )
    deny = auth_post(client, f"/api/v1/tasks/{detail}/cancel")
    assert deny.status_code == 409


def test_file_delete_requires_project_admin(
    client: TestClient, admin: dict, make_user, make_member, make_client  # type: ignore[no-untyped-def]
) -> None:
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    complete, _ = _upload_bytes(client, project_id, "deletable.log", b"x\n")
    file_id = complete.json()["files"][0]["id"]

    make_user("analyst-del@test.local")
    make_member(project_id, "analyst-del@test.local", role="analyst")
    analyst = make_client()
    analyst.post(
        "/api/v1/auth/login",
        json={"email": "analyst-del@test.local", "password": "User-pass-1234"},
    )
    assert (
        analyst.delete(f"/api/v1/files/{file_id}", headers={"X-CSRF-Token": "x"}).status_code
        == 403
    )

    assert auth_delete(client, f"/api/v1/files/{file_id}").status_code == 204
    assert client.get(f"/api/v1/files/{file_id}").status_code == 404


def test_quota_enforced(client: TestClient, admin: dict, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from app.core.config import get_settings

    monkeypatch.setenv("LOGMIND_PROJECT_STORAGE_QUOTA_BYTES", "1000")
    get_settings.cache_clear()
    try:
        me = client.get("/api/v1/auth/me").json()
        project_id = me["memberships"][0]["project_id"]
        resp = auth_post(
            client,
            f"/api/v1/projects/{project_id}/uploads/init",
            json={"original_name": "big.log", "total_size": 5000},
        )
        assert resp.status_code == 409
        assert "配额" in resp.json()["error"]["message"]
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
