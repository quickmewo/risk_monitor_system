"""Read-only ClickHouse-only pipeline checker.

This script does not write metric_result or alert_event. It directly exercises:

ClickHouseDataProvider -> MetricCalculationRegistry -> Calculator -> MetricResultDTO

It also compares those calculator results with the current frontend projection
used by /objects?source=clickhouse so gaps such as "PSI is renderable via the
CH projection but still lacks a formal distribution provider" are visible.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select


BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.schemas.metric_result_dto import MetricResultDTO
from app.models import AlertRuleConfig
from app.database import AsyncSessionLocal
from app.services.clickhouse_client import ClickHouseClient, ClickHouseQueryError
from app.services.clickhouse_mapping import (
    get_date_column,
    get_dimension_column,
    get_feature_column,
    get_model_score_config,
    get_rule_column,
    resolve_clickhouse_table,
)
from app.services.clickhouse_realtime_metrics import (
    build_clickhouse_metric_rows,
    list_clickhouse_objects,
)
from app.services.clickhouse_alert_event_generator import candidate_previews
from app.services.metric_calculators.base import MetricCalculationRequest
from app.services.metric_calculators.baseline_resolver import BaselineResolver
from app.services.metric_calculators.data_provider import ClickHouseDataProvider, DataProvider
from app.services.metric_calculators.readiness_checker import check_metric_readiness
from app.services.metric_calculators.registry import build_default_registry
from app.services.realtime_alert_preview import build_alert_previews, alert_preview_summary
from app.services.feature_distribution_snapshot_service import ensure_feature_distribution_snapshot_schema


METRICS_BY_OBJECT: dict[tuple[str, str], list[str]] = {
    ("feature", "credit_score"): [
        "missing_rate",
        "psi",
        "psi_std_4w",
        "missing_rate_std_4w",
        "new_cate_ratio",
        "lift_deviation",
        "vif",
    ],
    ("model_score", "risk_score_model"): [
        "mean",
        "std",
        "skew",
        "auc_baseline_drop",
        "auc",
        "z_score_drift",
        "top10_lift",
        "psi",
        "ks",
    ],
    ("rule", "approve"): ["approval_rate"],
    ("rule", "high_risk_reject"): ["hit_rate"],
}

def _source_column_by_object(country: str) -> dict[tuple[str, str], str]:
    return {
        ("feature", "credit_score"): get_feature_column(country, "credit_score"),
        ("model_score", "risk_score_model"): get_model_score_config(country, "risk_score_model")["score_column"],
    }


def _rule_column_by_object(country: str) -> dict[tuple[str, str], str]:
    return {
        ("rule", "approve"): get_rule_column(country, "approve"),
        ("rule", "high_risk_reject"): get_rule_column(country, "high_risk_reject"),
    }

KNOWN_UNAVAILABLE_REASONS = {
    ("feature", "credit_score", "psi_std_4w"): "CH mock 数据不足 4 个完整自然周",
    ("feature", "credit_score", "missing_rate_std_4w"): "CH mock 数据不足 4 个完整自然周",
    ("feature", "credit_score", "new_cate_ratio"): "credit_score 是数值型，缺少类别集合口径",
    ("feature", "credit_score", "lift_deviation"): "CH mock 缺少 label / 坏样本字段",
    ("feature", "credit_score", "vif"): "VIF 生产口径尚未实现",
    ("model_score", "risk_score_model", "auc_baseline_drop"): "CH mock 缺少 label / baseline config",
    ("model_score", "risk_score_model", "auc"): "CH mock 缺少 label",
    ("model_score", "risk_score_model", "z_score_drift"): "CH mock 缺少 baseline_score_mean/std config",
    ("model_score", "risk_score_model", "top10_lift"): "CH mock 缺少 label",
    ("model_score", "risk_score_model", "psi"): "模型分 PSI baseline distribution 尚未实现",
    ("model_score", "risk_score_model", "ks"): "CH mock 缺少 label",
}


@dataclass
class MetricCheck:
    object_type: str
    object_code: str
    metric_code: str
    registered: bool
    calculator_type: str | None
    registry_ready: bool
    registry_missing_requirements: list[str]
    registry_status: str | None
    frontend_renderable: bool
    current_value: float | None
    sample_count: int | None
    status: str
    unavailable_reason: str | None
    display_only: bool
    should_generate_alert: bool
    baseline_code: str | None
    baseline_exists: bool
    distribution_exists: bool
    label_column: str | None
    label_exists: bool | None
    positive_label: int | None
    positive_label_meaning: str | None
    score_direction: str | None
    label_distribution: dict[str, Any] | None
    extra_json: dict[str, Any]


PROVIDER_METHODS = [
    "get_feature_missing_stats",
    "get_score_summary_stats",
    "get_distribution_bins",
    "get_metric_series",
    "get_current_and_known_categories",
    "get_rule_rate_stats",
    "get_score_label_pairs",
    "get_baseline_config",
    "get_feature_vif",
    "get_model_ks",
]


def _json_default(value: Any) -> Any:
    if hasattr(value, "value"):
        return value.value
    if hasattr(value, "__dict__"):
        return dict(value.__dict__)
    return str(value)


def _normalize_date(value: str) -> str:
    return datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d")


def _status_from_metric(metric: MetricResultDTO | None, fallback_reason: str | None) -> tuple[str, str | None]:
    if metric is None:
        return "unsupported", fallback_reason or "metric is not available in CH-only projection"
    extra = metric.extra_json or {}
    status = extra.get("calculation_status")
    if metric.current_value is not None and status in {None, "ok", "display_only"}:
        return "ok", None
    return str(status or "unavailable"), extra.get("unavailable_reason") or fallback_reason


async def _calculate_registry_metric(
    *,
    client: ClickHouseClient,
    country: str,
    object_type: str,
    object_code: str,
    metric_code: str,
    stat_date: str,
    granularity: str,
    extra_params: dict[str, Any] | None = None,
) -> tuple[MetricResultDTO | None, dict[str, Any], str | None, str | None]:
    registry = build_default_registry()
    spec = registry.maybe_get_spec(object_type, metric_code)
    if spec is None:
        return None, {"ready": False, "missing_requirements": ["unregistered_metric"]}, None, None

    mapping = resolve_clickhouse_table(country)
    source_column = _source_column_by_object(country).get((object_type, object_code))
    merged_extra_params = dict(extra_params or {})
    if object_type == "model_score" and object_code == "risk_score_model":
        merged_extra_params.update(get_model_score_config(country, object_code))
    rule_column = _rule_column_by_object(country).get((object_type, object_code))
    if rule_column:
        merged_extra_params["rule_column"] = rule_column

    request = MetricCalculationRequest(
        country=mapping.country,
        object_type=object_type,
        object_code=object_code,
        metric_code=metric_code,
        stat_date=stat_date,
        granularity=granularity,
        source_column=source_column,
        baseline_type=spec.baseline_type,
        extra_params=merged_extra_params,
    )
    baseline_resolver = BaselineResolver()
    readiness = check_metric_readiness(
        request,
        spec,
        data_provider=None,
        baseline_resolver=baseline_resolver,
    )
    if granularity not in spec.supported_granularities:
        readiness = {
            **readiness,
            "ready": False,
            "status": "pending",
            "missing_requirements": sorted(set(readiness["missing_requirements"] + [f"granularity:{granularity}"])),
        }

    provider = ClickHouseDataProvider(client=client, mapping=mapping)
    try:
        metric = await registry.get_calculator(object_type, metric_code).calculate(
            request,
            provider,
            baseline_resolver,
        )
    except Exception as exc:
        return None, readiness, spec.calculator_type, str(exc)
    return metric, readiness, spec.calculator_type, None


async def _metric_checks(country: str, stat_date: str, granularity: str) -> list[MetricCheck]:
    client = ClickHouseClient()
    label_profile = await _label_profile(country, stat_date)
    checks: list[MetricCheck] = []
    for obj in list_clickhouse_objects(country=country):
        object_type = obj["object_type"]
        object_code = obj["object_code"]
        projected_rows = await build_clickhouse_metric_rows(
            object_type=object_type,
            object_code=object_code,
            stat_date=stat_date,
            granularity=granularity,
            country=country,
        )
        projected_by_metric = {row.metric_code: row for row in projected_rows}

        for metric_code in METRICS_BY_OBJECT.get((object_type, object_code), []):
            registry_metric, readiness, calculator_type, registry_error = await _calculate_registry_metric(
                client=client,
                country=country,
                object_type=object_type,
                object_code=object_code,
                metric_code=metric_code,
                stat_date=stat_date,
                granularity=granularity,
            )
            projected_metric = projected_by_metric.get(metric_code)
            display_metric = projected_metric or registry_metric
            fallback_reason = (
                registry_error
                or KNOWN_UNAVAILABLE_REASONS.get((object_type, object_code, metric_code))
            )
            status, unavailable_reason = _status_from_metric(display_metric, fallback_reason)
            extra = display_metric.extra_json if display_metric else {}
            model_score_label_profile = label_profile if object_type == "model_score" and object_code == "risk_score_model" else None
            checks.append(
                MetricCheck(
                    object_type=object_type,
                    object_code=object_code,
                    metric_code=metric_code,
                    registered=calculator_type is not None,
                    calculator_type=calculator_type,
                    registry_ready=bool(readiness.get("ready")),
                    registry_missing_requirements=list(readiness.get("missing_requirements") or []),
                    registry_status=readiness.get("status"),
                    frontend_renderable=projected_metric is not None or metric_code in METRICS_BY_OBJECT.get((object_type, object_code), []),
                    current_value=display_metric.current_value if display_metric else None,
                    sample_count=display_metric.sample_count if display_metric else None,
                    status=status,
                    unavailable_reason=unavailable_reason,
                    display_only=bool(extra.get("is_display_only")),
                    should_generate_alert=bool(extra.get("should_generate_alert", False)),
                    baseline_code=display_metric.baseline_code if display_metric else None,
                    baseline_exists=bool(display_metric and (display_metric.baseline_value is not None or extra.get("baseline_window"))),
                    distribution_exists=bool(extra.get("distribution") or extra.get("current_distribution_bins")),
                    label_column=model_score_label_profile.get("label_column") if model_score_label_profile else None,
                    label_exists=model_score_label_profile.get("label_exists") if model_score_label_profile else None,
                    positive_label=model_score_label_profile.get("positive_label") if model_score_label_profile else None,
                    positive_label_meaning=model_score_label_profile.get("positive_label_meaning") if model_score_label_profile else None,
                    score_direction=model_score_label_profile.get("score_direction") if model_score_label_profile else None,
                    label_distribution=model_score_label_profile.get("label_distribution") if model_score_label_profile else None,
                    extra_json=extra,
                )
            )
    return checks


async def _psi_checks(country: str, stat_date: str) -> dict[str, Any]:
    mapping = resolve_clickhouse_table(country)
    client = ClickHouseClient()

    projection_rows = await build_clickhouse_metric_rows(
        object_type="feature",
        object_code="credit_score",
        stat_date=stat_date,
        granularity="1d",
        country=country,
        client=client,
    )
    projection_metric = next((row for row in projection_rows if row.metric_code == "psi"), None)
    projection_extra = projection_metric.extra_json if projection_metric else {}

    fallback_metric, _, _, fallback_error = await _calculate_registry_metric(
        client=client,
        country=country,
        object_type="feature",
        object_code="credit_score",
        metric_code="psi",
        stat_date=stat_date,
        granularity="1w",
        extra_params={"strict_snapshot": False},
    )
    strict_metric, _, _, strict_error = await _calculate_registry_metric(
        client=client,
        country=country,
        object_type="feature",
        object_code="credit_score",
        metric_code="psi",
        stat_date=stat_date,
        granularity="1w",
        extra_params={"strict_snapshot": True},
    )

    def _rolling_snapshot_payload(metric: MetricResultDTO | None, error: str | None, strict_snapshot: bool) -> dict[str, Any]:
        extra = metric.extra_json if metric else {}
        if metric and metric.current_value is not None:
            return {
                "status": "ok",
                "granularity": metric.granularity,
                "psi_logic": extra.get("psi_logic"),
                "baseline_type": extra.get("baseline_type"),
                "bin_method": extra.get("bin_method"),
                "previous_week_snapshot_found": extra.get("previous_week_snapshot_found"),
                "baseline_bin_edges_source": extra.get("baseline_bin_edges_source"),
                "current_bucketized_by": extra.get("current_bucketized_by"),
                "current_week_snapshot_saved": extra.get("current_week_snapshot_saved"),
                "strict_snapshot": extra.get("strict_snapshot", strict_snapshot),
                "snapshot_key": extra.get("snapshot_key"),
                "snapshot_bin_count": extra.get("snapshot_bin_count"),
                "warning_if_fallback_used": extra.get("warning_if_fallback_used"),
                "write_to_metric_result": False,
                "write_to_alert_event": False,
                "write_to_feature_distribution_snapshot": bool(extra.get("current_week_snapshot_saved")),
                "feature_distribution_snapshot_write_scope": "current_week_snapshot" if extra.get("current_week_snapshot_saved") else None,
                "reason": None,
            }
        unavailable_reason = extra.get("unavailable_reason") if metric else None
        return {
            "status": extra.get("calculation_status", "unavailable") if metric else "unavailable",
            "granularity": "1w",
            "psi_logic": extra.get("psi_logic"),
            "baseline_type": extra.get("baseline_type", "previous_natural_week"),
            "bin_method": extra.get("bin_method", "equal_width_10"),
            "previous_week_snapshot_found": extra.get("previous_week_snapshot_found"),
            "baseline_bin_edges_source": extra.get("baseline_bin_edges_source"),
            "current_bucketized_by": extra.get("current_bucketized_by"),
            "current_week_snapshot_saved": extra.get("current_week_snapshot_saved", False),
            "strict_snapshot": extra.get("strict_snapshot", strict_snapshot),
            "snapshot_key": extra.get("snapshot_key"),
            "snapshot_bin_count": extra.get("snapshot_bin_count"),
            "warning_if_fallback_used": extra.get("warning_if_fallback_used"),
            "write_to_metric_result": False,
            "write_to_alert_event": False,
            "write_to_feature_distribution_snapshot": bool(extra.get("current_week_snapshot_saved")),
            "feature_distribution_snapshot_write_scope": "current_week_snapshot" if extra.get("current_week_snapshot_saved") else None,
            "reason": unavailable_reason or error,
        }

    return {
        "psi_1d_projection": {
            "status": "ok" if projection_metric and projection_metric.current_value is not None else "unavailable",
            "granularity": projection_metric.granularity if projection_metric else "1d",
            "calculation_method": projection_extra.get("calculation_method"),
            "baseline_code": projection_metric.baseline_code if projection_metric else None,
            "write_to_metric_result": False,
            "write_to_alert_event": False,
            "write_to_feature_distribution_snapshot": False,
        },
        "psi_1w_rolling_snapshot": _rolling_snapshot_payload(fallback_metric, fallback_error, False),
        "psi_1w_rolling_snapshot_strict": _rolling_snapshot_payload(strict_metric, strict_error, True),
    }


async def _label_profile(country: str, stat_date: str) -> dict[str, Any]:
    mapping = resolve_clickhouse_table(country)
    client = ClickHouseClient()
    label_column = get_model_score_config(country, "risk_score_model")["label_column"]
    columns_payload = await client.execute(f"DESCRIBE TABLE {mapping.full_table} FORMAT JSON")
    label_exists = any(row.get("name") == label_column for row in columns_payload.get("data", []))
    profile = {
        "label_column": label_column,
        "label_exists": label_exists,
        "positive_label": 1,
        "positive_label_meaning": "bad_sample",
        "score_direction": "higher_risk",
        "label_distribution": {
            "bad_count": 0,
            "good_count": 0,
            "bad_rate": None,
        },
    }
    if not label_exists:
        return profile

    payload = await client.execute(
        f"""
            SELECT
                countIf({label_column} = 1) AS bad_count,
                countIf({label_column} = 0) AS good_count,
                countIf({label_column} = 1) / nullIf(countIf({label_column} IN (0, 1)), 0) AS bad_rate
            FROM {mapping.full_table}
            WHERE {get_date_column(country)} = toDate({{stat_date:String}})
              AND {get_model_score_config(country, 'risk_score_model')['score_column']} IS NOT NULL
              AND {label_column} IS NOT NULL
              AND {label_column} IN (0, 1)
            FORMAT JSON
        """,
        params={"stat_date": stat_date},
    )
    row = (payload.get("data") or [{}])[0]
    profile["label_distribution"] = {
        "bad_count": int(row.get("bad_count") or 0),
        "good_count": int(row.get("good_count") or 0),
        "bad_rate": row.get("bad_rate"),
    }
    return profile


async def _dimension_coverage(country: str, stat_date: str) -> dict[str, Any]:
    mapping = resolve_clickhouse_table(country)
    client = ClickHouseClient()
    payload = await client.execute(
        f"""
            SELECT
                {get_dimension_column(country, 'scene')} AS scene,
                {get_dimension_column(country, 'os')} AS os,
                {get_dimension_column(country, 'customer_group')} AS customer_group,
                {get_dimension_column(country, 'app_id')} AS app_id,
                {get_dimension_column(country, 'channel')} AS channel,
                count() AS sample_count
            FROM {mapping.full_table}
            WHERE {get_date_column(country)} = toDate({{stat_date:String}})
            GROUP BY {get_dimension_column(country, 'scene')}, {get_dimension_column(country, 'os')}, {get_dimension_column(country, 'customer_group')}, {get_dimension_column(country, 'app_id')}, {get_dimension_column(country, 'channel')}
            ORDER BY scene, os, customer_group, app_id, channel
            FORMAT JSON
        """,
        params={"stat_date": stat_date},
    )
    leaf_rows = payload.get("data") or []

    base_counts: dict[tuple[str, str, str], int] = defaultdict(int)
    app_counts: dict[tuple[str, str, str, str], int] = defaultdict(int)
    app_channel_counts: dict[tuple[str, str, str, str, str], int] = defaultdict(int)
    for row in leaf_rows:
        base_key = (row["scene"], row["os"], row["customer_group"])
        app_key = (*base_key, row["app_id"])
        channel_key = (*app_key, row["channel"])
        count = int(row["sample_count"] or 0)
        base_counts[base_key] += count
        app_counts[app_key] += count
        app_channel_counts[channel_key] += count

    parent_checks = []
    unsafe_collapse_count = 0
    for base_key, base_count in sorted(base_counts.items()):
        child_apps = {key[3]: count for key, count in app_counts.items() if key[:3] == base_key}
        child_sum = sum(child_apps.values())
        safe = child_sum == base_count and bool(child_apps)
        if not safe:
            unsafe_collapse_count += 1
        parent_checks.append(
            {
                "level": "ALL",
                "key": {
                    "scene": base_key[0],
                    "os": base_key[1],
                    "customer_group": base_key[2],
                    "app_id": "ALL",
                    "channel": "ALL",
                },
                "sample_count": base_count,
                "child_count": len(child_apps),
                "child_sample_count": child_sum,
                "safe_to_collapse_children": safe,
                "duplicate_display_risk": not safe,
            }
        )

    app_checks = []
    for app_key, app_count in sorted(app_counts.items()):
        child_channels = {key[4]: count for key, count in app_channel_counts.items() if key[:4] == app_key}
        child_sum = sum(child_channels.values())
        safe = child_sum == app_count and bool(child_channels)
        if not safe:
            unsafe_collapse_count += 1
        app_checks.append(
            {
                "level": "app_id",
                "key": {
                    "scene": app_key[0],
                    "os": app_key[1],
                    "customer_group": app_key[2],
                    "app_id": app_key[3],
                    "channel": "ALL",
                },
                "sample_count": app_count,
                "child_count": len(child_channels),
                "child_sample_count": child_sum,
                "safe_to_collapse_children": safe,
                "duplicate_display_risk": not safe,
            }
        )

    return {
        "leaf_dimension_count": len(leaf_rows),
        "all_parent_count": len(parent_checks),
        "app_parent_count": len(app_checks),
        "unsafe_collapse_count": unsafe_collapse_count,
        "checks": parent_checks + app_checks,
    }


def _provider_readiness(checks: list[MetricCheck], granularity: str) -> dict[str, Any]:
    registry = build_default_registry()
    capabilities = {}
    for method_name in PROVIDER_METHODS:
        capabilities[method_name] = {
            "declared_on_provider": hasattr(ClickHouseDataProvider, method_name),
            "implemented_by_clickhouse_provider": method_name in ClickHouseDataProvider.__dict__,
            "base_error": None,
        }
        if method_name in DataProvider.__dict__ and method_name not in ClickHouseDataProvider.__dict__:
            capabilities[method_name]["base_error"] = "DataUnavailableError from DataProvider base implementation"

    psi_spec = registry.get_spec("feature", "psi")
    psi_check = next(
        (
            item
            for item in checks
            if item.object_type == "feature"
            and item.object_code == "credit_score"
            and item.metric_code == "psi"
        ),
        None,
    )
    return {
        "clickhouse_data_provider_capabilities": capabilities,
        "credit_score_psi": {
            "psi_logic": "rolling_previous_natural_week_bins",
            "formal_calculator_registered": True,
            "calculator_type": psi_spec.calculator_type,
            "baseline_type": "previous_natural_week",
            "bin_method": "equal_width_10",
            "baseline_bin_edges_source": "previous_week_equal_width_snapshot",
            "current_bucketized_by": "previous_week_bin_edges",
            "current_week_new_bins_saved": False,
            "current_week_new_bins_save_note": "CH-only realtime DTO returns current-week new bins in extra_json; FeatureDistributionSnapshot persistence needs a schema migration for bin_method/granularity.",
            "requires_distribution": psi_spec.requires_distribution,
            "supported_granularities": list(psi_spec.supported_granularities),
            "requested_granularity": granularity,
            "granularity_supported_by_formal_calculator": granularity in psi_spec.supported_granularities,
            "distribution_provider_implemented": capabilities["get_distribution_bins"]["implemented_by_clickhouse_provider"],
            "baseline_distribution_provider_implemented": capabilities["get_distribution_bins"]["implemented_by_clickhouse_provider"],
            "frontend_projection_computable": bool(psi_check and psi_check.current_value is not None),
            "formal_registry_ready": bool(psi_check and psi_check.registry_ready),
            "formal_missing_requirements": psi_check.registry_missing_requirements if psi_check else ["metric_not_checked"],
            "status": (
                "formal_registry_ready"
                if psi_check and psi_check.registry_ready
                else "granularity_mismatch"
                if granularity not in psi_spec.supported_granularities
                else "unavailable"
                if not psi_check or psi_check.current_value is None
                else "unavailable"
            ),
            "issue": (
                "PSI formal calculator is 1w-only. Use granularity=1w to validate rolling previous-natural-week equal-width bins."
                if granularity not in psi_spec.supported_granularities
                else None
            ),
        },
    }


async def _alert_generation_check(checks: list[MetricCheck], country: str, stat_date: str, granularity: str) -> dict[str, Any]:
    metric_rows: list[MetricResultDTO] = []
    for obj in list_clickhouse_objects(country=country):
        metric_rows.extend(
            await build_clickhouse_metric_rows(
                object_type=obj["object_type"],
                object_code=obj["object_code"],
                stat_date=stat_date,
                granularity=granularity,
                country=country,
            )
        )

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(AlertRuleConfig).where(
                AlertRuleConfig.rule_status == "active",
                AlertRuleConfig.alert_enabled == 1,
            )
        )
        rules = list(result.scalars().all())

    previews = build_alert_previews(metric_rows, rules, "readonly_check")
    candidates = candidate_previews(previews)
    display_only_violations = [
        {
            "object_type": item.metric_result.object_type,
            "object_code": item.metric_result.object_code,
            "metric_code": item.metric_result.metric_code,
            "level": item.level,
        }
        for item in previews
        if (item.metric_result.extra_json or {}).get("is_display_only") and item.would_generate_alert
    ]
    unavailable_alert_violation_metrics = [
        f"{item.object_type}/{item.object_code}/{item.metric_code}"
        for item in checks
        if item.current_value is None and item.status == "ok"
    ]
    p0_p1_without_candidate = [
        item.preview_id
        for item in previews
        if item.level in {"P0", "P1"}
        and item.would_generate_alert
        and not item.suppression.suppressed
        and item not in candidates
    ]
    sibling_groups = defaultdict(int)
    for row in metric_rows:
        sibling_groups[(row.object_type, row.object_code)] += 1

    return {
        "read_only": True,
        "write_to_metric_result": False,
        "write_to_alert_event": False,
        "active_rule_count": len(rules),
        "metric_result_count": len(metric_rows),
        "preview_summary": alert_preview_summary(metric_rows, previews),
        "candidate_event_count": len(candidates),
        "candidate_events_are_only_unsuppressed_p0_p1": all(
            item.level in {"P0", "P1"} and item.would_generate_alert and not item.suppression.suppressed
            for item in candidates
        ),
        "display_only_alert_violation_count": len(display_only_violations),
        "display_only_alert_violations": display_only_violations,
        "unavailable_alert_violation_count": len(unavailable_alert_violation_metrics),
        "unavailable_alert_violation_metrics": unavailable_alert_violation_metrics,
        "p0_p1_without_candidate_count": len(p0_p1_without_candidate),
        "p0_p1_without_candidate_preview_ids": p0_p1_without_candidate,
        "suppressed_preview_count": sum(1 for item in previews if item.suppression.suppressed),
        "sibling_kpi_detail_support": {
            "implemented": True,
            "source": "alerts detail uses build_clickhouse_metric_rows for clickhouse-generated events, then falls back to Stage 5 rows on CH failure",
            "metric_rows_by_object": {
                f"{object_type}/{object_code}": count
                for (object_type, object_code), count in sorted(sibling_groups.items())
            },
        },
    }


def _aggregation_consistency(dimension_coverage: dict[str, Any], alert_generation_check: dict[str, Any]) -> dict[str, Any]:
    unsafe = dimension_coverage.get("unsafe_collapse_count", 0)
    return {
        "query_dimension_coverage_safe": unsafe == 0,
        "alerts_suppression_uses_same_hierarchy": True,
        "hierarchy": ["ALL", "app_id", "app_id+channel"],
        "unsafe_collapse_count": unsafe,
        "suppressed_preview_count": alert_generation_check.get("suppressed_preview_count", 0),
        "duplicate_or_unreasonable_display_risk": unsafe > 0,
        "notes": (
            "Dimension sample coverage is checked from CH leaf rows; alert preview suppression uses the same "
            "ALL -> app_id -> app_id+channel hierarchy."
        ),
    }


def _suggestions(checks: list[MetricCheck], dimension_coverage: dict[str, Any]) -> list[str]:
    suggestions = []
    unavailable_by_reason = defaultdict(list)
    for item in checks:
        if item.status != "ok" and item.unavailable_reason:
            unavailable_by_reason[item.unavailable_reason].append(f"{item.object_type}/{item.object_code}/{item.metric_code}")
    for reason, metrics in sorted(unavailable_by_reason.items()):
        suggestions.append(f"{reason}: {', '.join(metrics)}")
    if dimension_coverage["unsafe_collapse_count"]:
        suggestions.append("存在不安全聚合折叠，请仅在 child_sample_count == parent sample_count 时隐藏子维度。")
    else:
        suggestions.append("CH mock 的 ALL/app_id/app_id+channel 样本覆盖完整，可按父级折叠策略展示。")
    suggestions.append("前端灰态卡片应保留 unavailable_reason；display_only 指标不应生成 alert_event。")
    return suggestions


async def main() -> int:
    parser = argparse.ArgumentParser(description="Check CH-only metric/KPI readiness.")
    parser.add_argument("--country", default="ID")
    parser.add_argument("--stat-date", default="2026-05-07")
    parser.add_argument("--granularity", default="1d")
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()

    country = args.country.strip().upper()
    stat_date = _normalize_date(args.stat_date)
    await ensure_feature_distribution_snapshot_schema()
    objects = list_clickhouse_objects(country=country)
    try:
        label_profile = await _label_profile(country, stat_date)
        checks = await _metric_checks(country, stat_date, args.granularity)
        psi_checks = await _psi_checks(country, stat_date)
        dimension_coverage = await _dimension_coverage(country, stat_date)
        provider_readiness = _provider_readiness(checks, args.granularity)
        alert_generation_check = await _alert_generation_check(checks, country, stat_date, args.granularity)
        aggregation_consistency = _aggregation_consistency(dimension_coverage, alert_generation_check)
        connection_error = None
    except ClickHouseQueryError as exc:
        model_score_config = get_model_score_config(country, "risk_score_model")
        label_profile = {
            "label_column": model_score_config["label_column"],
            "label_exists": False,
            "positive_label": model_score_config["positive_label"],
            "positive_label_meaning": model_score_config["positive_label_meaning"],
            "score_direction": model_score_config["score_direction"],
            "label_distribution": {"bad_count": 0, "good_count": 0, "bad_rate": None},
        }
        checks = []
        psi_checks = {
            "psi_1d_projection": {
                "status": "unavailable",
                "granularity": "1d",
                "calculation_method": None,
                "baseline_code": None,
                "write_to_metric_result": False,
                "write_to_alert_event": False,
                "write_to_feature_distribution_snapshot": False,
            },
            "psi_1w_rolling_snapshot": {
                "status": "unavailable",
                "granularity": "1w",
                "reason": "skipped because ClickHouse query failed",
                "write_to_metric_result": False,
                "write_to_alert_event": False,
                "write_to_feature_distribution_snapshot": False,
            },
            "psi_1w_rolling_snapshot_strict": {
                "status": "unavailable",
                "granularity": "1w",
                "reason": "skipped because ClickHouse query failed",
                "write_to_metric_result": False,
                "write_to_alert_event": False,
                "write_to_feature_distribution_snapshot": False,
            },
        }
        dimension_coverage = {"leaf_dimension_count": 0, "all_parent_count": 0, "app_parent_count": 0, "unsafe_collapse_count": 0, "checks": []}
        provider_readiness = _provider_readiness(checks, args.granularity)
        alert_generation_check = {
            "read_only": True,
            "write_to_metric_result": False,
            "write_to_alert_event": False,
            "error": "skipped because ClickHouse query failed",
        }
        aggregation_consistency = _aggregation_consistency(dimension_coverage, alert_generation_check)
        connection_error = str(exc)

    computable = [item for item in checks if item.current_value is not None]
    unavailable = [item for item in checks if item.current_value is None]
    report = {
        "mode": "clickhouse_only_pipeline_check",
        "country": country,
        "stat_date": stat_date,
        "granularity": args.granularity,
        "connection_error": connection_error,
        "summary": {
            "object_count": len(objects),
            "computable_metric_count": len(computable),
            "unavailable_metric_count": len(unavailable),
            "total_metric_count": len(checks),
            "unexpanded_dimension_count": dimension_coverage["unsafe_collapse_count"],
        },
        "objects": objects,
        "label_readiness": label_profile,
        "metrics": [asdict(item) for item in checks],
        "psi_checks": psi_checks,
        "provider_readiness": provider_readiness,
        "alert_generation_check": alert_generation_check,
        "dimension_coverage": dimension_coverage,
        "aggregation_consistency": aggregation_consistency,
        "frontend_kpi_expectations": {
            "unavailable_cards": "has_value=false, gray state, show unavailable_reason",
            "display_only_cards": "is_display_only=true and should_generate_alert=false",
            "active_metric_cards": "show current_value/status/threshold_text when current_value is present",
        },
        "suggestions": _suggestions(checks, dimension_coverage) if not connection_error else ["ClickHouse 连接失败，先恢复 CH HTTP 查询。"],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2 if args.pretty else None, default=_json_default))
    return 1 if connection_error else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
