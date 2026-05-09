"""
Orchestrates rule matching + direction evaluation for a single MetricResult.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Any

from evaluator.rule_registry import find_rule_for_result
from evaluator.direction_handlers import evaluate_direction


@dataclass
class EvalResult:
    metric_result_id: int
    rule: Optional[Any]       # AlertRuleConfig ORM object or None
    match_reason: str         # 'object' / 'country' / 'global' / 'no_rule'
    level: str                # 'P0' / 'P1' / 'normal' / 'display_only' / 'pending' / 'no_rule'
    current_value: Optional[float]
    baseline_value: Optional[float]
    # Internal: keep a reference to the original metric_result for alert generation
    _metric_result: Any = field(default=None, repr=False, compare=False)


def evaluate_one(metric_result, rules: list) -> EvalResult:
    """Evaluate a single MetricResult against a list of rules.

    Returns an EvalResult with the matched rule, match reason, and alert level.
    """
    rule, match_reason = find_rule_for_result(metric_result, rules)

    def _get(obj, attr):
        if isinstance(obj, dict):
            return obj.get(attr)
        return getattr(obj, attr, None)

    current_value = _get(metric_result, "current_value")
    baseline_value = _get(metric_result, "baseline_value")
    delta_value = _get(metric_result, "delta_value")
    delta_ratio = _get(metric_result, "delta_ratio")
    mr_id = _get(metric_result, "id") or 0

    if rule is None:
        return EvalResult(
            metric_result_id=mr_id,
            rule=None,
            match_reason="no_rule",
            level="no_rule",
            current_value=current_value,
            baseline_value=baseline_value,
            _metric_result=metric_result,
        )

    level = evaluate_direction(
        rule=rule,
        current_value=current_value,
        baseline_value=baseline_value,
        delta_value=delta_value,
        delta_ratio=delta_ratio,
    )

    return EvalResult(
        metric_result_id=mr_id,
        rule=rule,
        match_reason=match_reason,
        level=level,
        current_value=current_value,
        baseline_value=baseline_value,
        _metric_result=metric_result,
    )
