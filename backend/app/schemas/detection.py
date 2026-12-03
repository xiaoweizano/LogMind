"""异常组与 Incident schema。"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class AnomalyGroupOut(BaseModel):
    id: UUID
    project_id: UUID
    fingerprint: str
    title: str
    severity: str
    status: str
    first_seen_at: datetime
    last_seen_at: datetime
    occurrence_count: int
    detector_type: str
    sample_event_ids: list[Any]


class IncidentOut(BaseModel):
    id: UUID
    project_id: UUID
    title: str
    severity: str
    status: str
    first_seen_at: datetime
    last_seen_at: datetime
    summary: str


class IncidentEventOut(BaseModel):
    anomaly_group_id: UUID
    relation_type: str
    relation_reason: str
    confidence_label: str


class StatusUpdateRequest(BaseModel):
    status: str


class RuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    match_type: str = Field(pattern="^(level|keyword|exception)$")
    pattern: str = Field(min_length=1, max_length=500)
    severity: str = Field(pattern="^(info|low|medium|high|critical)$")


class RuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    pattern: str | None = Field(default=None, min_length=1, max_length=500)
    severity: str | None = Field(default=None, pattern="^(info|low|medium|high|critical)$")
    enabled: bool | None = None


class RuleOut(BaseModel):
    id: UUID
    project_id: UUID | None
    name: str
    match_type: str
    pattern: str
    severity: str
    enabled: bool
    version: int
