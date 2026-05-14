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

router = APIRouter(tags=["misc"])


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
    db: AsyncSession = Depends(get_db),
):
    try:
        c = _normalize_country(country)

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
        })
    except Exception as e:
        return err(str(e))


@router.post("/evaluate/run")
async def evaluate_run(
    stat_date: str,
    granularity: str = "1d",
    country: Optional[str] = None,
):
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
        })
    except Exception as e:
        return err(str(e))
