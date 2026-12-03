"""规则 CRUD 与数据源管理端点集成测试（缺口补齐 A1/A2/A3）。"""

from __future__ import annotations

import io

from fastapi.testclient import TestClient

from app.tests.integration.conftest import (
    auth_delete,
    auth_patch,
    auth_post,
    csrf_header,
)


def _create_rule(client: TestClient, name: str = "e2e-rule") -> dict:  # type: ignore[no-untyped-def]
    resp = auth_post(
        client,
        "/api/v1/detection-rules",
        json={"name": name, "match_type": "keyword", "pattern": "OOM", "severity": "critical"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _upload_file(client: TestClient, project_id: str, name: str, content: bytes) -> dict:  # type: ignore[no-untyped-def]
    init = auth_post(
        client,
        f"/api/v1/projects/{project_id}/uploads/init",
        json={"original_name": name, "total_size": len(content)},
    )
    assert init.status_code == 201, init.text
    upload_id = init.json()["upload_id"]
    put = client.put(
        f"/api/v1/uploads/{upload_id}/parts/1",
        content=content,
        headers={"Content-Type": "application/octet-stream", **csrf_header(client)},
    )
    assert put.status_code == 204, put.text
    done = auth_post(client, f"/api/v1/uploads/{upload_id}/complete", json={"parts": [1]})
    assert done.status_code == 201, done.text
    return done.json()["files"][0]


def test_global_rule_crud_by_admin(client: TestClient, admin: dict) -> None:
    rule = _create_rule(client, "crud-rule-a")
    rule_id = rule["id"]

    detail = client.get(f"/api/v1/detection-rules/{rule_id}")
    assert detail.status_code == 200
    assert detail.json()["enabled"] is True
    assert detail.json()["version"] == 1

    updated = auth_patch(
        client,
        f"/api/v1/detection-rules/{rule_id}",
        json={"pattern": "OutOfMemory", "enabled": False},
    )
    assert updated.status_code == 200
    body = updated.json()
    assert body["pattern"] == "OutOfMemory"
    assert body["enabled"] is False
    assert body["version"] == 2  # pattern 变更 → version+1

    deleted = auth_delete(client, f"/api/v1/detection-rules/{rule_id}")
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/detection-rules/{rule_id}").status_code == 404


def test_project_rule_crud_by_project_admin(
    client: TestClient, admin: dict, make_user, make_member, make_project, make_client  # type: ignore[no-untyped-def]
) -> None:
    project_id = make_project("规则项目")["id"]
    make_user("prule-padmin@test.local")
    make_member(project_id, "prule-padmin@test.local", role="project_admin")
    padmin = make_client()
    padmin.post(
        "/api/v1/auth/login",
        json={"email": "prule-padmin@test.local", "password": "User-pass-1234"},
    )

    created = auth_post(
        padmin,
        f"/api/v1/projects/{project_id}/detection-rules",
        json={"name": "proj-rule", "match_type": "level", "pattern": "ERROR", "severity": "high"},
    )
    assert created.status_code == 201, created.text
    listing = padmin.get(f"/api/v1/projects/{project_id}/detection-rules").json()
    assert any(r["name"] == "proj-rule" for r in listing)

    # 同名重复 → 409
    dup = auth_post(
        padmin,
        f"/api/v1/projects/{project_id}/detection-rules",
        json={"name": "proj-rule", "match_type": "level", "pattern": "ERROR", "severity": "high"},
    )
    assert dup.status_code == 409

    # 禁用后不再命中（analyze_events 只读 enabled=1）
    disabled = auth_patch(
        padmin,
        f"/api/v1/projects/{project_id}/detection-rules/{created.json()['id']}",
        json={"enabled": False},
    )
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False


def test_global_rule_denied_for_non_admin(
    client: TestClient, admin: dict, make_user, make_member, make_project, make_client  # type: ignore[no-untyped-def]
) -> None:
    make_user("prule-viewer@test.local")
    viewer = make_client()
    viewer.post(
        "/api/v1/auth/login",
        json={"email": "prule-viewer@test.local", "password": "User-pass-1234"},
    )
    assert viewer.get("/api/v1/detection-rules").status_code == 403
    denied_create = viewer.post(
        "/api/v1/detection-rules",
        json={"name": "x", "match_type": "level", "pattern": "ERROR", "severity": "high"},
        headers={"X-CSRF-Token": "x"},
    )
    assert denied_create.status_code == 403


def test_source_detail_update_delete(
    client: TestClient, admin: dict
) -> None:  # type: ignore[no-untyped-def]
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    file_row = _upload_file(client, project_id, "src-test.log", b"line\n")
    source_id = file_row["source_id"]

    detail = client.get(f"/api/v1/sources/{source_id}")
    assert detail.status_code == 200
    assert detail.json()["name"] == "src-test.log"
    assert detail.json()["source_type"] == "upload"

    updated = auth_patch(
        client,
        f"/api/v1/sources/{source_id}",
        json={"name": "renamed-src.log"},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "renamed-src.log"

    # 有日志文件的源：删除被拒（409，原始证据不可隐式删除）
    blocked = auth_delete(client, f"/api/v1/sources/{source_id}")
    assert blocked.status_code == 409

    # 空源（init 创建、未上传文件）可删
    empty_init = auth_post(
        client,
        f"/api/v1/projects/{project_id}/uploads/init",
        json={"original_name": "empty-src.log", "total_size": 0},
    )
    empty_source_id = empty_init.json()["source_id"]
    empty_delete = auth_delete(client, f"/api/v1/sources/{empty_source_id}")
    assert empty_delete.status_code == 204


def test_watch_start_stop_for_directory_source(
    client: TestClient, admin: dict, tmp_path  # type: ignore[no-untyped-def]
) -> None:
    import zipfile

    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    root = tmp_path / "watch-logs"
    root.mkdir()

    # 登记 allowlist
    allow = auth_post(client, "/api/v1/admin/scan-allowlist", json={"path": str(root)})
    assert allow.status_code == 201

    # 建目录源（含 watch 所需类型）
    created = auth_post(
        client,
        f"/api/v1/projects/{project_id}/sources",
        json={"name": "watch-src", "path": str(root), "pattern": "*.log"},
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["id"]

    # stop → disabled；start → active
    stopped = auth_post(client, f"/api/v1/sources/{source_id}/watch/stop")
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "disabled"
    started = auth_post(client, f"/api/v1/sources/{source_id}/watch/start")
    assert started.status_code == 200
    assert started.json()["status"] == "active"

    # 非目录源 watch → 422
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("a.log", b"x\n")
    upload = _upload_file(client, project_id, "plain.zip", buf.getvalue())
    upload_source = None
    files = client.get(f"/api/v1/projects/{project_id}/files").json()["items"]
    for f in files:
        if f["id"] == upload["id"]:
            upload_source = f["source_id"]
    watch = auth_post(client, f"/api/v1/sources/{upload_source}/watch/stop")
    assert watch.status_code == 422


def _upload_file(client: TestClient, project_id: str, name: str, content: bytes) -> dict:  # type: ignore[no-untyped-def]
    init = auth_post(
        client,
        f"/api/v1/projects/{project_id}/uploads/init",
        json={"original_name": name, "total_size": len(content)},
    )
    assert init.status_code == 201, init.text
    upload_id = init.json()["upload_id"]
    put = client.put(
        f"/api/v1/uploads/{upload_id}/parts/1",
        content=content,
        headers={"Content-Type": "application/octet-stream", **csrf_header(client)},
    )
    assert put.status_code == 204, put.text
    done = auth_post(client, f"/api/v1/uploads/{upload_id}/complete", json={"parts": [1]})
    assert done.status_code == 201, done.text
    return done.json()["files"][0]
