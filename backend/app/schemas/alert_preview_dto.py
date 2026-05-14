"""DTOs for realtime alert previews.

These schemas are not SQLAlchemy ORM models and are never persisted.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from app.schemas.metric_result_dto import MetricResultDTO


class AlertPreviewRuleDTO(BaseModel):
    rule_code: str
    rule_name: str | None = None
    rule_level: str
    direction: str
    p1_threshold: float | None = None
    p0_threshold: float | None = None
    threshold_unit: str | None = None
    aggregation_hierarchy: str | None = None


class AlertPreviewSuppressionDTO(BaseModel):
    suppressed: bool = False
    suppressed_by_preview_id: str | None = None
    independent_child_note: str | None = None


class AlertPreviewDTO(BaseModel):
    preview_id: str
    preview_batch_id: str
    would_generate_alert: bool
    level: str
    match_reason: str
    metric_result: MetricResultDTO
    rule: AlertPreviewRuleDTO | None = None
    reason_text: str
    threshold_text: str
    reason_struct: dict[str, Any]
    suppression: AlertPreviewSuppressionDTO
