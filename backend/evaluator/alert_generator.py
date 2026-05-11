"""
Generate AlertEvent rows from EvalResults.
Only P0 and P1 levels produce events.
"""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import select

from app.models import AlertEvent


def _get(obj, attr, default=None):
    """Attribute access that works for both ORM objects and dicts."""
    if isinstance(obj, dict):
        return obj.get(attr, default)
    return getattr(obj, attr, default) if getattr(obj, attr, None) is not None else default


def make_dedup_key(metric_result, rule_code: str) -> str:
    """Stable dedup key based on identifying dimensions + rule_code."""
    parts = [
        str(_get(metric_result, "stat_date", "")),
        str(_get(metric_result, "granularity", "")),
        str(_get(metric_result, "object_type", "")),
        str(_get(metric_result, "object_code", "")),
        str(_get(metric_result, "metric_code", "")),
        str(_get(metric_result, "country", "")),
        str(_get(metric_result, "scene", "")),
        str(_get(metric_result, "os", "")),
        str(_get(metric_result, "customer_group", "")),
        str(_get(metric_result, "aggregation_level", "")),
        str(_get(metric_result, "app_id", "")),
        str(_get(metric_result, "channel", "")),
        rule_code,
    ]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:32]


def _build_threshold_text(rule) -> str:
    """Human-readable threshold string, e.g. 'P1≥0.10, P0≥0.25'."""
    parts = []
    unit = getattr(rule, "threshold_unit", None) or ""
    if rule.p1_threshold is not None:
        parts.append(f"P1≥{rule.p1_threshold}{unit}")
    if rule.p0_threshold is not None:
        parts.append(f"P0≥{rule.p0_threshold}{unit}")
    return ", ".join(parts) if parts else ""


def _build_reason(metric_result, rule, level: str) -> tuple[str, dict]:
    """Returns (reason_text, reason_struct dict)."""
    current = _get(metric_result, "current_value")
    baseline = _get(metric_result, "baseline_value")
    direction = rule.direction

    struct: dict = {
        "level": level,
        "direction": direction,
        "current_value": current,
        "baseline_value": baseline,
        "p1_threshold": rule.p1_threshold,
        "p0_threshold": rule.p0_threshold,
        "rule_code": rule.rule_code,
    }

    if direction in ("higher_abnormal", "lower_abnormal"):
        text = (
            f"{level} alert: current value {current} triggered "
            f"{direction} rule [{rule.rule_code}]."
        )
    elif direction in (
        "baseline_increase_abnormal",
        "baseline_decrease_abnormal",
        "baseline_both_shift_abnormal",
    ):
        delta = None
        if current is not None and baseline is not None:
            delta = current - baseline
        struct["delta"] = delta
        text = (
            f"{level} alert: value changed from {baseline} to {current} "
            f"(delta={delta}), triggered {direction} rule [{rule.rule_code}]."
        )
    else:
        text = f"{level} alert triggered by rule [{rule.rule_code}]."

    return text, struct


async def generate_alerts(
    eval_results: list,
    session,
    event_batch_id: str,
) -> list:
    """
    For each EvalResult with level in (P0, P1):
      - Compute dedup_key
      - Skip if an AlertEvent with that dedup_key already exists (idempotent)
      - Otherwise insert a new AlertEvent

    Returns list of newly created AlertEvent objects.
    """
    created: list[AlertEvent] = []

    for er in eval_results:
        if er.level not in ("P0", "P1"):
            continue

        rule = er.rule
        mr = er._metric_result  # set by evaluate_one()

        dedup_key = make_dedup_key(mr, rule.rule_code)

        # Idempotency check
        existing_row = await session.execute(
            select(AlertEvent).where(AlertEvent.dedup_key == dedup_key)
        )
        if existing_row.scalars().first() is not None:
            continue

        reason_text, reason_struct = _build_reason(mr, rule, er.level)
        threshold_text = _build_threshold_text(rule)

        event = AlertEvent(
            object_type=_get(mr, "object_type"),
            object_code=_get(mr, "object_code"),
            metric_code=_get(mr, "metric_code"),
            stat_date=_get(mr, "stat_date"),
            granularity=_get(mr, "granularity", "1d"),
            country=_get(mr, "country", "ALL"),
            scene=_get(mr, "scene", "ALL"),
            os=_get(mr, "os", "ALL"),
            customer_group=_get(mr, "customer_group", "ALL"),
            app_id=_get(mr, "app_id", "ALL"),
            channel=_get(mr, "channel", "ALL"),
            aggregation_level=_get(mr, "aggregation_level", "ALL"),
            current_value=er.current_value,
            baseline_value=er.baseline_value,
            delta_value=_get(mr, "delta_value"),
            delta_ratio=_get(mr, "delta_ratio"),
            level=er.level,
            rule_id=rule.rule_id,
            rule_code=rule.rule_code,
            rule_name=rule.rule_name,
            threshold_text=threshold_text,
            reason_text=reason_text,
            reason_struct_json=json.dumps(reason_struct, ensure_ascii=False),
            suppressed_by_event_id=None,
            independent_child_note=None,
            status="open",
            dedup_key=dedup_key,
            event_batch_id=event_batch_id,
        )
        session.add(event)
        created.append(event)

    await session.flush()  # populate .id on all new events
    return created
