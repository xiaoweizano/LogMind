"""AI 结构化输出 schema 与证据校验（API_AI_SPEC.md §7）。"""

from __future__ import annotations

from pydantic import BaseModel, Field, ValidationError

from app.core.errors import AppError, ErrorCode

PROMPT_VERSION = "1"


class Observation(BaseModel):
    statement: str
    evidence_refs: list[str] = Field(default_factory=list)


class Hypothesis(BaseModel):
    statement: str
    confidence: str = Field(pattern="^(low|medium|high)$")
    reasoning: str = ""
    evidence_refs: list[str] = Field(default_factory=list)


class Recommendation(BaseModel):
    action: str
    reason: str = ""
    risk: str = Field(default="low", pattern="^(low|medium|high)$")


class AnalysisResultSchema(BaseModel):
    summary: str
    observations: list[Observation] = Field(default_factory=list)
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    alternative_causes: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    recommendations: list[Recommendation] = Field(default_factory=list)


def parse_model_output(text: str) -> AnalysisResultSchema:
    """解析模型 JSON 输出；格式非法抛 VALIDATION_ERROR（调用方标记 invalid_output）。"""
    import json

    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("```")[1]
        if cleaned.startswith("json"):
            cleaned = cleaned[4:]
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise AppError(ErrorCode.VALIDATION_ERROR, "AI 输出不是合法 JSON") from exc
    try:
        return AnalysisResultSchema.model_validate(payload)
    except ValidationError as exc:
        detail = exc.errors()[:3]
        raise AppError(ErrorCode.VALIDATION_ERROR, f"AI 输出不符合 schema: {detail}") from exc


def validate_evidence_refs(
    result: AnalysisResultSchema, allowed_ids: set[str]
) -> tuple[AnalysisResultSchema, list[str]]:
    """校验证据引用：不存在的 ID 直接丢弃引用并记录（模型伪造证据 → 丢弃，不展示）。"""
    dropped: list[str] = []

    def _clean(refs: list[str]) -> list[str]:
        out = []
        for ref in refs:
            if ref in allowed_ids:
                out.append(ref)
            else:
                dropped.append(ref)
        return out

    for obs in result.observations:
        obs.evidence_refs = _clean(obs.evidence_refs)
    for hyp in result.hypotheses:
        hyp.evidence_refs = _clean(hyp.evidence_refs)
    return result, dropped
