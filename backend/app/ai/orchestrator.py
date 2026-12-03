"""AI 分析编排：外发预览、显式授权、Provider 调用、schema/证据校验、落库。

安全链路（API_AI_SPEC.md §5/§8）：
- 全局开关（LOGMIND_AI_CLOUD_ENABLED，默认 False）+ Provider enabled + 项目策略三层门禁；
- 本地 Provider（ollama）不受云端开关限制；
- 每次云端调用前必须 preview + confirmed=true；
- 输出 JSON 校验失败可一次受限修复请求，仍失败标记 invalid_output；
- 伪造证据 ID 直接丢弃引用并记录。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.context_builder import build_evidence_context, render_context_block
from app.ai.providers import build_provider
from app.ai.redaction import RedactionEngine
from app.ai.schemas import (
    PROMPT_VERSION,
    parse_model_output,
    validate_evidence_refs,
)
from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.models import AiAnalysis, AiProviderConfig, Project
from app.models.ai import AnalysisStatus

logger = logging.getLogger(__name__)

# Fernet 加密（密钥来自 LOGMIND_SECRET_KEY 派生；密钥本身绝不返回前端）
_FERNET: Any | None = None


def _fernet() -> Any:
    global _FERNET
    if _FERNET is None:
        import base64

        from cryptography.fernet import Fernet

        from app.core.config import get_settings

        secret = get_settings().secret_key
        key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())
        _FERNET = Fernet(key)
    return _FERNET


def encrypt_api_key(plain: str) -> str:
    if not plain:
        return ""
    return _fernet().encrypt(plain.encode()).decode()


def decrypt_api_key(cipher: str) -> str:
    if not cipher:
        return ""
    return _fernet().decrypt(cipher.encode()).decode()


@dataclass
class EvidenceBundle:
    events: list[dict[str, Any]]
    redacted_block: str
    evidence_index: dict[str, str]
    redaction_mapping: dict[str, str]
    omitted_summary: str


def build_evidence_bundle(events: list[dict[str, Any]]) -> EvidenceBundle:
    """证据 → 去重/预算 → 脱敏 → 渲染（外发预览展示此结果）。"""
    context = build_evidence_context(events)
    engine = RedactionEngine()
    redacted_block = render_context_block(context)
    result = engine.redact(redacted_block)
    return EvidenceBundle(
        events=context.events,
        redacted_block=result.text,
        evidence_index=context.evidence_index,
        redaction_mapping=result.mapping,
        omitted_summary=context.omitted_summary,
    )


def check_cloud_allowed(
    *, provider: AiProviderConfig, project: Project, settings: Settings
) -> None:
    """三层外发门禁：全局开关 → Provider 启用 → 项目策略。本地 Provider 豁免云端开关。"""
    is_local = bool(provider.is_local)
    if not is_local:
        if not settings.ai_cloud_enabled:
            raise AppError(ErrorCode.PERMISSION_DENIED, "云端 AI 外发已被全局关闭")
        if not provider.enabled:
            raise AppError(ErrorCode.PERMISSION_DENIED, "该 Provider 未启用")
    project_settings = project.ai_settings if isinstance(project.ai_settings, dict) else {}
    allowed = project_settings.get("cloud_enabled", False) or is_local
    if not allowed:
        raise AppError(
            ErrorCode.PERMISSION_DENIED,
            "项目未开启 AI 分析授权；请先查看外发预览并显式开启",
        )


def build_prompt(bundle: EvidenceBundle, question: str, scope_title: str) -> str:
    return (
        "你是日志分析助手。仅基于以下证据回答，区分事实(observations)与推断(hypotheses)，"
        "证据引用必须使用证据块中的方括号 event_id，不得编造。\n"
        f"分析范围: {scope_title}\n"
        f"用户问题: {question or '根因辅助分析'}\n"
        "证据（已脱敏）:\n"
        f"{bundle.redacted_block}\n"
        '输出 JSON（严格遵循 schema）：{"summary": str, "observations": [{"statement": str,'
        ' "evidence_refs": [str]}], "hypotheses": [{"statement": str, "confidence":'
        ' "low|medium|high", "reasoning": str, "evidence_refs": [str]}],'
        ' "alternative_causes": [str], "unknowns": [str], "recommendations":'
        ' [{"action": str, "reason": str, "risk": "low|medium|high"}]}'
    )


async def _call_provider(
    provider: AiProviderConfig, messages: list[dict[str, str]]
) -> tuple[str, int, int]:
    from app.ai.ssrf import validate_provider_base_url

    validate_provider_base_url(provider.base_url, is_local=bool(provider.is_local))
    impl = build_provider(
        provider.provider_type,
        decrypt_api_key(provider.api_key_encrypted),
        provider.base_url,
    )
    response = await impl.generate(
        messages=messages,
        model=provider.model,
        max_tokens=provider.max_tokens,
        timeout_seconds=float(provider.timeout_seconds),
    )
    return response.text, response.token_input, response.token_output


def run_analysis(
    db: Session,
    *,
    project: Project,
    provider_config: AiProviderConfig,
    analysis_type: str,
    incident_id: UUID | None,
    anomaly_group_id: UUID | None,
    events: list[dict[str, Any]],
    question: str,
    user_id: UUID,
    confirmed: bool,
    settings: Settings,
) -> AiAnalysis:
    """执行一次分析（同步入口；内部跑 asyncio provider 调用）。"""
    if not confirmed:
        raise AppError(ErrorCode.VALIDATION_ERROR, "缺少显式授权（confirmed=true）")
    check_cloud_allowed(provider=provider_config, project=project, settings=settings)

    bundle = build_evidence_bundle(events)
    evidence_ids = set(bundle.evidence_index.keys())
    prompt = build_prompt(
        bundle,
        question,
        f"incident={incident_id}" if incident_id else f"group={anomaly_group_id}",
    )

    analysis = AiAnalysis(
        project_id=project.id,
        incident_id=incident_id,
        anomaly_group_id=anomaly_group_id,
        analysis_type=analysis_type,
        provider=provider_config.name,
        model=provider_config.model,
        prompt_version=PROMPT_VERSION,
        redaction_policy_version=bundle_redaction_version(),
        evidence_event_ids_json=list(evidence_ids),
        result_json={"preview": True, "redacted_block_chars": len(bundle.redacted_block)},
        chat_json=[],
        status=AnalysisStatus.RUNNING,
        created_by=user_id,
    )
    db.add(analysis)
    db.commit()

    allowed_ids = evidence_ids
    try:
        text, tin, tout = asyncio.run(
            _call_provider(provider_config, [{"role": "user", "content": prompt}])
        )
        try:
            result = parse_model_output(text)
        except AppError:
            # 一次受限修复请求
            repair_prompt = (
                f"{prompt}\n\n你上次的输出不是合法 JSON 或不符合 schema，"
                "请仅输出符合 schema 的 JSON，不要任何额外文本。"
            )
            text, tin2, tout2 = asyncio.run(
                _call_provider(provider_config, [{"role": "user", "content": repair_prompt}])
            )
            tin += tin2
            tout += tout2
            result = parse_model_output(text)  # 仍失败 → 抛出，标记 invalid_output
        result, dropped = validate_evidence_refs(result, allowed_ids)
        analysis.status = AnalysisStatus.SUCCEEDED
        analysis.token_input = tin
        analysis.token_output = tout
        analysis.result_json = {
            **result.model_dump(),
            "dropped_evidence_refs": dropped,
            "omitted_summary": bundle.omitted_summary,
            "redaction_mapping": bundle.redaction_mapping,
        }
    except AppError as exc:
        if exc.code.value == "VALIDATION_ERROR":
            analysis.status = AnalysisStatus.INVALID_OUTPUT
        else:
            analysis.status = AnalysisStatus.FAILED
        analysis.error_code = exc.code.value
        analysis.error_message = exc.message[:500]
    except Exception as exc:  # 网络/超时/HTTP 错误
        logger.warning("ai provider call failed: %s", type(exc).__name__)
        analysis.status = AnalysisStatus.FAILED
        analysis.error_code = "PROVIDER_ERROR"
        analysis.error_message = f"{type(exc).__name__}（详情见服务端日志）"
    db.commit()
    db.refresh(analysis)
    return analysis


def bundle_redaction_version() -> str:
    from app.ai.redaction import REDACTION_POLICY_VERSION

    return REDACTION_POLICY_VERSION


MAX_FOLLOWUP_RESULT_CHARS = 6000
MAX_FOLLOWUP_HISTORY_TURNS = 6  # 保留最近 N 轮问答
MAX_FOLLOWUP_QUESTION_CHARS = 2000


def build_followup_messages(analysis: AiAnalysis, question: str) -> list[dict[str, str]]:
    """对话式追问：基于已有分析结果构造消息（不重新发送全部证据）。

    上下文预算：分析结果截断至 6k 字符；历史只保留最近 6 轮，
    且每条回答截断至 2k 字符（最早的先丢，保证问题本身不被挤掉）。
    """
    result_summary = json.dumps(
        {k: v for k, v in (analysis.result_json or {}).items() if k != "redaction_mapping"},
        ensure_ascii=False,
    )[:MAX_FOLLOWUP_RESULT_CHARS]
    messages: list[dict[str, str]] = [
        {"role": "system", "content": "你是日志分析助手，基于已有分析结果回答追问。"},
        {"role": "user", "content": f"之前的分析结果：{result_summary}"},
    ]
    history = list(analysis.chat_json or [])[-MAX_FOLLOWUP_HISTORY_TURNS:]
    for turn in history:
        if not isinstance(turn, dict):
            continue
        q = str(turn.get("question", ""))[:MAX_FOLLOWUP_QUESTION_CHARS]
        a = str(turn.get("answer", ""))[:MAX_FOLLOWUP_QUESTION_CHARS]
        if q:
            messages.append({"role": "user", "content": q})
        if a:
            messages.append({"role": "assistant", "content": a})
    messages.append({"role": "user", "content": question[:MAX_FOLLOWUP_QUESTION_CHARS]})
    return messages
