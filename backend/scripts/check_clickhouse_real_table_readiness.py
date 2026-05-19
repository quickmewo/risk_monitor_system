"""Read-only readiness checker for real ClickHouse tables.

This script inspects schema and data readiness for the current CH-only runtime
without writing metric_result, alert_event, or feature_distribution_snapshot.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import date, datetime, timedelta
from typing import Any


BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.services.clickhouse_client import ClickHouseClient, ClickHouseQueryError
from app.services.clickhouse_mapping import resolve_clickhouse_table
from app.services.metric_calculators.data_provider import UnsafeClickHouseIdentifier, _validate_column


DEFAULT_LOOKBACK_DAYS = 14
TOP_VALUE_LIMIT = 10
LABEL_SEMANTICS_ASSUMED = "1=bad,0=good"
SCORE_DIRECTION_ASSUMED = "higher_risk"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Check real ClickHouse table readiness for rm_monitor.")
    parser.add_argument("--country", required=True)
    parser.add_argument("--stat-date", required=True)
    parser.add_argument("--database")
    parser.add_argument("--table")
    parser.add_argument("--date-column", default="ds")
    parser.add_argument("--feature-column", default="credit_score")
    parser.add_argument("--score-column", default="risk_score_model")
    parser.add_argument("--label-column", default="y_label")
    parser.add_argument("--customer-group-column", default="segment")
    parser.add_argument("--scene-column", default="scene")
    parser.add_argument("--os-column", default="os")
    parser.add_argument("--app-id-column", default="app_id")
    parser.add_argument("--channel-column", default="channel")
    parser.add_argument("--approve-column", default="rule__approve")
    parser.add_argument("--reject-column", default="rule__high_risk_reject")
    parser.add_argument("--lookback-days", type=int, default=DEFAULT_LOOKBACK_DAYS)
    parser.add_argument("--pretty", action="store_true")
    return parser


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = build_parser()
    args = parser.parse_args(argv)
    if bool(args.database) != bool(args.table):
        parser.error("--database and --table must be provided together")
    if args.lookback_days <= 0:
        parser.error("--lookback-days must be greater than 0")
    args.country = (args.country or "").strip().upper()
    args.stat_date = _normalize_date(args.stat_date)
    return args


def validate_identifier(value: str) -> str:
    return _validate_column(value)


def validate_table_override(database: str | None, table: str | None) -> tuple[str, str] | None:
    if not database and not table:
        return None
    return validate_identifier(database), validate_identifier(table)


def resolve_table_target(args: argparse.Namespace) -> dict[str, str]:
    override = validate_table_override(args.database, args.table)
    if override:
        database, table = override
        return {
            "country": args.country,
            "database": database,
            "table": table,
            "full_table": f"{database}.{table}",
            "table_source": "cli_override",
        }

    mapping = resolve_clickhouse_table(args.country)
    return {
        "country": mapping.country,
        "database": mapping.database,
        "table": mapping.table,
        "full_table": mapping.full_table,
        "table_source": "mapping",
    }


def required_column_config(args: argparse.Namespace) -> dict[str, str]:
    return {
        "date_column": validate_identifier(args.date_column),
        "feature_column": validate_identifier(args.feature_column),
        "score_column": validate_identifier(args.score_column),
        "label_column": validate_identifier(args.label_column),
        "customer_group_column": validate_identifier(args.customer_group_column),
        "scene_column": validate_identifier(args.scene_column),
        "os_column": validate_identifier(args.os_column),
        "app_id_column": validate_identifier(args.app_id_column),
        "channel_column": validate_identifier(args.channel_column),
        "approve_column": validate_identifier(args.approve_column),
        "reject_column": validate_identifier(args.reject_column),
    }


def _normalize_date(value: str) -> str:
    return datetime.strptime(value, "%Y-%m-%d").date().isoformat()


def natural_week_windows(stat_date: str) -> dict[str, str]:
    anchor = datetime.strptime(stat_date, "%Y-%m-%d").date()
    current_start = anchor - timedelta(days=anchor.weekday())
    current_end = current_start + timedelta(days=6)
    previous_start = current_start - timedelta(days=7)
    previous_end = current_start - timedelta(days=1)
    lookback_start = anchor - timedelta(days=DEFAULT_LOOKBACK_DAYS - 1)
    return {
        "stat_date": anchor.isoformat(),
        "current_week_start": current_start.isoformat(),
        "current_week_end": current_end.isoformat(),
        "previous_week_start": previous_start.isoformat(),
        "previous_week_end": previous_end.isoformat(),
        "default_lookback_start": lookback_start.isoformat(),
    }


def lookback_start(stat_date: str, lookback_days: int) -> str:
    anchor = datetime.strptime(stat_date, "%Y-%m-%d").date()
    return (anchor - timedelta(days=lookback_days - 1)).isoformat()


async def query_json(client: ClickHouseClient, query: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    sql = query if "FORMAT JSON" in query.upper() else f"{query.rstrip()} FORMAT JSON"
    return await client.execute(sql, params or {})


async def first_row(client: ClickHouseClient, query: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = await query_json(client, query, params)
    rows = payload.get("data") or []
    return rows[0] if rows else {}


async def describe_table(client: ClickHouseClient, full_table: str) -> list[dict[str, Any]]:
    payload = await query_json(client, f"DESCRIBE TABLE {full_table}")
    return payload.get("data") or []


def schema_report(columns: list[dict[str, Any]], config: dict[str, str]) -> dict[str, Any]:
    column_names = [str(row.get("name")) for row in columns if row.get("name")]
    column_set = set(column_names)
    required = [config["date_column"], config["feature_column"], config["score_column"], config["label_column"]]
    recommended = [
        config["scene_column"],
        config["os_column"],
        config["customer_group_column"],
        config["app_id_column"],
        config["channel_column"],
    ]
    rule_columns = [config["approve_column"], config["reject_column"]]
    return {
        "table_exists": bool(columns),
        "column_count": len(column_names),
        "columns": column_names,
        "column_types": {str(row.get("name")): row.get("type") for row in columns if row.get("name")},
        "missing_required_columns": [name for name in required if name not in column_set],
        "optional_missing_columns": [name for name in recommended if name not in column_set],
        "missing_rule_columns": [name for name in rule_columns if name not in column_set],
    }


async def date_range_report(
    client: ClickHouseClient,
    full_table: str,
    date_column: str,
    stat_date: str,
    lookback_days: int,
) -> dict[str, Any]:
    windows = natural_week_windows(stat_date)
    params = {
        "stat_date": stat_date,
        "lookback_start": lookback_start(stat_date, lookback_days),
        "current_week_start": windows["current_week_start"],
        "current_week_end": windows["current_week_end"],
        "previous_week_start": windows["previous_week_start"],
        "previous_week_end": windows["previous_week_end"],
    }
    row = await first_row(
        client,
        f"""
        SELECT
            min(toDate({date_column})) AS min_date,
            max(toDate({date_column})) AS max_date,
            uniqExact(toDate({date_column})) AS distinct_date_count,
            countIf(toDate({date_column}) = toDate({{stat_date:String}})) AS stat_date_rows,
            countIf(toDate({date_column}) >= toDate({{current_week_start:String}}) AND toDate({date_column}) <= toDate({{current_week_end:String}})) AS current_week_rows,
            countIf(toDate({date_column}) >= toDate({{previous_week_start:String}}) AND toDate({date_column}) <= toDate({{previous_week_end:String}})) AS previous_week_rows,
            countIf(toDate({date_column}) >= toDate({{lookback_start:String}}) AND toDate({date_column}) <= toDate({{stat_date:String}})) AS lookback_rows
        FROM {full_table}
        """,
        params,
    )
    has_stat_date = int(row.get("stat_date_rows") or 0) > 0
    has_current_week = int(row.get("current_week_rows") or 0) > 0
    has_previous_week = int(row.get("previous_week_rows") or 0) > 0
    status = "ok" if has_stat_date and has_current_week and has_previous_week else "warning"
    return {
        "min_date": _to_iso_date(row.get("min_date")),
        "max_date": _to_iso_date(row.get("max_date")),
        "has_stat_date": has_stat_date,
        "has_previous_week_data": has_previous_week,
        "has_current_week_data": has_current_week,
        "distinct_date_count": int(row.get("distinct_date_count") or 0),
        "lookback_rows": int(row.get("lookback_rows") or 0),
        "date_range_status": status,
        "windows": windows,
    }


async def dimension_report(
    client: ClickHouseClient,
    full_table: str,
    date_column: str,
    stat_date: str,
    lookback_days: int,
    dimensions: dict[str, str],
    existing_columns: set[str],
) -> dict[str, Any]:
    start = lookback_start(stat_date, lookback_days)
    result: dict[str, Any] = {}
    for label, column in dimensions.items():
        if column not in existing_columns:
            result[label] = {
                "exists": False,
                "column": column,
                "distinct_count": 0,
                "top_values": [],
                "null_count": None,
                "empty_string_count": None,
            }
            continue
        summary = await first_row(
            client,
            f"""
            SELECT
                uniqExactIf(toString({column}), NOT isNull({column}) AND toString({column}) != '') AS distinct_count,
                countIf(isNull({column})) AS null_count,
                countIf(NOT isNull({column}) AND toString({column}) = '') AS empty_string_count
            FROM {full_table}
            WHERE toDate({date_column}) >= toDate({{start_date:String}})
              AND toDate({date_column}) <= toDate({{stat_date:String}})
            """,
            {"start_date": start, "stat_date": stat_date},
        )
        payload = await query_json(
            client,
            f"""
            SELECT
                if(isNull({column}), '__NULL__', toString({column})) AS value,
                count() AS sample_count
            FROM {full_table}
            WHERE toDate({date_column}) >= toDate({{start_date:String}})
              AND toDate({date_column}) <= toDate({{stat_date:String}})
            GROUP BY value
            ORDER BY sample_count DESC, value
            LIMIT {TOP_VALUE_LIMIT}
            """,
            {"start_date": start, "stat_date": stat_date},
        )
        result[label] = {
            "exists": True,
            "column": column,
            "distinct_count": int(summary.get("distinct_count") or 0),
            "top_values": payload.get("data") or [],
            "null_count": int(summary.get("null_count") or 0),
            "empty_string_count": int(summary.get("empty_string_count") or 0),
        }
    return result


async def numeric_column_readiness(
    client: ClickHouseClient,
    full_table: str,
    date_column: str,
    target_column: str,
    stat_date: str,
    lookback_days: int,
    existing_columns: set[str],
    include_std: bool = False,
) -> dict[str, Any]:
    if target_column not in existing_columns:
        return {
            "exists": False,
            "total_count": 0,
            "non_null_count": 0,
            "null_count": 0,
            "null_rate": None,
            "min": None,
            "max": None,
            "avg": None,
            **({"std": None} if include_std else {}),
        }

    start = lookback_start(stat_date, lookback_days)
    std_expr = ", stddevSamp(toFloat64({})) AS std".format(target_column) if include_std else ""
    row = await first_row(
        client,
        f"""
        SELECT
            count() AS total_count,
            countIf({target_column} IS NOT NULL) AS non_null_count,
            countIf({target_column} IS NULL) AS null_count,
            min(toFloat64({target_column})) AS min_value,
            max(toFloat64({target_column})) AS max_value,
            avg(toFloat64({target_column})) AS avg_value
            {std_expr}
        FROM {full_table}
        WHERE toDate({date_column}) >= toDate({{start_date:String}})
          AND toDate({date_column}) <= toDate({{stat_date:String}})
        """,
        {"start_date": start, "stat_date": stat_date},
    )
    total = int(row.get("total_count") or 0)
    non_null = int(row.get("non_null_count") or 0)
    null_count = int(row.get("null_count") or 0)
    result = {
        "exists": True,
        "total_count": total,
        "non_null_count": non_null,
        "null_count": null_count,
        "null_rate": (null_count / total) if total else None,
        "min": row.get("min_value"),
        "max": row.get("max_value"),
        "avg": row.get("avg_value"),
    }
    if include_std:
        result["std"] = row.get("std")
    return result


async def feature_readiness_report(
    client: ClickHouseClient,
    full_table: str,
    date_column: str,
    feature_column: str,
    stat_date: str,
    lookback_days: int,
    existing_columns: set[str],
) -> tuple[dict[str, Any], dict[str, Any]]:
    base = await numeric_column_readiness(
        client,
        full_table,
        date_column,
        feature_column,
        stat_date,
        lookback_days,
        existing_columns,
        include_std=False,
    )
    if not base["exists"]:
        feature = {
            **base,
            "current_week_non_null_count": 0,
            "previous_week_non_null_count": 0,
            "missing_rate_readiness": False,
        }
        psi = {
            "has_previous_week_data": False,
            "has_current_week_data": False,
            "previous_week_sample_count": 0,
            "current_week_sample_count": 0,
            "psi_ready": False,
            "reason": f"missing column: {feature_column}",
        }
        return feature, psi

    windows = natural_week_windows(stat_date)
    row = await first_row(
        client,
        f"""
        SELECT
            countIf(toDate({date_column}) >= toDate({{current_week_start:String}})
                AND toDate({date_column}) <= toDate({{current_week_end:String}})
                AND {feature_column} IS NOT NULL) AS current_week_non_null_count,
            countIf(toDate({date_column}) >= toDate({{previous_week_start:String}})
                AND toDate({date_column}) <= toDate({{previous_week_end:String}})
                AND {feature_column} IS NOT NULL) AS previous_week_non_null_count
        FROM {full_table}
        """,
        {
            "current_week_start": windows["current_week_start"],
            "current_week_end": windows["current_week_end"],
            "previous_week_start": windows["previous_week_start"],
            "previous_week_end": windows["previous_week_end"],
        },
    )
    current_week_non_null = int(row.get("current_week_non_null_count") or 0)
    previous_week_non_null = int(row.get("previous_week_non_null_count") or 0)
    feature = {
        **base,
        "current_week_non_null_count": current_week_non_null,
        "previous_week_non_null_count": previous_week_non_null,
        "missing_rate_readiness": bool(base["non_null_count"] > 0),
    }
    psi_ready = current_week_non_null > 0 and previous_week_non_null > 0
    psi = {
        "has_previous_week_data": previous_week_non_null > 0,
        "has_current_week_data": current_week_non_null > 0,
        "previous_week_sample_count": previous_week_non_null,
        "current_week_sample_count": current_week_non_null,
        "psi_ready": psi_ready,
        "reason": None if psi_ready else "missing current or previous natural week feature samples",
    }
    return feature, psi


async def label_readiness_report(
    client: ClickHouseClient,
    full_table: str,
    date_column: str,
    label_column: str,
    stat_date: str,
    lookback_days: int,
    existing_columns: set[str],
) -> dict[str, Any]:
    if label_column not in existing_columns:
        return {
            "exists": False,
            "total_count": 0,
            "non_null_count": 0,
            "valid_label_count": 0,
            "invalid_label_count": 0,
            "good_count": 0,
            "bad_count": 0,
            "bad_rate": None,
            "has_both_classes": False,
            "label_semantics_assumed": LABEL_SEMANTICS_ASSUMED,
            "label_readiness": False,
        }

    start = lookback_start(stat_date, lookback_days)
    row = await first_row(
        client,
        f"""
        SELECT
            count() AS total_count,
            countIf({label_column} IS NOT NULL) AS non_null_count,
            countIf({label_column} IN (0, 1)) AS valid_label_count,
            countIf({label_column} IS NOT NULL AND {label_column} NOT IN (0, 1)) AS invalid_label_count,
            countIf({label_column} = 0) AS good_count,
            countIf({label_column} = 1) AS bad_count
        FROM {full_table}
        WHERE toDate({date_column}) >= toDate({{start_date:String}})
          AND toDate({date_column}) <= toDate({{stat_date:String}})
        """,
        {"start_date": start, "stat_date": stat_date},
    )
    valid = int(row.get("valid_label_count") or 0)
    good = int(row.get("good_count") or 0)
    bad = int(row.get("bad_count") or 0)
    has_both = good > 0 and bad > 0
    return {
        "exists": True,
        "total_count": int(row.get("total_count") or 0),
        "non_null_count": int(row.get("non_null_count") or 0),
        "valid_label_count": valid,
        "invalid_label_count": int(row.get("invalid_label_count") or 0),
        "good_count": good,
        "bad_count": bad,
        "bad_rate": (bad / valid) if valid else None,
        "has_both_classes": has_both,
        "label_semantics_assumed": LABEL_SEMANTICS_ASSUMED,
        "label_readiness": valid > 0 and has_both,
    }


def model_performance_readiness_report(score: dict[str, Any], label: dict[str, Any]) -> dict[str, Any]:
    score_exists = bool(score.get("exists"))
    label_exists = bool(label.get("exists"))
    valid_pair_count = min(int(score.get("non_null_count") or 0), int(label.get("valid_label_count") or 0)) if score_exists and label_exists else 0
    has_both_classes = bool(label.get("has_both_classes"))
    ready = score_exists and label_exists and valid_pair_count > 1 and has_both_classes
    reason = None
    if not score_exists:
        reason = "missing score column"
    elif not label_exists:
        reason = "missing label column"
    elif valid_pair_count <= 1:
        reason = "insufficient score-label pairs"
    elif not has_both_classes:
        reason = "label has only one class"
    return {
        "score_exists": score_exists,
        "label_exists": label_exists,
        "valid_pair_count": valid_pair_count,
        "bad_count": int(label.get("bad_count") or 0),
        "good_count": int(label.get("good_count") or 0),
        "has_both_classes": has_both_classes,
        "score_direction_assumed": SCORE_DIRECTION_ASSUMED,
        "auc_ready": ready,
        "top10_lift_ready": ready,
        "reason": reason,
    }


async def rule_metric_report(
    client: ClickHouseClient,
    full_table: str,
    date_column: str,
    rule_column: str,
    stat_date: str,
    lookback_days: int,
    existing_columns: set[str],
) -> dict[str, Any]:
    if rule_column not in existing_columns:
        return {
            "exists": False,
            "non_null_count": 0,
            "value_distribution": [],
            "binary_like": False,
            "rate_preview": None,
            "denominator_assumption": "all rows in filtered scope",
            "warning_if_denominator_unclear": "rule column is missing",
        }

    start = lookback_start(stat_date, lookback_days)
    summary = await first_row(
        client,
        f"""
        SELECT
            countIf({rule_column} IS NOT NULL) AS non_null_count,
            uniqExactIf(toString({rule_column}), {rule_column} IS NOT NULL) AS distinct_non_null_count,
            countIf({rule_column} = 1) / nullIf(count(), 0) AS rate_preview,
            countIf({rule_column} IS NOT NULL AND {rule_column} IN (0, 1)) AS binary_non_null_count
        FROM {full_table}
        WHERE toDate({date_column}) >= toDate({{start_date:String}})
          AND toDate({date_column}) <= toDate({{stat_date:String}})
        """,
        {"start_date": start, "stat_date": stat_date},
    )
    distribution = await query_json(
        client,
        f"""
        SELECT
            if(isNull({rule_column}), '__NULL__', toString({rule_column})) AS value,
            count() AS sample_count
        FROM {full_table}
        WHERE toDate({date_column}) >= toDate({{start_date:String}})
          AND toDate({date_column}) <= toDate({{stat_date:String}})
        GROUP BY value
        ORDER BY sample_count DESC, value
        LIMIT {TOP_VALUE_LIMIT}
        """,
        {"start_date": start, "stat_date": stat_date},
    )
    non_null = int(summary.get("non_null_count") or 0)
    binary_non_null = int(summary.get("binary_non_null_count") or 0)
    return {
        "exists": True,
        "non_null_count": non_null,
        "value_distribution": distribution.get("data") or [],
        "binary_like": non_null > 0 and binary_non_null == non_null,
        "rate_preview": summary.get("rate_preview"),
        "denominator_assumption": "all rows in filtered scope",
        "warning_if_denominator_unclear": "business should confirm whether denominator should be all rows or approval-scoped rows",
    }


def aggregate_status(
    *,
    schema: dict[str, Any],
    date_range: dict[str, Any],
    feature_readiness: dict[str, Any],
    score_readiness: dict[str, Any],
    label_readiness: dict[str, Any],
    permission_checks: dict[str, Any],
) -> str:
    if not permission_checks.get("describe_ok") or not schema.get("table_exists"):
        return "failed"
    if schema.get("missing_required_columns"):
        return "failed" if schema["missing_required_columns"][0] == schema.get("required_date_column", "") else "warning"
    if not permission_checks.get("aggregation_ok"):
        return "failed"
    if not feature_readiness.get("exists") or not score_readiness.get("exists") or not label_readiness.get("exists"):
        return "warning"
    if not date_range.get("has_stat_date") or not date_range.get("has_current_week_data"):
        return "warning"
    return "ok"


def collect_risks(
    schema: dict[str, Any],
    date_range: dict[str, Any],
    psi_readiness: dict[str, Any],
    label_readiness: dict[str, Any],
    model_performance_readiness: dict[str, Any],
    rule_metric_readiness: dict[str, Any],
    permission_checks: dict[str, Any],
) -> list[str]:
    risks: list[str] = []
    if schema.get("missing_required_columns"):
        risks.append(f"missing required columns: {', '.join(schema['missing_required_columns'])}")
    if schema.get("optional_missing_columns"):
        risks.append(f"missing recommended dimension columns: {', '.join(schema['optional_missing_columns'])}")
    if schema.get("missing_rule_columns"):
        risks.append(f"missing rule columns: {', '.join(schema['missing_rule_columns'])}")
    if not date_range.get("has_previous_week_data"):
        risks.append("missing previous natural week data for PSI")
    if not psi_readiness.get("psi_ready"):
        risks.append(f"psi not ready: {psi_readiness.get('reason')}")
    if not label_readiness.get("label_readiness"):
        risks.append("label column is not ready for AUC/Lift under assumed 1=bad,0=good semantics")
    if not model_performance_readiness.get("auc_ready"):
        risks.append(f"AUC/Lift not ready: {model_performance_readiness.get('reason')}")
    for name, payload in rule_metric_readiness.items():
        if payload.get("exists") and not payload.get("binary_like"):
            risks.append(f"{name} is not binary-like")
    if permission_checks.get("error_messages"):
        risks.extend(permission_checks["error_messages"])
    return risks


def collect_next_actions(status: str, risks: list[str], config: dict[str, str]) -> list[str]:
    actions: list[str] = []
    if status == "failed":
        actions.append("Fix schema or permission blockers before attempting real-table runtime validation.")
    if any(config[key] in " ".join(risks) for key in ("date_column", "customer_group_column", "score_column", "label_column")):
        actions.append("Confirm real-table column names and update runtime mappings before connecting product flows.")
    if any("previous natural week" in risk or "psi not ready" in risk for risk in risks):
        actions.append("Prepare at least two natural weeks of feature data before enabling rolling PSI validation.")
    if any("AUC/Lift not ready" in risk or "label column is not ready" in risk for risk in risks):
        actions.append("Confirm label semantics (1=bad, 0=good) and score direction before validating AUC/Lift.")
    if any("rule columns" in risk for risk in risks):
        actions.append("Map approve/reject rule result columns or document equivalent derivation logic.")
    if not actions:
        actions.append("Update mapping/env for the target real table, then run object detail, AUC/Lift readiness, and alert dry-run checks.")
    return actions


async def run_readiness(args: argparse.Namespace) -> dict[str, Any]:
    config = required_column_config(args)
    target = resolve_table_target(args)
    full_table = target["full_table"]
    client = ClickHouseClient()

    permission_checks = {
        "describe_ok": False,
        "distinct_ok": False,
        "aggregation_ok": False,
        "error_messages": [],
    }

    schema: dict[str, Any]
    try:
        described = await describe_table(client, full_table)
        permission_checks["describe_ok"] = True
        schema = schema_report(described, config)
        schema["required_date_column"] = config["date_column"]
    except ClickHouseQueryError as exc:
        permission_checks["error_messages"].append(f"DESCRIBE TABLE failed: {exc}")
        return {
            "status": "failed",
            "country": target["country"],
            "table": full_table,
            "table_source": target["table_source"],
            "stat_date": args.stat_date,
            "schema": {
                "table_exists": False,
                "column_count": 0,
                "columns": [],
                "missing_required_columns": [config["date_column"], config["feature_column"], config["score_column"], config["label_column"]],
                "optional_missing_columns": [config["scene_column"], config["os_column"], config["customer_group_column"], config["app_id_column"], config["channel_column"]],
                "missing_rule_columns": [config["approve_column"], config["reject_column"]],
            },
            "date_range": {},
            "dimensions": {},
            "feature_readiness": {},
            "psi_readiness": {},
            "score_readiness": {},
            "label_readiness": {},
            "model_performance_readiness": {},
            "rule_metric_readiness": {},
            "permission_checks": permission_checks,
            "risks": permission_checks["error_messages"],
            "next_actions": ["Confirm ClickHouse connectivity, table existence, and DESCRIBE permission."],
        }

    existing_columns = set(schema["columns"])

    try:
        date_range = await date_range_report(client, full_table, config["date_column"], args.stat_date, args.lookback_days)
        permission_checks["aggregation_ok"] = True
    except ClickHouseQueryError as exc:
        permission_checks["error_messages"].append(f"date range aggregation failed: {exc}")
        date_range = {
            "min_date": None,
            "max_date": None,
            "has_stat_date": False,
            "has_previous_week_data": False,
            "has_current_week_data": False,
            "distinct_date_count": 0,
            "date_range_status": "failed",
            "windows": natural_week_windows(args.stat_date),
        }

    dimensions = {}
    try:
        dimensions = await dimension_report(
            client,
            full_table,
            config["date_column"],
            args.stat_date,
            args.lookback_days,
            {
                "scene": config["scene_column"],
                "os": config["os_column"],
                "customer_group": config["customer_group_column"],
                "app_id": config["app_id_column"],
                "channel": config["channel_column"],
            },
            existing_columns,
        )
        permission_checks["distinct_ok"] = True
    except ClickHouseQueryError as exc:
        permission_checks["error_messages"].append(f"dimension distinct failed: {exc}")

    try:
        feature_readiness, psi_readiness = await feature_readiness_report(
            client,
            full_table,
            config["date_column"],
            config["feature_column"],
            args.stat_date,
            args.lookback_days,
            existing_columns,
        )
        score_readiness = await numeric_column_readiness(
            client,
            full_table,
            config["date_column"],
            config["score_column"],
            args.stat_date,
            args.lookback_days,
            existing_columns,
            include_std=True,
        )
        score_readiness["score_readiness"] = bool(score_readiness.get("exists") and score_readiness.get("non_null_count", 0) > 0)
        label_readiness = await label_readiness_report(
            client,
            full_table,
            config["date_column"],
            config["label_column"],
            args.stat_date,
            args.lookback_days,
            existing_columns,
        )
    except ClickHouseQueryError as exc:
        permission_checks["error_messages"].append(f"column readiness aggregation failed: {exc}")
        feature_readiness = {"exists": config["feature_column"] in existing_columns, "missing_rate_readiness": False}
        psi_readiness = {"psi_ready": False, "reason": str(exc)}
        score_readiness = {"exists": config["score_column"] in existing_columns, "score_readiness": False}
        label_readiness = {"exists": config["label_column"] in existing_columns, "label_readiness": False}

    model_performance_readiness = model_performance_readiness_report(score_readiness, label_readiness)

    rule_metric_readiness = {}
    for name, column in {
        "approve": config["approve_column"],
        "reject": config["reject_column"],
    }.items():
        try:
            rule_metric_readiness[name] = await rule_metric_report(
                client,
                full_table,
                config["date_column"],
                column,
                args.stat_date,
                args.lookback_days,
                existing_columns,
            )
        except ClickHouseQueryError as exc:
            permission_checks["error_messages"].append(f"{name} rule readiness failed: {exc}")
            rule_metric_readiness[name] = {
                "exists": column in existing_columns,
                "non_null_count": 0,
                "value_distribution": [],
                "binary_like": False,
                "rate_preview": None,
                "denominator_assumption": "all rows in filtered scope",
                "warning_if_denominator_unclear": str(exc),
            }

    status = aggregate_status(
        schema=schema,
        date_range=date_range,
        feature_readiness=feature_readiness,
        score_readiness=score_readiness,
        label_readiness=label_readiness,
        permission_checks=permission_checks,
    )
    risks = collect_risks(
        schema,
        date_range,
        psi_readiness,
        label_readiness,
        model_performance_readiness,
        rule_metric_readiness,
        permission_checks,
    )
    next_actions = collect_next_actions(status, risks, config)
    return {
        "status": status,
        "country": target["country"],
        "table": full_table,
        "table_source": target["table_source"],
        "stat_date": args.stat_date,
        "schema": schema,
        "date_range": date_range,
        "dimensions": dimensions,
        "feature_readiness": feature_readiness,
        "psi_readiness": psi_readiness,
        "score_readiness": score_readiness,
        "label_readiness": label_readiness,
        "model_performance_readiness": model_performance_readiness,
        "rule_metric_readiness": rule_metric_readiness,
        "permission_checks": permission_checks,
        "risks": risks,
        "next_actions": next_actions,
    }


def _to_iso_date(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _json_default(value: Any) -> Any:
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


async def main_async(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        report = await run_readiness(args)
    except UnsafeClickHouseIdentifier as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2 if args.pretty else None, default=_json_default))
    return 0 if report.get("status") != "failed" else 1


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(main_async(argv))


if __name__ == "__main__":
    raise SystemExit(main())
