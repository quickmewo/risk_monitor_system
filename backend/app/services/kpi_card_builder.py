"""KPI card builders for object-centric alert details."""
from __future__ import annotations

import json
from typing import Any

from app.services.detail_builder import (
    METRIC_UNIT,
    STATUS_PRIORITY,
    format_delta,
    format_display_value,
    format_threshold_text,
    metric_label,
    metric_order,
    rule_for_metric,
    status_for_metric,
)


FEATURE_KPI_DEFINITIONS: dict[str, dict[str, Any]] = {
    "psi": {
        "calculation_method": "当前窗口特征取值分布 vs 基准窗口特征取值分布的 Population Stability Index",
        "baseline_desc": "需要 baseline distribution",
        "threshold_text": "P1 > 0.2，P0 > 0.3",
        "is_alert_metric": True,
    },
    "psi_std_4w": {
        "calculation_method": "最近 4 个自然周 PSI 的标准差",
        "baseline_desc": "最近 4 个自然周 PSI",
        "threshold_text": "P1 > 0.1，P0 > 0.17",
        "is_alert_metric": True,
    },
    "missing_rate": {
        "calculation_method": "该特征 NULL 样本数 / 总样本数",
        "baseline_desc": "当前日窗口",
        "threshold_text": "P1 > 90%，P0 > 95%",
        "is_alert_metric": True,
    },
    "missing_rate_std_4w": {
        "calculation_method": "最近 4 周该特征缺失率标准差",
        "baseline_desc": "最近 4 周缺失率",
        "threshold_text": "P1 > 5%，P0 > 10%",
        "is_alert_metric": True,
    },
    "new_cate_ratio": {
        "calculation_method": "当前窗口该特征新增类别样本占比",
        "baseline_desc": "当前窗口类别集合 vs 基准类别集合",
        "threshold_text": "P1 > 1%，P0 > 5%",
        "is_alert_metric": True,
    },
    "lift_deviation": {
        "calculation_method": "当前周该特征分箱的加权 Lift 偏差",
        "baseline_desc": "当前周特征分箱与风险表现",
        "threshold_text": "P1 > 0.2，P0 > 0.4",
        "is_alert_metric": True,
    },
    "vif": {
        "calculation_method": "该特征的方差膨胀因子，用于多重共线性观察",
        "baseline_desc": "展示型诊断指标",
        "threshold_text": "展示类，不生成 P0/P1",
        "is_alert_metric": False,
        "is_display_only": True,
    },
}


MODEL_SCORE_KPI_DEFINITIONS: dict[str, dict[str, Any]] = {
    "auc_baseline_drop": {
        "calculation_method": "baseline_auc - current_auc",
        "baseline_desc": "当前 AUC vs 基准 AUC",
        "threshold_text": "P1 > 0.05，P0 > 0.1",
        "is_alert_metric": True,
    },
    "auc": {
        "calculation_method": "当前窗口 AUC",
        "baseline_desc": "当前窗口模型效果",
        "threshold_text": "P1 < 0.55，P0 < 0.52",
        "is_alert_metric": True,
    },
    "z_score_drift": {
        "calculation_method": "abs((μ_current - μ_base) / σ_base)",
        "baseline_desc": "模型分当前分布 vs 基准分布",
        "threshold_text": "P1 > 0.1，P0 > 0.5",
        "is_alert_metric": True,
    },
    "top10_lift": {
        "calculation_method": "Top 10% score lift",
        "baseline_desc": "模型分高分段表现",
        "threshold_text": "P1 > 0.6，P0 > 1",
        "is_alert_metric": True,
    },
    "ks": {
        "calculation_method": "KS statistic",
        "baseline_desc": "模型分正负样本累计分布差异",
        "threshold_text": "展示类，不生成 P0/P1",
        "is_alert_metric": False,
        "is_display_only": True,
    },
    "mean": {
        "calculation_method": "avg(score)",
        "baseline_desc": "模型分当前窗口分布摘要",
        "threshold_text": "展示类",
        "is_alert_metric": False,
        "is_display_only": True,
    },
    "std": {
        "calculation_method": "stddev(score)",
        "baseline_desc": "模型分当前窗口分布摘要",
        "threshold_text": "展示类",
        "is_alert_metric": False,
        "is_display_only": True,
    },
    "skew": {
        "calculation_method": "skewness(score)",
        "baseline_desc": "模型分当前窗口分布摘要",
        "threshold_text": "展示类",
        "is_alert_metric": False,
        "is_display_only": True,
    },
}

RULE_KPI_DEFINITIONS: dict[str, dict[str, Any]] = {
    "approval_rate": {
        "calculation_method": "rule__approve = 1 样本数 / 总样本数",
        "baseline_desc": "ClickHouse 当前窗口聚合",
        "threshold_text": "按规则配置判断",
        "is_alert_metric": True,
    },
    "hit_rate": {
        "calculation_method": "规则命中样本数 / 总样本数",
        "baseline_desc": "ClickHouse 当前窗口聚合",
        "threshold_text": "按规则配置判断",
        "is_alert_metric": True,
    },
}


def build_detail_kpi_cards(
    object_type: str,
    metric_rows: list[Any],
    rules: list[Any],
    event: Any | None = None,
    peer_events: list[Any] | None = None,
) -> list[dict]:
    rows_by_metric = _rows_by_metric(metric_rows, event)
    events_by_metric = _events_by_metric(peer_events or [])
    cards = []
    card_metric_order = metric_order(object_type)
    if object_type == "rule" and rows_by_metric:
        card_metric_order = [code for code in card_metric_order if code in rows_by_metric]
    for code in card_metric_order:
        definition = _definition_for(object_type, code)
        row = rows_by_metric.get(code)
        peer = events_by_metric.get(code)
        source = row or peer or (event if event is not None and _value(event, "metric_code") == code else None)

        if source is None:
            cards.append(_unavailable_card(object_type, event, code, definition))
            continue

        is_event_source = _has_attr(source, "reason_struct_json")
        value = _value(source, "current_value")
        has_value = value is not None
        rule = rule_for_metric(source, rules)
        status = _value(source, "level") if is_event_source else status_for_metric(source, rules, event=None)[0]
        if not has_value:
            cards.append(_unavailable_card(object_type, event, code, definition))
            continue

        event_reason = _parse_reason_struct(source) if is_event_source else {}
        metric_extra = _metric_extra_from_reason(event_reason)
        threshold = _value(source, "threshold_text") if is_event_source else format_threshold_text(rule, code)
        threshold = threshold or definition.get("threshold_text", "")
        sample_count = _value(source, "sample_count") or metric_extra.get("total_count")
        data_source = _data_source(source, is_event_source, event_reason)
        compare_desc = _compare_desc(status)

        cards.append(
            {
                "object_type": _value(source, "object_type", object_type),
                "object_code": _value(source, "object_code", _value(event, "object_code")),
                "metric_code": code,
                "metric_name": metric_label(code),
                "label": metric_label(code),
                "value": value,
                "formatted_value": format_display_value(code, value),
                "display_value": format_display_value(code, value),
                "status": status,
                "severity": status if status in {"P0", "P1"} else None,
                "is_alert_metric": bool(definition.get("is_alert_metric", True)),
                "is_display_only": bool(definition.get("is_display_only", False)),
                "has_value": True,
                "calculation_method": definition.get("calculation_method", ""),
                "baseline_desc": definition.get("baseline_desc", ""),
                "threshold_text": threshold,
                "compare_desc": compare_desc,
                "data_source": data_source,
                "sample_count": sample_count,
                "unavailable_reason": None,
                "extra": metric_extra,
                # Legacy fields consumed by current frontend.
                "granularity": _value(source, "granularity"),
                "baseline": _value(source, "baseline_value"),
                "baseline_display": format_display_value(code, _value(source, "baseline_value")),
                "delta": _value(source, "delta_value"),
                "delta_display": format_delta(code, _value(source, "delta_value")),
                "unit": METRIC_UNIT.get(code, "number"),
                "window_info": None,
            }
        )
    return cards


def enrich_kpi_cards_with_chart_blocks(kpi_cards: list[dict], chart_blocks: list[dict]) -> list[dict]:
    """Fill KPI card count extras from object distribution blocks when needed."""
    missing_counts = _missing_counts_from_chart_blocks(chart_blocks)
    if not missing_counts:
        return kpi_cards
    for card in kpi_cards:
        if card.get("metric_code") != "missing_rate" or not card.get("has_value"):
            continue
        extra = dict(card.get("extra") or {})
        extra.setdefault("missing_count", missing_counts["missing_count"])
        extra.setdefault("total_count", missing_counts["total_count"])
        card["extra"] = extra
        card["sample_count"] = card.get("sample_count") or missing_counts["total_count"]
    return kpi_cards


def _rows_by_metric(metric_rows: list[Any], event: Any | None) -> dict[str, Any]:
    event_metric = _value(event, "metric_code") if event else None
    event_granularity = _value(event, "granularity") if event else None
    rows: dict[str, Any] = {}
    for row in metric_rows:
        code = _value(row, "metric_code")
        if code not in rows:
            rows[code] = row
        elif code == event_metric and _value(row, "granularity") == event_granularity:
            rows[code] = row
    return rows


def _missing_counts_from_chart_blocks(chart_blocks: list[dict]) -> dict | None:
    for block in chart_blocks:
        if block.get("block_type") != "object_value_distribution":
            continue
        for chart in block.get("charts") or []:
            if chart.get("chart_type") != "missing_non_missing_ratio":
                continue
            extra = chart.get("extra") or {}
            if extra.get("missing_count") is not None and extra.get("total_count") is not None:
                return {
                    "missing_count": int(extra["missing_count"]),
                    "total_count": int(extra["total_count"]),
                }
    return None


def _events_by_metric(peer_events: list[Any]) -> dict[str, Any]:
    events: dict[str, Any] = {}
    for event in peer_events:
        code = _value(event, "metric_code")
        existing = events.get(code)
        if existing is None or STATUS_PRIORITY.get(_value(event, "level"), 0) > STATUS_PRIORITY.get(_value(existing, "level"), 0):
            events[code] = event
    return events


def _unavailable_card(object_type: str, event: Any | None, code: str, definition: dict) -> dict:
    return {
        "object_type": object_type,
        "object_code": _value(event, "object_code"),
        "metric_code": code,
        "metric_name": metric_label(code),
        "label": metric_label(code),
        "value": None,
        "formatted_value": "暂无数据",
        "display_value": "暂无数据",
        "status": "unavailable",
        "severity": None,
        "is_alert_metric": bool(definition.get("is_alert_metric", True)),
        "is_display_only": bool(definition.get("is_display_only", False)),
        "has_value": False,
        "calculation_method": definition.get("calculation_method", ""),
        "baseline_desc": definition.get("baseline_desc", ""),
        "threshold_text": definition.get("threshold_text", ""),
        "compare_desc": "",
        "data_source": None,
        "sample_count": None,
        "unavailable_reason": _unavailable_reason(code),
        "extra": {},
        # Legacy fields.
        "granularity": None,
        "baseline": None,
        "baseline_display": "—",
        "delta": None,
        "delta_display": "",
        "unit": METRIC_UNIT.get(code, "number"),
        "window_info": None,
    }


def _definition_for(object_type: str, metric_code: str) -> dict:
    if object_type == "feature":
        return FEATURE_KPI_DEFINITIONS.get(metric_code, {})
    if object_type == "model_score":
        return MODEL_SCORE_KPI_DEFINITIONS.get(metric_code, {})
    if object_type == "rule":
        return RULE_KPI_DEFINITIONS.get(metric_code, {})
    return {}


def _unavailable_reason(metric_code: str) -> str:
    if metric_code == "psi":
        return "当前 alert_event 未携带 PSI 计算结果；ClickHouse mock source 暂未生成 baseline distribution"
    if metric_code in {"psi_std_4w", "missing_rate_std_4w"}:
        return "当前 alert_event 未携带该波动率指标；需要历史窗口数据"
    if metric_code in {"new_cate_ratio", "lift_deviation"}:
        return "当前 ClickHouse mock source 暂未生成该指标结果"
    if metric_code == "vif":
        return "当前 ClickHouse mock source 暂未生成 VIF 展示指标"
    return "当前对象详情暂无该指标结果"


def _parse_reason_struct(event: Any) -> dict:
    raw = _value(event, "reason_struct_json")
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _metric_extra_from_reason(reason_struct: dict) -> dict:
    metric_extra = reason_struct.get("metric_extra")
    return metric_extra if isinstance(metric_extra, dict) else {}


def _row_extra(row: Any) -> dict:
    raw = _value(row, "extra_json")
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _data_source(source: Any, is_event_source: bool, reason_struct: dict) -> str:
    if is_event_source and reason_struct.get("source") == "clickhouse":
        return "alert_event / clickhouse_generated"
    if is_event_source:
        return "alert_event"

    row_extra = _row_extra(source)
    row_source = row_extra.get("source")
    if row_source == "clickhouse":
        return "clickhouse_realtime"
    if row_source:
        return str(row_source)
    return "legacy_metric_result"


def _compare_desc(status: str | None) -> str:
    if status == "P0":
        return "当前值超过 P0 阈值"
    if status == "P1":
        return "当前值超过 P1 阈值"
    if status == "normal":
        return "当前值未触发预警"
    return ""


def _has_attr(obj: Any, attr: str) -> bool:
    if isinstance(obj, dict):
        return attr in obj
    return hasattr(obj, attr)


def _value(obj: Any, attr: str, default=None):
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(attr, default)
    return getattr(obj, attr, default)
