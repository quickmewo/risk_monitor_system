import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import AlertRuleConfig
from app.routers.common import ok
from app.services.detail_builder import rule_for_metric
from app.services.clickhouse_client import ClickHouseClient, ClickHouseQueryError
from app.services.clickhouse_alert_event_generator import (
    build_alert_event_generation_plan,
    insert_alert_events_from_plan,
    make_event_batch_id,
)
from app.services.clickhouse_mapping import (
    UnsupportedClickHouseCountry,
    UnsupportedClickHouseLogicalField,
    get_date_column,
    get_dimension_column,
    get_feature_column,
    get_model_score_config,
    get_rule_column,
    resolve_clickhouse_table,
)
from app.services.clickhouse_metric_calculator import (
    FEATURE_METRIC_CODE,
    FEATURE_OBJECT_CODE,
    UnsupportedMetricPreviewParameter,
    preview_metric_results,
    validate_metric_preview_params,
)
from app.services.realtime_alert_preview import (
    DEMO_MODE_FORCE_MISSING_RATE_ALERT,
    alert_preview_summary,
    build_alert_previews,
    build_demo_metric_results,
)
from app.services.metric_calculators.base import MetricCalculationError, MetricCalculationRequest
from app.services.metric_calculators.baseline_resolver import BaselineResolver
from app.services.metric_calculators.data_provider import (
    ClickHouseDataProvider,
    DataUnavailableError,
    UnsafeClickHouseIdentifier,
)
from app.services.metric_calculators.readiness_checker import check_metric_readiness
from app.services.metric_calculators.registry import build_default_registry
from app.services.clickhouse_realtime_metrics import (
    build_expanded_clickhouse_metric_rows,
    build_clickhouse_metric_report,
    build_clickhouse_metric_rows,
    list_clickhouse_objects,
    normalize_stat_date,
)

router = APIRouter(prefix="/clickhouse/probe", tags=["clickhouse-probe"])


def get_clickhouse_client() -> ClickHouseClient:
    return ClickHouseClient()


def _error(message: str, data: dict | None = None) -> dict:
    return {"code": 1, "message": message, "data": data}


def _first_row(payload: dict) -> dict:
    rows = payload.get("data") or []
    return rows[0] if rows else {}


def _metric_result_preview_summary(items: list) -> dict:
    aggregation_level_counts = {
        "ALL": 0,
        "app_id": 0,
        "app_id+channel": 0,
    }
    scenes = set()
    customer_groups = set()
    os_values = set()
    app_ids = set()
    channels = set()

    for item in items:
        aggregation_level_counts[item.aggregation_level] = aggregation_level_counts.get(item.aggregation_level, 0) + 1
        scenes.add(item.scene)
        customer_groups.add(item.customer_group)
        os_values.add(item.os)
        if item.app_id != "ALL":
            app_ids.add(item.app_id)
        if item.channel != "ALL":
            channels.add(item.channel)

    return {
        "aggregation_level_counts": aggregation_level_counts,
        "scene_count": len(scenes),
        "customer_group_count": len(customer_groups),
        "os_count": len(os_values),
        "app_count": len(app_ids),
        "channel_count": len(channels),
    }


def _calculation_status(metric_result) -> str:
    extra = getattr(metric_result, "extra_json", None) or {}
    return str(extra.get("calculation_status") or "ok")


def _is_unavailable_metric(metric_result) -> bool:
    if getattr(metric_result, "current_value", None) is not None:
        return False
    status = _calculation_status(metric_result)
    return status in {"unavailable", "pending", "unsupported"} or getattr(metric_result, "current_value", None) is None


def _dry_run_summary(items: list[dict]) -> dict:
    summary = {
        "metric_row_count": len(items),
        "matched_rule_count": 0,
        "would_generate_count": 0,
        "no_rule_count": 0,
        "normal_count": 0,
        "p1_count": 0,
        "p0_count": 0,
        "display_only_count": 0,
        "unavailable_count": 0,
    }
    for item in items:
        if item["rule_matched"]:
            summary["matched_rule_count"] += 1
        if item["would_generate_alert"]:
            summary["would_generate_count"] += 1
        if item["level"] == "no_rule":
            summary["no_rule_count"] += 1
        elif item["level"] == "normal":
            summary["normal_count"] += 1
        elif item["level"] == "P1":
            summary["p1_count"] += 1
        elif item["level"] == "P0":
            summary["p0_count"] += 1
        elif item["level"] == "display_only":
            summary["display_only_count"] += 1
        if item["unavailable"]:
            summary["unavailable_count"] += 1
    return summary


def _expanded_dry_run_summary(items: list[dict], metric_rows: list, expansion_meta: dict) -> dict:
    summary = _dry_run_summary(items)
    summary.update(
        {
            "raw_metric_row_count": len(metric_rows),
            "visible_alert_count": sum(
                1 for item in items if item["would_generate_alert"] and not item["suppressed"]
            ),
            "suppressed_count": sum(1 for item in items if item["suppressed"]),
            "scope_count": expansion_meta.get("scope_count", 0),
            "aggregation_level_counts": expansion_meta.get("aggregation_level_counts", {}),
        }
    )
    return summary


def _dry_run_item(item, rules: list[AlertRuleConfig]) -> dict:
    metric_result = item.metric_result
    rule = item.rule
    level = item.level
    if rule is None:
        fallback_rule = rule_for_metric(metric_result, rules)
        if fallback_rule is not None and fallback_rule.direction in {"display_only", "pending"}:
            rule = fallback_rule
            level = fallback_rule.direction
    unavailable = _is_unavailable_metric(metric_result)
    would_generate = bool(level in {"P0", "P1"} and not unavailable and rule is not None)
    extra = getattr(metric_result, "extra_json", None) or {}
    return {
        "object_type": metric_result.object_type,
        "object_code": metric_result.object_code,
        "metric_code": metric_result.metric_code,
        "stat_date": metric_result.stat_date,
        "granularity": metric_result.granularity,
        "country": metric_result.country,
        "scene": metric_result.scene,
        "os": metric_result.os,
        "customer_group": metric_result.customer_group,
        "app_id": metric_result.app_id,
        "channel": metric_result.channel,
        "aggregation_level": metric_result.aggregation_level,
        "current_value": metric_result.current_value,
        "sample_count": metric_result.sample_count,
        "calculation_status": _calculation_status(metric_result),
        "unavailable": unavailable,
        "rule_matched": rule is not None,
        "rule_code": rule.rule_code if rule else None,
        "rule_level": rule.rule_level if rule else None,
        "direction": rule.direction if rule else None,
        "p1_threshold": rule.p1_threshold if rule else None,
        "p0_threshold": rule.p0_threshold if rule else None,
        "level": level,
        "would_generate_alert": would_generate,
        "reason": None if would_generate else item.reason_text,
        "suppressed": item.suppression.suppressed,
        "suppressed_by_preview_id": item.suppression.suppressed_by_preview_id,
        "extra_json": extra,
    }


def _validate_alert_preview_params(
    country: str,
    object_code: str,
    metric_code: str,
    granularity: str,
    stat_date: str,
) -> str:
    if (country or "").strip().upper() != "ID":
        raise UnsupportedMetricPreviewParameter("alert preview currently only supports country=ID")
    if object_code != FEATURE_OBJECT_CODE or metric_code != FEATURE_METRIC_CODE:
        raise UnsupportedMetricPreviewParameter("alert preview currently only supports credit_score/missing_rate")
    return validate_metric_preview_params(
        object_code=object_code,
        metric_code=metric_code,
        granularity=granularity,
        stat_date=stat_date,
    )


def _validate_alert_preview_demo_mode(demo_mode: str | None) -> str | None:
    if demo_mode in (None, ""):
        return None
    if demo_mode == DEMO_MODE_FORCE_MISSING_RATE_ALERT:
        return demo_mode
    raise UnsupportedMetricPreviewParameter("unsupported alert preview demo_mode")


def _validate_generate_alert_events_params(
    country: str,
    object_code: str,
    metric_code: str,
    granularity: str,
    stat_date: str,
    demo_mode: str | None,
) -> str:
    if demo_mode not in (None, ""):
        raise UnsupportedMetricPreviewParameter("demo_mode results cannot be persisted")
    return _validate_alert_preview_params(
        country=country,
        object_code=object_code,
        metric_code=metric_code,
        granularity=granularity,
        stat_date=stat_date,
    )


def _validate_framework_stat_date(stat_date: str) -> str:
    try:
        return datetime.strptime(stat_date, "%Y-%m-%d").date().isoformat()
    except ValueError as exc:
        raise UnsupportedMetricPreviewParameter("stat_date must be YYYY-MM-DD") from exc


def _framework_source_column(country: str, object_type: str, object_code: str) -> str | None:
    if object_type == "feature":
        return object_code
    if object_type == "model_score":
        return get_model_score_config(country, object_code)["score_column"]
    return None


async def _query(client: ClickHouseClient, sql: str) -> dict:
    if "FORMAT JSON" not in sql.upper():
        sql = f"{sql.rstrip()} FORMAT JSON"
    return await client.execute(sql)


@router.get("/health")
async def clickhouse_health():
    client = get_clickhouse_client()
    try:
        payload = await _query(client, "SELECT 1 AS ok")
    except ClickHouseQueryError as exc:
        return _error(
            "clickhouse connection failed",
            {"connected": False, "error": str(exc)},
        )
    row = _first_row(payload)
    return ok({"connected": True, "ok": row.get("ok")})


@router.get("/table-summary")
async def table_summary(country: str = Query("ID")):
    try:
        mapping = resolve_clickhouse_table(country)
    except UnsupportedClickHouseCountry as exc:
        return _error("unsupported clickhouse country", {"country": country, "error": str(exc)})

    client = get_clickhouse_client()
    sql = f"""
        SELECT
            count() AS total_rows,
            min({get_date_column(mapping.country)}) AS min_ds,
            max({get_date_column(mapping.country)}) AS max_ds,
            uniqExact({get_dimension_column(mapping.country, 'scene', mapping.bid)}) AS scene_count,
            uniqExact({get_dimension_column(mapping.country, 'customer_group', mapping.bid)}) AS segment_count,
            uniqExact({get_dimension_column(mapping.country, 'os', mapping.bid)}) AS os_count,
            uniqExact({get_dimension_column(mapping.country, 'app_id', mapping.bid)}) AS app_count,
            uniqExact({get_dimension_column(mapping.country, 'channel', mapping.bid)}) AS channel_count,
            uniqExact(exp__risk_model_ab) AS exp_group_count
        FROM {mapping.full_table}
    """
    try:
        payload = await _query(client, sql)
    except ClickHouseQueryError as exc:
        return _error("clickhouse query failed", {"connected": False, "error": str(exc)})
    return ok({**mapping.as_dict(), "summary": _first_row(payload)})


@router.get("/dimensions")
async def dimensions(country: str = Query("ID")):
    try:
        mapping = resolve_clickhouse_table(country)
    except UnsupportedClickHouseCountry as exc:
        return _error("unsupported clickhouse country", {"country": country, "error": str(exc)})

    client = get_clickhouse_client()
    sql = f"""
        SELECT
            arraySort(groupArrayDistinct({get_dimension_column(mapping.country, 'scene', mapping.bid)})) AS scenes,
            arraySort(groupArrayDistinct({get_dimension_column(mapping.country, 'customer_group', mapping.bid)})) AS segments,
            arraySort(groupArrayDistinct({get_dimension_column(mapping.country, 'os', mapping.bid)})) AS os_list,
            arraySort(groupArrayDistinct({get_dimension_column(mapping.country, 'app_id', mapping.bid)})) AS app_ids,
            arraySort(groupArrayDistinct({get_dimension_column(mapping.country, 'channel', mapping.bid)})) AS channels,
            arraySort(groupArrayDistinct(exp__risk_model_ab)) AS exp_groups
        FROM {mapping.full_table}
    """
    try:
        payload = await _query(client, sql)
    except ClickHouseQueryError as exc:
        return _error("clickhouse query failed", {"connected": False, "error": str(exc)})
    return ok({**mapping.as_dict(), "dimensions": _first_row(payload)})


@router.get("/metric-preview")
async def metric_preview(country: str = Query("ID")):
    try:
        mapping = resolve_clickhouse_table(country)
    except UnsupportedClickHouseCountry as exc:
        return _error("unsupported clickhouse country", {"country": country, "error": str(exc)})

    client = get_clickhouse_client()
    table = mapping.full_table
    queries = {
        "credit_score_missing_rate_by_day": f"""
            SELECT
                {get_date_column(mapping.country)} AS ds,
                count() AS total,
                countIf(isNull({get_feature_column(mapping.country, 'credit_score')})) AS missing_count,
                missing_count / total AS missing_rate
            FROM {table}
            GROUP BY {get_date_column(mapping.country)}
            ORDER BY {get_date_column(mapping.country)}
        """,
        "approval_rate_by_day": f"""
            SELECT
                {get_date_column(mapping.country)} AS ds,
                count() AS total,
                countIf({get_rule_column(mapping.country, 'approve')} = 1) AS approved,
                approved / total AS approval_rate
            FROM {table}
            WHERE {get_dimension_column(mapping.country, 'scene', mapping.bid)} = 'approval'
            GROUP BY {get_date_column(mapping.country)}
            ORDER BY {get_date_column(mapping.country)}
        """,
        "high_risk_hit_rate_by_day": f"""
            SELECT
                {get_date_column(mapping.country)} AS ds,
                count() AS total,
                countIf({get_rule_column(mapping.country, 'high_risk_reject')} = 1) AS hit_count,
                hit_count / total AS hit_rate
            FROM {table}
            WHERE {get_dimension_column(mapping.country, 'scene', mapping.bid)} = 'approval'
            GROUP BY {get_date_column(mapping.country)}
            ORDER BY {get_date_column(mapping.country)}
        """,
        "risk_score_summary_by_day": f"""
            SELECT
                {get_date_column(mapping.country)} AS ds,
                countIf({get_model_score_config(mapping.country, 'risk_score_model')['score_column']} IS NOT NULL) AS sample_count,
                avg({get_model_score_config(mapping.country, 'risk_score_model')['score_column']}) AS mean,
                stddevSamp({get_model_score_config(mapping.country, 'risk_score_model')['score_column']}) AS std,
                skewSamp({get_model_score_config(mapping.country, 'risk_score_model')['score_column']}) AS skew
            FROM {table}
            GROUP BY {get_date_column(mapping.country)}
            ORDER BY {get_date_column(mapping.country)}
        """,
        "ab_group_summary": f"""
            SELECT
                exp__risk_model_ab AS group_name,
                count() AS total,
                countIf({get_rule_column(mapping.country, 'approve')} = 1) / total AS approval_rate,
                countIf({get_rule_column(mapping.country, 'high_risk_reject')} = 1) / total AS high_risk_hit_rate,
                avg({get_model_score_config(mapping.country, 'risk_score_model')['score_column']}) AS avg_risk_score,
                countIf(isNull({get_feature_column(mapping.country, 'credit_score')})) / total AS credit_score_missing_rate
            FROM {table}
            GROUP BY group_name
            ORDER BY group_name
        """,
    }

    data = {}
    try:
        for key, sql in queries.items():
            data[key] = (await _query(client, sql)).get("data", [])
    except ClickHouseQueryError as exc:
        return _error("clickhouse query failed", {"connected": False, "error": str(exc)})

    return ok({**mapping.as_dict(), "preview": data})


@router.get("/metric-results-preview")
async def metric_results_preview(
    country: str = Query("ID"),
    object_code: str = Query("credit_score"),
    metric_code: str = Query("missing_rate"),
    stat_date: str = Query("2026-05-07"),
    granularity: str = Query("1d"),
):
    try:
        mapping = resolve_clickhouse_table(country)
    except UnsupportedClickHouseCountry as exc:
        return _error("unsupported clickhouse country", {"country": country, "error": str(exc)})

    try:
        normalized_stat_date = validate_metric_preview_params(
            object_code=object_code,
            metric_code=metric_code,
            granularity=granularity,
            stat_date=stat_date,
        )
    except UnsupportedMetricPreviewParameter as exc:
        return _error("unsupported metric preview parameter", {"error": str(exc)})

    client = get_clickhouse_client()
    try:
        items = await preview_metric_results(
            client=client,
            mapping=mapping,
            object_code=object_code,
            metric_code=metric_code,
            stat_date=normalized_stat_date,
        )
    except ClickHouseQueryError as exc:
        return _error("clickhouse query failed", {"connected": False, "error": str(exc)})
    object_type = items[0].object_type if items else ("model_score" if object_code in {"risk_score_model", get_model_score_config(mapping.country, 'risk_score_model')['score_column']} else "feature")

    return ok({
        "mode": "realtime_preview",
        "history_snapshot_enabled": False,
        "country": mapping.country,
        "source": {
            "bid": mapping.bid,
            "database": mapping.database,
            "table": mapping.table,
            "full_table": mapping.full_table,
        },
        "object_type": object_type,
        "object_code": object_code,
        "metric_code": metric_code,
        "granularity": granularity,
        "stat_date": normalized_stat_date,
        "count": len(items),
        "summary": _metric_result_preview_summary(items),
        "items": [item.model_dump() for item in items],
    })


@router.get("/framework-metric-preview")
async def framework_metric_preview(
    country: str = Query("ID"),
    object_type: str = Query(...),
    object_code: str = Query(...),
    metric_code: str = Query(...),
    stat_date: str = Query(...),
    granularity: str = Query("1d"),
    scene: str = Query("ALL"),
    os: str = Query("ALL"),
    customer_group: str = Query("ALL"),
    app_id: str = Query("ALL"),
    channel: str = Query("ALL"),
    rule_column: str | None = Query(None),
):
    try:
        mapping = resolve_clickhouse_table(country)
        normalized_stat_date = _validate_framework_stat_date(stat_date)
        registry = build_default_registry()
        calculator = registry.get_calculator(object_type, metric_code)
        spec = registry.get_spec(object_type, metric_code)
        if granularity not in spec.supported_granularities:
            raise UnsupportedMetricPreviewParameter(
                f"unsupported granularity for {object_type}/{metric_code}: {granularity}"
            )
    except UnsupportedClickHouseCountry as exc:
        return _error("unsupported clickhouse country", {"country": country, "error": str(exc)})
    except UnsupportedClickHouseLogicalField as exc:
        return _error("unsafe clickhouse identifier", {"error": str(exc)})
    except (UnsupportedMetricPreviewParameter, MetricCalculationError) as exc:
        return _error("unsupported framework metric preview parameter", {"error": str(exc)})

    extra_params = {"clickhouse_bid": mapping.bid}
    if rule_column:
        extra_params["rule_column"] = rule_column
    try:
        source_column = _framework_source_column(mapping.country, object_type, object_code)
    except UnsupportedClickHouseLogicalField as exc:
        return _error("unsafe clickhouse identifier", {"error": str(exc)})

    request = MetricCalculationRequest(
        country=mapping.country,
        object_type=object_type,
        object_code=object_code,
        metric_code=metric_code,
        stat_date=normalized_stat_date,
        granularity=granularity,
        source_column=source_column,
        scene=scene,
        os=os,
        customer_group=customer_group,
        app_id=app_id,
        channel=channel,
        aggregation_level=(
            "app_id+channel"
            if app_id != "ALL" and channel != "ALL"
            else "app_id"
            if app_id != "ALL"
            else "ALL"
        ),
        baseline_type=spec.baseline_type,
        extra_params=extra_params,
    )


    baseline_resolver = BaselineResolver()
    provider = ClickHouseDataProvider(client=get_clickhouse_client(), mapping=mapping)
    readiness = check_metric_readiness(
        request,
        spec,
        data_provider=provider,
        baseline_resolver=baseline_resolver,
    )

    try:
        metric_result = await calculator.calculate(request, provider, baseline_resolver)
    except UnsafeClickHouseIdentifier as exc:
        return _error("unsafe clickhouse identifier", {"error": str(exc)})
    except DataUnavailableError as exc:
        return _error("clickhouse data unavailable", {"error": str(exc)})
    except ClickHouseQueryError as exc:
        return _error("clickhouse query failed", {"connected": False, "error": str(exc)})
    except MetricCalculationError as exc:
        return _error("metric calculation failed", {"status": exc.status.value, "error": str(exc)})

    return ok(
        {
            "mode": "framework_preview",
            "source": "clickhouse",
            "write_to_metric_result": False,
            "write_to_alert_event": False,
            "country": mapping.country,
            "source_table": {
                "bid": mapping.bid,
                "database": mapping.database,
                "table": mapping.table,
                "full_table": mapping.full_table,
            },
            "metric_result": metric_result.model_dump(),
            "readiness": readiness,
        }
    )


@router.get("/metric-readiness-report")
async def metric_readiness_report(
    country: str = Query("ID"),
    stat_date: str = Query("2026-05-07"),
):
    try:
        mapping = resolve_clickhouse_table(country)
        normalized_stat_date = normalize_stat_date(stat_date)
        report = await build_clickhouse_metric_report(stat_date=normalized_stat_date, country=mapping.country)
    except UnsupportedClickHouseCountry as exc:
        return _error("unsupported clickhouse country", {"country": country, "error": str(exc)})
    except ValueError as exc:
        return _error("invalid stat_date", {"error": str(exc)})
    except ClickHouseQueryError as exc:
        return _error("clickhouse query failed", {"connected": False, "error": str(exc)})
    return ok(
        {
            "mode": "clickhouse_metric_readiness_report",
            "country": mapping.country,
            "stat_date": normalized_stat_date,
            "source_table": mapping.as_dict(),
            "items": report,
        }
    )


@router.get("/alert-dry-run")
async def alert_dry_run(
    country: str = Query("ID"),
    stat_date: str = Query("2026-05-07"),
    object_type: str | None = Query(None),
    object_code: str | None = Query(None),
    metric_code: str | None = Query(None),
    granularity: str = Query("1d"),
    expand_dimensions: bool = Query(False),
    max_rows: int | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    try:
        mapping = resolve_clickhouse_table(country)
        normalized_stat_date = normalize_stat_date(stat_date)
    except UnsupportedClickHouseCountry as exc:
        return _error("unsupported clickhouse country", {"country": country, "error": str(exc)})
    except ValueError as exc:
        return _error("invalid stat_date", {"error": str(exc)})

    if granularity != "1d":
        return _error("unsupported granularity", {"granularity": granularity, "supported": ["1d"]})

    client = get_clickhouse_client()
    metric_rows = []
    expansion_meta = {"scope_count": 0, "aggregation_level_counts": {}}
    try:
        if expand_dimensions:
            rules_for_expansion = await db.execute(
                select(AlertRuleConfig).where(
                    AlertRuleConfig.rule_status == "active",
                    AlertRuleConfig.alert_enabled == 1,
                )
            )
            rules = list(rules_for_expansion.scalars().all())
            metric_rows, expansion_meta = await build_expanded_clickhouse_metric_rows(
                rules=rules,
                stat_date=normalized_stat_date,
                granularity=granularity,
                country=mapping.country,
                object_type=object_type,
                object_code=object_code,
                metric_code=metric_code,
                client=client,
                max_rows=max_rows,
            )
        else:
            objects = list_clickhouse_objects(country=mapping.country, object_type=object_type)
            if object_code:
                objects = [item for item in objects if item["object_code"] == object_code]
            for obj in objects:
                rows = await build_clickhouse_metric_rows(
                    object_type=obj["object_type"],
                    object_code=obj["object_code"],
                    stat_date=normalized_stat_date,
                    granularity=granularity,
                    country=mapping.country,
                    client=client,
                )
                if metric_code:
                    rows = [row for row in rows if row.metric_code == metric_code]
                metric_rows.extend(rows)
    except (ClickHouseQueryError, MetricCalculationError, DataUnavailableError, UnsafeClickHouseIdentifier) as exc:
        return _error("clickhouse alert dry-run failed", {"error": str(exc)})

    rules_result = await db.execute(
        select(AlertRuleConfig).where(
            AlertRuleConfig.rule_status == "active",
            AlertRuleConfig.alert_enabled == 1,
        )
    )
    rules = list(rules_result.scalars().all())
    preview_batch_id = f"dry_run_{uuid.uuid4()}"
    previews = build_alert_previews(metric_rows, rules, preview_batch_id)
    items = [_dry_run_item(item, rules) for item in previews]

    return ok(
        {
            "mode": "clickhouse_alert_dry_run",
            "read_only": True,
            "source": "clickhouse",
            "write_to_alert_event": False,
            "write_to_metric_result": False,
            "country": mapping.country,
            "stat_date": normalized_stat_date,
            "granularity": granularity,
            "filters": {
                "object_type": object_type,
                "object_code": object_code,
                "metric_code": metric_code,
                "expand_dimensions": expand_dimensions,
                "max_rows": max_rows,
            },
            "summary": (
                _expanded_dry_run_summary(items, metric_rows, expansion_meta)
                if expand_dimensions
                else _dry_run_summary(items)
            ),
            "items": items,
        }
    )


@router.get("/alert-preview")
async def alert_preview(
    country: str = Query("ID"),
    object_code: str = Query("credit_score"),
    metric_code: str = Query("missing_rate"),
    stat_date: str = Query("2026-05-07"),
    granularity: str = Query("1d"),
    demo_mode: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    try:
        normalized_demo_mode = _validate_alert_preview_demo_mode(demo_mode)
        normalized_stat_date = _validate_alert_preview_params(
            country=country,
            object_code=object_code,
            metric_code=metric_code,
            granularity=granularity,
            stat_date=stat_date,
        )
        mapping = resolve_clickhouse_table(country)
    except (UnsupportedClickHouseCountry, UnsupportedMetricPreviewParameter) as exc:
        return _error("unsupported alert preview parameter", {"error": str(exc)})

    client = get_clickhouse_client()
    try:
        metric_results = await preview_metric_results(
            client=client,
            mapping=mapping,
            object_code=object_code,
            metric_code=metric_code,
            stat_date=normalized_stat_date,
        )
    except ClickHouseQueryError as exc:
        return _error("clickhouse query failed", {"connected": False, "error": str(exc)})

    metric_results_for_preview = (
        build_demo_metric_results(metric_results)
        if normalized_demo_mode == DEMO_MODE_FORCE_MISSING_RATE_ALERT
        else metric_results
    )

    rules_result = await db.execute(
        select(AlertRuleConfig).where(
            AlertRuleConfig.rule_status == "active",
            AlertRuleConfig.alert_enabled == 1,
        )
    )
    rules = list(rules_result.scalars().all())
    preview_batch_id = f"preview_{uuid.uuid4()}"
    previews = build_alert_previews(metric_results_for_preview, rules, preview_batch_id)

    data = {
        "mode": "realtime_alert_preview",
        "history_snapshot_enabled": False,
        "write_to_metric_result": False,
        "write_to_alert_event": False,
        "country": mapping.country,
        "source": {
            "bid": mapping.bid,
            "database": mapping.database,
            "table": mapping.table,
            "full_table": mapping.full_table,
        },
        "object_code": object_code,
        "metric_code": metric_code,
        "granularity": granularity,
        "stat_date": normalized_stat_date,
        "summary": alert_preview_summary(metric_results_for_preview, previews),
        "items": [item.model_dump() for item in previews],
    }
    if normalized_demo_mode == DEMO_MODE_FORCE_MISSING_RATE_ALERT:
        data.update(
            {
                "demo_mode": normalized_demo_mode,
                "simulated": True,
                "not_from_raw_clickhouse": True,
            }
        )
    return ok(data)


@router.post("/generate-alert-events")
async def generate_alert_events(
    country: str = Query("ID"),
    object_type: str | None = Query(None),
    object_code: str | None = Query(None),
    metric_code: str | None = Query(None),
    stat_date: str = Query("2026-05-07"),
    granularity: str = Query("1d"),
    dry_run: bool = Query(True),
    demo_mode: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    try:
        mapping = resolve_clickhouse_table(country)
        normalized_stat_date = normalize_stat_date(stat_date)
    except UnsupportedClickHouseCountry as exc:
        return _error("unsupported alert event generation parameter", {"error": str(exc)})
    except ValueError as exc:
        return _error("invalid stat_date", {"error": str(exc)})

    if demo_mode not in (None, ""):
        return _error("unsupported alert event generation parameter", {"error": "demo_mode results cannot be persisted"})
    if granularity != "1d":
        return _error("unsupported granularity", {"granularity": granularity, "supported": ["1d"]})

    client = get_clickhouse_client()
    objects = list_clickhouse_objects(country=mapping.country, object_type=object_type)
    if object_code:
        objects = [item for item in objects if item["object_code"] == object_code]

    if not objects:
        return _error(
            "no clickhouse monitor object matched filters",
            {"object_type": object_type, "object_code": object_code},
        )

    metric_results = []
    try:
        for obj in objects:
            rows = await build_clickhouse_metric_rows(
                object_type=obj["object_type"],
                object_code=obj["object_code"],
                stat_date=normalized_stat_date,
                granularity=granularity,
                country=mapping.country,
                client=client,
            )
            if metric_code:
                rows = [row for row in rows if row.metric_code == metric_code]
            metric_results.extend(rows)
    except (ClickHouseQueryError, MetricCalculationError, DataUnavailableError, UnsafeClickHouseIdentifier) as exc:
        return _error("clickhouse alert event generation failed", {"error": str(exc)})

    rules_result = await db.execute(
        select(AlertRuleConfig).where(
            AlertRuleConfig.rule_status == "active",
            AlertRuleConfig.alert_enabled == 1,
        )
    )
    rules = list(rules_result.scalars().all())
    preview_batch_id = f"preview_{uuid.uuid4()}"
    previews = build_alert_previews(metric_results, rules, preview_batch_id)
    event_batch_id = make_event_batch_id(
        country=mapping.country,
        object_code=object_code or object_type or "ALL",
        metric_code=metric_code or "ALL",
        stat_date=normalized_stat_date,
        granularity=granularity,
    )
    plan = await build_alert_event_generation_plan(
        previews=previews,
        rules=rules,
        mapping=mapping,
        event_batch_id=event_batch_id,
        session=db,
    )
    preview_summary = alert_preview_summary(metric_results, previews)

    summary = {
        "evaluated_count": preview_summary["metric_result_count"],
        "p0_count": preview_summary["eval_counts"]["P0"],
        "p1_count": preview_summary["eval_counts"]["P1"],
        "suppressed_count": preview_summary["suppressed_preview_count"],
        "candidate_event_count": plan["candidate_event_count"],
    }

    if dry_run:
        summary.update(
            {
                "would_insert_count": plan["would_insert_count"],
                "duplicate_count": plan["duplicate_count"],
            }
        )
        return ok(
            {
                "mode": "clickhouse_alert_event_generation",
                "dry_run": True,
                "write_to_metric_result": False,
                "write_to_alert_event": False,
                "country": mapping.country,
                "object_type": object_type,
                "object_code": object_code,
                "metric_code": metric_code,
                "granularity": granularity,
                "stat_date": normalized_stat_date,
                "preview_batch_id": preview_batch_id,
                "event_batch_id": event_batch_id,
                "summary": summary,
                "events": plan["events"],
            }
        )

    inserted_event_ids = await insert_alert_events_from_plan(plan=plan, session=db)
    await db.commit()
    summary.update(
        {
            "inserted_count": len(inserted_event_ids),
            "skipped_duplicate_count": plan["duplicate_count"],
        }
    )
    return ok(
        {
            "mode": "clickhouse_alert_event_generation",
            "dry_run": False,
            "write_to_metric_result": False,
            "write_to_alert_event": True,
            "country": mapping.country,
            "object_type": object_type,
            "object_code": object_code,
            "metric_code": metric_code,
            "granularity": granularity,
            "stat_date": normalized_stat_date,
            "event_batch_id": event_batch_id,
            "summary": summary,
            "inserted_event_ids": inserted_event_ids,
        }
    )
