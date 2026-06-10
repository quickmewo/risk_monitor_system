"""Read-only ClickHouse realtime metric projection for object/query pages."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from itertools import product
from typing import Any

from app.schemas.metric_result_dto import MetricResultDTO
from app.services.clickhouse_client import ClickHouseClient, ClickHouseQueryError
from app.services.clickhouse_mapping import (
    ClickHouseTableMapping,
    UnsupportedClickHouseLogicalField,
    get_date_column,
    get_dimension_column,
    get_feature_column,
    get_model_score_config,
    get_rule_column,
    resolve_clickhouse_table,
)
from app.services.metadata_catalog import MetadataCatalog, MetadataCatalogUnavailableError
from app.services.metric_calculators.base import CalculationStatus
from app.services.metric_calculators.base import MetricCalculationRequest
from app.services.metric_calculators.baseline_resolver import BaselineResolver
from app.services.metric_calculators.data_provider import ClickHouseDataProvider, DataUnavailableError, UnsafeClickHouseIdentifier
from app.services.metric_calculators.registry import build_default_registry


FEATURE_METRIC_CODES_BY_GRANULARITY = {
    "1d": ["psi", "missing_rate"],
    "1w": ["psi", "missing_rate_std_4w", "psi_std_4w"],
}


@dataclass(frozen=True)
class RealtimeMetricIssue:
    object_type: str
    object_code: str
    metric_code: str
    baseline_window: str | None
    display_only: bool
    issues: list[str]

    def as_dict(self) -> dict:
        return {
            "object_type": self.object_type,
            "object_code": self.object_code,
            "metric_code": self.metric_code,
            "current_value_computable": False,
            "sample_count": 0,
            "baseline_exists": False,
            "baseline_window": self.baseline_window,
            "distribution_exists": False,
            "display_only": self.display_only,
            "front_end_renderable": True,
            "issues": self.issues,
        }


def list_clickhouse_objects(
    *,
    country: str | None = "ID",
    object_type: str | None = None,
    keyword: str | None = None,
) -> list[dict]:
    normalized_country = (country or "ID").strip().upper()
    rows = _metadata_feature_objects(normalized_country)
    if not rows:
        rows = _clickhouse_feature_objects(normalized_country)
    if object_type:
        rows = [item for item in rows if item["object_type"] == object_type]
    if keyword:
        kw = keyword.strip().lower()
        rows = [
            item
            for item in rows
            if kw in item["object_code"].lower() or kw in item["object_name"].lower()
        ]
    return rows


def get_clickhouse_object(object_type: str, object_code: str, country: str | None = "ID") -> dict | None:
    for item in list_clickhouse_objects(country=country, object_type=object_type):
        if item["object_code"] == object_code:
            return item
    return None


async def get_clickhouse_date_coverage(
    *,
    country: str | None = "ID",
    lookback_days: int = 60,
    client: ClickHouseClient | None = None,
) -> dict[str, Any]:
    mapping = resolve_clickhouse_table(country)
    client = client or ClickHouseClient()
    date_column = get_date_column(mapping.country)
    feature_objects = list_clickhouse_objects(country=mapping.country, object_type="feature")
    computable_feature = next((item for item in feature_objects if item.get("clickhouse_column_exists", True)), None)
    missing_rate_feature = computable_feature["object_code"] if computable_feature else None
    missing_rate_expr = (
        f"countIf({get_feature_column(mapping.country, missing_rate_feature)} IS NOT NULL)"
        if missing_rate_feature
        else "0"
    )
    payload = await client.execute(
        f"""
            SELECT
                toString(toDate({date_column})) AS stat_date,
                count() AS total_rows,
                {missing_rate_expr} AS missing_rate_ready_rows
            FROM {mapping.full_table}
            GROUP BY toDate({date_column})
            ORDER BY toDate({date_column}) DESC
            LIMIT {int(lookback_days)}
            FORMAT JSON
        """
    )
    rows = payload.get("data") or []
    ordered_rows = list(reversed(rows))
    available_stat_dates = [str(row.get("stat_date")) for row in ordered_rows if row.get("stat_date")]
    missing_rate_dates = [
        str(row.get("stat_date"))
        for row in ordered_rows
        if row.get("stat_date") and int(row.get("missing_rate_ready_rows") or 0) > 0
    ]
    latest_stat_date = available_stat_dates[-1] if available_stat_dates else None
    latest_missing_rate_stat_date = missing_rate_dates[-1] if missing_rate_dates else latest_stat_date
    return {
        "country": mapping.country,
        "table": mapping.as_dict(),
        "table_date_range": {
            "min_ds": available_stat_dates[0] if available_stat_dates else None,
            "max_ds": latest_stat_date,
        },
        "available_stat_dates": available_stat_dates,
        "latest_stat_date": latest_stat_date,
        "query_available_dates_1d": missing_rate_dates,
        "query_latest_date_1d": latest_missing_rate_stat_date,
        "coverage_basis": "feature_missing_rate",
        "metric_availability": {
            "feature": {
                "missing_rate": {
                    "available_stat_dates": missing_rate_dates,
                    "latest_stat_date": latest_missing_rate_stat_date,
                }
            }
        },
    }


async def build_clickhouse_metric_rows(
    *,
    object_type: str,
    object_code: str,
    stat_date: str,
    granularity: str = "1d",
    country: str | None = "ID",
    scene: str = "ALL",
    os: str = "ALL",
    customer_group: str = "ALL",
    app_id: str = "ALL",
    channel: str = "ALL",
    aggregation_level: str = "ALL",
    client: ClickHouseClient | None = None,
) -> list[MetricResultDTO]:
    if granularity not in {"1d", "1w"}:
        return []
    mapping = resolve_clickhouse_table(country)
    client = client or ClickHouseClient()
    rows: list[MetricResultDTO] = []
    if object_type == "feature":
        rows.extend(
            await _feature_metric_rows(
                client=client,
                mapping=mapping,
                object_code=object_code,
                stat_date=stat_date,
                granularity=granularity,
                scene=scene,
                os=os,
                customer_group=customer_group,
                app_id=app_id,
                channel=channel,
                aggregation_level=aggregation_level,
            )
        )
    elif object_type == "model_score" and object_code == "risk_score_model":
        rows.extend(
            await _model_score_rows(
                client=client,
                mapping=mapping,
                stat_date=stat_date,
                scene=scene,
                os=os,
                customer_group=customer_group,
                app_id=app_id,
                channel=channel,
                aggregation_level=aggregation_level,
            )
        )
    elif object_type == "rule" and object_code in {"approve", "high_risk_reject"}:
        rows.extend(
            await _rule_rows(
                client=client,
                mapping=mapping,
                object_code=object_code,
                stat_date=stat_date,
                scene=scene,
                os=os,
                customer_group=customer_group,
                app_id=app_id,
                channel=channel,
                aggregation_level=aggregation_level,
            )
        )
    return rows


async def build_expanded_clickhouse_metric_rows(
    *,
    rules: list,
    stat_date: str,
    granularity: str = "1d",
    country: str | None = "ID",
    object_type: str | None = None,
    object_code: str | None = None,
    metric_code: str | None = None,
    client: ClickHouseClient | None = None,
    max_rows: int | None = None,
) -> tuple[list[MetricResultDTO], dict[str, Any]]:
    """Build metric rows by expanding rule analysis scopes and locate hierarchy.

    Rules express the intended evaluation shape:
    analysis_scope_dimensions fixes scene/os/customer_group, while
    aggregation_hierarchy controls ALL -> app_id -> app_id+channel drilldown.
    """
    if granularity != "1d":
        return [], _expanded_meta([])

    mapping = resolve_clickhouse_table(country)
    client = client or ClickHouseClient()
    objects = list_clickhouse_objects(country=mapping.country, object_type=object_type)
    if object_code:
        objects = [item for item in objects if item["object_code"] == object_code]

    rows: list[MetricResultDTO] = []
    emitted: set[tuple] = set()
    scope_keys: set[tuple[str, str, str]] = set()

    for obj in objects:
        object_rules = _rules_for_object(
            rules=rules,
            object_type=obj["object_type"],
            object_code=obj["object_code"],
            metric_code=metric_code,
        )
        for rule in object_rules:
            scopes = await _analysis_scopes_for_rule(
                client=client,
                mapping=mapping,
                rule=rule,
                stat_date=stat_date,
            )
            levels = _hierarchy_levels(getattr(rule, "aggregation_hierarchy", None))
            for scope in scopes:
                scope_keys.add((scope["scene"], scope["os"], scope["customer_group"]))
                locate_rows = await _locate_rows_for_scope(
                    client=client,
                    mapping=mapping,
                    stat_date=stat_date,
                    scope=scope,
                    levels=levels,
                )
                for locate in locate_rows:
                    key = (
                        obj["object_type"],
                        obj["object_code"],
                        rule.metric_code,
                        scope["scene"],
                        scope["os"],
                        scope["customer_group"],
                        locate["aggregation_level"],
                        locate["app_id"],
                        locate["channel"],
                    )
                    if key in emitted:
                        continue
                    emitted.add(key)
                    metric_rows = await build_clickhouse_metric_rows(
                        object_type=obj["object_type"],
                        object_code=obj["object_code"],
                        stat_date=stat_date,
                        granularity=granularity,
                        country=mapping.country,
                        scene=scope["scene"],
                        os=scope["os"],
                        customer_group=scope["customer_group"],
                        app_id=locate["app_id"],
                        channel=locate["channel"],
                        aggregation_level=locate["aggregation_level"],
                        client=client,
                    )
                    metric_rows = [row for row in metric_rows if row.metric_code == rule.metric_code]
                    rows.extend(metric_rows)
                    if max_rows is not None and len(rows) >= max_rows:
                        return rows[:max_rows], _expanded_meta(rows[:max_rows], scope_keys)

    return rows, _expanded_meta(rows, scope_keys)


async def build_clickhouse_metric_report(stat_date: str, country: str | None = "ID") -> list[dict]:
    rows: list[dict] = []
    for obj in list_clickhouse_objects(country=country):
        metric_rows = await build_clickhouse_metric_rows(
            object_type=obj["object_type"],
            object_code=obj["object_code"],
            stat_date=stat_date,
            country=country,
        )
        for metric in metric_rows:
            extra = metric.extra_json or {}
            rows.append(
                {
                    "object_type": metric.object_type,
                    "object_code": metric.object_code,
                    "metric_code": metric.metric_code,
                    "current_value_computable": metric.current_value is not None,
                    "current_value": metric.current_value,
                    "sample_count": metric.sample_count or 0,
                    "baseline_exists": metric.baseline_value is not None or bool(extra.get("baseline_window")),
                    "baseline_window": extra.get("baseline_window") or metric.baseline_code,
                    "distribution_exists": bool(extra.get("distribution")),
                    "display_only": bool(extra.get("is_display_only")),
                    "front_end_renderable": True,
                    "issues": [],
                }
            )
        rows.extend(issue.as_dict() for issue in _known_unavailable_metrics(obj["object_type"], obj["object_code"]))
    return rows


def _rules_for_object(
    *,
    rules: list,
    object_type: str,
    object_code: str,
    metric_code: str | None,
) -> list:
    result = []
    for rule in rules:
        if getattr(rule, "rule_status", None) != "active":
            continue
        if getattr(rule, "alert_enabled", None) != 1:
            continue
        if rule.object_type != object_type:
            continue
        if rule.object_code not in {object_code, "ALL"}:
            continue
        if metric_code and rule.metric_code != metric_code:
            continue
        if not rule.aggregation_hierarchy:
            continue
        result.append(rule)
    return result


async def _analysis_scopes_for_rule(
    *,
    client: ClickHouseClient,
    mapping: ClickHouseTableMapping,
    rule,
    stat_date: str,
) -> list[dict[str, str]]:
    dimensions = _dimension_list(getattr(rule, "analysis_scope_dimensions", None))
    if not dimensions:
        return [{"scene": "ALL", "os": "ALL", "customer_group": "ALL"}]

    values_by_dimension: dict[str, list[str]] = {}
    for dimension in dimensions:
        if dimension not in {"scene", "os", "customer_group"}:
            continue
        values_by_dimension[dimension] = await _distinct_dimension_values(
            client=client,
            mapping=mapping,
            stat_date=stat_date,
            dimension=dimension,
        )

    scenes = values_by_dimension.get("scene") or ["ALL"]
    os_values = values_by_dimension.get("os") or ["ALL"]
    customer_groups = values_by_dimension.get("customer_group") or ["ALL"]
    return [
        {"scene": scene, "os": os_value, "customer_group": customer_group}
        for scene, os_value, customer_group in product(scenes, os_values, customer_groups)
    ]


async def _distinct_dimension_values(
    *,
    client: ClickHouseClient,
    mapping: ClickHouseTableMapping,
    stat_date: str,
    dimension: str,
) -> list[str]:
    column = {
        "scene": get_dimension_column(mapping.country, "scene", mapping.bid),
        "os": get_dimension_column(mapping.country, "os", mapping.bid),
        "customer_group": get_dimension_column(mapping.country, "customer_group", mapping.bid),
    }[dimension]
    payload = await client.execute(
        f"""
            SELECT DISTINCT {column} AS value
            FROM {mapping.full_table}
            WHERE {get_date_column(mapping.country)} = toDate({{stat_date:String}})
              AND {column} IS NOT NULL
              AND {column} != ''
            ORDER BY value
            FORMAT JSON
        """,
        {"stat_date": stat_date},
    )
    return [str(row["value"]) for row in payload.get("data", []) if row.get("value") not in (None, "")]


async def _locate_rows_for_scope(
    *,
    client: ClickHouseClient,
    mapping: ClickHouseTableMapping,
    stat_date: str,
    scope: dict[str, str],
    levels: list[str],
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    if "ALL" in levels:
        rows.append({"aggregation_level": "ALL", "app_id": "ALL", "channel": "ALL"})
    if "app_id" in levels:
        for app_id in await _distinct_app_ids(client=client, mapping=mapping, stat_date=stat_date, scope=scope):
            rows.append({"aggregation_level": "app_id", "app_id": app_id, "channel": "ALL"})
    if "app_id+channel" in levels:
        for pair in await _distinct_app_channel_pairs(client=client, mapping=mapping, stat_date=stat_date, scope=scope):
            rows.append({"aggregation_level": "app_id+channel", "app_id": pair["app_id"], "channel": pair["channel"]})
    return rows


async def _distinct_app_ids(
    *,
    client: ClickHouseClient,
    mapping: ClickHouseTableMapping,
    stat_date: str,
    scope: dict[str, str],
) -> list[str]:
    payload = await client.execute(
        f"""
            SELECT DISTINCT {get_dimension_column(mapping.country, 'app_id', mapping.bid)} AS app_id
            FROM {mapping.full_table}
            WHERE {get_date_column(mapping.country)} = toDate({{stat_date:String}})
              AND {_dimension_where_clause(mapping.country, scope["scene"], scope["os"], scope["customer_group"], "ALL", "ALL", mapping.bid)}
              AND {get_dimension_column(mapping.country, 'app_id', mapping.bid)} IS NOT NULL
              AND toString({get_dimension_column(mapping.country, 'app_id', mapping.bid)}) != ''
            ORDER BY app_id
            FORMAT JSON
        """,
        {"stat_date": stat_date, **_where_params(scope["scene"], scope["os"], scope["customer_group"], "ALL", "ALL")},
    )
    return [str(row["app_id"]) for row in payload.get("data", []) if row.get("app_id") not in (None, "")]


async def _distinct_app_channel_pairs(
    *,
    client: ClickHouseClient,
    mapping: ClickHouseTableMapping,
    stat_date: str,
    scope: dict[str, str],
) -> list[dict[str, str]]:
    payload = await client.execute(
        f"""
            SELECT DISTINCT {get_dimension_column(mapping.country, 'app_id', mapping.bid)} AS app_id, {get_dimension_column(mapping.country, 'channel', mapping.bid)} AS channel
            FROM {mapping.full_table}
            WHERE {get_date_column(mapping.country)} = toDate({{stat_date:String}})
              AND {_dimension_where_clause(mapping.country, scope["scene"], scope["os"], scope["customer_group"], "ALL", "ALL", mapping.bid)}
              AND {get_dimension_column(mapping.country, 'app_id', mapping.bid)} IS NOT NULL
              AND toString({get_dimension_column(mapping.country, 'app_id', mapping.bid)}) != ''
              AND {get_dimension_column(mapping.country, 'channel', mapping.bid)} IS NOT NULL
              AND toString({get_dimension_column(mapping.country, 'channel', mapping.bid)}) != ''
            ORDER BY app_id, channel
            FORMAT JSON
        """,
        {"stat_date": stat_date, **_where_params(scope["scene"], scope["os"], scope["customer_group"], "ALL", "ALL")},
    )
    return [
        {"app_id": str(row["app_id"]), "channel": str(row["channel"])}
        for row in payload.get("data", [])
        if row.get("app_id") not in (None, "") and row.get("channel") not in (None, "")
    ]


def _dimension_list(value: str | None) -> list[str]:
    return [item.strip() for item in (value or "").split(",") if item.strip()]


def _hierarchy_levels(value: str | None) -> list[str]:
    return [item.strip() for item in (value or "").split(">") if item.strip()]


def _expanded_meta(rows: list[MetricResultDTO], scope_keys: set[tuple[str, str, str]] | None = None) -> dict[str, Any]:
    aggregation_level_counts: dict[str, int] = {}
    for row in rows:
        aggregation_level_counts[row.aggregation_level] = aggregation_level_counts.get(row.aggregation_level, 0) + 1
    return {
        "scope_count": len(scope_keys or {(row.scene, row.os, row.customer_group) for row in rows}),
        "aggregation_level_counts": aggregation_level_counts,
    }


async def build_clickhouse_trend(
    *,
    object_type: str,
    object_code: str,
    metric_code: str,
    start_date: str,
    end_date: str,
    country: str | None = "ID",
    client: ClickHouseClient | None = None,
) -> list[dict]:
    mapping = resolve_clickhouse_table(country)
    client = client or ClickHouseClient()
    metric_expr = _trend_metric_expr(mapping.country, object_type, object_code, metric_code)
    if metric_expr is None:
        return []
    try:
        payload = await client.execute(
            f"""
                SELECT
                    toString({get_date_column(mapping.country)}) AS stat_date,
                    {metric_expr} AS value
                FROM {mapping.full_table}
                WHERE {get_date_column(mapping.country)} >= toDate({{start_date:String}})
                  AND {get_date_column(mapping.country)} <= toDate({{end_date:String}})
                GROUP BY {get_date_column(mapping.country)}
                ORDER BY {get_date_column(mapping.country)}
                FORMAT JSON
            """,
            params={"start_date": start_date, "end_date": end_date},
        )
    except Exception as exc:
        message = str(exc)
        if (
            "Unknown expression identifier" not in message
            and "Unknown expression or function identifier" not in message
            and "UNKNOWN_IDENTIFIER" not in message
        ):
            raise
        return []
    return [
        {"stat_date": row["stat_date"], "value": row.get("value"), "baseline": None, "level": "normal"}
        for row in payload.get("data", [])
    ]


async def _feature_metric_rows(
    *,
    client: ClickHouseClient,
    mapping: ClickHouseTableMapping,
    object_code: str,
    stat_date: str,
    granularity: str,
    scene: str,
    os: str,
    customer_group: str,
    app_id: str,
    channel: str,
    aggregation_level: str,
) -> list[MetricResultDTO]:
    rows: list[MetricResultDTO] = []
    source_column = get_feature_column(mapping.country, object_code)
    for metric_code in FEATURE_METRIC_CODES_BY_GRANULARITY.get(granularity, []):
        rows.append(
            await _framework_metric_safe(
                client=client,
                mapping=mapping,
                object_type="feature",
                object_code=object_code,
                metric_code=metric_code,
                stat_date=stat_date,
                granularity=granularity,
                scene=scene,
                os=os,
                customer_group=customer_group,
                app_id=app_id,
                channel=channel,
                aggregation_level=aggregation_level,
                source_column=source_column,
                extra_params={"save_snapshot": False} if metric_code == "psi" and granularity == "1d" else None,
            )
        )
    return rows


async def _model_score_rows(
    *,
    client: ClickHouseClient,
    mapping: ClickHouseTableMapping,
    stat_date: str,
    scene: str,
    os: str,
    customer_group: str,
    app_id: str,
    channel: str,
    aggregation_level: str,
) -> list[MetricResultDTO]:
    rows = []
    model_score_config = get_model_score_config(mapping.country, "risk_score_model")
    for code in ("mean", "std", "skew", "auc", "top10_lift"):
        extra_params = (
            {
                "label_column": model_score_config["label_column"],
                "positive_label": model_score_config["positive_label"],
                "positive_label_meaning": model_score_config["positive_label_meaning"],
                "score_direction": model_score_config["score_direction"],
            }
            if code in {"auc", "top10_lift"}
            else None
        )
        rows.append(
            await _framework_metric(
                client=client,
                mapping=mapping,
                object_type="model_score",
                object_code="risk_score_model",
                metric_code=code,
                stat_date=stat_date,
                scene=scene,
                os=os,
                customer_group=customer_group,
                app_id=app_id,
                channel=channel,
                aggregation_level=aggregation_level,
                source_column=model_score_config["score_column"],
                extra_params=extra_params,
            )
        )
    return rows


async def _rule_rows(
    *,
    client: ClickHouseClient,
    mapping: ClickHouseTableMapping,
    object_code: str,
    stat_date: str,
    scene: str,
    os: str,
    customer_group: str,
    app_id: str,
    channel: str,
    aggregation_level: str,
) -> list[MetricResultDTO]:
    metric_code = "approval_rate" if object_code == "approve" else "hit_rate"
    rule_column = get_rule_column(mapping.country, object_code)
    return [
        await _framework_metric(
            client=client,
            mapping=mapping,
            object_type="rule",
            object_code=object_code,
            metric_code=metric_code,
            stat_date=stat_date,
            scene=scene,
            os=os,
            customer_group=customer_group,
            app_id=app_id,
            channel=channel,
            aggregation_level=aggregation_level,
            extra_params={"rule_column": rule_column},
        )
    ]


async def _credit_score_psi(
    *,
    client: ClickHouseClient,
    mapping: ClickHouseTableMapping,
    stat_date: str,
    scene: str,
    os: str,
    customer_group: str,
    app_id: str,
    channel: str,
) -> dict | None:
    payload = await client.execute(
        f"""
            WITH
            current AS (
                SELECT
                    {_credit_score_bin_expr(mapping.country)} AS bin,
                    count() AS cnt
                FROM {mapping.full_table}
                WHERE {_where_clause(mapping.country, scene, os, customer_group, app_id, channel, mapping.bid)}
                GROUP BY bin
            ),
            baseline AS (
                SELECT
                    {_credit_score_bin_expr(mapping.country)} AS bin,
                    count() AS cnt
                FROM {mapping.full_table}
                WHERE {get_date_column(mapping.country)} < toDate({{stat_date:String}})
                  AND {_dimension_where_clause(mapping.country, scene, os, customer_group, app_id, channel, mapping.bid)}
                GROUP BY bin
            ),
            totals AS (
                SELECT
                    (SELECT sum(cnt) FROM current) AS curr_total,
                    (SELECT sum(cnt) FROM baseline) AS base_total
            )
            SELECT
                coalesce(c.bin, b.bin) AS bin,
                ifNull(c.cnt, 0) AS current_count,
                ifNull(b.cnt, 0) AS baseline_count,
                current_count / nullIf(curr_total, 0) AS current_pct,
                baseline_count / nullIf(base_total, 0) AS baseline_pct,
                if(current_pct > 0 AND baseline_pct > 0, (current_pct - baseline_pct) * log(current_pct / baseline_pct), 0) AS psi_part
            FROM current c
            FULL OUTER JOIN baseline b ON c.bin = b.bin
            CROSS JOIN totals
            ORDER BY bin
            FORMAT JSON
        """,
        {"stat_date": stat_date, **_where_params(scene, os, customer_group, app_id, channel)},
    )
    bins = payload.get("data") or []
    if not bins:
        return None
    psi = sum(float(row.get("psi_part") or 0) for row in bins)
    return {
        "psi": psi,
        "baseline_window": f"before {stat_date}",
        "distribution": {
            "xAxis": [row["bin"] for row in bins],
            "current": [row.get("current_pct") for row in bins],
            "baseline": [row.get("baseline_pct") for row in bins],
            "unit": "ratio",
        },
    }


async def _first_row(client: ClickHouseClient, query: str, params: dict[str, Any]) -> dict:
    payload = await client.execute(query, params=params)
    rows = payload.get("data") or []
    return rows[0] if rows else {}


def _dto(
    *,
    mapping: ClickHouseTableMapping,
    object_type: str,
    object_code: str,
    metric_code: str,
    stat_date: str,
    current_value: float | None,
    sample_count: int | None,
    baseline_code: str | None,
    scene: str,
    os: str,
    customer_group: str,
    app_id: str,
    channel: str,
    aggregation_level: str,
    extra: dict[str, Any],
) -> MetricResultDTO:
    return MetricResultDTO(
        object_type=object_type,
        object_code=object_code,
        metric_code=metric_code,
        stat_date=stat_date,
        granularity="1d",
        country=mapping.country,
        scene=scene,
        os=os,
        customer_group=customer_group,
        app_id=app_id,
        channel=channel,
        aggregation_level=aggregation_level,
        current_value=current_value,
        baseline_value=None,
        delta_value=None,
        delta_ratio=None,
        baseline_code=baseline_code,
        sample_count=sample_count,
        extra_json={
            "source": "clickhouse",
            "source_table": mapping.full_table,
            **extra,
        },
    )


async def _framework_metric(
    *,
    client: ClickHouseClient,
    mapping: ClickHouseTableMapping,
    object_type: str,
    object_code: str,
    metric_code: str,
    stat_date: str,
    granularity: str = "1d",
    scene: str,
    os: str,
    customer_group: str,
    app_id: str,
    channel: str,
    aggregation_level: str,
    source_column: str | None = None,
    extra_params: dict[str, Any] | None = None,
) -> MetricResultDTO:
    registry = build_default_registry()
    spec = registry.get_spec(object_type, metric_code)
    request = MetricCalculationRequest(
        country=mapping.country,
        object_type=object_type,
        object_code=object_code,
        metric_code=metric_code,
        stat_date=stat_date,
        granularity=granularity,
        source_column=source_column,
        scene=scene,
        os=os,
        customer_group=customer_group,
        app_id=app_id,
        channel=channel,
        aggregation_level=aggregation_level,
        baseline_type=spec.baseline_type,
        extra_params={
            **(extra_params or {}),
            "clickhouse_bid": mapping.bid,
        },
    )
    provider = ClickHouseDataProvider(client=client, mapping=mapping)
    metric = await registry.get_calculator(object_type, metric_code).calculate(
        request,
        provider,
        BaselineResolver(),
    )
    metric.extra_json.update(
        {
            "source": "clickhouse",
            "source_table": mapping.full_table,
            "calculation_mode": "metric_calculator_framework",
        }
    )
    return metric


async def _framework_metric_safe(
    **kwargs,
) -> MetricResultDTO:
    try:
        return await _framework_metric(**kwargs)
    except (UnsupportedClickHouseLogicalField, DataUnavailableError, UnsafeClickHouseIdentifier) as exc:
        return _unavailable_metric_dto(
            mapping=kwargs["mapping"],
            object_type=kwargs["object_type"],
            object_code=kwargs["object_code"],
            metric_code=kwargs["metric_code"],
            stat_date=kwargs["stat_date"],
            granularity=kwargs.get("granularity", "1d"),
            scene=kwargs["scene"],
            os=kwargs["os"],
            customer_group=kwargs["customer_group"],
            app_id=kwargs["app_id"],
            channel=kwargs["channel"],
            aggregation_level=kwargs["aggregation_level"],
            status=CalculationStatus.UNAVAILABLE.value,
            reason=str(exc),
            source_column=kwargs.get("source_column"),
        )
    except Exception as exc:
        message = str(exc)
        if (
            "Unknown expression identifier" not in message
            and "Unknown expression or function identifier" not in message
            and "UNKNOWN_IDENTIFIER" not in message
        ):
            raise
        return _unavailable_metric_dto(
            mapping=kwargs["mapping"],
            object_type=kwargs["object_type"],
            object_code=kwargs["object_code"],
            metric_code=kwargs["metric_code"],
            stat_date=kwargs["stat_date"],
            granularity=kwargs.get("granularity", "1d"),
            scene=kwargs["scene"],
            os=kwargs["os"],
            customer_group=kwargs["customer_group"],
            app_id=kwargs["app_id"],
            channel=kwargs["channel"],
            aggregation_level=kwargs["aggregation_level"],
            status=CalculationStatus.UNAVAILABLE.value,
            reason=message,
            source_column=kwargs.get("source_column"),
        )


def _where_clause(country: str, scene: str, os: str, customer_group: str, app_id: str, channel: str, bid: str | None = None) -> str:
    return f"{get_date_column(country)} = toDate({{stat_date:String}}) AND " + _dimension_where_clause(
        country,
        scene,
        os,
        customer_group,
        app_id,
        channel,
        bid,
    )


def _dimension_where_clause(country: str, scene: str, os: str, customer_group: str, app_id: str, channel: str, bid: str | None = None) -> str:
    clauses = ["1 = 1"]
    if scene != "ALL":
        clauses.append(f"{get_dimension_column(country, 'scene', bid)} = {{scene:String}}")
    if os != "ALL":
        clauses.append(f"{get_dimension_column(country, 'os', bid)} = {{os:String}}")
    if customer_group != "ALL":
        clauses.append(f"{get_dimension_column(country, 'customer_group', bid)} = {{customer_group:String}}")
    if app_id != "ALL":
        clauses.append(f"{get_dimension_column(country, 'app_id', bid)} = {{app_id:String}}")
    if channel != "ALL":
        clauses.append(f"{get_dimension_column(country, 'channel', bid)} = {{channel:String}}")
    return " AND ".join(clauses)


def _where_params(scene: str, os: str, customer_group: str, app_id: str, channel: str) -> dict[str, str]:
    params = {}
    if scene != "ALL":
        params["scene"] = scene
    if os != "ALL":
        params["os"] = os
    if customer_group != "ALL":
        params["customer_group"] = customer_group
    if app_id != "ALL":
        params["app_id"] = app_id
    if channel != "ALL":
        params["channel"] = channel
    return params


def _credit_score_bin_expr(country: str) -> str:
    feature_column = get_feature_column(country, "credit_score")
    return f"""
        multiIf(
            isNull({feature_column}), 'missing',
            {feature_column} < 400, '300-399',
            {feature_column} < 500, '400-499',
            {feature_column} < 600, '500-599',
            {feature_column} < 700, '600-699',
            '700+'
        )
    """


def _trend_metric_expr(country: str, object_type: str, object_code: str, metric_code: str) -> str | None:
    if object_type == "feature" and metric_code == "missing_rate":
        feature_column = get_feature_column(country, object_code)
        return f"countIf(isNull({feature_column})) / nullIf(count(), 0)"
    if object_type == "model_score" and object_code == "risk_score_model":
        score_column = get_model_score_config(country, object_code)["score_column"]
        if metric_code == "mean":
            return f"avg({score_column})"
        if metric_code == "std":
            return f"stddevSamp({score_column})"
        if metric_code == "skew":
            return f"skewSamp({score_column})"
    if object_type == "rule" and object_code == "approve" and metric_code == "approval_rate":
        rule_column = get_rule_column(country, object_code)
        return f"countIf({rule_column} = 1) / nullIf(count(), 0)"
    if object_type == "rule" and object_code == "high_risk_reject" and metric_code == "hit_rate":
        rule_column = get_rule_column(country, object_code)
        return f"countIf({rule_column} = 1) / nullIf(count(), 0)"
    return None


def _known_unavailable_metrics(object_type: str, object_code: str) -> list[RealtimeMetricIssue]:
    if object_type == "feature":
        return [
            RealtimeMetricIssue(object_type, object_code, "new_cate_ratio", "historical_category_set", False, ["feature-first real CH phase does not include category baseline yet"]),
            RealtimeMetricIssue(object_type, object_code, "lift_deviation", "category_lift_baseline", False, ["feature-first real CH phase does not include label-based lift yet"]),
            RealtimeMetricIssue(object_type, object_code, "vif", None, True, ["VIF production path is not implemented"]),
        ]
    if object_type == "model_score" and object_code == "risk_score_model":
        return [
            RealtimeMetricIssue(object_type, object_code, "auc_baseline_drop", "model_online_auc", False, ["missing baseline_auc"]),
            RealtimeMetricIssue(object_type, object_code, "z_score_drift", "baseline_score_mean_std", False, ["CH mock 缺少 baseline_score_mean/std config"]),
            RealtimeMetricIssue(object_type, object_code, "psi", "score_distribution_baseline", True, ["模型分 PSI baseline distribution 尚未实现"]),
            RealtimeMetricIssue(object_type, object_code, "ks", None, True, ["calculator placeholder / not implemented"]),
        ]
    return []


def _metadata_feature_objects(country: str) -> list[dict[str, Any]]:
    catalog = MetadataCatalog()
    if not catalog.is_enabled():
        return []
    try:
        rows = catalog.list_feature_objects(country)
    except MetadataCatalogUnavailableError:
        return []
    return _mark_clickhouse_feature_availability(country, rows)


def _mark_clickhouse_feature_availability(country: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    existing = set(_clickhouse_feature_names(country))
    marked_rows: list[dict[str, Any]] = []
    for item in rows:
        object_code = item.get("object_code")
        column_exists = object_code in existing
        marked = dict(item)
        marked["clickhouse_column_exists"] = column_exists
        marked["query_unavailable_reason"] = None if column_exists else "当前国家 ClickHouse 表中不存在此列，无法计算。"
        marked_rows.append(marked)
    return marked_rows


def _clickhouse_feature_objects(country: str) -> list[dict[str, Any]]:
    try:
        mapping = resolve_clickhouse_table(country)
    except Exception:
        return []

    definition_by_name = {}
    catalog = MetadataCatalog()
    if catalog.is_enabled():
        try:
            definition_by_name = catalog._feature_definition_map()
        except MetadataCatalogUnavailableError:
            definition_by_name = {}

    items: list[dict[str, Any]] = []
    for index, feature_name in enumerate(_clickhouse_feature_names(country), start=1):
        definition = definition_by_name.get(feature_name, {})
        description = str(
            definition.get("description")
            or definition.get("output_name")
            or f"Feature {feature_name} from ClickHouse table {mapping.full_table}"
        ).strip()
        items.append(
            {
                "object_id": 200000 + index,
                "object_type": "feature",
                "object_code": feature_name,
                "object_name": feature_name,
                "country": mapping.country,
                "description": description,
                "is_active": 1,
                "bid": mapping.bid,
                "feature_type": definition.get("feature_type"),
                "source": definition.get("source") or "clickhouse_schema",
            }
        )
    return items


def _clickhouse_feature_names(country: str) -> list[str]:
    try:
        mapping = resolve_clickhouse_table(country)
        payload = ClickHouseClient()._execute_sync(f"DESCRIBE TABLE {mapping.full_table} FORMAT JSON", {})
    except (UnsupportedClickHouseLogicalField, ClickHouseQueryError, ValueError):
        return []
    rows = payload.get("data") or []
    return [name for name in (_clickhouse_feature_name(row.get("name")) for row in rows) if name]


def _clickhouse_feature_name(column_name: Any) -> str | None:
    name = str(column_name or "").strip()
    if not name:
        return None
    if name in {
        "entity_id",
        "ds",
        "scene",
        "segment",
        "request_id",
        "os",
        "app_id",
        "channel",
        "utm_source",
        "y_label",
        "risk_score_model",
        "created_at",
    }:
        return None
    if name.startswith(("rule__", "flow__", "exp__")):
        return None
    return name


def _unavailable_metric_dto(
    *,
    mapping: ClickHouseTableMapping,
    object_type: str,
    object_code: str,
    metric_code: str,
    stat_date: str,
    granularity: str,
    scene: str,
    os: str,
    customer_group: str,
    app_id: str,
    channel: str,
    aggregation_level: str,
    status: str,
    reason: str,
    source_column: str | None,
) -> MetricResultDTO:
    return MetricResultDTO(
        object_type=object_type,
        object_code=object_code,
        metric_code=metric_code,
        stat_date=stat_date,
        granularity=granularity,
        country=mapping.country,
        scene=scene,
        os=os,
        customer_group=customer_group,
        app_id=app_id,
        channel=channel,
        aggregation_level=aggregation_level,
        current_value=None,
        baseline_value=None,
        delta_value=None,
        delta_ratio=None,
        baseline_code=None,
        sample_count=None,
        extra_json={
            "source": "clickhouse",
            "source_table": mapping.full_table,
            "source_column": source_column,
            "calculation_mode": "metric_calculator_framework",
            "calculation_status": status,
            "unavailable_reason": reason,
            "is_alert_metric": True,
            "is_display_only": False,
            "should_generate_alert": False,
        },
    )


def normalize_stat_date(stat_date: str | None) -> str:
    if stat_date:
        return datetime.strptime(stat_date, "%Y-%m-%d").strftime("%Y-%m-%d")
    coverage = _default_clickhouse_date_coverage()
    return coverage.get("latest_missing_rate_stat_date") or coverage.get("latest_stat_date") or "2026-05-07"


@lru_cache(maxsize=8)
def _default_clickhouse_date_coverage() -> dict[str, str | None]:
    client = ClickHouseClient()
    mapping = resolve_clickhouse_table("ID")
    date_column = get_date_column(mapping.country)
    payload = client._execute_sync(
        f"""
        SELECT
            max(toDate({date_column})) AS latest_stat_date,
            maxIf(toDate({date_column}), {get_feature_column(mapping.country, 'credit_score')} IS NOT NULL) AS latest_missing_rate_stat_date
        FROM {mapping.full_table}
        FORMAT JSON
        """
    )
    row = (payload.get("data") or [{}])[0]
    latest_stat_date = row.get("latest_stat_date")
    latest_missing_rate_stat_date = row.get("latest_missing_rate_stat_date")
    return {
        "latest_stat_date": str(latest_stat_date) if latest_stat_date else None,
        "latest_missing_rate_stat_date": str(latest_missing_rate_stat_date) if latest_missing_rate_stat_date else None,
    }
