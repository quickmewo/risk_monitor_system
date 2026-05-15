"""Model score performance calculator skeletons and pure helpers."""
from __future__ import annotations

from app.services.metric_calculators.base import (
    CalculationStatus,
    MetricCalculationSpec,
    MetricCalculator,
    build_metric_result_dto,
)
from app.services.metric_calculators.data_provider import DataUnavailableError


AUC_BASELINE_DROP_SPEC = MetricCalculationSpec(
    object_type="model_score",
    metric_code="auc_baseline_drop",
    metric_name="AUC较基准",
    calculator_type="model_score_performance",
    baseline_type="model_online_auc",
    required_fields=("source_column", "label_column"),
    requires_label=True,
    requires_baseline_config=True,
    supported_granularities=("1w",),
    is_alert_metric=True,
    is_display_only=False,
    should_generate_alert=True,
)

AUC_SPEC = MetricCalculationSpec(
    object_type="model_score",
    metric_code="auc",
    metric_name="AUC",
    calculator_type="model_score_performance",
    baseline_type="none",
    required_fields=("source_column", "label_column"),
    requires_label=True,
    supported_granularities=("1w",),
    is_alert_metric=True,
    is_display_only=False,
    should_generate_alert=True,
    notes="Registered now; real score/label AUC calculation is added after production label mapping is confirmed.",
)

TOP10_LIFT_SPEC = MetricCalculationSpec(
    object_type="model_score",
    metric_code="top10_lift",
    metric_name="Lift",
    calculator_type="model_score_performance",
    baseline_type="model_top10_lift",
    required_fields=("source_column", "label_column"),
    requires_label=True,
    requires_baseline_config=True,
    supported_granularities=("1w",),
    is_alert_metric=True,
    is_display_only=False,
    should_generate_alert=True,
    notes="Registered now; business must confirm whether threshold compares lift or lift deviation.",
)

KS_SPEC = MetricCalculationSpec(
    object_type="model_score",
    metric_code="ks",
    metric_name="KS",
    calculator_type="model_score_performance",
    baseline_type="none",
    required_fields=("source_column", "label_column"),
    requires_label=True,
    supported_granularities=("1w",),
    is_alert_metric=False,
    is_display_only=True,
    should_generate_alert=False,
)


def calculate_auc_baseline_drop(current_auc: float, baseline_auc: float) -> dict:
    return {
        "current_auc": current_auc,
        "baseline_auc": baseline_auc,
        "auc_drop": baseline_auc - current_auc,
    }


class AucBaselineDropCalculator(MetricCalculator):
    spec = AUC_BASELINE_DROP_SPEC

    async def calculate(self, request, data_provider, baseline_resolver):
        baseline_spec = baseline_resolver.resolve(request)
        try:
            config = await data_provider.get_baseline_config(request, baseline_spec)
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

        current_auc = float(config["current_auc"])
        baseline_auc = float(config["baseline_auc"])
        result = calculate_auc_baseline_drop(current_auc, baseline_auc)
        return build_metric_result_dto(
            request,
            current_value=result["auc_drop"],
            baseline_value=baseline_auc,
            sample_count=config.get("sample_count"),
            baseline_code=baseline_spec.baseline_code,
            extra_json={
                "calculation_status": CalculationStatus.OK.value,
                **result,
                "is_alert_metric": True,
                "is_display_only": False,
                "should_generate_alert": True,
            },
        )


class UnsupportedPerformanceCalculator(MetricCalculator):
    def __init__(self, spec: MetricCalculationSpec):
        self.spec = spec

    async def calculate(self, request, data_provider, baseline_resolver):
        return build_metric_result_dto(
            request,
            current_value=None,
            sample_count=None,
            extra_json={
                "calculation_status": CalculationStatus.UNSUPPORTED.value,
                "unavailable_reason": "real score/label calculation is not implemented yet",
                "is_alert_metric": self.spec.is_alert_metric,
                "is_display_only": self.spec.is_display_only,
                "should_generate_alert": self.spec.should_generate_alert,
            },
        )
