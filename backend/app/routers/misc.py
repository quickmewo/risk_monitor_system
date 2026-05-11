"""Dimensions options and evaluate/run endpoints."""
from __future__ import annotations
import sys, os, uuid
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from fastapi import APIRouter, Depends
from sqlalchemy import select, distinct
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db, AsyncSessionLocal
from app.models import MonitorObject, MetricResult
from app.routers.common import ok, err

router = APIRouter(tags=["misc"])


@router.get("/dimensions/options")
async def dimension_options(db: AsyncSession = Depends(get_db)):
    try:
        async def distinct_col(col):
            r = await db.execute(select(distinct(col)).where(col != None))
            return sorted(set(v for (v,) in r.all() if v and v != "ALL"))

        country = await distinct_col(MetricResult.country)
        scene = await distinct_col(MetricResult.scene)
        os_vals = await distinct_col(MetricResult.os)
        cg = await distinct_col(MetricResult.customer_group)
        app_id = await distinct_col(MetricResult.app_id)
        channel = await distinct_col(MetricResult.channel)
        granularity = await distinct_col(MetricResult.granularity)

        ot_r = await db.execute(select(distinct(MonitorObject.object_type)))
        object_type = sorted(set(v for (v,) in ot_r.all() if v))

        # metric_code by object_type
        mc_r = await db.execute(select(MetricResult.object_type, MetricResult.metric_code).distinct())
        metric_code_by_type: dict = {}
        for ot, mc in mc_r.all():
            metric_code_by_type.setdefault(ot, set()).add(mc)
        metric_code_by_type = {k: sorted(v) for k, v in metric_code_by_type.items()}

        return ok({
            "country": country,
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
async def evaluate_run(stat_date: str, granularity: str = "1d"):
    try:
        from evaluator.run_batch import run_batch
        async with AsyncSessionLocal() as session:
            summary = await run_batch(stat_date, session, granularity=granularity)

        # Count visible (unsuppressed) events
        from sqlalchemy import func
        from app.models import AlertEvent
        async with AsyncSessionLocal() as session2:
            vis_r = await session2.execute(
                select(func.count()).select_from(AlertEvent).where(
                    AlertEvent.stat_date == stat_date,
                    AlertEvent.granularity == granularity,
                    AlertEvent.suppressed_by_event_id == None,  # noqa: E711
                )
            )
            visible_count = vis_r.scalar() or 0

        return ok({
            "event_batch_id": summary["event_batch_id"],
            "granularity": summary["granularity"],
            "generated_count": summary["alerts_created"],
            "visible_count": visible_count,
            "suppressed_count": summary["alerts_suppressed"],
            "eval_counts": summary["eval_counts"],
        })
    except Exception as e:
        return err(str(e))
