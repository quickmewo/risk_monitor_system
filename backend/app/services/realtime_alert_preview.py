"""Realtime alert preview service.

This module evaluates MetricResultDTO objects in memory. It does not create
ORM objects, write SQLite rows, or call the persisted alert generation flow.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from app.schemas.alert_preview_dto import (
    AlertPreviewDTO,
    AlertPreviewRuleDTO,
    AlertPreviewSuppressionDTO,
)
from app.schemas.metric_result_dto import MetricResultDTO
from evaluator.evaluator import evaluate_one


_HIERARCHY = ["ALL", "app_id", "app_id+channel"]
DEMO_MODE_FORCE_MISSING_RATE_ALERT = "force_missing_rate_alert"


def build_alert_previews(
    metric_results: list[MetricResultDTO],
    rules: list,
    preview_batch_id: str,
) -> list[AlertPreviewDTO]:
    previews = [
        _build_preview_item(idx, metric_result, rules, preview_batch_id)
        for idx, metric_result in enumerate(metric_results, start=1)
    ]
    apply_preview_suppression(previews)
    return previews


def build_demo_metric_results(metric_results: list[MetricResultDTO]) -> list[MetricResultDTO]:
    """Build a tiny simulated set for demonstrating P0/P1 preview behavior.

    The returned DTOs are copied from realtime ClickHouse preview DTOs and then
    changed only in memory. This function does not read or write any storage.
    """
    if not metric_results:
        return []

    return [
        _demo_metric_result(
            metric_results,
            scene="approval",
            os_value="iOS",
            customer_group="old",
            aggregation_level="ALL",
            app_id="ALL",
            channel="ALL",
            current_value=0.97,
        ),
        _demo_metric_result(
            metric_results,
            scene="approval",
            os_value="iOS",
            customer_group="old",
            aggregation_level="app_id",
            app_id="app_174",
            channel="ALL",
            current_value=0.92,
        ),
        _demo_metric_result(
            metric_results,
            scene="approval",
            os_value="Android",
            customer_group="new",
            aggregation_level="ALL",
            app_id="ALL",
            channel="ALL",
            current_value=0.92,
        ),
        _demo_metric_result(
            metric_results,
            scene="approval",
            os_value="Android",
            customer_group="new",
            aggregation_level="app_id",
            app_id="app_175",
            channel="ALL",
            current_value=0.97,
        ),
        _demo_metric_result(
            metric_results,
            scene="credit",
            os_value="iOS",
            customer_group="repeat",
            aggregation_level="ALL",
            app_id="ALL",
            channel="ALL",
            current_value=0.10,
        ),
    ]


def alert_preview_summary(metric_results: list[MetricResultDTO], previews: list[AlertPreviewDTO]) -> dict:
    level_counts = Counter(item.level for item in previews)
    eval_counts = {level: level_counts.get(level, 0) for level in ["P0", "P1", "normal", "display_only", "pending", "no_rule"]}
    return {
        "metric_result_count": len(metric_results),
        "eval_counts": eval_counts,
        "would_generate_alert_count": sum(1 for item in previews if item.would_generate_alert),
        "suppressed_preview_count": sum(1 for item in previews if item.suppression.suppressed),
    }


def _demo_metric_result(
    metric_results: list[MetricResultDTO],
    *,
    scene: str,
    os_value: str,
    customer_group: str,
    aggregation_level: str,
    app_id: str,
    channel: str,
    current_value: float,
) -> MetricResultDTO:
    source = _find_demo_source(
        metric_results,
        scene=scene,
        os_value=os_value,
        customer_group=customer_group,
        aggregation_level=aggregation_level,
        app_id=app_id,
        channel=channel,
    )
    original_extra = dict(source.extra_json or {})
    extra_json = {
        **original_extra,
        "raw_segment": customer_group,
        "simulated": True,
        "not_from_raw_clickhouse": True,
        "simulation_reason": "force_missing_rate_alert_demo",
        "original_current_value": source.current_value,
    }
    total_count = extra_json.get("total_count") or source.sample_count
    if total_count is not None:
        extra_json["missing_count"] = int(round(total_count * current_value))

    return source.model_copy(
        update={
            "scene": scene,
            "os": os_value,
            "customer_group": customer_group,
            "aggregation_level": aggregation_level,
            "app_id": app_id,
            "channel": channel,
            "current_value": current_value,
            "extra_json": extra_json,
        }
    )


def _find_demo_source(
    metric_results: list[MetricResultDTO],
    *,
    scene: str,
    os_value: str,
    customer_group: str,
    aggregation_level: str,
    app_id: str,
    channel: str,
) -> MetricResultDTO:
    for item in metric_results:
        if (
            item.scene == scene
            and item.os == os_value
            and item.customer_group == customer_group
            and item.aggregation_level == aggregation_level
            and item.app_id == app_id
            and item.channel == channel
        ):
            return item
    for item in metric_results:
        if item.aggregation_level == aggregation_level and item.app_id == app_id and item.channel == channel:
            return item
    for item in metric_results:
        if item.aggregation_level == aggregation_level:
            return item
    return metric_results[0]


def apply_preview_suppression(previews: list[AlertPreviewDTO]) -> None:
    alert_items = [item for item in previews if item.level in {"P0", "P1"} and item.rule is not None]
    if not alert_items:
        return

    index: dict[tuple, dict[str, list[AlertPreviewDTO]]] = defaultdict(lambda: defaultdict(list))
    for item in alert_items:
        index[_preview_group_key(item)][item.metric_result.aggregation_level].append(item)

    for level_map in index.values():
        for child_level, children in level_map.items():
            if child_level == "ALL":
                continue
            for child in children:
                for parent in _candidate_parents(child, level_map, child_level):
                    _apply_preview_pair(parent, child)
                    if child.suppression.suppressed:
                        break


def _build_preview_item(
    index: int,
    metric_result: MetricResultDTO,
    rules: list,
    preview_batch_id: str,
) -> AlertPreviewDTO:
    eval_result = evaluate_one(metric_result, rules)
    rule = eval_result.rule
    would_generate_alert = eval_result.level in {"P0", "P1"}
    rule_dto = _rule_to_dto(rule) if rule is not None else None
    threshold_text = _build_threshold_text(rule) if rule is not None else ""
    reason_text, reason_struct = _build_reason(metric_result, rule, eval_result.level)

    return AlertPreviewDTO(
        preview_id=f"preview_{index:06d}",
        preview_batch_id=preview_batch_id,
        would_generate_alert=would_generate_alert,
        level=eval_result.level,
        match_reason=eval_result.match_reason,
        metric_result=metric_result,
        rule=rule_dto,
        reason_text=reason_text,
        threshold_text=threshold_text,
        reason_struct=reason_struct,
        suppression=AlertPreviewSuppressionDTO(),
    )


def _rule_to_dto(rule: Any) -> AlertPreviewRuleDTO:
    return AlertPreviewRuleDTO(
        rule_code=rule.rule_code,
        rule_name=getattr(rule, "rule_name", None),
        rule_level=rule.rule_level,
        direction=rule.direction,
        p1_threshold=rule.p1_threshold,
        p0_threshold=rule.p0_threshold,
        threshold_unit=rule.threshold_unit,
        aggregation_hierarchy=rule.aggregation_hierarchy,
    )


def _build_threshold_text(rule: Any) -> str:
    parts = []
    unit = getattr(rule, "threshold_unit", None) or ""
    if rule.p1_threshold is not None:
        parts.append(f"P1≥{rule.p1_threshold}{unit}")
    if rule.p0_threshold is not None:
        parts.append(f"P0≥{rule.p0_threshold}{unit}")
    return ", ".join(parts)


def _build_reason(metric_result: MetricResultDTO, rule: Any | None, level: str) -> tuple[str, dict]:
    if rule is None:
        return "no active rule matched this MetricResultDTO", {"level": level, "rule_code": None}

    struct = {
        "level": level,
        "direction": rule.direction,
        "current_value": metric_result.current_value,
        "baseline_value": metric_result.baseline_value,
        "p1_threshold": rule.p1_threshold,
        "p0_threshold": rule.p0_threshold,
        "rule_code": rule.rule_code,
    }
    if level in {"P0", "P1"}:
        return (
            f"{level} preview: current value {metric_result.current_value} triggered "
            f"{rule.direction} rule [{rule.rule_code}].",
            struct,
        )
    return (
        f"{level} preview: current value {metric_result.current_value} did not generate a persisted alert.",
        struct,
    )


def _preview_group_key(item: AlertPreviewDTO) -> tuple:
    mr = item.metric_result
    return (
        mr.object_type,
        mr.object_code,
        mr.metric_code,
        mr.country,
        mr.scene,
        mr.os,
        mr.customer_group,
        mr.stat_date,
        mr.granularity,
        item.rule.rule_code if item.rule else None,
    )


def _parent_level(child_level: str) -> str | None:
    try:
        idx = _HIERARCHY.index(child_level)
    except ValueError:
        return None
    return _HIERARCHY[idx - 1] if idx > 0 else None


def _candidate_parents(
    child: AlertPreviewDTO,
    level_map: dict[str, list[AlertPreviewDTO]],
    child_level: str,
) -> list[AlertPreviewDTO]:
    candidates = []
    current_level = child_level
    while True:
        parent_level = _parent_level(current_level)
        if parent_level is None:
            return candidates
        parent = _find_matching_parent(child, level_map.get(parent_level, []), current_level)
        if parent is not None:
            candidates.append(parent)
        current_level = parent_level


def _find_matching_parent(child: AlertPreviewDTO, parents: list[AlertPreviewDTO], child_level: str) -> AlertPreviewDTO | None:
    if child_level == "app_id+channel":
        for parent in parents:
            if parent.metric_result.app_id == child.metric_result.app_id:
                return parent
        return None
    return parents[0] if parents else None


def _apply_preview_pair(parent: AlertPreviewDTO, child: AlertPreviewDTO) -> None:
    if parent.level == "P0":
        child.suppression.suppressed = True
        child.suppression.suppressed_by_preview_id = parent.preview_id
    elif parent.level == "P1":
        if child.level == "P1":
            child.suppression.suppressed = True
            child.suppression.suppressed_by_preview_id = parent.preview_id
        elif child.level == "P0":
            note = f"Independent child P0 preview id={child.preview_id} at {child.metric_result.aggregation_level}"
            parent.suppression.independent_child_note = (
                f"{parent.suppression.independent_child_note}; {note}"
                if parent.suppression.independent_child_note
                else note
            )
