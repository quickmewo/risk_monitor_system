"""Feature volatility calculators for four-week metric standard deviation."""
from __future__ import annotations

import math
from typing import Any

from app.services.metric_calculators.base import (
    CalculationStatus,
    MetricCalculationSpec,
    MetricCalculator,
    build_metric_result_dto,
)
from app.services.metric_calculators.data_provider import DataUnavailableError


VOLATILITY_SPECS = {
    "missing_rate_std_4w": MetricCalculationSpec(
        object_type="feature",
        metric_code="missing_rate_std_4w",
        metric_name="缺失率波动率",
        calculator_type="feature_volatility",
        baseline_type="last_4_week_metric_std",
        required_fields=("source_column",),
        requires_metric_series=True,
        supported_granularities=("1w",),
        is_alert_metric=True,
        is_display_only=False,
        should_generate_alert=True,
    ),
    "psi_std_4w": MetricCalculationSpec(
        object_type="feature",
        metric_code="psi_std_4w",
        metric_name="PSI波动率",
        calculator_type="feature_volatility",
        baseline_type="last_4_week_metric_std",
        required_fields=("source_column",),
        requires_metric_series=True,
        supported_granularities=("1w",),
        is_alert_metric=True,
        is_display_only=False,
        should_generate_alert=True,
    ),
}


SERIES_METRIC_CODE = {
    "missing_rate_std_4w": "missing_rate",
    "psi_std_4w": "psi",
}


def stddev_samp(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return math.sqrt(variance)


class FeatureVolatilityCalculator(MetricCalculator):
    def __init__(self, metric_code: str):
        self.metric_code = metric_code
        self.spec = VOLATILITY_SPECS[metric_code]

    async def calculate(self, request, data_provider, baseline_resolver):
        baseline_spec = baseline_resolver.resolve(request)
        series_metric_code = SERIES_METRIC_CODE[self.metric_code]
        try:
            series = await data_provider.get_metric_series(request, baseline_spec)
        except DataUnavailableError as exc:
            return _pending_dto(request, baseline_spec, series_metric_code, str(exc), [])

        values = [_series_value(row) for row in series]
        values = [value for value in values if value is not None]
        if len(values) < 4:
            return _pending_dto(
                request,
                baseline_spec,
                series_metric_code,
                "insufficient_window: at least 4 weekly points are required",
                series,
            )

        current_value = stddev_samp([float(value) for value in values[:4]])
        return build_metric_result_dto(
            request,
            current_value=current_value,
            sample_count=len(values[:4]),
            baseline_code=baseline_spec.baseline_code,
            extra_json={
                "calculation_status": CalculationStatus.OK.value,
                "calculation_mode": "metric_calculator_framework",
                "series": series[:4],
                "series_metric_code": series_metric_code,
                "window_count": len(values[:4]),
                "std_method": "stddevSamp",
                "is_alert_metric": True,
                "is_display_only": False,
                "should_generate_alert": True,
            },
        )


def _series_value(row: dict[str, Any]) -> float | None:
    value = row.get("value")
    if value is None:
        value = row.get("current_value")
    return None if value is None else float(value)


def _pending_dto(request, baseline_spec, series_metric_code: str, reason: str, series):
    return build_metric_result_dto(
        request,
        current_value=None,
        sample_count=len(series) if series else None,
        baseline_code=baseline_spec.baseline_code,
        extra_json={
            "calculation_status": CalculationStatus.PENDING.value,
            "unavailable_reason": reason,
            "series": series,
            "series_metric_code": series_metric_code,
            "window_count": len(series) if series else 0,
            "std_method": "stddevSamp",
            "is_alert_metric": True,
            "is_display_only": False,
            "should_generate_alert": True,
        },
    )
