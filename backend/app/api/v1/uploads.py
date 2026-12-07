"""分块上传与文件 API（Phase 3）。

分块上传主通道为 raw octet-stream PUT（流式落盘，不经内存聚合）。
"""

from __future__ import annotations

import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from app.core.errors import AppError, ErrorCode
from app.core.permissions import (
    CurrentUser,
    DbSession,
    ProjectContext,
    SettingsDep,
    check_project_access,
    require_project_role,
)
from app.models import LogFile, UploadSession
from app.models.enums import ProjectRole
from app.schemas.common import Page, clamp_paging
from app.schemas.files import (
    FileOut,
    UploadCompleteRequest,
    UploadCompleteResponse,
    UploadInitRequest,
    UploadStatusResponse,
)
from app.services.uploads import service as uploads_service
from app.storage.raw_files import RawFileStore

router = APIRouter(tags=["uploads"])

ProjectViewerCtx = Annotated[
    ProjectContext, Depends(require_project_role(ProjectRole.VIEWER))
]
ProjectAnalystCtx = Annotated[
    ProjectContext, Depends(require_project_role(ProjectRole.ANALYST))
]
ProjectAdminCtx = Annotated[
    ProjectContext, Depends(require_project_role(ProjectRole.PROJECT_ADMIN))
]


def get_store(settings: SettingsDep) -> RawFileStore:
    store = RawFileStore(settings.data_dir)
    store.ensure_layout()
    return store


StoreDep = Annotated[RawFileStore, Depends(get_store)]


def _file_out(f: LogFile) -> FileOut:
    return FileOut(
        id=f.id,
        project_id=f.project_id,
        source_id=f.source_id,
        original_name=f.original_name,
        size_bytes=f.size_bytes,
        sha256=f.sha256,
        status=f.status.value,
        created_at=f.created_at,
    )


def _session_response(session: UploadSession) -> UploadStatusResponse:
    return UploadStatusResponse(
        upload_id=session.id,
        source_id=session.source_id,
        status=session.status.value,
        original_name=session.original_name,
        total_size=session.total_size,
        part_size=session.part_size,
        received_parts=json.loads(session.received_parts) if session.received_parts else [],
        completed_at=session.completed_at,
    )


def _session_or_404(db: DbSession, upload_id: UUID) -> UploadSession:
    session = uploads_service.get_upload_session(db, upload_id)
    if session is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    return session


@router.post(
    "/projects/{project_id}/uploads/init",
    response_model=UploadStatusResponse,
    status_code=201,
)
def init_upload(
    payload: UploadInitRequest,
    ctx: ProjectAnalystCtx,
    db: DbSession,
    settings: SettingsDep,
    store: StoreDep,
) -> UploadStatusResponse:
    from app.core.disk_guard import require_free_space

    require_free_space(
        settings.data_dir,
        min_free_bytes=settings.min_free_disk_bytes,
        incoming_bytes=payload.total_size,
    )
    session = uploads_service.init_upload(
        db,
        project=ctx.project,
        original_name=payload.original_name,
        total_size=payload.total_size,
        user=ctx.user,
        settings=settings,
        store=store,
    )
    return _session_response(session)


@router.put("/uploads/{upload_id}/parts/{part_number}", status_code=204)
async def put_part(
    upload_id: UUID,
    part_number: int,
    request: Request,
    db: DbSession,
    user: CurrentUser,
    settings: SettingsDep,
    store: StoreDep,
) -> Response:
    session = _session_or_404(db, upload_id)
    check_project_access(db, user, session.project_id, ProjectRole.ANALYST)
    # 请求体为 application/octet-stream，流式写盘
    written = await uploads_service.save_part(
        db,
        session=session,
        part_number=part_number,
        stream=request.stream(),
        store=store,
        max_part_bytes=max(settings.upload_part_size_bytes, settings.max_upload_size_bytes),
    )
    return Response(status_code=204, headers={"X-Bytes-Written": str(written)})


@router.post(
    "/uploads/{upload_id}/complete",
    response_model=UploadCompleteResponse,
    status_code=201,
)
def complete_upload(
    upload_id: UUID,
    payload: UploadCompleteRequest,
    request: Request,
    db: DbSession,
    user: CurrentUser,
    settings: SettingsDep,
    store: StoreDep,
) -> UploadCompleteResponse:
    session = _session_or_404(db, upload_id)
    check_project_access(db, user, session.project_id, ProjectRole.ANALYST)
    files, duplicate = uploads_service.complete_upload(
        db,
        session=session,
        ordered_parts=payload.parts,
        user=user,
        settings=settings,
        store=store,
    )
    return UploadCompleteResponse(
        files=[_file_out(f) for f in files], duplicate=duplicate
    )


@router.get("/uploads/{upload_id}", response_model=UploadStatusResponse)
def upload_status(
    upload_id: UUID,
    db: DbSession,
    user: CurrentUser,
) -> UploadStatusResponse:
    session = _session_or_404(db, upload_id)
    check_project_access(db, user, session.project_id, ProjectRole.VIEWER)
    return _session_response(session)


@router.get("/projects/{project_id}/files", response_model=Page[FileOut])
def list_files(
    ctx: ProjectViewerCtx,
    db: DbSession,
    limit: int = 50,
    offset: int = 0,
) -> Page[FileOut]:
    limit_n, offset_n = clamp_paging(limit, offset)
    files, total = uploads_service.list_project_files(
        db, ctx.project.id, limit=limit_n, offset=offset_n
    )
    return Page(items=[_file_out(f) for f in files], total=total, limit=limit_n, offset=offset_n)


def _file_or_404(db: DbSession, file_id: UUID) -> LogFile:
    log_file = uploads_service.get_log_file(db, file_id)
    if log_file is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    return log_file


@router.get("/files/{file_id}", response_model=FileOut)
def get_file(file_id: UUID, db: DbSession, user: CurrentUser) -> FileOut:
    log_file = _file_or_404(db, file_id)
    check_project_access(db, user, log_file.project_id, ProjectRole.VIEWER)
    return _file_out(log_file)


@router.delete("/files/{file_id}", status_code=204)
def delete_file(
    file_id: UUID,
    request: Request,
    db: DbSession,
    user: CurrentUser,
    store: StoreDep,
) -> None:
    log_file = _file_or_404(db, file_id)
    check_project_access(db, user, log_file.project_id, ProjectRole.PROJECT_ADMIN)
    uploads_service.delete_log_file(db, log_file=log_file, user=user, store=store)
