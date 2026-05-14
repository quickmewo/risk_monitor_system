"""DTOs for logical metric result previews.

These schemas are not SQLAlchemy ORM models and are never persisted.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class MetricResultDTO(BaseModel):
    object_type: str
    object_code: str
    metric_code: str
    stat_date: str
    granularity: str
    country: str
    scene: str
    os: str
    customer_group: str
    app_id: str
    channel: str
    aggregation_level: str
    current_value: float | None
    baseline_value: float | None = None
    delta_value: float | None = None
    delta_ratio: float | None = None
    baseline_code: str | None = None
    sample_count: int | None = None
    extra_json: dict[str, Any]
