"""上传服务：分块接收、合并、去重、压缩包安全展开、文件与任务落库。"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.ingestion import archive as archive_mod
from app.ingestion.file_identity import stat_identity
from app.models import (
    DataSource,
    FileGeneration,
    IngestionTask,
    LogFile,
    Project,
    UploadSession,
    User,
)
from app.models.enums import (
    DataSourceType,
    FileStatus,
    UploadStatus,
)
from app.services.audit.service import write_audit
from app.services.tasks.service import create_ingestion_task, project_usage_bytes
from app.storage.raw_files import RawFileStore, sanitize_display_name

logger = logging.getLogger(__name__)

MAX_PART_NUMBER = 100_000


def init_upload(
    db: Session,
    *,
    project: Project,
    original_name: str,
    total_size: int,
    user: User,
    settings: Settings,
    store: RawFileStore,
) -> UploadSession:
    name = sanitize_display_name(original_name)
    if not name or name == "unnamed":
        raise AppError(ErrorCode.VALIDATION_ERROR, "文件名无效")
    if total_size < 0 or total_size > settings.max_upload_size_bytes:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            f"文件大小超出上限（{settings.max_upload_size_bytes} 字节）",
        )
    usage = project_usage_bytes(db, project.id)
    if usage + total_size > settings.project_storage_quota_bytes:
        raise AppError(ErrorCode.CONFLICT, "项目存储配额不足")

    source = DataSource(
        project_id=project.id,
        name=name,
        source_type=DataSourceType.UPLOAD,
        created_by=user.id,
    )
    db.add(source)
    db.flush()
    session = UploadSession(
        project_id=project.id,
        source_id=source.id,
        original_name=name,
        total_size=total_size,
        part_size=settings.upload_part_size_bytes,
        received_parts="[]",
        status=UploadStatus.PENDING,
        created_by=user.id,
    )
    db.add(session)
    db.flush()
    write_audit(
        db,
        action="upload.initialized",
        actor_user_id=user.id,
        project_id=project.id,
        resource_type="upload_session",
        resource_id=str(session.id),
        ip_address=None,
        metadata={"name": name, "total_size": total_size},
    )
    db.commit()
    return session


async def save_part(
    db: Session,
    *,
    session: UploadSession,
    part_number: int,
    stream,
    store: RawFileStore,
    max_part_bytes: int,
) -> int:
    """流式写入分块到暂存目录（async 请求体流）；返回已写字节数。"""
    if session.status != UploadStatus.PENDING:
        raise AppError(ErrorCode.CONFLICT, "上传会话已完成或失效")
    if part_number < 1 or part_number > MAX_PART_NUMBER:
        raise AppError(ErrorCode.VALIDATION_ERROR, "分块编号超出范围")
    part_path = None
    written = 0
    try:
        part_path = store.part_path(str(session.id), part_number)
        with open(part_path, "wb") as dst:
            async for chunk in stream:
                written += len(chunk)
                if written > max_part_bytes:
                    raise AppError(ErrorCode.VALIDATION_ERROR, "分块超过大小限制")
                dst.write(chunk)
    except BaseException:
        if part_path is not None:
            part_path.unlink(missing_ok=True)
        raise
    received = json.loads(session.received_parts) if session.received_parts else []
    if part_number not in received:
        received.append(part_number)
    session.received_parts = json.dumps(sorted(received))
    db.commit()
    return written


def complete_upload(
    db: Session,
    *,
    session: UploadSession,
    ordered_parts: list[int],
    user: User,
    settings: Settings,
    store: RawFileStore,
) -> tuple[list[LogFile], bool]:
    """合并分块 → 去重/解压 → 生成 log_file 与导入任务。

    返回 (本次产生的文件列表, 是否命中去重)。
    """
    if session.status != UploadStatus.PENDING:
        raise AppError(ErrorCode.CONFLICT, "上传会话已完成或失效")
    if not ordered_parts or len(set(ordered_parts)) != len(ordered_parts):
        raise AppError(ErrorCode.VALIDATION_ERROR, "分块列表无效")
    received = set(json.loads(session.received_parts) if session.received_parts else [])
    missing = [p for p in ordered_parts if p not in received]
    if missing:
        raise AppError(ErrorCode.CONFLICT, f"分块缺失: {missing[:5]}")

    staging_dir = store.upload_session_dir(str(session.id))
    merged = staging_dir / "merged.bin"
    sha256 = hashlib.sha256()
    size = 0
    with open(merged, "wb") as dst:
        for part_number in ordered_parts:
            with store.part_path(str(session.id), part_number).open("rb") as src:
                while True:
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    sha256.update(chunk)
                    size += len(chunk)
                    dst.write(chunk)
    digest = sha256.hexdigest()

    if session.total_size and size != session.total_size:
        merged.unlink(missing_ok=True)
        raise AppError(
            ErrorCode.CONFLICT,
            f"文件大小与会话声明不一致（声明 {session.total_size}，实际 {size}）",
        )

    # 项目级去重：同项目同 sha256 视为重复上传（ACCEPTANCE §2）
    existing = db.execute(
        select(LogFile).where(
            LogFile.project_id == session.project_id, LogFile.sha256 == digest
        )
    ).scalars().first()
    files: list[LogFile] = []
    duplicate = existing is not None
    if existing is not None:
        logger.info("duplicate upload detected, sha256=%s -> file %s", digest, existing.id)
        files.append(existing)
    created_tasks: list[IngestionTask] = []
    if existing is None:
        files, created_tasks = _ingest_merged(
            db,
            session=session,
            merged=merged,
            digest=digest,
            size=size,
            user=user,
            settings=settings,
            store=store,
        )

    session.status = UploadStatus.COMPLETED
    session.completed_at = datetime.now(UTC)
    write_audit(
        db,
        action="upload.completed",
        actor_user_id=user.id,
        project_id=session.project_id,
        resource_type="upload_session",
        resource_id=str(session.id),
        metadata={
            "sha256": digest,
            "size": size,
            "duplicate": duplicate,
            "files": [str(f.id) for f in files],
        },
    )
    store.remove_upload_session(str(session.id))
    db.commit()
    from app.services.tasks.service import dispatch_ingestion

    for task in created_tasks:
        dispatch_ingestion(task)
    return files, duplicate


def _ingest_merged(
    db: Session,
    *,
    session: UploadSession,
    merged: Path,
    digest: str,
    size: int,
    user: User,
    settings: Settings,
    store: RawFileStore,
) -> tuple[list[LogFile], list[IngestionTask]]:
    source = db.get(DataSource, session.source_id)
    assert source is not None
    results: list[LogFile] = []

    def persist_one(
        src_path: Path, display_name: str, status: FileStatus
    ) -> LogFile:
        log_file = LogFile(
            project_id=session.project_id,
            source_id=source.id,
            original_name=sanitize_display_name(display_name),
            storage_key="",  # move 后回填
            size_bytes=0,
            sha256=digest if status != FileStatus.ARCHIVED else digest,
            status=status,
            created_by=user.id,
        )
        db.add(log_file)
        db.flush()
        target = store.move_into_store(src_path, str(session.project_id), str(log_file.id))
        relative = target.resolve().relative_to(store.base_dir.resolve()).as_posix()
        log_file.storage_key = relative
        log_file.size_bytes = target.stat().st_size
        identity = stat_identity(target)
        db.add(
            FileGeneration(
                log_file_id=log_file.id,
                identity_key=identity.identity_key,
                device_id=identity.device_id,
                inode=identity.inode,
                size_bytes=identity.size_bytes,
                mtime_ns=identity.mtime_ns,
                generation=0,
                status="active",
            )
        )
        db.flush()
        return log_file

    created_tasks: list[IngestionTask] = []

    def make_task(log_file: LogFile) -> None:
        created_tasks.append(create_ingestion_task(db, log_file=log_file, user=user))

    head = archive_mod.read_head(merged)
    kind = archive_mod.detect_archive(session.original_name, head)
    if kind == "zip":
        members = archive_mod.extract_zip(
            merged,
            staging_dir_for(store, str(session.id), "extract"),
            max_members=settings.max_archive_members,
            max_total_bytes=settings.max_archive_total_bytes,
            max_member_bytes=settings.max_archive_member_bytes,
            max_ratio=settings.max_archive_ratio,
        )
        archive_row = persist_one(merged, session.original_name, FileStatus.ARCHIVED)
        results.append(archive_row)
        for member in members:
            member_file = persist_one(member.path, member.member_name, FileStatus.IMPORTING)
            results.append(member_file)
            make_task(member_file)
    elif kind == "gzip":
        member = archive_mod.extract_gzip(
            merged,
            staging_dir_for(store, str(session.id), "extract"),
            max_total_bytes=settings.max_archive_total_bytes,
            max_ratio=settings.max_archive_ratio,
        )
        archive_row = persist_one(merged, session.original_name, FileStatus.ARCHIVED)
        results.append(archive_row)
        decompressed_name = (
            session.original_name[:-3] if session.original_name.lower().endswith(".gz")
            else f"{session.original_name}.out"
        )
        member_file = persist_one(member.path, decompressed_name, FileStatus.IMPORTING)
        results.append(member_file)
        make_task(member_file)
    elif kind == "targz":
        members = archive_mod.extract_targz(
            merged,
            staging_dir_for(store, str(session.id), "extract"),
            max_members=settings.max_archive_members,
            max_total_bytes=settings.max_archive_total_bytes,
            max_member_bytes=settings.max_archive_member_bytes,
            max_ratio=settings.max_archive_ratio,
        )
        archive_row = persist_one(merged, session.original_name, FileStatus.ARCHIVED)
        results.append(archive_row)
        for member in members:
            member_file = persist_one(member.path, member.member_name, FileStatus.IMPORTING)
            results.append(member_file)
            make_task(member_file)
    else:
        log_file = persist_one(merged, session.original_name, FileStatus.IMPORTING)
        results.append(log_file)
        make_task(log_file)
    return results, created_tasks


def staging_dir_for(store: RawFileStore, upload_id: str, sub: str) -> Path:
    d = store.staging_dir / upload_id / sub
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_upload_session(db: Session, upload_id: UUID) -> UploadSession | None:
    return db.get(UploadSession, upload_id)


def delete_log_file(db: Session, *, log_file: LogFile, user: User, store: RawFileStore) -> None:
    """删除文件及其关联记录（generations/tasks）；原始文件一并删除并留审计。"""
    from sqlalchemy import delete

    db.execute(delete(FileGeneration).where(FileGeneration.log_file_id == log_file.id))
    db.execute(delete(IngestionTask).where(IngestionTask.log_file_id == log_file.id))
    store.delete_file(log_file.storage_key)
    db.delete(log_file)
    write_audit(
        db,
        action="file.deleted",
        actor_user_id=user.id,
        project_id=log_file.project_id,
        resource_type="log_file",
        resource_id=str(log_file.id),
        metadata={"name": log_file.original_name, "sha256": log_file.sha256},
    )
    db.commit()


def list_project_files(
    db: Session, project_id: UUID, *, limit: int, offset: int
) -> tuple[list[LogFile], int]:
    total = db.execute(
        select(func.count()).select_from(LogFile).where(LogFile.project_id == project_id)
    ).scalar_one()
    stmt = (
        select(LogFile)
        .where(LogFile.project_id == project_id)
        .order_by(LogFile.created_at.desc(), LogFile.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(db.execute(stmt).scalars()), total


def get_log_file(db: Session, file_id: UUID) -> LogFile | None:
    return db.get(LogFile, file_id)
