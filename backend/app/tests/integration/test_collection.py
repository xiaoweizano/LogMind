"""Phase 9 集成测试：allowlist 门禁、增量采集、rename/copy-truncate 轮转、恢复。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db.postgres import session_scope
from app.ingestion.directory import (
    DirectoryCollector,
    PathNotAllowedError,
    assert_path_allowed,
)
from app.tests.integration.conftest import auth_post


class RecordingSink:
    """记录写入的批次（可注入 DirectoryCollector）。"""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def write(self, rows: list[dict], batch_seq: int) -> None:
        self.rows.extend(rows)

    def close(self) -> None:
        return None


def test_path_allowlist_rejects_outside(tmp_path: Path) -> None:
    allowed = tmp_path / "logs"
    allowed.mkdir()
    outside = tmp_path / "other" / "x.log"
    with pytest.raises(PathNotAllowedError):
        assert_path_allowed(outside, [str(allowed)])
    assert assert_path_allowed(allowed / "a.log", [str(allowed)]) == (allowed / "a.log").resolve()


def _collector(
    db: Any,
    project_id: str,
    user_id: Any,
    root: Path,
    sink: RecordingSink,
    source_id: str | None = None,
) -> tuple[DirectoryCollector, Any]:
    """source_id 为空时创建新数据源；否则复用（模拟 scheduler 对同一源的持续采集）。"""
    import json as json_mod
    from uuid import UUID

    from app.models import DataSource

    if source_id is not None:
        source = db.get(
            DataSource, source_id if isinstance(source_id, UUID) else UUID(source_id)
        )
        assert source is not None
        return DirectoryCollector(
            db, source=source, sink=sink, allowlist=[str(root)]
        ), source
    source = DataSource(
        project_id=UUID(project_id),
        name="dir-src",
        source_type="directory",
        config_json=json_mod.dumps({"path": str(root), "pattern": "*.log"}),
        created_by=user_id,
    )
    db.add(source)
    db.flush()
    return DirectoryCollector(
        db, source=source, sink=sink, allowlist=[str(root)]
    ), source


def test_incremental_collection_and_resume(
    client: TestClient, admin: dict, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]

    from sqlalchemy import select

    from app.models import User

    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    root = tmp_path / "logs"
    root.mkdir()
    log = root / "app.log"
    log.write_text("2026-12-02 10:00:00 INFO first line\n", encoding="utf-8")

    sink = RecordingSink()
    with session_scope() as db:
        user = db.execute(
            select(User).where(User.email == "admin@test.local")
        ).scalar_one()
        collector, source = _collector(db, project_id, user.id, root, sink)
        r1 = collector.collect()
    assert r1[0].events_emitted == 1
    # Windows 文本模式写出 \r\n，按实际字节数断言
    assert r1[0].new_offset == log.stat().st_size
    assert sink.rows[0]["message"].endswith("first line")
    assert sink.rows[0]["parse_status"] == "parsed"

    # 无新增：不重复消费（复用同一数据源）
    with session_scope() as db:
        user = db.execute(select(User).where(User.email == "admin@test.local")).scalar_one()
        collector, _ = _collector(db, project_id, user.id, root, sink, source.id)
        r2 = collector.collect()
    assert r2[0].events_emitted == 0

    # 追加两行（最后一行不带换行 → 不消费）；二进制追加避免 Windows 文本翻译
    with open(log, "ab") as f:
        f.write(b"2026-12-02 10:01:00 ERROR second\n2026-12-02 10:02:00 partial")
    sink2 = RecordingSink()
    with session_scope() as db:
        user = db.execute(select(User).where(User.email == "admin@test.local")).scalar_one()
        collector, _ = _collector(db, project_id, user.id, root, sink2, source.id)
        r3 = collector.collect()
    assert r3[0].events_emitted == 1
    assert sink2.rows[0]["level"] == "ERROR"
    assert r3[0].new_offset < log.stat().st_size  # partial 行未消费


def test_rename_rotation_resets_offset(client: TestClient, admin: dict, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]

    from sqlalchemy import select

    from app.models import User

    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    root = tmp_path / "logs2"
    root.mkdir()
    log = root / "app.log"
    log.write_text("line one\n", encoding="utf-8")

    sink1 = RecordingSink()
    with session_scope() as db:
        user = db.execute(select(User).where(User.email == "admin@test.local")).scalar_one()
        collector, source = _collector(db, project_id, user.id, root, sink1)
        collector.collect()

    # rename 轮转：旧文件改名，新文件产生
    log.rename(root / "app.log.1")
    log.write_text("new file line\n", encoding="utf-8")
    sink2 = RecordingSink()
    with session_scope() as db:
        user = db.execute(select(User).where(User.email == "admin@test.local")).scalar_one()
        collector, _ = _collector(db, project_id, user.id, root, sink2, source.id)
        r = collector.collect()
    assert r[0].rotated is True
    assert r[0].generation == 1
    assert r[0].events_emitted == 1
    assert sink2.rows[0]["message"] == "new file line"


def test_copy_truncate_detected(client: TestClient, admin: dict, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]

    from sqlalchemy import select

    from app.models import User

    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    root = tmp_path / "logs3"
    root.mkdir()
    log = root / "app.log"
    log.write_text("a" * 200 + "\n", encoding="utf-8")

    sink1 = RecordingSink()
    with session_scope() as db:
        user = db.execute(select(User).where(User.email == "admin@test.local")).scalar_one()
        collector, source = _collector(db, project_id, user.id, root, sink1)
        collector.collect()

    # copy-truncate：同 inode 原地截断后写入新内容
    with open(log, "r+b") as f:
        f.truncate(0)
    log.write_text("fresh content\n", encoding="utf-8")
    sink2 = RecordingSink()
    with session_scope() as db:
        user = db.execute(select(User).where(User.email == "admin@test.local")).scalar_one()
        collector, _ = _collector(db, project_id, user.id, root, sink2, source.id)
        r = collector.collect()
    assert r[0].rotated is True
    assert r[0].generation == 1
    assert sink2.rows[0]["message"] == "fresh content"


def test_allowlist_api_and_source_creation(client: TestClient, admin: dict, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    root = tmp_path / "allowed"
    root.mkdir()

    added = auth_post(client, "/api/v1/admin/scan-allowlist", json={"path": str(root)})
    assert added.status_code == 201, added.text

    # allowlist 内：创建成功
    ok = auth_post(
        client,
        f"/api/v1/projects/{project_id}/sources",
        json={"name": "dir", "path": str(root), "pattern": "*.log"},
    )
    assert ok.status_code == 201, ok.text
    source_id = ok.json()["id"]

    # allowlist 外：拒绝
    outside = tmp_path / "secret"
    outside.mkdir()
    denied = auth_post(
        client,
        f"/api/v1/projects/{project_id}/sources",
        json={"name": "bad", "path": str(outside)},
    )
    assert denied.status_code == 403

    # 手动扫描（无 sink 网络依赖：Fake CH sink 由 clickhouse_events 构造——本机无 CH 会失败）
    # 这里直接断言 allowlist 列表与审计
    listing = client.get("/api/v1/admin/scan-allowlist").json()
    assert any(item["path"] == str(root.resolve()) for item in listing)
    audit = client.get("/api/v1/audit-logs", params={"action": "scan_allowlist"}).json()
    assert audit["total"] >= 1
    del source_id


def test_archive_rotation_collected_once(
    client: TestClient, admin: dict, tmp_path  # type: ignore[no-untyped-def]
) -> None:
    """轮转压缩归档（app.log.1.gz）：整体消费一次，重扫不重复。"""
    import gzip

    from sqlalchemy import select

    from app.models import User

    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    root = tmp_path / "archive-logs"
    root.mkdir()
    # 当前活动日志 + 已轮转压缩归档
    (root / "app.log").write_text("2026-12-03 10:00:00 INFO active\n", encoding="utf-8")
    with gzip.open(root / "app.log.1.gz", "wb") as gz:
        gz.write(b"2026-12-03 09:00:00 ERROR archived one\n"
                 b"2026-12-03 09:01:00 INFO archived two\n")

    sink = RecordingSink()
    with session_scope() as db:
        user = db.execute(select(User).where(User.email == "admin@test.local")).scalar_one()
        collector, source = _collector(db, project_id, user.id, root, sink)
        results = collector.collect()

    by_name = {r.file_name: r for r in results}
    assert "app.log.1.gz" in by_name
    archive_result = by_name["app.log.1.gz"]
    assert archive_result.events_emitted == 2
    archived_rows = [r for r in sink.rows if r["attributes"].get("archive") == "app.log.1.gz"]
    assert len(archived_rows) == 2
    assert any(r["level"] == "ERROR" for r in archived_rows)

    # 重扫：归档不可变 → 不再重复产出
    sink2 = RecordingSink()
    with session_scope() as db:
        user = db.execute(select(User).where(User.email == "admin@test.local")).scalar_one()
        collector, _ = _collector(db, project_id, user.id, root, sink2, source.id)
        results2 = collector.collect()
    r2 = {r.file_name: r for r in results2}["app.log.1.gz"]
    assert r2.events_emitted == 0
    assert not [r for r in sink2.rows if r["attributes"].get("archive")]


def test_archive_zip_bomb_guard(
    client: TestClient, admin: dict, tmp_path  # type: ignore[no-untyped-def]
) -> None:
    """归档采集复用压弹防护：压缩比超限的归档不产生事件。"""
    import zipfile

    from sqlalchemy import select

    from app.models import User

    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    root = tmp_path / "bomb-logs"
    root.mkdir()
    bomb = root / "app.log.bomb.zip"
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("huge.log", b"0" * (4 * 1024 * 1024))

    sink = RecordingSink()
    with session_scope() as db:
        user = db.execute(select(User).where(User.email == "admin@test.local")).scalar_one()
        collector, _ = _collector(db, project_id, user.id, root, sink)
        collector.collect()
    assert sink.rows == []  # 被拒绝，未产生事件


# ---- V1.1 扩展：文件 tail / Docker json-file / status 过滤 ----

def _make_tail_source(db: Any, project_id: str, user_id: Any, path: Path) -> Any:
    import json as json_mod
    from uuid import UUID

    from app.models import DataSource

    source = DataSource(
        project_id=UUID(project_id),
        name="tail-src",
        source_type="file_tail",
        config_json=json_mod.dumps({"path": str(path)}),
        created_by=user_id,
    )
    db.add(source)
    db.flush()
    return source


def test_file_tail_collects_single_file(
    client: TestClient, admin: dict, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy import select

    from app.models import User

    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    root = tmp_path / "tailroot"
    root.mkdir()
    (root / "ignored.log").write_text("2026-12-02 10:00:00 INFO not me\n", encoding="utf-8")
    target = root / "app.log"
    target.write_bytes(b"2026-12-02 10:00:00 INFO tail only\n")

    sink = RecordingSink()
    with session_scope() as db:
        user = db.execute(select(User).where(User.email == "admin@test.local")).scalar_one()
        source = _make_tail_source(db, project_id, user.id, target)
        collector = DirectoryCollector(db, source=source, sink=sink, allowlist=[str(root)])
        results = collector.collect()
    assert len(results) == 1
    assert results[0].events_emitted == 1
    assert sink.rows[0]["message"].endswith("tail only")
    assert sink.rows[0]["attributes"]["collector"] == "directory"


def test_docker_source_pipeline_and_status_filter(
    client: TestClient, admin: dict, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    """docker 源：采集事件；watch/stop 后 scheduler sweep 不再处理该源。"""
    import json as json_mod
    from uuid import UUID

    from sqlalchemy import select

    from app.ingestion.directory import sweep_collection_sources
    from app.models import DataSource, User

    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    root = tmp_path / "containers"
    container = root / "cafe01"
    container.mkdir(parents=True)
    logfile = container / "cafe01-json.log"
    logfile.write_bytes(
        json_mod.dumps({
            "log": "2026-12-02 10:00:00 ERROR boom\n", "stream": "stderr",
            "time": "2026-12-02T10:00:00Z",
        }).encode() + b"\n"
    )
    sink = RecordingSink()
    with session_scope() as db:
        user = db.execute(select(User).where(User.email == "admin@test.local")).scalar_one()
        source = DataSource(
            project_id=UUID(project_id), name="docker", source_type="docker_json_file",
            config_json=json_mod.dumps({"container_log_dir": str(root)}),
            created_by=user.id,
        )
        db.add(source)
        db.flush()
        source_id = source.id
    # 第一次 sweep：采集 1 条
    assert sweep_collection_sources(sink=sink, allowlist=[str(root)]) == 1
    assert len(sink.rows) == 1 and sink.rows[0]["level"] == "ERROR"
    assert sink.rows[0]["attributes"]["container"] == "cafe01"
    # 停用后 sweep 跳过
    with session_scope() as db:
        src = db.get(DataSource, source_id)
        src.status = "disabled"  # type: ignore[union-attr]
    assert sweep_collection_sources(sink=sink, allowlist=[str(root)]) == 0
    assert len(sink.rows) == 1


def test_create_docker_and_tail_sources_via_api(
    client: TestClient, admin: dict, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    root = tmp_path / "allowed2"
    root.mkdir()
    logfile = root / "a.log"
    logfile.write_bytes(b"x\n")
    auth_post(client, "/api/v1/admin/scan-allowlist", json={"path": str(root)})
    headers = {"X-CSRF-Token": client.cookies.get("logmind_csrf", "")}

    docker = client.post(
        f"/api/v1/projects/{project_id}/sources/docker",
        json={"name": "docker", "container_log_dir": str(root)}, headers=headers,
    )
    assert docker.status_code == 201, docker.text
    assert docker.json()["source_type"] == "docker_json_file"

    tail = client.post(
        f"/api/v1/projects/{project_id}/sources/tail",
        json={"name": "tail", "path": str(logfile)}, headers=headers,
    )
    assert tail.status_code == 201, tail.text
    assert tail.json()["source_type"] == "file_tail"

    # tail 目标不存在 → 422
    missing = client.post(
        f"/api/v1/projects/{project_id}/sources/tail",
        json={"name": "m", "path": str(root / "missing.log")}, headers=headers,
    )
    assert missing.status_code == 422

    # 类型不是 upload 即可启停（watch/stop 对 tail 生效）
    stopped = client.post(
        f"/api/v1/sources/{tail.json()['id']}/watch/stop", headers=headers
    )
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "disabled"


def test_cross_batch_multiline_continuation(
    client: TestClient, admin: dict, tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    """开启跨批续接后：第一批只留堆栈头，第二批的续行拼进同一事件。"""
    monkeypatch.setenv("LOGMIND_COLLECTION_CROSS_BATCH_MULTILINE", "1")
    from app.core.config import get_settings

    get_settings.cache_clear()

    from sqlalchemy import select

    from app.models import User

    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    root = tmp_path / "cross"
    root.mkdir()
    log = root / "app.log"
    # 第一批：异常头 + 一行续行（尚未闭合）
    log.write_bytes(
        b"2026-12-02 10:00:00 ERROR com.x.Svc: boom\n    at com.x.Svc.run(Svc.java:10)\n"
    )
    sink1 = RecordingSink()
    with session_scope() as db:
        user = db.execute(select(User).where(User.email == "admin@test.local")).scalar_one()
        collector, source = _collector(db, project_id, user.id, root, sink1)
        r1 = collector.collect()
    assert r1[0].events_emitted == 0  # 未闭合：不产出，暂存 pending
    # 第二批：续行 + 新事件起始
    with open(log, "ab") as f:
        f.write(b"    at com.x.Svc.main(Svc.java:20)\n2026-12-02 10:00:01 INFO next\n")
    sink2 = RecordingSink()
    with session_scope() as db:
        user = db.execute(select(User).where(User.email == "admin@test.local")).scalar_one()
        collector, _ = _collector(db, project_id, user.id, root, sink2, source.id)
        r2 = collector.collect()
    assert r2[0].events_emitted >= 1
    stack_msg = sink2.rows[0]["message"]
    assert "boom" in stack_msg and "Svc.java:20" in stack_msg  # 跨批拼接成同一事件
    # 恢复默认，避免影响其他用例
    monkeypatch.setenv("LOGMIND_COLLECTION_CROSS_BATCH_MULTILINE", "0")
    get_settings.cache_clear()
