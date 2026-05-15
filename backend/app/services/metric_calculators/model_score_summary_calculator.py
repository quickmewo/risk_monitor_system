"""Model score summary calculators for mean/std/skew."""
from __future__ import annotations

from app.services.metric_calculators.base import (
    CalculationStatus,
    MetricCalculationSpec,
    MetricCalculator,
    build_metric_result_dto,
)
from app.services.metric_calculators.data_provider import DataUnavailableError


SUMMARY_METRIC_SPECS = {
    metric_code: MetricCalculationSpec(
        object_type="model_score",
        metric_code=metric_code,
        metric_name=metric_name,
        calculator_type="model_score_summary",
        baseline_type="none",
        required_fields=("source_column",),
        supported_granularities=("1d",),
        is_alert_metric=False,
        is_display_only=True,
        should_generate_alert=False,
        notes="Display-only score distribution summary.",
    )
    for metric_code, metric_name in {
        "mean": "均值 μ",
        "std": "标准差 σ",
        "skew": "Skew",
    }.items()
}


class ModelScoreSummaryCalculator(MetricCalculator):
    def __init__(self, metric_code: str):
        self.metric_code = metric_code
        self.spec = SUMMARY_METRIC_SPECS[metric_code]

    async def calculate(self, request, data_provider, baseline_resolver):
        baseline_spec = baseline_resolver.resolve(request)
        try:
            stats = await data_provider.get_score_summary_stats(request)
        except DataUnavailableError as exc:
            return build_metric_result_dto(
                request,
                current_value=None,
                sample_count=None,
                baseline_code=baseline_spec.baseline_code,
                extra_json={
                    "calculation_status": CalculationStatus.UNAVAILABLE.value,
                    "unavailable_reason": str(exc),
                    "metric_family": "score_summary",
                    "is_alert_metric": False,
                    "is_display_only": True,
                    "should_generate_alert": False,
                },
            )

        non_null_count = int(stats.get("non_null_count") or 0)
        total_count = int(stats.get("total_count") or 0)
        null_count = int(stats.get("null_count") or max(total_count - non_null_count, 0))
        return build_metric_result_dto(
            request,
            current_value=stats.get(self.metric_code),
            sample_count=non_null_count,
            baseline_code=baseline_spec.baseline_code,
            extra_json={
                "calculation_status": CalculationStatus.DISPLAY_ONLY.value,
                "calculation_mode": "metric_calculator_framework",
                "metric_family": "score_summary",
                "total_count": total_count,
                "non_null_count": non_null_count,
                "null_count": null_count,
                "is_alert_metric": False,
                "is_display_only": True,
                "should_generate_alert": False,
            },
        )
