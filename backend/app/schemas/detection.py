"""异常组与 Incident schema。"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel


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
