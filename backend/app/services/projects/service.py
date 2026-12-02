"""项目与成员服务。事务边界：每个变更函数一次 commit。"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode
from app.models import Project, ProjectMember, User, Workspace
from app.models.enums import GlobalRole, ProjectRole, ProjectStatus, UserStatus
from app.schemas.project import MemberAdd, ProjectCreate, ProjectUpdate
from app.services.audit.service import write_audit
from app.services.auth.service import get_user_by_email

DEFAULT_WORKSPACE_NAME = "default"


def get_default_workspace(db: Session) -> Workspace:
    workspace = db.execute(
        select(Workspace).where(Workspace.name == DEFAULT_WORKSPACE_NAME)
    ).scalar_one_or_none()
    if workspace is None:
        # 迁移已播种默认工作区；此处兜底自愈，避免异常环境阻塞
        workspace = Workspace(name=DEFAULT_WORKSPACE_NAME)
        db.add(workspace)
        db.flush()
    return workspace


def create_project(
    db: Session, *, data: ProjectCreate, actor: User, ip: str | None
) -> Project:
    project = Project(
        workspace_id=get_default_workspace(db).id,
        name=data.name,
        description=data.description,
        created_by=actor.id,
        status=ProjectStatus.ACTIVE,
    )
    db.add(project)
    db.flush()
    db.add(ProjectMember(project_id=project.id, user_id=actor.id, role=ProjectRole.PROJECT_ADMIN))
    write_audit(
        db,
        action="project.created",
        actor_user_id=actor.id,
        project_id=project.id,
        resource_type="project",
        resource_id=str(project.id),
        ip_address=ip,
    )
    db.commit()
    return project


def update_project(
    db: Session,
    *,
    project: Project,
    data: ProjectUpdate,
    actor: User,
    ip: str | None,
) -> Project:
    changed = False
    if data.name is not None and data.name != project.name:
        project.name = data.name
        changed = True
    if data.description is not None and data.description != project.description:
        project.description = data.description
        changed = True
    if not changed:
        raise AppError(ErrorCode.VALIDATION_ERROR, "没有需要更新的字段")
    write_audit(
        db,
        action="project.updated",
        actor_user_id=actor.id,
        project_id=project.id,
        resource_type="project",
        resource_id=str(project.id),
        ip_address=ip,
    )
    db.commit()
    return project


def delete_project(db: Session, *, project: Project, actor: User, ip: str | None) -> None:
    """V1：删除项目行与成员关联；关联数据（文件/事件）删除工作流在 Phase 3+ 扩展。"""
    db.execute(delete(ProjectMember).where(ProjectMember.project_id == project.id))
    db.delete(project)
    write_audit(
        db,
        action="project.deleted",
        actor_user_id=actor.id,
        project_id=project.id,
        resource_type="project",
        resource_id=str(project.id),
        ip_address=ip,
    )
    db.commit()


def list_projects(db: Session, *, user: User, limit: int, offset: int) -> tuple[list[Project], int]:
    base = select(Project).where(Project.status == ProjectStatus.ACTIVE)
    count_stmt = select(func.count()).select_from(Project).where(
        Project.status == ProjectStatus.ACTIVE
    )
    if user.global_role != GlobalRole.SYSTEM_ADMIN:
        member_project_ids = select(ProjectMember.project_id).where(
            ProjectMember.user_id == user.id
        )
        base = base.where(Project.id.in_(member_project_ids))
        count_stmt = count_stmt.where(Project.id.in_(member_project_ids))
    total = db.execute(count_stmt).scalar_one()
    stmt = base.order_by(Project.created_at.desc(), Project.id.desc()).limit(limit).offset(offset)
    return list(db.execute(stmt).scalars()), total


def member_count(db: Session, project_id: UUID) -> int:
    return db.execute(
        select(func.count())
        .select_from(ProjectMember)
        .where(ProjectMember.project_id == project_id)
    ).scalar_one()


def get_membership(db: Session, *, project_id: UUID, user_id: UUID) -> ProjectMember | None:
    return db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == user_id
        )
    ).scalar_one_or_none()


def list_memberships(db: Session, *, user_id: UUID) -> list[tuple[ProjectMember, Project]]:
    rows = db.execute(
        select(ProjectMember, Project)
        .join(Project, Project.id == ProjectMember.project_id)
        .where(ProjectMember.user_id == user_id, Project.status == ProjectStatus.ACTIVE)
        .order_by(Project.name)
    ).all()
    return [(member, project) for member, project in rows]


def list_members(db: Session, *, project_id: UUID) -> list[tuple[ProjectMember, User]]:
    rows = db.execute(
        select(ProjectMember, User)
        .join(User, User.id == ProjectMember.user_id)
        .where(ProjectMember.project_id == project_id)
        .order_by(User.email)
    ).all()
    return [(member, user) for member, user in rows]


def add_member(
    db: Session, *, project: Project, data: MemberAdd, actor: User, ip: str | None
) -> ProjectMember:
    if data.user_id is not None:
        target = db.get(User, data.user_id)
    else:
        target = get_user_by_email(db, data.email or "")
    if target is None or target.status != UserStatus.ACTIVE:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "目标用户不存在或已被禁用")
    existing = get_membership(db, project_id=project.id, user_id=target.id)
    if existing is not None:
        raise AppError(ErrorCode.CONFLICT, "该用户已是项目成员")
    membership = ProjectMember(project_id=project.id, user_id=target.id, role=data.role)
    db.add(membership)
    db.flush()
    write_audit(
        db,
        action="member.added",
        actor_user_id=actor.id,
        project_id=project.id,
        resource_type="project_member",
        resource_id=str(target.id),
        ip_address=ip,
        metadata={"role": data.role.value, "email": target.email},
    )
    db.commit()
    return membership


def remove_member(
    db: Session, *, project: Project, target_user_id: UUID, actor: User, ip: str | None
) -> None:
    membership = get_membership(db, project_id=project.id, user_id=target_user_id)
    if membership is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "该用户不是项目成员")
    if membership.role == ProjectRole.PROJECT_ADMIN:
        admin_count = db.execute(
            select(func.count())
            .select_from(ProjectMember)
            .where(ProjectMember.project_id == project.id,
                   ProjectMember.role == ProjectRole.PROJECT_ADMIN)
        ).scalar_one()
        if admin_count <= 1:
            raise AppError(ErrorCode.CONFLICT, "项目至少保留一名项目管理员")
    db.delete(membership)
    db.flush()
    write_audit(
        db,
        action="member.removed",
        actor_user_id=actor.id,
        project_id=project.id,
        resource_type="project_member",
        resource_id=str(target_user_id),
        ip_address=ip,
    )
    db.commit()
