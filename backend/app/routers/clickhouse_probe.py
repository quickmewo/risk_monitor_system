import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import AlertRuleConfig
from app.routers.common import ok
from app.services.clickhouse_client import ClickHouseClient, ClickHouseQueryError
from app.services.clickhouse_mapping import UnsupportedClickHouseCountry, resolve_clickhouse_table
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
            min(ds) AS min_ds,
            max(ds) AS max_ds,
            uniqExact(scene) AS scene_count,
            uniqExact(segment) AS segment_count,
            uniqExact(os) AS os_count,
            uniqExact(app_id) AS app_count,
            uniqExact(channel) AS channel_count,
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
            arraySort(groupArrayDistinct(scene)) AS scenes,
            arraySort(groupArrayDistinct(segment)) AS segments,
            arraySort(groupArrayDistinct(os)) AS os_list,
            arraySort(groupArrayDistinct(app_id)) AS app_ids,
            arraySort(groupArrayDistinct(channel)) AS channels,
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
                ds,
                count() AS total,
                countIf(isNull(credit_score)) AS missing_count,
                missing_count / total AS missing_rate
            FROM {table}
            GROUP BY ds
            ORDER BY ds
        """,
        "approval_rate_by_day": f"""
            SELECT
                ds,
                count() AS total,
                countIf(rule__approve = 1) AS approved,
                approved / total AS approval_rate
            FROM {table}
            WHERE scene = 'approval'
            GROUP BY ds
            ORDER BY ds
        """,
        "high_risk_hit_rate_by_day": f"""
            SELECT
                ds,
                count() AS total,
                countIf(rule__high_risk_reject = 1) AS hit_count,
                hit_count / total AS hit_rate
            FROM {table}
            WHERE scene = 'approval'
            GROUP BY ds
            ORDER BY ds
        """,
        "risk_score_summary_by_day": f"""
            SELECT
                ds,
                countIf(risk_score_model IS NOT NULL) AS sample_count,
                avg(risk_score_model) AS mean,
                stddevSamp(risk_score_model) AS std,
                skewSamp(risk_score_model) AS skew
            FROM {table}
            GROUP BY ds
            ORDER BY ds
        """,
        "ab_group_summary": f"""
            SELECT
                exp__risk_model_ab AS group_name,
                count() AS total,
                countIf(rule__approve = 1) / total AS approval_rate,
                countIf(rule__high_risk_reject = 1) / total AS high_risk_hit_rate,
                avg(risk_score_model) AS avg_risk_score,
                countIf(isNull(credit_score)) / total AS credit_score_missing_rate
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
    object_type = items[0].object_type if items else ("model_score" if object_code == "risk_score_model" else "feature")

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
