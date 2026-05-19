"""Rule-level rate calculators."""
from __future__ import annotations

from app.services.metric_calculators.base import (
    CalculationStatus,
    MetricCalculationSpec,
    MetricCalculator,
    build_metric_result_dto,
)
from app.services.clickhouse_mapping import get_rule_column
from app.services.metric_calculators.data_provider import DataUnavailableError


APPROVAL_RATE_SPEC = MetricCalculationSpec(
    object_type="rule",
    metric_code="approval_rate",
    metric_name="通过率",
    calculator_type="rule_rate",
    baseline_type="none",
    required_fields=("rule_column",),
    supported_granularities=("1d",),
    is_alert_metric=True,
    is_display_only=False,
    should_generate_alert=True,
)

HIT_RATE_SPEC = MetricCalculationSpec(
    object_type="rule",
    metric_code="hit_rate",
    metric_name="规则命中率",
    calculator_type="rule_rate",
    baseline_type="none",
    required_fields=("rule_column",),
    supported_granularities=("1d",),
    is_alert_metric=True,
    is_display_only=False,
    should_generate_alert=True,
)

REJECT_RATE_SPEC = MetricCalculationSpec(
    object_type="rule",
    metric_code="reject_rate",
    metric_name="拒绝率",
    calculator_type="rule_rate",
    baseline_type="none",
    required_fields=("reject_column",),
    supported_granularities=("1d",),
    is_alert_metric=True,
    is_display_only=False,
    should_generate_alert=True,
    notes="Registered as placeholder until the formal reject field is confirmed.",
)


class RuleRateCalculator(MetricCalculator):
    def __init__(self, metric_code: str):
        self.metric_code = metric_code
        self.spec = APPROVAL_RATE_SPEC if metric_code == "approval_rate" else HIT_RATE_SPEC

    async def calculate(self, request, data_provider, baseline_resolver):
        baseline_spec = baseline_resolver.resolve(request)
        rule_column = _resolve_rule_column(request, self.metric_code)
        try:
            stats = await data_provider.get_rule_rate_stats(request)
        except DataUnavailableError as exc:
            return _unavailable_dto(request, baseline_spec, rule_column, str(exc), None, None)

        total_count = int(stats.get("total_count") or 0)
        hit_count = int(stats.get("hit_count", stats.get("rule_count", stats.get("approved_count", 0))) or 0)
        rule_column = stats.get("rule_column") or rule_column
        if total_count <= 0:
            return _unavailable_dto(request, baseline_spec, rule_column, "total_count is 0", hit_count, total_count)

        return build_metric_result_dto(
            request,
            current_value=hit_count / total_count,
            sample_count=total_count,
            baseline_code=baseline_spec.baseline_code,
            extra_json={
                "calculation_status": CalculationStatus.OK.value,
                "calculation_mode": "metric_calculator_framework",
                "rule_column": rule_column,
                "hit_count": hit_count,
                "total_count": total_count,
                "calculation_method": "hit_count / total_count",
                "is_alert_metric": True,
                "is_display_only": False,
                "should_generate_alert": True,
            },
        )


class UnsupportedRuleMetricCalculator(MetricCalculator):
    spec = REJECT_RATE_SPEC

    async def calculate(self, request, data_provider, baseline_resolver):
        return build_metric_result_dto(
            request,
            current_value=None,
            sample_count=None,
            extra_json={
                "calculation_status": CalculationStatus.UNSUPPORTED.value,
                "unavailable_reason": "formal reject field is not confirmed yet",
                "is_alert_metric": True,
                "is_display_only": False,
                "should_generate_alert": True,
            },
        )


def _resolve_rule_column(request, metric_code: str) -> str:
    if metric_code == "approval_rate":
        return request.extra_params.get("rule_column") or get_rule_column(request.country, "approve")
    rule_column = request.extra_params.get("rule_column")
    if rule_column:
        return rule_column
    logical_rule = request.object_code.removeprefix("rule__")
    return get_rule_column(request.country, logical_rule)


def _unavailable_dto(request, baseline_spec, rule_column: str, reason: str, hit_count, total_count):
    return build_metric_result_dto(
        request,
        current_value=None,
        sample_count=total_count,
        baseline_code=baseline_spec.baseline_code,
        extra_json={
            "calculation_status": CalculationStatus.UNAVAILABLE.value,
            "unavailable_reason": reason,
            "rule_column": rule_column,
            "hit_count": hit_count,
            "total_count": total_count,
            "is_alert_metric": True,
            "is_display_only": False,
            "should_generate_alert": True,
        },
    )
