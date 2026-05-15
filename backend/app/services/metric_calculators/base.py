"""Base types for metric calculation.

These classes define the calculation layer boundary:
- rules declare how to judge a metric;
- calculators compute MetricResultDTO values;
- RuleEvaluator consumes DTO values and never computes baselines.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from app.schemas.metric_result_dto import MetricResultDTO


class CalculationStatus(str, Enum):
    OK = "ok"
    PENDING = "pending"
    UNAVAILABLE = "unavailable"
    UNSUPPORTED = "unsupported"
    DISPLAY_ONLY = "display_only"


@dataclass(frozen=True)
class MetricCalculationRequest:
    country: str
    object_type: str
    object_code: str
    metric_code: str
    stat_date: str
    granularity: str
    source_column: str | None = None
    scene: str = "ALL"
    os: str = "ALL"
    customer_group: str = "ALL"
    app_id: str = "ALL"
    channel: str = "ALL"
    aggregation_level: str = "ALL"
    baseline_type: str = "none"
    extra_params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MetricCalculationSpec:
    object_type: str
    metric_code: str
    metric_name: str
    calculator_type: str
    baseline_type: str
    required_fields: tuple[str, ...] = ()
    requires_label: bool = False
    requires_distribution: bool = False
    requires_metric_series: bool = False
    requires_historical_categories: bool = False
    requires_baseline_config: bool = False
    supported_granularities: tuple[str, ...] = ("1d",)
    supported_status: tuple[CalculationStatus, ...] = (
        CalculationStatus.OK,
        CalculationStatus.UNAVAILABLE,
    )
    is_alert_metric: bool = True
    is_display_only: bool = False
    should_generate_alert: bool = True
    notes: str = ""


@dataclass(frozen=True)
class BaselineSpec:
    baseline_type: str
    current_window_start: str | None = None
    current_window_end: str | None = None
    baseline_window_start: str | None = None
    baseline_window_end: str | None = None
    baseline_code: str | None = None
    series_windows: tuple[dict[str, str], ...] = ()
    historical_window_start: str | None = None
    historical_window_end: str | None = None
    requires_distribution: bool = False
    requires_series: bool = False
    requires_historical_categories: bool = False
    requires_config: bool = False
    status: CalculationStatus = CalculationStatus.OK


@dataclass(frozen=True)
class BaselineResult:
    baseline_value: float | None = None
    baseline_distribution: list[dict[str, Any]] | None = None
    baseline_code: str | None = None
    window_start: str | None = None
    window_end: str | None = None
    status: CalculationStatus = CalculationStatus.OK
    extra_json: dict[str, Any] = field(default_factory=dict)


class MetricCalculationError(ValueError):
    """Structured calculation-layer error."""

    def __init__(self, message: str, status: CalculationStatus = CalculationStatus.UNSUPPORTED):
        super().__init__(message)
        self.status = status


class MetricCalculator(ABC):
    spec: MetricCalculationSpec

    @abstractmethod
    async def calculate(self, request, data_provider, baseline_resolver) -> MetricResultDTO:
        """Calculate a metric result DTO without writing persistence."""


def build_metric_result_dto(
    request: MetricCalculationRequest,
    *,
    current_value: float | None,
    sample_count: int | None,
    baseline_value: float | None = None,
    delta_value: float | None = None,
    delta_ratio: float | None = None,
    baseline_code: str | None = None,
    extra_json: dict[str, Any] | None = None,
) -> MetricResultDTO:
    return MetricResultDTO(
        object_type=request.object_type,
        object_code=request.object_code,
        metric_code=request.metric_code,
        stat_date=request.stat_date,
        granularity=request.granularity,
        country=request.country,
        scene=request.scene,
        os=request.os,
        customer_group=request.customer_group,
        app_id=request.app_id,
        channel=request.channel,
        aggregation_level=request.aggregation_level,
        current_value=current_value,
        baseline_value=baseline_value,
        delta_value=delta_value,
        delta_ratio=delta_ratio,
        baseline_code=baseline_code,
        sample_count=sample_count,
        extra_json=extra_json or {},
    )
