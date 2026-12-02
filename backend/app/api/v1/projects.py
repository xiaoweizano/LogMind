"""项目与成员 API。权限：默认拒绝；非成员 404，角色不足 403。"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.api.v1.auth import client_ip
from app.core.permissions import (
    CurrentUser,
    DbSession,
    ProjectContext,
    SystemAdmin,
    require_project_role,
)
from app.models import User
from app.models.enums import ProjectRole
from app.schemas.audit import AuditOut
from app.schemas.common import Page, clamp_paging
from app.schemas.project import (
    MemberAdd,
    MemberOut,
    ProjectCreate,
    ProjectDetailOut,
    ProjectOut,
    ProjectUpdate,
)
from app.services.audit.service import query_audit
from app.services.projects import service as projects_service

router = APIRouter(prefix="/projects", tags=["projects"])

ProjectAdminCtx = Annotated[
    ProjectContext, Depends(require_project_role(ProjectRole.PROJECT_ADMIN))
]
ProjectViewerCtx = Annotated[
    ProjectContext, Depends(require_project_role(ProjectRole.VIEWER))
]


def _to_out(project) -> ProjectOut:  # type: ignore[no-untyped-def]
    return ProjectOut(
        id=project.id,
        name=project.name,
        description=project.description,
        status=project.status,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


def _detail_out(ctx: ProjectContext, db: DbSession) -> ProjectDetailOut:
    return ProjectDetailOut(
        **_to_out(ctx.project).model_dump(),
        my_role=ctx.role,
        member_count=projects_service.member_count(db, ctx.project.id),
    )


@router.get("", response_model=Page[ProjectOut])
def list_projects(
    db: DbSession,
    user: CurrentUser,
    limit: int = 50,
    offset: int = 0,
) -> Page[ProjectOut]:
    limit_n, offset_n = clamp_paging(limit, offset)
    projects, total = projects_service.list_projects(db, user=user, limit=limit_n, offset=offset_n)
    return Page(items=[_to_out(p) for p in projects], total=total, limit=limit_n, offset=offset_n)


@router.post("", response_model=ProjectDetailOut, status_code=201)
def create_new_project(
    payload: ProjectCreate,
    db: DbSession,
    admin: SystemAdmin,
    request: Request,
) -> ProjectDetailOut:
    project = projects_service.create_project(db, data=payload, actor=admin, ip=client_ip(request))
    ctx = ProjectContext(
        project=project, user=admin, role=ProjectRole.PROJECT_ADMIN, is_system_admin=True
    )
    return _detail_out(ctx, db)


@router.get("/{project_id}", response_model=ProjectDetailOut)
def get_project(ctx: ProjectViewerCtx, db: DbSession) -> ProjectDetailOut:
    return _detail_out(ctx, db)


@router.patch("/{project_id}", response_model=ProjectOut)
def patch_project(
    payload: ProjectUpdate,
    ctx: ProjectAdminCtx,
    db: DbSession,
    request: Request,
) -> ProjectOut:
    updated = projects_service.update_project(
        db, project=ctx.project, data=payload, actor=ctx.user, ip=client_ip(request)
    )
    return _to_out(updated)


@router.delete("/{project_id}", status_code=204)
def delete_one_project(
    ctx: ProjectViewerCtx,
    db: DbSession,
    request: Request,
    admin: SystemAdmin,
) -> None:
    # 删除项目是系统级操作（system admin）；ctx 保证存在性校验并对成员暴露一致语义
    projects_service.delete_project(db, project=ctx.project, actor=admin, ip=client_ip(request))


@router.get("/{project_id}/members", response_model=list[MemberOut])
def get_members(ctx: ProjectViewerCtx, db: DbSession) -> list[MemberOut]:
    rows = projects_service.list_members(db, project_id=ctx.project.id)
    return [
        MemberOut(
            user_id=user.id,
            email=user.email,
            display_name=user.display_name,
            role=member.role,
            added_at=member.added_at,
        )
        for member, user in rows
    ]


@router.post("/{project_id}/members", response_model=MemberOut, status_code=201)
def add_project_member(
    payload: MemberAdd,
    ctx: ProjectAdminCtx,
    db: DbSession,
    request: Request,
) -> MemberOut:
    membership = projects_service.add_member(
        db, project=ctx.project, data=payload, actor=ctx.user, ip=client_ip(request)
    )
    target_user = db.get(User, membership.user_id)
    assert target_user is not None  # add_member 已校验存在
    return MemberOut(
        user_id=target_user.id,
        email=target_user.email,
        display_name=target_user.display_name,
        role=membership.role,
        added_at=membership.added_at,
    )


@router.delete("/{project_id}/members/{user_id}", status_code=204)
def remove_project_member(
    user_id: UUID,
    ctx: ProjectAdminCtx,
    db: DbSession,
    request: Request,
) -> None:
    projects_service.remove_member(
        db, project=ctx.project, target_user_id=user_id, actor=ctx.user, ip=client_ip(request)
    )


@router.get("/{project_id}/audit-logs", response_model=Page[AuditOut])
def project_audit_logs(
    ctx: ProjectAdminCtx,
    db: DbSession,
    limit: int = 50,
    offset: int = 0,
) -> Page[AuditOut]:
    limit_n, offset_n = clamp_paging(limit, offset)
    entries, total = query_audit(db, project_id=ctx.project.id, limit=limit_n, offset=offset_n)
    return Page(
        items=[AuditOut.model_validate(e, from_attributes=True) for e in entries],
        total=total,
        limit=limit_n,
        offset=offset_n,
    )
