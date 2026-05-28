"""Dimensions options and evaluate/run endpoints."""
from __future__ import annotations
import sys, os, uuid
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from typing import Optional
from fastapi import APIRouter, Depends
from sqlalchemy import select, distinct, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db, AsyncSessionLocal
from app.models import MonitorObject, MetricResult, AlertEvent
from app.routers.common import ok, err
from app.services.clickhouse_client import ClickHouseClient, ClickHouseQueryError
from app.services.clickhouse_mapping import (
    UnsupportedClickHouseCountry,
    get_date_column,
    get_dimension_column,
    list_supported_clickhouse_countries,
    resolve_clickhouse_table,
)
from app.services.clickhouse_realtime_metrics import get_clickhouse_date_coverage, list_clickhouse_objects

router = APIRouter(tags=["misc"])

LEGACY_SOURCE_DEPRECATED_MESSAGE = (
    "legacy source is deprecated; use source=seed only for explicit legacy/debug access."
)


def _normalize_country(country: Optional[str]) -> Optional[str]:
    """
    Normalize country for filtering.

    Returns:
      - None        → None  (no filter, full sweep)
      - ""/"ALL"/*  → None  (no filter, full sweep)
      - "ng"/"Ng"   → "NG"  (specific country, upper-cased)
    """
    if not country:
        return None
    c = country.strip().upper()
    if c == "ALL":
        return None
    return c


@router.get("/dimensions/options")
async def dimension_options(
    country: Optional[str] = None,
    source: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    try:
        c = _normalize_country(country)
        supported_countries = list_supported_clickhouse_countries()
        default_country = c or (supported_countries[0] if supported_countries else "ID")
        source = (source or ("clickhouse" if list_clickhouse_objects(country=default_country, object_type="feature") else "seed")).strip().lower()
        if source == "legacy":
            return err(LEGACY_SOURCE_DEPRECATED_MESSAGE, code=400)
        if source not in {"clickhouse", "seed"}:
            return err("source must be one of: clickhouse, seed", code=400)

        if source == "clickhouse":
            c = default_country
            try:
                mapping = resolve_clickhouse_table(c)
            except UnsupportedClickHouseCountry as exc:
                return err("unsupported clickhouse country", {"country": country, "error": str(exc)})

            client = ClickHouseClient()
            sql = f"""
                SELECT
                    arraySort(groupArrayDistinct({get_dimension_column(mapping.country, 'scene', mapping.bid)})) AS scene,
                    arraySort(groupArrayDistinct({get_dimension_column(mapping.country, 'os', mapping.bid)})) AS os,
                    arraySort(groupArrayDistinct({get_dimension_column(mapping.country, 'customer_group', mapping.bid)})) AS customer_group,
                    arraySort(groupArrayDistinct({get_dimension_column(mapping.country, 'app_id', mapping.bid)})) AS app_id,
                    arraySort(groupArrayDistinct({get_dimension_column(mapping.country, 'channel', mapping.bid)})) AS channel,
                    arraySort(groupArrayDistinct(toString({get_date_column(mapping.country)}))) AS stat_date
                FROM {mapping.full_table}
                FORMAT JSON
            """
            try:
                payload = await client.execute(sql)
                coverage = await get_clickhouse_date_coverage(country=mapping.country, client=client)
            except ClickHouseQueryError as exc:
                return err("ClickHouse dimension options failed", {"country": c, "error": str(exc)})
            row = (payload.get("data") or [{}])[0]
            feature_objects = list_clickhouse_objects(country=mapping.country, object_type="feature")
            return ok({
                "country": supported_countries or [mapping.country],
                "scene": row.get("scene") or [],
                "os": row.get("os") or [],
                "customer_group": row.get("customer_group") or [],
                "app_id": row.get("app_id") or [],
                "channel": row.get("channel") or [],
                "granularity": ["1d", "1w"],
                "object_type": ["feature"],
                "metric_code_by_type": {
                    "feature": ["missing_rate", "psi", "psi_std_4w", "missing_rate_std_4w", "new_cate_ratio", "lift_deviation", "vif"],
                },
                "stat_date": row.get("stat_date") or [],
                "feature_count": len(feature_objects),
                "source": "clickhouse",
                "latest_stat_date": coverage.get("latest_stat_date"),
                "available_stat_dates": coverage.get("available_stat_dates") or [],
                "query_available_dates_1d": coverage.get("query_available_dates_1d") or [],
                "query_latest_date_1d": coverage.get("query_latest_date_1d"),
                "coverage_basis": coverage.get("coverage_basis"),
                "table_date_range": coverage.get("table_date_range") or {"min_ds": None, "max_ds": None},
                "metric_availability": coverage.get("metric_availability") or {},
                "real_object_catalog_ready": bool(feature_objects),
                "real_object_catalog_message": None if feature_objects else "当前国家尚未配置 monitored feature，或这些特征在对应国家的 ClickHouse 表中不存在可计算列。",
            })

        # LEGACY: source=seed remains available only for explicit debug/demo
        # access until legacy routes are separated from the main runtime.
        # country list: always returns all real countries (never filtered by country param)
        country_vals = await db.execute(
            select(distinct(MetricResult.country))
            .where(MetricResult.country != None, MetricResult.country != "ALL")
        )
        country_list = sorted(v for (v,) in country_vals.all() if v)

        # dim_filter scopes all other dimension columns
        dim_filter = [MetricResult.country == c] if c else []

        async def distinct_dim(col):
            q = select(distinct(col)).where(col != None, col != "ALL")
            if dim_filter:
                q = q.where(*dim_filter)
            r = await db.execute(q)
            return sorted(v for (v,) in r.all() if v)

        scene        = await distinct_dim(MetricResult.scene)
        os_vals      = await distinct_dim(MetricResult.os)
        cg           = await distinct_dim(MetricResult.customer_group)
        app_id       = await distinct_dim(MetricResult.app_id)
        channel      = await distinct_dim(MetricResult.channel)
        granularity  = await distinct_dim(MetricResult.granularity)

        # metric_code_by_type also scoped by country
        mc_q = select(MetricResult.object_type, MetricResult.metric_code).distinct()
        if dim_filter:
            mc_q = mc_q.where(*dim_filter)
        mc_r = await db.execute(mc_q)
        metric_code_by_type: dict = {}
        for ot, mc in mc_r.all():
            metric_code_by_type.setdefault(ot, set()).add(mc)
        metric_code_by_type = {k: sorted(v) for k, v in metric_code_by_type.items()}

        ot_r = await db.execute(select(distinct(MonitorObject.object_type)))
        object_type = sorted(v for (v,) in ot_r.all() if v)

        return ok({
            "country": country_list,
            "scene": scene,
            "os": os_vals,
            "customer_group": cg,
            "app_id": app_id,
            "channel": channel,
            "granularity": granularity,
            "object_type": object_type,
            "metric_code_by_type": metric_code_by_type,
            "source": "seed",
        })
    except Exception as e:
        return err(str(e))


@router.post("/evaluate/run")
async def evaluate_run(
    stat_date: str,
    granularity: str = "1d",
    country: Optional[str] = None,
):
    # LEGACY: this endpoint reads MetricResult via evaluator.run_batch and is
    # kept only for explicit demo/debug workflows, not for the CH-only runtime.
    try:
        c = _normalize_country(country)
        from evaluator.run_batch import run_batch
        async with AsyncSessionLocal() as session:
            summary = await run_batch(stat_date, session, granularity=granularity, country=c)

        # Count visible (unsuppressed) events, scoped by country
        vis_filters = [
            AlertEvent.stat_date == stat_date,
            AlertEvent.granularity == granularity,
            AlertEvent.suppressed_by_event_id == None,  # noqa: E711
        ]
        if c:
            vis_filters.append(AlertEvent.country == c)
        async with AsyncSessionLocal() as session2:
            vis_r = await session2.execute(
                select(func.count()).select_from(AlertEvent).where(*vis_filters)
            )
            visible_count = vis_r.scalar() or 0

        return ok({
            "event_batch_id": summary["event_batch_id"],
            "granularity": summary["granularity"],
            "country": summary["country"],
            "generated_count": summary["alerts_created"],
            "visible_count": visible_count,
            "suppressed_count": summary["alerts_suppressed"],
            "eval_counts": summary["eval_counts"],
            "warning": "legacy evaluator uses persisted metric_result rows and is not part of the CH-only runtime.",
            "runtime_source": "legacy_metric_result",
        })
    except Exception as e:
        return err(str(e))
