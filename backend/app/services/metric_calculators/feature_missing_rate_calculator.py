"""Feature missing-rate calculator."""
from __future__ import annotations

from app.services.metric_calculators.base import (
    CalculationStatus,
    MetricCalculationSpec,
    MetricCalculator,
    build_metric_result_dto,
)
from app.services.metric_calculators.data_provider import DataUnavailableError


MISSING_RATE_SPEC = MetricCalculationSpec(
    object_type="feature",
    metric_code="missing_rate",
    metric_name="缺失率",
    calculator_type="feature_missing_rate",
    baseline_type="current_day",
    required_fields=("source_column",),
    supported_granularities=("1d",),
    is_alert_metric=True,
    is_display_only=False,
    should_generate_alert=True,
)


class FeatureMissingRateCalculator(MetricCalculator):
    spec = MISSING_RATE_SPEC

    async def calculate(self, request, data_provider, baseline_resolver):
        baseline_spec = baseline_resolver.resolve(request)
        try:
            stats = await data_provider.get_feature_missing_stats(request)
        except DataUnavailableError as exc:
            return build_metric_result_dto(
                request,
                current_value=None,
                sample_count=None,
                baseline_code=baseline_spec.baseline_code,
                extra_json={
                    "calculation_status": CalculationStatus.UNAVAILABLE.value,
                    "unavailable_reason": str(exc),
                    "is_alert_metric": True,
                    "is_display_only": False,
                    "should_generate_alert": True,
                },
            )

        total_count = int(stats.get("total_count") or 0)
        missing_count = int(stats.get("missing_count") or 0)
        non_missing_count = int(stats.get("non_missing_count") or max(total_count - missing_count, 0))
        if total_count <= 0:
            return build_metric_result_dto(
                request,
                current_value=None,
                sample_count=0,
                baseline_code=baseline_spec.baseline_code,
                extra_json={
                    "calculation_status": CalculationStatus.UNAVAILABLE.value,
                    "unavailable_reason": "total_count is 0",
                    "missing_count": missing_count,
                    "total_count": total_count,
                    "non_missing_count": non_missing_count,
                    "calculation_method": "missing_count / total_count",
                    "is_alert_metric": True,
                    "is_display_only": False,
                    "should_generate_alert": True,
                },
            )

        current_value = missing_count / total_count
        return build_metric_result_dto(
            request,
            current_value=current_value,
            sample_count=total_count,
            baseline_code=baseline_spec.baseline_code,
            extra_json={
                "calculation_status": CalculationStatus.OK.value,
                "calculation_mode": "metric_calculator_framework",
                "missing_count": missing_count,
                "total_count": total_count,
                "non_missing_count": non_missing_count,
                "calculation_method": "missing_count / total_count",
                "is_alert_metric": True,
                "is_display_only": False,
                "should_generate_alert": True,
            },
        )
