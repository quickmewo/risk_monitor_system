"""Feature new-category ratio calculator."""
from __future__ import annotations

from app.services.metric_calculators.base import (
    CalculationStatus,
    MetricCalculationSpec,
    MetricCalculator,
    build_metric_result_dto,
)
from app.services.metric_calculators.data_provider import DataUnavailableError


NEW_CATE_RATIO_SPEC = MetricCalculationSpec(
    object_type="feature",
    metric_code="new_cate_ratio",
    metric_name="新类别监控",
    calculator_type="feature_new_category",
    baseline_type="historical_category_set",
    required_fields=("source_column",),
    requires_historical_categories=True,
    supported_granularities=("1d",),
    is_alert_metric=True,
    is_display_only=False,
    should_generate_alert=True,
)


class FeatureNewCategoryCalculator(MetricCalculator):
    spec = NEW_CATE_RATIO_SPEC

    async def calculate(self, request, data_provider, baseline_resolver):
        baseline_spec = baseline_resolver.resolve(request)
        try:
            data = await data_provider.get_current_and_known_categories(request, baseline_spec)
        except DataUnavailableError as exc:
            return _pending_dto(request, baseline_spec, str(exc))

        current_counts = {str(key): int(value) for key, value in (data.get("current_category_counts") or {}).items()}
        known_categories = data.get("known_categories")
        if known_categories is None:
            return _pending_dto(request, baseline_spec, "historical known categories are not available")

        known_set = {str(item) for item in known_categories}
        total_count = sum(int(value) for value in current_counts.values())
        if total_count <= 0:
            return build_metric_result_dto(
                request,
                current_value=None,
                sample_count=0,
                baseline_code=baseline_spec.baseline_code,
                extra_json={
                    "calculation_status": CalculationStatus.UNAVAILABLE.value,
                    "unavailable_reason": "total_count is 0",
                    "category_distribution": current_counts,
                    "is_alert_metric": True,
                    "is_display_only": False,
                    "should_generate_alert": True,
                },
            )

        new_categories = sorted(str(category) for category in current_counts if str(category) not in known_set)
        new_category_sample_count = sum(current_counts[category] for category in new_categories)
        current_value = new_category_sample_count / total_count
        return build_metric_result_dto(
            request,
            current_value=current_value,
            sample_count=total_count,
            baseline_code=baseline_spec.baseline_code,
            extra_json={
                "calculation_status": CalculationStatus.OK.value,
                "calculation_mode": "metric_calculator_framework",
                "new_categories": new_categories,
                "known_categories_count": len(known_set),
                "new_category_sample_count": new_category_sample_count,
                "total_count": total_count,
                "category_distribution": current_counts,
                "is_alert_metric": True,
                "is_display_only": False,
                "should_generate_alert": True,
            },
        )


def _pending_dto(request, baseline_spec, reason: str):
    return build_metric_result_dto(
        request,
        current_value=None,
        sample_count=None,
        baseline_code=baseline_spec.baseline_code,
        extra_json={
            "calculation_status": CalculationStatus.PENDING.value,
            "unavailable_reason": reason,
            "is_alert_metric": True,
            "is_display_only": False,
            "should_generate_alert": True,
        },
    )
