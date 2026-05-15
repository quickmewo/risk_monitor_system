"""Metric calculation registry."""
from __future__ import annotations

from app.services.metric_calculators.base import (
    CalculationStatus,
    MetricCalculationError,
    MetricCalculationSpec,
    MetricCalculator,
)
from app.services.metric_calculators.feature_display_calculator import FeatureVifCalculator
from app.services.metric_calculators.feature_missing_rate_calculator import FeatureMissingRateCalculator
from app.services.metric_calculators.feature_new_category_calculator import FeatureNewCategoryCalculator
from app.services.metric_calculators.feature_psi_calculator import FeaturePsiCalculator
from app.services.metric_calculators.feature_volatility_calculator import FeatureVolatilityCalculator
from app.services.metric_calculators.model_score_drift_calculator import ModelScoreDriftCalculator
from app.services.metric_calculators.model_score_performance_calculator import (
    AUC_SPEC,
    KS_SPEC,
    TOP10_LIFT_SPEC,
    AucBaselineDropCalculator,
    UnsupportedPerformanceCalculator,
)
from app.services.metric_calculators.model_score_summary_calculator import ModelScoreSummaryCalculator
from app.services.metric_calculators.rule_metric_calculator import (
    REJECT_RATE_SPEC,
    RuleRateCalculator,
    UnsupportedRuleMetricCalculator,
)


LIFT_DEVIATION_SPEC = MetricCalculationSpec(
    object_type="feature",
    metric_code="lift_deviation",
    metric_name="风险对比",
    calculator_type="feature_lift_deviation",
    baseline_type="category_lift_baseline",
    required_fields=("source_column", "label_column"),
    requires_label=True,
    requires_baseline_config=True,
    supported_granularities=("1w",),
    is_alert_metric=True,
    is_display_only=False,
    should_generate_alert=True,
    notes="Registered as placeholder until label and category lift baseline are confirmed.",
)


class MetricCalculationRegistry:
    def __init__(self) -> None:
        self._calculators: dict[tuple[str, str], MetricCalculator] = {}
        self._specs: dict[tuple[str, str], MetricCalculationSpec] = {}

    def register(self, calculator: MetricCalculator) -> None:
        key = (calculator.spec.object_type, calculator.spec.metric_code)
        self._calculators[key] = calculator
        self._specs[key] = calculator.spec

    def get_calculator(self, object_type: str, metric_code: str) -> MetricCalculator:
        key = (object_type, metric_code)
        calculator = self._calculators.get(key)
        if calculator is None:
            raise MetricCalculationError(
                f"unsupported metric calculator: {object_type}/{metric_code}",
                status=CalculationStatus.UNSUPPORTED,
            )
        return calculator

    def get_spec(self, object_type: str, metric_code: str) -> MetricCalculationSpec:
        key = (object_type, metric_code)
        spec = self._specs.get(key)
        if spec is None:
            raise MetricCalculationError(
                f"unsupported metric spec: {object_type}/{metric_code}",
                status=CalculationStatus.UNSUPPORTED,
            )
        return spec

    def maybe_get_spec(self, object_type: str, metric_code: str) -> MetricCalculationSpec | None:
        return self._specs.get((object_type, metric_code))

    def supported_metrics(self) -> list[MetricCalculationSpec]:
        return sorted(self._specs.values(), key=lambda item: (item.object_type, item.metric_code))


def build_default_registry() -> MetricCalculationRegistry:
    registry = MetricCalculationRegistry()
    registry.register(FeatureMissingRateCalculator())
    registry.register(FeaturePsiCalculator())
    registry.register(FeatureVifCalculator())
    registry.register(FeatureNewCategoryCalculator())
    registry.register(FeatureVolatilityCalculator("missing_rate_std_4w"))
    registry.register(FeatureVolatilityCalculator("psi_std_4w"))
    registry.register(UnsupportedPerformanceCalculator(LIFT_DEVIATION_SPEC))
    registry.register(ModelScoreDriftCalculator())
    registry.register(AucBaselineDropCalculator())
    registry.register(UnsupportedPerformanceCalculator(AUC_SPEC))
    registry.register(UnsupportedPerformanceCalculator(TOP10_LIFT_SPEC))
    registry.register(UnsupportedPerformanceCalculator(KS_SPEC))
    for metric_code in ("mean", "std", "skew"):
        registry.register(ModelScoreSummaryCalculator(metric_code))
    registry.register(RuleRateCalculator("approval_rate"))
    registry.register(RuleRateCalculator("hit_rate"))
    registry.register(UnsupportedRuleMetricCalculator())
    return registry
