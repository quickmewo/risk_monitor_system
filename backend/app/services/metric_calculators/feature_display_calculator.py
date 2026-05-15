"""Feature display-only calculators."""
from __future__ import annotations

from app.services.metric_calculators.base import (
    CalculationStatus,
    MetricCalculationSpec,
    MetricCalculator,
    build_metric_result_dto,
)
from app.services.metric_calculators.data_provider import DataUnavailableError


VIF_SPEC = MetricCalculationSpec(
    object_type="feature",
    metric_code="vif",
    metric_name="VIF",
    calculator_type="feature_display",
    baseline_type="none",
    required_fields=("source_column",),
    supported_granularities=("1d", "1w"),
    is_alert_metric=False,
    is_display_only=True,
    should_generate_alert=False,
    notes="Display-only feature diagnostic metric.",
)


class FeatureVifCalculator(MetricCalculator):
    spec = VIF_SPEC

    async def calculate(self, request, data_provider, baseline_resolver):
        baseline_spec = baseline_resolver.resolve(request)
        try:
            stats = await data_provider.get_feature_vif(request)
        except DataUnavailableError as exc:
            return build_metric_result_dto(
                request,
                current_value=None,
                sample_count=None,
                baseline_code=baseline_spec.baseline_code,
                extra_json={
                    "calculation_status": CalculationStatus.UNAVAILABLE.value,
                    "unavailable_reason": str(exc),
                    "metric_family": "feature_diagnostics",
                    "is_alert_metric": False,
                    "is_display_only": True,
                    "should_generate_alert": False,
                },
            )
        return build_metric_result_dto(
            request,
            current_value=stats.get("vif"),
            sample_count=stats.get("sample_count"),
            baseline_code=baseline_spec.baseline_code,
            extra_json={
                "calculation_status": CalculationStatus.DISPLAY_ONLY.value,
                "metric_family": "feature_diagnostics",
                "is_alert_metric": False,
                "is_display_only": True,
                "should_generate_alert": False,
            },
        )
