"""LEGACY: generate demo feature missing_rate metric_result rows.

This script only writes metric_result rows for feature missing_rate. It does
not run evaluation and does not write alert_event. CH-only runtime must not
depend on this output.

Usage:
  cd backend
  python3 seed/calculate_feature_missing_rate_metrics.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import delete, func, select  # noqa: E402

from app.database import AsyncSessionLocal, Base, engine  # noqa: E402
from app.models import AlertEvent, MetricResult  # noqa: E402
from seed.seed_feature_distribution import (  # noqa: E402
    AGGREGATION_ROWS,
    COUNTRY,
    SAMPLE_COUNTS,
    SCOPE_ROWS,
    STAT_DATE,
)


OBJECT_CODES = ("age", "credit_score")
METRIC_CODE = "missing_rate"
GRANULARITY = "1d"
BASELINE_CODE = "last_1d"


async def calculate_feature_missing_rate_metrics(session) -> dict[str, object]:
    """Delete and reinsert this script's demo missing_rate metric rows."""
    await session.execute(
        delete(MetricResult).where(
            MetricResult.object_type == "feature",
            MetricResult.object_code.in_(OBJECT_CODES),
            MetricResult.metric_code == METRIC_CODE,
            MetricResult.stat_date == STAT_DATE,
            MetricResult.granularity == GRANULARITY,
            MetricResult.baseline_code == BASELINE_CODE,
        )
    )
    rows = build_missing_rate_rows()
    session.add_all(rows)
    await session.commit()
    return {"inserted": len(rows)}


def build_missing_rate_rows() -> list[MetricResult]:
    rows: list[MetricResult] = []
    for object_code in OBJECT_CODES:
        for scope in SCOPE_ROWS:
            for agg in AGGREGATION_ROWS:
                missing_rate = _missing_rate_for(object_code, scope, agg)
                sample_count = SAMPLE_COUNTS[agg["aggregation_level"]]
                missing_count = round(sample_count * missing_rate)
                rows.append(
                    MetricResult(
                        object_type="feature",
                        object_code=object_code,
                        metric_code=METRIC_CODE,
                        stat_date=STAT_DATE,
                        granularity=GRANULARITY,
                        country=COUNTRY,
                        scene=scope["scene"],
                        os=scope["os"],
                        customer_group=scope["customer_group"],
                        app_id=agg["app_id"],
                        channel=agg["channel"],
                        aggregation_level=agg["aggregation_level"],
                        current_value=missing_rate,
                        baseline_value=None,
                        delta_value=None,
                        delta_ratio=None,
                        baseline_code=BASELINE_CODE,
                        sample_count=sample_count,
                        extra_json=_extra_json(missing_count, sample_count),
                        update_time=datetime.utcnow(),
                    )
                )
    return rows


def _scope_key(scope: dict[str, str]) -> tuple[str, str, str]:
    return (scope["scene"], scope["os"], scope["customer_group"])


def _missing_rate_for(object_code: str, scope: dict[str, str], agg: dict[str, str]) -> float:
    scope_key = _scope_key(scope)
    app_id = agg["app_id"]
    channel = agg["channel"]

    if (
        object_code == "age"
        and scope_key == ("approval", "Android", "new")
        and app_id == "app_175"
        and channel == "GG"
    ):
        return 0.96
    if (
        object_code == "credit_score"
        and scope_key == ("pre_credit", "Android", "repeat")
        and app_id == "app_176"
        and channel == "TT"
    ):
        return 0.97
    if (
        object_code == "age"
        and scope_key == ("credit", "iOS", "repeat")
        and app_id == "app_174"
        and channel == "FB"
    ):
        return 0.92
    if (
        object_code == "credit_score"
        and scope_key == ("approval", "iOS", "old")
        and app_id == "app_175"
        and channel == "FB"
    ):
        return 0.91
    if (
        object_code == "age"
        and scope_key == ("approval", "iOS", "old")
        and app_id == "app_174"
        and channel == "FB"
    ):
        return 0.12
    if (
        object_code == "credit_score"
        and scope_key == ("credit", "Android", "old")
        and app_id == "app_175"
        and channel == "GG"
    ):
        return 0.08

    return 0.10 if object_code == "age" else 0.07


def _extra_json(missing_count: int, sample_count: int) -> str:
    return json.dumps(
        {
            "metric_source": "demo_missing_rate_seed",
            "window_type": "1d",
            "current_window": {"date": STAT_DATE},
            "calculation": {"method": "missing_count / sample_count"},
            "missing_count": missing_count,
            "sample_count": sample_count,
        },
        ensure_ascii=False,
    )


async def run_calculate_feature_missing_rate_metrics() -> int:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as session:
        alert_before_r = await session.execute(select(func.count()).select_from(AlertEvent))
        alert_before = alert_before_r.scalar() or 0
        result = await calculate_feature_missing_rate_metrics(session)
        metric_total_r = await session.execute(
            select(func.count()).select_from(MetricResult).where(
                MetricResult.object_type == "feature",
                MetricResult.object_code.in_(OBJECT_CODES),
                MetricResult.metric_code == METRIC_CODE,
                MetricResult.stat_date == STAT_DATE,
                MetricResult.granularity == GRANULARITY,
                MetricResult.baseline_code == BASELINE_CODE,
            )
        )
        metric_total = metric_total_r.scalar() or 0
        alert_after_r = await session.execute(select(func.count()).select_from(AlertEvent))
        alert_after = alert_after_r.scalar() or 0

    print("=== Feature Missing Rate Metric Calculation ===")
    print(f"  inserted metric_result rows: {result['inserted']}")
    print(f"  target missing_rate metric_result rows: {metric_total}")
    print(f"  alert_event rows before/after: {alert_before}/{alert_after}")
    return int(result["inserted"])


if __name__ == "__main__":
    asyncio.run(run_calculate_feature_missing_rate_metrics())
