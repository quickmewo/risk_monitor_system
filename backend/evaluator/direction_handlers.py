"""
Direction-based threshold evaluation logic.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional, Any


@dataclass
class EvalResult:
    level: str                        # "normal"|"P1"|"P0"|"display_only"|"pending"|"no_rule"
    matched_rule_id: Optional[str]
    matched_rule_code: Optional[str]
    threshold_text: str
    reason_text: str
    reason_struct: dict
    alert_enabled: bool
    trace: str


def evaluate_direction(
    rule: Any,
    current_value: Optional[float],
    baseline_value: Optional[float],
    delta_value: Optional[float],
    delta_ratio: Optional[float],
) -> str:
    """Returns level string: P0, P1, normal, display_only, or pending."""
    direction = rule.direction
    p0 = rule.p0_threshold
    p1 = rule.p1_threshold

    if direction == "higher_abnormal":
        if p0 is not None and current_value is not None and current_value >= p0:
            return "P0"
        if p1 is not None and current_value is not None and current_value >= p1:
            return "P1"
        return "normal"

    elif direction == "lower_abnormal":
        if p0 is not None and current_value is not None and current_value <= p0:
            return "P0"
        if p1 is not None and current_value is not None and current_value <= p1:
            return "P1"
        return "normal"

    elif direction in (
        "baseline_increase_abnormal",
        "baseline_decrease_abnormal",
        "baseline_both_shift_abnormal",
    ):
        # Resolve delta_value
        dv = delta_value
        if dv is None:
            if current_value is not None and baseline_value is not None:
                dv = current_value - baseline_value
            else:
                return "normal"

        if direction == "baseline_increase_abnormal":
            if p0 is not None and dv >= p0:
                return "P0"
            if p1 is not None and dv >= p1:
                return "P1"
            return "normal"

        elif direction == "baseline_decrease_abnormal":
            # thresholds are positive; abnormal when delta is sufficiently negative
            if p0 is not None and dv <= -p0:
                return "P0"
            if p1 is not None and dv <= -p1:
                return "P1"
            return "normal"

        else:  # baseline_both_shift_abnormal
            abs_dv = abs(dv)
            if p0 is not None and abs_dv >= p0:
                return "P0"
            if p1 is not None and abs_dv >= p1:
                return "P1"
            return "normal"

    elif direction == "display_only":
        return "display_only"

    elif direction == "pending":
        return "pending"

    return "normal"
