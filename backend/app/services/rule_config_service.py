"""Shared rule configuration normalization, validation, and serialization helpers."""
from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import uuid4

from evaluator.scope_parser import ALLOWED_SCOPE_DIMS, parse_scope_expr
from seed.validators import ALLOWED_HIERARCHIES, validate_aggregation_hierarchy

VALID_RULE_LEVELS = {"global", "country", "object"}
VALID_RULE_STATUSES = {"draft", "active", "disabled"}
VALID_DIRECTIONS = {
    "higher_abnormal",
    "lower_abnormal",
    "baseline_increase_abnormal",
    "baseline_decrease_abnormal",
    "baseline_both_shift_abnormal",
    "display_only",
    "pending",
}
VALID_COMPARE_TYPES = {"fixed_threshold", "historical_baseline"}
VALID_BASELINE_TYPES = {
    "none",
    "not_applicable",
    "current_day",
    "last_1d",
    "previous_natural_week_distribution",
    "last_two_natural_weeks",
    "last_4_week_metric_std",
    "last_4_natural_weeks_std",
    "historical_category_set",
    "model_online_auc",
    "baseline_score_mean_std",
    "category_lift_baseline",
}
VALID_OBJECT_TYPES = {"feature", "model_score", "rule"}


class RuleValidationError(ValueError):
    pass


def _str(value: Any) -> str:
    return str(value or "").strip()


def _none_if_empty(value: Any) -> str | None:
    text = _str(value)
    return text or None


def _float_or_none(value: Any) -> float | None:
    text = _str(value)
    if not text:
        return None
    return float(text)


def normalize_scope_dimensions(value: Any, expr: str) -> str | None:
    dims = []
    raw = value if isinstance(value, list) else _str(value).split(",") if _str(value) else []
    for item in raw:
        dim = _str(item)
        if dim and dim not in dims:
            dims.append(dim)
    for dim in parse_scope_expr(expr).keys():
        if dim not in dims:
            dims.append(dim)
    return ",".join(dims) if dims else None


def normalize_rule_payload(payload: dict[str, Any], *, current_country: str | None = None) -> dict[str, Any]:
    current_country = _str(current_country).upper() or None
    rule_level = _str(payload.get("rule_level")).lower() or "country"
    country = _str(payload.get("country")).upper()
    if not country:
        country = current_country or "ALL"
    object_code = _str(payload.get("object_code")) or "ALL"
    metric_code = _str(payload.get("metric_code"))
    if rule_level == "global":
        country = "ALL"
        object_code = "ALL"
    elif rule_level == "country":
        if country == "ALL" and current_country:
            country = current_country
        object_code = "ALL"
    expr = _str(payload.get("analysis_scope_expr")) or "ALL"
    normalized = {
        "rule_code": _str(payload.get("rule_code")),
        "rule_name": _str(payload.get("rule_name")),
        "rule_level": rule_level,
        "rule_status": _str(payload.get("rule_status")).lower() or "draft",
        "alert_enabled": 1 if int(payload.get("alert_enabled", 1) or 0) else 0,
        "object_type": _str(payload.get("object_type")).lower(),
        "object_code": object_code,
        "metric_code": metric_code,
        "country": country,
        "analysis_scope_expr": expr,
        "aggregation_hierarchy": _str(payload.get("aggregation_hierarchy")) or "ALL",
        "direction": _str(payload.get("direction")),
        "compare_type": _str(payload.get("compare_type")),
        "baseline_type": _str(payload.get("baseline_type")) or "not_applicable",
        "p1_threshold": _float_or_none(payload.get("p1_threshold")),
        "p0_threshold": _float_or_none(payload.get("p0_threshold")),
        "threshold_unit": _none_if_empty(payload.get("threshold_unit")),
        "remark": _none_if_empty(payload.get("remark")),
        "locate_dimensions": _none_if_empty(payload.get("locate_dimensions")) or "app_id,channel",
    }
    normalized["analysis_scope_dimensions"] = normalize_scope_dimensions(payload.get("analysis_scope_dimensions"), normalized["analysis_scope_expr"])
    return normalized


def validate_rule_payload(payload: dict[str, Any], *, current_country: str | None = None) -> tuple[dict[str, Any], list[str], list[str]]:
    normalized = normalize_rule_payload(payload, current_country=current_country)
    errors: list[str] = []
    warnings: list[str] = []

    for field in [
        "rule_code",
        "rule_name",
        "rule_level",
        "rule_status",
        "object_type",
        "object_code",
        "metric_code",
        "country",
        "direction",
        "compare_type",
        "baseline_type",
    ]:
        if field != "object_code" and not normalized.get(field):
            errors.append(f"{field} 不能为空")

    if normalized["rule_level"] not in VALID_RULE_LEVELS:
        errors.append(f"rule_level 非法: {normalized['rule_level']}")
    if normalized["rule_status"] not in VALID_RULE_STATUSES:
        errors.append(f"rule_status 非法: {normalized['rule_status']}")
    if normalized["object_type"] not in VALID_OBJECT_TYPES:
        errors.append(f"object_type 非法: {normalized['object_type']}")
    if normalized["direction"] not in VALID_DIRECTIONS:
        errors.append(f"direction 非法: {normalized['direction']}")
    if normalized["compare_type"] not in VALID_COMPARE_TYPES:
        errors.append(f"compare_type 非法: {normalized['compare_type']}")
    if normalized["baseline_type"] not in VALID_BASELINE_TYPES:
        errors.append(f"baseline_type 非法: {normalized['baseline_type']}")

    if normalized["rule_level"] == "global":
        if normalized["country"] != "ALL":
            errors.append("global 规则必须使用 country=ALL")
        if normalized["object_code"] != "ALL":
            errors.append("global 规则必须使用 object_code=ALL")
    elif normalized["rule_level"] == "country":
        if normalized["country"] == "ALL":
            errors.append("country 规则必须绑定具体国家")
        if normalized["object_code"] != "ALL":
            errors.append("country 规则必须使用 object_code=ALL")
    elif normalized["rule_level"] == "object":
        if normalized["object_code"] == "ALL":
            errors.append("object 规则必须绑定具体对象")

    try:
        parsed_scope = parse_scope_expr(normalized["analysis_scope_expr"])
    except ValueError as exc:
        parsed_scope = {}
        errors.append(str(exc))
    dims = [dim for dim in (normalized.get("analysis_scope_dimensions") or "").split(",") if dim]
    for dim in dims:
        if dim not in ALLOWED_SCOPE_DIMS:
            errors.append(f"analysis_scope_dimensions 非法维度: {dim}")
    if dims and any(dim not in dims for dim in parsed_scope.keys()):
        errors.append("analysis_scope_expr 中出现了未包含在 analysis_scope_dimensions 里的维度")

    ok, hierarchy_error = validate_aggregation_hierarchy(normalized["aggregation_hierarchy"])
    if not ok:
        errors.append(hierarchy_error)

    p1 = normalized["p1_threshold"]
    p0 = normalized["p0_threshold"]
    if normalized["direction"] not in {"display_only", "pending"}:
        if p1 is None:
            errors.append("非 display_only/pending 规则必须填写 p1_threshold")
        if p0 is None:
            errors.append("非 display_only/pending 规则必须填写 p0_threshold")
    if p1 is not None and p0 is not None:
        if normalized["direction"] in {"higher_abnormal", "baseline_increase_abnormal", "baseline_both_shift_abnormal", "baseline_decrease_abnormal"} and p0 <= p1:
            errors.append("当前 direction 下必须满足 p0_threshold > p1_threshold")
        if normalized["direction"] == "lower_abnormal" and p0 >= p1:
            errors.append("lower_abnormal 下必须满足 p0_threshold < p1_threshold")

    if normalized["compare_type"] == "fixed_threshold" and normalized["baseline_type"] not in {"none", "not_applicable"}:
        warnings.append("fixed_threshold 通常应使用 not_applicable/none baseline_type")
    if normalized["compare_type"] == "historical_baseline" and normalized["baseline_type"] in {"none", "not_applicable"}:
        warnings.append("historical_baseline 通常应使用真实 baseline_type")

    return normalized, errors, warnings


def build_rule_identity(prefix: str = "rule") -> str:
    ts = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    return f"{prefix}_{ts}_{uuid4().hex[:8]}"


def serialize_rule(rule: Any) -> dict[str, Any]:
    created_at = getattr(rule, "created_at", None)
    updated_at = getattr(rule, "updated_at", None)
    return {
        "rule_id": rule.id,
        "rule_code": rule.rule_code,
        "rule_name": rule.rule_name,
        "rule_level": rule.rule_level,
        "rule_status": rule.rule_status,
        "alert_enabled": rule.alert_enabled,
        "object_type": rule.object_type,
        "object_code": rule.object_code,
        "metric_code": rule.metric_code,
        "country": rule.country,
        "analysis_scope_dimensions": rule.analysis_scope_dimensions,
        "analysis_scope_expr": rule.analysis_scope_expr,
        "locate_dimensions": rule.locate_dimensions,
        "aggregation_hierarchy": rule.aggregation_hierarchy,
        "direction": rule.direction,
        "compare_type": rule.compare_type,
        "baseline_type": rule.baseline_type,
        "p1_threshold": rule.p1_threshold,
        "p0_threshold": rule.p0_threshold,
        "threshold_unit": rule.threshold_unit,
        "version": rule.version,
        "remark": rule.remark,
        "created_at": created_at.isoformat() if isinstance(created_at, datetime) else created_at,
        "updated_at": updated_at.isoformat() if isinstance(updated_at, datetime) else updated_at,
    }


def apply_rule_payload(rule: Any, payload: dict[str, Any], *, increment_version: bool) -> Any:
    for field, value in payload.items():
        setattr(rule, field, value)
    if increment_version:
        rule.version = int(getattr(rule, "version", 0) or 0) + 1
    return rule
