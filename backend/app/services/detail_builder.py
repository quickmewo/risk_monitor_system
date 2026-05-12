"""Build object/alert detail payloads from metric_result rows."""
from __future__ import annotations

import json
from typing import Any

from evaluator.direction_handlers import evaluate_direction
from evaluator.rule_registry import find_rule_for_result


METRIC_ORDER: dict[str, list[str]] = {
    "feature": ["missing_rate", "psi", "vif"],
    "model_score": ["auc", "ks", "lift", "psi", "mean", "std", "skew"],
    "rule": [],
}

METRIC_LABEL: dict[str, str] = {
    "missing_rate": "缺失率",
    "psi": "PSI",
    "vif": "VIF",
    "auc": "AUC",
    "auc_baseline_drop": "AUC较基准下降",
    "z_score_drift": "Z-Score Drift",
    "top10_lift": "Top10 Lift",
    "ks": "KS",
    "lift": "Lift",
    "mean": "均值 μ",
    "std": "标准差 σ",
    "skew": "Skew",
    "hit_rate": "命中率",
    "hit_count": "命中笔数",
}

METRIC_UNIT: dict[str, str] = {
    "missing_rate": "percent",
    "hit_rate": "percent",
    "hit_count": "count",
}

CHART_KEY_BY_TYPE = {
    "feature": ("distribution", "distribution"),
    "rule": ("group_compare", "group_compare"),
    "model_score": ("score_distribution", "score_distribution"),
}

STATUS_PRIORITY = {
    "P0": 5,
    "P1": 4,
    "display_only": 3,
    "pending": 2,
    "normal": 1,
    "no_rule": 0,
}


def metric_label(metric_code: str | None) -> str:
    if not metric_code:
        return ""
    return METRIC_LABEL.get(metric_code, metric_code)


def metric_order(object_type: str) -> list[str]:
    return METRIC_ORDER.get(object_type, [])


def _value(obj: Any, attr: str, default=None):
    if isinstance(obj, dict):
        return obj.get(attr, default)
    return getattr(obj, attr, default)


def format_metric_value(metric_code: str, value: float | int | None) -> str:
    """统一格式化函数：除 missing_rate 显示为百分比外，其余保留 4 位小数。"""
    if value is None:
        return "—"
    n = float(value)
    if metric_code == "missing_rate":
        return f"{n * 100:.2f}%"
    return f"{n:.4f}"


def format_number(value: float | int | None) -> str:
    """普通数值格式化，始终保留 4 位小数，不去尾零。"""
    if value is None:
        return "—"
    return f"{float(value):.4f}"


def format_display_value(metric_code: str, value: float | int | None) -> str:
    return format_metric_value(metric_code, value)


def format_delta(metric_code: str, delta: float | int | None) -> str:
    """Delta 格式化：missing_rate 显示为百分点（X.XX pp），其余保留 4 位小数带 ± 前缀。"""
    if delta is None:
        return ""
    sign = "+" if delta > 0 else ""
    if metric_code == "missing_rate":
        return f"{sign}{format_metric_value(metric_code, delta)} pp"
    return f"{sign}{format_metric_value(metric_code, delta)}"


def format_threshold_text(rule: Any | None, metric_code: str = "") -> str:
    """阈值说明：missing_rate 显示为百分比，其余保留 4 位小数。"""
    if rule is None:
        return ""
    p1 = _value(rule, "p1_threshold")
    p0 = _value(rule, "p0_threshold")
    if p1 is None and p0 is None:
        return ""
    p1_str = format_metric_value(metric_code, p1)
    p0_str = format_metric_value(metric_code, p0)
    return f"P1 阈值 {p1_str}，P0 阈值 {p0_str}"


def parse_extra_json(row: Any) -> dict:
    raw = _value(row, "extra_json")
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def pick_distribution(object_type: str, metric_rows: list[Any], focus_metric_code: str | None = None) -> tuple[str | None, dict | None]:
    key_pair = CHART_KEY_BY_TYPE.get(object_type)
    if not key_pair:
        return None, None
    chart_key, chart_type = key_pair
    # Prefer the row matching the focus metric (the alert event's metric_code).
    # Fall back to the first row with distribution data.
    ordered = metric_rows
    if focus_metric_code:
        focus_rows = [r for r in metric_rows if _value(r, "metric_code") == focus_metric_code]
        other_rows = [r for r in metric_rows if _value(r, "metric_code") != focus_metric_code]
        ordered = focus_rows + other_rows
    for row in ordered:
        payload = parse_extra_json(row)
        chart_data = payload.get(chart_key)
        if isinstance(chart_data, dict):
            return chart_type, chart_data
        if chart_key == "distribution" and isinstance(chart_data, list):
            return chart_type, normalize_distribution_list(chart_data)
    return chart_type, None


def normalize_distribution_list(rows: list[Any]) -> dict | None:
    bins = [row for row in rows if isinstance(row, dict)]
    if not bins:
        return None
    return {
        "xAxis": [str(row.get("bin_label") or row.get("bin_index") or "") for row in bins],
        "baseline": [row.get("baseline_pct") for row in bins],
        "current": [row.get("current_pct") for row in bins],
        "unit": "ratio",
    }


def rule_for_metric(row: Any, rules: list[Any]) -> Any | None:
    rule, _ = find_rule_for_result(row, rules)
    if rule is not None:
        return rule

    # 展示型指标（ks / lift / psi / mean / std / skew）本轮无 active 告警规则，
    # find_rule_for_result 已排除 direction in {display_only, pending} 的规则，
    # 因此这些展示型 metric_result 不会匹配到规则，默认 status="normal"，
    # 不会生成 alert_event。KPI 卡片默认普通展示；
    # 若真实告警指标（auc / auc_baseline_drop / top10_lift / z_score_drift）触发，
    # 通过 ALERT_TO_DISPLAY_STATUS 映射让对应展示卡按 P0/P1 状态高亮。
    for candidate in rules:
        if getattr(candidate, "rule_status", None) != "active":
            continue
        if getattr(candidate, "alert_enabled", None) != 1:
            continue
        if getattr(candidate, "object_type", None) != _value(row, "object_type"):
            continue
        if getattr(candidate, "metric_code", None) != _value(row, "metric_code"):
            continue
        if getattr(candidate, "country", "ALL") not in (_value(row, "country") or "ALL", "ALL"):
            continue
        if getattr(candidate, "object_code", "ALL") not in (_value(row, "object_code"), "ALL"):
            continue
        if getattr(candidate, "direction", None) in {"display_only", "pending"}:
            return candidate
    return None


def status_for_metric(row: Any, rules: list[Any], event: Any | None = None) -> tuple[str, Any | None]:
    if event is not None and _value(row, "metric_code") == _value(event, "metric_code"):
        return _value(event, "level", "normal"), rule_for_metric(row, rules)

    rule = rule_for_metric(row, rules)
    if rule is None:
        return "normal", None
    level = evaluate_direction(
        rule=rule,
        current_value=_value(row, "current_value"),
        baseline_value=_value(row, "baseline_value"),
        delta_value=_value(row, "delta_value"),
        delta_ratio=_value(row, "delta_ratio"),
    )
    if level == "no_rule":
        return "normal", rule
    return level, rule


def _extract_window_info_from_row(row: Any) -> dict | None:
    """Extract window_info from a metric_result row's extra_json."""
    payload = parse_extra_json(row)
    current_window = payload.get("current_window")
    baseline_window = payload.get("baseline_window")
    if current_window or baseline_window:
        return {
            "window_type": payload.get("window_type"),
            "current_window": current_window,
            "baseline_window": baseline_window,
        }
    return None


def build_kpi_cards(
    object_type: str,
    metric_rows: list[Any],
    rules: list[Any],
    event: Any | None = None,
    peer_events: list[Any] | None = None,
) -> list[dict]:
    """Build fixed-per-object-type KPI cards.

    Each metric_code gets exactly one card.  *peer_events* are the visible
    alert_events sharing the same dimension key as the focused event; they
    determine card status independently of which event the user clicked.
    """
    # Deduplicate metric_rows by metric_code.  If the focused event's
    # metric_code matches, prefer the row with the same granularity.
    event_metric = _value(event, "metric_code") if event else None
    event_granularity = _value(event, "granularity") if event else None

    rows_by_metric: dict[str, Any] = {}
    for row in metric_rows:
        code = _value(row, "metric_code")
        if code not in rows_by_metric:
            rows_by_metric[code] = row
            continue
        # Prefer the row whose granularity matches the focused event's.
        if code == event_metric and _value(row, "granularity") == event_granularity:
            rows_by_metric[code] = row

    # Mapping: alert metric_code -> display card metric_code to highlight.
    # When these alert metrics fire, the corresponding display card should reflect the alert level.
    ALERT_TO_DISPLAY_STATUS: dict[str, str] = {
        "auc": "auc",
        "auc_baseline_drop": "auc",
        "top10_lift": "lift",
        "z_score_drift": "mean",
    }

    # Build peer event lookup by metric_code.
    event_by_metric: dict[str, Any] = {}
    for pe in (peer_events or []):
        mc = _value(pe, "metric_code")
        existing = event_by_metric.get(mc)
        if existing is None or STATUS_PRIORITY.get(_value(pe, "level"), 0) > STATUS_PRIORITY.get(_value(existing, "level"), 0):
            event_by_metric[mc] = pe

    # Build cascading alert status for display cards.
    # Keyed by display card metric_code -> highest alert level from mapped alerts.
    alert_status_by_display_card: dict[str, str] = {}
    for alert_mc, card_mc in ALERT_TO_DISPLAY_STATUS.items():
        pe = event_by_metric.get(alert_mc)
        if pe is None:
            continue
        existing_status = alert_status_by_display_card.get(card_mc)
        if existing_status is None or STATUS_PRIORITY.get(_value(pe, "level"), 0) > STATUS_PRIORITY.get(existing_status, 0):
            alert_status_by_display_card[card_mc] = _value(pe, "level")

    cards = []
    for code in metric_order(object_type):
        row = rows_by_metric.get(code)
        peer = event_by_metric.get(code)

        # Card status: cascade from alert mapping takes priority over own peer event.
        cascaded = alert_status_by_display_card.get(code)
        own_status = _value(peer, "level", "normal") if peer else "normal"
        if cascaded is not None and STATUS_PRIORITY.get(cascaded, 0) > STATUS_PRIORITY.get(own_status, 0):
            status = cascaded
        elif peer is not None:
            status = own_status
        else:
            status = "normal"

        if row is None:
            # No metric_result for this metric_code — empty placeholder card.
            status = _value(peer, "level", "normal") if peer else "normal"
            cards.append({
                "label": metric_label(code),
                "metric_code": code,
                "value": None,
                "display_value": "—",
                "granularity": None,
                "baseline": None,
                "baseline_display": "—",
                "delta": None,
                "delta_display": "",
                "threshold_text": "",
                "status": status,
                "unit": METRIC_UNIT.get(code, "number"),
                "window_info": None,
            })
            continue

        # Determine card status:
        #   1. If a peer_event exists for this metric_code → use its level.
        #   2. Otherwise, evaluate via RuleEvaluator.
        rule = rule_for_metric(row, rules)
        if peer is not None:
            status = _value(peer, "level", "normal")
        else:
            level_eval, rule = status_for_metric(row, rules, event=None)
            status = level_eval

        delta = _value(row, "delta_value")
        cards.append({
            "label": metric_label(code),
            "metric_code": code,
            "value": _value(row, "current_value"),
            "display_value": format_display_value(code, _value(row, "current_value")),
            "granularity": _value(row, "granularity"),
            "baseline": _value(row, "baseline_value"),
            "baseline_display": format_display_value(code, _value(row, "baseline_value")),
            "delta": delta,
            "delta_display": format_delta(code, delta),
            "threshold_text": format_threshold_text(rule, code),
            "status": status,
            "unit": METRIC_UNIT.get(code, "number"),
            "window_info": _extract_window_info_from_row(row),
        })
    return cards


def build_active_metric_alerts(peer_events: list[Any]) -> list[dict]:
    """Build the active_metric_alerts helper from peer_events."""
    alerts = []
    seen: set[str] = set()
    for ev in peer_events:
        mc = _value(ev, "metric_code")
        # Keep highest-level per metric_code.
        if mc in seen:
            continue
        seen.add(mc)
        alerts.append({
            "metric_code": mc,
            "granularity": _value(ev, "granularity"),
            "level": _value(ev, "level"),
            "event_id": _value(ev, "id") or _value(ev, "event_id"),
        })
    return alerts


def serialize_metric_row(row: Any, rules: list[Any], event: Any | None = None) -> dict:
    status, rule = status_for_metric(row, rules, event)
    return {
        "metric_code": _value(row, "metric_code"),
        "metric_label": metric_label(_value(row, "metric_code")),
        "stat_date": _value(row, "stat_date"),
        "granularity": _value(row, "granularity"),
        "aggregation_level": _value(row, "aggregation_level"),
        "scene": _value(row, "scene"),
        "os": _value(row, "os"),
        "customer_group": _value(row, "customer_group"),
        "app_id": _value(row, "app_id"),
        "channel": _value(row, "channel"),
        "current_value": _value(row, "current_value"),
        "baseline_value": _value(row, "baseline_value"),
        "delta_value": _value(row, "delta_value"),
        "delta_ratio": _value(row, "delta_ratio"),
        "sample_count": _value(row, "sample_count"),
        "level": status,
        "matched_rule": getattr(rule, "rule_code", None) if rule else None,
        "dimension_display": format_dimension_display(row),
    }


def latest_status_for_cards(cards: list[dict]) -> str:
    status = "no_rule"
    for card in cards:
        card_status = card.get("status") or "normal"
        if STATUS_PRIORITY.get(card_status, 0) > STATUS_PRIORITY.get(status, 0):
            status = card_status
    return status


def normalize_app(value: str | None) -> str:
    if not value:
        return ""
    return value.replace("app_", "")


def format_dimension_display(row_or_event: Any) -> str:
    tags: list[str] = []
    app_id = _value(row_or_event, "app_id", "ALL")
    channel = _value(row_or_event, "channel", "ALL")
    customer_group = _value(row_or_event, "customer_group", "ALL")
    scene = _value(row_or_event, "scene", "ALL")
    os_value = _value(row_or_event, "os", "ALL")

    tags.append("ALL App" if app_id == "ALL" else f"App {normalize_app(app_id)}")
    tags.append("ALL 渠道" if channel == "ALL" else str(channel))
    tags.append("ALL 客群" if customer_group == "ALL" else str(customer_group))
    if scene and scene != "ALL":
        tags.append(str(scene))
    if os_value and os_value != "ALL":
        tags.append(str(os_value))
    return " / ".join(tags)


def metric_display(metric_code: str, value: float | int | None) -> str:
    return f"{metric_label(metric_code)} {format_display_value(metric_code, value)}"
