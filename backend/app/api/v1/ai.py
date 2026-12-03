"""AI API：Provider 管理（admin，密钥不回传）、项目策略、分析预览/执行、追问、用量。"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.ai.orchestrator import (
    build_evidence_bundle,
    build_followup_messages,
    check_cloud_allowed,
    encrypt_api_key,
    run_analysis,
)
from app.api.v1.auth import client_ip
from app.api.v1.logs import get_log_store
from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorCode
from app.core.permissions import (
    CurrentUser,
    DbSession,
    ProjectContext,
    SystemAdmin,
    check_project_access,
    require_project_role,
)
from app.models import AiAnalysis, AiProviderConfig, Project
from app.models.ai import AnalysisStatus, ProviderTypeEnum
from app.models.enums import ProjectRole
from app.services.audit.service import write_audit

router = APIRouter(tags=["ai"])

ProjectAnalystCtx = Annotated[
    ProjectContext, Depends(require_project_role(ProjectRole.ANALYST))
]
ProjectAdminCtx = Annotated[
    ProjectContext, Depends(require_project_role(ProjectRole.PROJECT_ADMIN))
]


# ---- Provider 管理（System Admin） ----

class ProviderUpsertRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    provider_type: str
    base_url: str = ""
    api_key: str = ""  # 写入后不回传
    model: str = Field(min_length=1, max_length=100)
    enabled: bool = False
    max_tokens: int = Field(default=2000, ge=100, le=32000)
    timeout_seconds: int = Field(default=60, ge=5, le=600)


def _provider_out(p: AiProviderConfig) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "name": p.name,
        "provider_type": p.provider_type,
        "base_url": p.base_url,
        "model": p.model,
        "enabled": bool(p.enabled),
        "is_local": bool(p.is_local),
        "max_tokens": p.max_tokens,
        "timeout_seconds": p.timeout_seconds,
        "api_key_set": bool(p.api_key_encrypted),
    }


@router.get("/admin/ai/providers")
def list_providers(admin: SystemAdmin, db: DbSession) -> list[dict[str, Any]]:
    from sqlalchemy import select

    rows = db.execute(select(AiProviderConfig)).scalars().all()
    return [_provider_out(p) for p in rows]


@router.put("/admin/ai/providers/{provider_id}")
def upsert_provider(
    provider_id: UUID,
    payload: ProviderUpsertRequest,
    admin: SystemAdmin,
    db: DbSession,
    request: Request,
) -> dict[str, Any]:
    allowed_types = (
        ProviderTypeEnum.ANTHROPIC,
        ProviderTypeEnum.OPENAI_COMPATIBLE,
        ProviderTypeEnum.OLLAMA,
    )
    if payload.provider_type not in allowed_types:
        raise AppError(ErrorCode.VALIDATION_ERROR, "不支持的 Provider 类型")
    provider = db.get(AiProviderConfig, provider_id)
    if provider is None:
        provider = AiProviderConfig(name=payload.name, provider_type=payload.provider_type)
        db.add(provider)
    provider.name = payload.name
    provider.provider_type = payload.provider_type
    provider.base_url = payload.base_url
    provider.model = payload.model
    provider.enabled = int(payload.enabled)
    provider.max_tokens = payload.max_tokens
    provider.timeout_seconds = payload.timeout_seconds
    provider.is_local = int(payload.provider_type == ProviderTypeEnum.OLLAMA)
    if payload.api_key:
        provider.api_key_encrypted = encrypt_api_key(payload.api_key)
    # SSRF 防护（API_AI_SPEC.md §4）：注册时校验 endpoint
    from app.ai.ssrf import validate_provider_base_url

    validate_provider_base_url(
        provider.base_url,
        is_local=bool(provider.is_local),
    )
    write_audit(
        db,
        action="ai_provider.updated",
        actor_user_id=admin.id,
        resource_type="ai_provider",
        resource_id=str(provider.id),
        ip_address=client_ip(request),
        metadata={"name": provider.name, "enabled": bool(provider.enabled)},
    )
    db.commit()
    return _provider_out(provider)


# ---- 项目策略（Project Admin） ----

def _project_ai_settings(project: Project) -> dict[str, Any]:
    return project.ai_settings if isinstance(project.ai_settings, dict) else {}


@router.get("/projects/{project_id}/ai-policy")
def get_ai_policy(ctx: ProjectAdminCtx) -> dict[str, Any]:
    return _project_ai_settings(ctx.project)


class AiPolicyRequest(BaseModel):
    cloud_enabled: bool


@router.put("/projects/{project_id}/ai-policy")
def put_ai_policy(
    project_id: UUID,
    payload: AiPolicyRequest,
    ctx: ProjectAdminCtx,
    request: Request,
    db: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    if payload.cloud_enabled and not settings.ai_cloud_enabled:
        raise AppError(
            ErrorCode.PERMISSION_DENIED,
            "云端 AI 全局开关未启用，项目策略不能越过系统级限制",
        )
    project = ctx.project
    project.ai_settings = {"cloud_enabled": payload.cloud_enabled}
    write_audit(
        db,
        action="project.ai_policy_changed",
        actor_user_id=ctx.user.id,
        project_id=project.id,
        resource_type="project",
        resource_id=str(project.id),
        ip_address=client_ip(request),
        metadata={"cloud_enabled": payload.cloud_enabled},
    )
    db.commit()
    return _project_ai_settings(project)


# ---- 分析：预览 / 执行 / 查询 / 追问 ----

class AnalysisRequest(BaseModel):
    provider_id: UUID
    analysis_type: str = Field(default="incident_rca")
    incident_id: UUID | None = None
    anomaly_group_id: UUID | None = None
    question: str = Field(default="", max_length=2000)
    confirmed: bool = False  # 外发显式授权


def _load_evidence_for(
    db: DbSession, store: Any, *, incident_id: UUID | None, anomaly_group_id: UUID | None,
    project_id: UUID,
) -> list[dict[str, Any]]:
    """从异常组/Incident 采样事件（事件正文从 LogStore 读取）。"""
    from sqlalchemy import select

    from app.models import AnomalyGroup, IncidentEvent

    sample_ids: list[str] = []
    if incident_id is not None:
        relations = db.execute(
            select(IncidentEvent).where(IncidentEvent.incident_id == incident_id)
        ).scalars().all()
        group_ids = [r.anomaly_group_id for r in relations]
        if group_ids:
            groups = db.execute(
                select(AnomalyGroup).where(AnomalyGroup.id.in_(group_ids))
            ).scalars().all()
            for g in groups:
                sample_ids.extend(str(s) for s in (g.sample_event_ids or []))
    elif anomaly_group_id is not None:
        group = db.get(AnomalyGroup, anomaly_group_id)
        if group is None:
            raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
        sample_ids.extend(str(s) for s in (group.sample_event_ids or []))
    else:
        raise AppError(ErrorCode.VALIDATION_ERROR, "需要 incident_id 或 anomaly_group_id")

    events: list[dict[str, Any]] = []
    for event_id in sample_ids[:30]:
        event = store.get_event(str(project_id), event_id)
        if event is not None:
            events.append(event)
    return events


@router.post("/projects/{project_id}/ai-analyses/preview")
def preview_analysis(
    project_id: UUID,
    payload: AnalysisRequest,
    ctx: ProjectAnalystCtx,
    db: DbSession,
    store: LogStoreDep,
) -> dict[str, Any]:
    """外发预览：返回将发送的脱敏证据摘要与映射，不调用任何 Provider。"""
    events = _load_evidence_for(
        db, store, incident_id=payload.incident_id,
        anomaly_group_id=payload.anomaly_group_id, project_id=project_id,
    )
    bundle = build_evidence_bundle(events)
    provider = db.get(AiProviderConfig, payload.provider_id)
    cloud_allowed: bool | None = None
    if provider is not None:
        try:
            check_cloud_allowed(
                provider=provider, project=ctx.project, settings=get_settings()
            )
            cloud_allowed = True
        except AppError:
            cloud_allowed = False
    return {
        "evidence_count": len(bundle.events),
        "evidence_index": bundle.evidence_index,
        "redacted_preview": bundle.redacted_block[:4000],
        "redaction_mapping": bundle.redaction_mapping,
        "omitted_summary": bundle.omitted_summary,
        "cloud_allowed": cloud_allowed,
        "provider_is_local": bool(provider.is_local) if provider else None,
    }


LogStoreDep = Annotated[Any, Depends(get_log_store)]


@router.post("/projects/{project_id}/ai-analyses", response_model=dict)
def create_analysis(
    project_id: UUID,
    payload: AnalysisRequest,
    ctx: ProjectAnalystCtx,
    request: Request,
    db: DbSession,
    store: LogStoreDep,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    provider = db.get(AiProviderConfig, payload.provider_id)
    if provider is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Provider 不存在")
    events = _load_evidence_for(
        db, store, incident_id=payload.incident_id,
        anomaly_group_id=payload.anomaly_group_id, project_id=project_id,
    )
    analysis = run_analysis(
        db,
        project=ctx.project,
        provider_config=provider,
        analysis_type=payload.analysis_type,
        incident_id=payload.incident_id,
        anomaly_group_id=payload.anomaly_group_id,
        events=events,
        question=payload.question,
        user_id=ctx.user.id,
        confirmed=payload.confirmed,
        settings=settings,
    )
    write_audit(
        db,
        action="ai_analysis.created",
        actor_user_id=ctx.user.id,
        project_id=project_id,
        resource_type="ai_analysis",
        resource_id=str(analysis.id),
        ip_address=client_ip(request),
        metadata={"provider": provider.name, "status": analysis.status},
    )
    db.commit()
    return _analysis_out(analysis)


def _analysis_out(a: AiAnalysis) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "project_id": str(a.project_id),
        "analysis_type": a.analysis_type,
        "provider": a.provider,
        "model": a.model,
        "prompt_version": a.prompt_version,
        "redaction_policy_version": a.redaction_policy_version,
        "status": a.status,
        "result": a.result_json,
        "chat": list(a.chat_json or []),
        "token_input": a.token_input,
        "token_output": a.token_output,
        "estimated_cost": float(a.estimated_cost) if a.estimated_cost is not None else None,
        "error_code": a.error_code,
        "error_message": a.error_message,
        "created_at": a.created_at.isoformat(),
    }


def _analysis_or_404(db: DbSession, user: CurrentUser, analysis_id: UUID) -> AiAnalysis:
    analysis = db.get(AiAnalysis, analysis_id)
    if analysis is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    check_project_access(db, user, analysis.project_id, ProjectRole.VIEWER)
    return analysis


@router.get("/ai-analyses/{analysis_id}")
def get_analysis(analysis_id: UUID, db: DbSession, user: CurrentUser) -> dict[str, Any]:
    return _analysis_out(_analysis_or_404(db, user, analysis_id))


@router.get("/ai-analyses/{analysis_id}/usage")
def get_analysis_usage(analysis_id: UUID, db: DbSession, user: CurrentUser) -> dict[str, Any]:
    analysis = _analysis_or_404(db, user, analysis_id)
    return {
        "token_input": analysis.token_input,
        "token_output": analysis.token_output,
        "estimated_cost": (
            float(analysis.estimated_cost) if analysis.estimated_cost is not None else None
        ),
        "provider": analysis.provider,
        "model": analysis.model,
    }


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


@router.post("/ai-analyses/{analysis_id}/chat")
def chat_with_analysis(
    analysis_id: UUID,
    payload: ChatRequest,
    db: DbSession,
    user: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """对话式追问：本地无 Provider 时不可用；云端需策略开启（复用门禁）。"""
    analysis = _analysis_or_404(db, user, analysis_id)
    from sqlalchemy import select

    provider = db.execute(
        select(AiProviderConfig).where(AiProviderConfig.name == analysis.provider)
    ).scalars().first()
    if provider is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "原 Provider 已删除")
    project = db.get(Project, analysis.project_id)
    assert project is not None
    check_cloud_allowed(provider=provider, project=project, settings=settings)

    from app.ai.orchestrator import _call_provider

    messages = build_followup_messages(analysis, payload.question)
    text, tin, tout = asyncio_run(_call_provider(provider, messages))
    analysis.chat_json = list(analysis.chat_json or []) + [
        {"question": payload.question, "answer": text}
    ]
    analysis.token_input += tin
    analysis.token_output += tout
    db.commit()
    return {"answer": text, "token_input": tin, "token_output": tout}


def asyncio_run(coro: Any) -> Any:
    import asyncio

    return asyncio.run(coro)


@router.post("/ai-analyses/{analysis_id}/cancel", response_model=dict)
def cancel_analysis(
    analysis_id: UUID,
    db: DbSession,
    user: CurrentUser,
) -> dict[str, Any]:
    analysis = _analysis_or_404(db, user, analysis_id)
    if analysis.status in (AnalysisStatus.PENDING, AnalysisStatus.RUNNING):
        analysis.status = AnalysisStatus.CANCELLED
        db.commit()
    return _analysis_out(analysis)
