"""Model score drift calculations."""
from __future__ import annotations

from app.services.metric_calculators.base import (
    CalculationStatus,
    MetricCalculationSpec,
    MetricCalculator,
    build_metric_result_dto,
)
from app.services.metric_calculators.data_provider import DataUnavailableError


Z_SCORE_DRIFT_SPEC = MetricCalculationSpec(
    object_type="model_score",
    metric_code="z_score_drift",
    metric_name="Z-Score Drift",
    calculator_type="model_score_drift",
    baseline_type="baseline_score_mean_std",
    required_fields=("source_column",),
    requires_baseline_config=True,
    supported_granularities=("1d", "1w"),
    is_alert_metric=True,
    is_display_only=False,
    should_generate_alert=True,
)


def calculate_z_score_drift(current_mean: float, baseline_mean: float, baseline_std: float) -> dict:
    if baseline_std == 0:
        return {
            "status": CalculationStatus.UNAVAILABLE,
            "unavailable_reason": "baseline_std is 0",
            "signed_z": None,
            "abs_z": None,
        }
    signed_z = (current_mean - baseline_mean) / baseline_std
    return {
        "status": CalculationStatus.OK,
        "signed_z": signed_z,
        "abs_z": abs(signed_z),
    }


class ModelScoreDriftCalculator(MetricCalculator):
    spec = Z_SCORE_DRIFT_SPEC

    async def calculate(self, request, data_provider, baseline_resolver):
        baseline_spec = baseline_resolver.resolve(request)
        try:
            stats = await data_provider.get_score_summary_stats(request)
            config = await data_provider.get_baseline_config(request, baseline_spec)
        except DataUnavailableError as exc:
            reason = "missing baseline_score_mean/baseline_score_std" if "baseline config" in str(exc) else str(exc)
            return build_metric_result_dto(
                request,
                current_value=None,
                sample_count=None,
                baseline_code=baseline_spec.baseline_code,
                extra_json={
                    "calculation_status": CalculationStatus.UNAVAILABLE.value,
                    "unavailable_reason": reason,
                    "is_alert_metric": True,
                    "is_display_only": False,
                    "should_generate_alert": True,
                },
            )

        if config.get("baseline_score_mean") is None or config.get("baseline_score_std") is None:
            return build_metric_result_dto(
                request,
                current_value=None,
                sample_count=stats.get("non_null_count"),
                baseline_code=baseline_spec.baseline_code,
                extra_json={
                    "calculation_status": CalculationStatus.UNAVAILABLE.value,
                    "unavailable_reason": "missing baseline_score_mean/baseline_score_std",
                    "is_alert_metric": True,
                    "is_display_only": False,
                    "should_generate_alert": True,
                },
            )

        result = calculate_z_score_drift(
            float(stats["mean"]),
            float(config["baseline_score_mean"]),
            float(config["baseline_score_std"]),
        )
        current_value = result["abs_z"]
        return build_metric_result_dto(
            request,
            current_value=current_value,
            baseline_value=config.get("baseline_score_mean"),
            sample_count=stats.get("non_null_count"),
            baseline_code=baseline_spec.baseline_code,
            extra_json={
                "calculation_status": result["status"].value,
                "unavailable_reason": result.get("unavailable_reason"),
                "current_mean": stats.get("mean"),
                "baseline_mean": config.get("baseline_score_mean"),
                "baseline_std": config.get("baseline_score_std"),
                "signed_z": result.get("signed_z"),
                "abs_z": result.get("abs_z"),
                "is_alert_metric": True,
                "is_display_only": False,
                "should_generate_alert": True,
            },
        )
