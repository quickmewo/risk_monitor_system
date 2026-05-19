"""LEGACY: generate feature metric_result rows for additional real alert metrics.

Metrics:
  - psi_std_4w: granularity=1w
  - missing_rate_std_4w: granularity=1w
  - new_cate_ratio: granularity=1d
  - lift_deviation: granularity=1w

Scope coverage matches feature PSI/missing_rate/VIF:
  2 objects x 6 concrete scopes x 13 aggregations x 4 metrics = 624 rows.

CH-only runtime must not depend on this output.

Usage:
  cd backend && python3 seed/seed_feature_extended_metrics.py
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
from app.models import MetricResult  # noqa: E402
from seed.seed_feature_distribution import (  # noqa: E402
    AGGREGATION_ROWS,
    COUNTRY,
    SAMPLE_COUNTS,
    SCOPE_ROWS,
    STAT_DATE,
)


OBJECT_CODES = ("age", "credit_score")

METRIC_SPECS = {
    "psi_std_4w": {"granularity": "1w", "baseline_code": "last_4_natural_weeks_std"},
    "missing_rate_std_4w": {"granularity": "1w", "baseline_code": "last_4_natural_weeks_std"},
    "new_cate_ratio": {"granularity": "1d", "baseline_code": "last_1d"},
    "lift_deviation": {"granularity": "1w", "baseline_code": "current_week_weighted_lift_deviation"},
}


def _scope_key(scope: dict[str, str]) -> tuple[str, str, str]:
    return (scope["scene"], scope["os"], scope["customer_group"])


def _metric_value(metric_code: str, object_code: str, scope: dict[str, str], agg: dict[str, str]) -> float:
    scope_key = _scope_key(scope)
    app_id = agg["app_id"]
    channel = agg["channel"]

    if metric_code == "psi_std_4w":
        if object_code == "age" and scope_key == ("approval", "iOS", "old") and app_id == "app_174":
            return 0.19
        if object_code == "credit_score" and scope_key == ("credit", "Android", "old") and channel == "GG":
            return 0.18
        if object_code == "age" and scope_key == ("approval", "Android", "new") and app_id == "app_175":
            return 0.12
        return 0.035

    if metric_code == "missing_rate_std_4w":
        if object_code == "age" and scope_key == ("approval", "Android", "new") and app_id == "app_175" and channel == "GG":
            return 0.12
        if object_code == "credit_score" and scope_key == ("pre_credit", "Android", "repeat") and app_id == "app_176":
            return 0.11
        if object_code == "credit_score" and scope_key == ("approval", "iOS", "old") and app_id == "app_175":
            return 0.07
        return 0.018

    if metric_code == "new_cate_ratio":
        if object_code == "age" and scope_key == ("credit", "iOS", "repeat") and app_id == "app_174" and channel == "FB":
            return 0.06
        if object_code == "credit_score" and scope_key == ("approval", "iOS", "old") and app_id == "app_175":
            return 0.055
        if object_code == "age" and scope_key == ("pre_credit", "iOS", "new") and app_id == "app_176":
            return 0.02
        return 0.002

    if metric_code == "lift_deviation":
        if object_code == "credit_score" and scope_key == ("credit", "Android", "old") and app_id == "app_175" and channel == "GG":
            return 0.48
        if object_code == "age" and scope_key == ("approval", "iOS", "old") and app_id == "app_174":
            return 0.42
        if object_code == "credit_score" and scope_key == ("pre_credit", "iOS", "new") and app_id == "app_176":
            return 0.28
        return 0.06

    return 0.0


def _build_row(metric_code: str, object_code: str, scope: dict[str, str], agg: dict[str, str]) -> MetricResult:
    spec = METRIC_SPECS[metric_code]
    current_value = _metric_value(metric_code, object_code, scope, agg)
    baseline_value = 0.0
    return MetricResult(
        object_type="feature",
        object_code=object_code,
        metric_code=metric_code,
        stat_date=STAT_DATE,
        granularity=spec["granularity"],
        country=COUNTRY,
        scene=scope["scene"],
        os=scope["os"],
        customer_group=scope["customer_group"],
        app_id=agg["app_id"],
        channel=agg["channel"],
        aggregation_level=agg["aggregation_level"],
        current_value=current_value,
        baseline_value=baseline_value,
        delta_value=current_value - baseline_value,
        delta_ratio=None,
        baseline_code=spec["baseline_code"],
        sample_count=SAMPLE_COUNTS[agg["aggregation_level"]],
        extra_json=json.dumps(
            {
                "data_source": "feature_extended_metrics",
                "metric_source": metric_code,
                "baseline_type": spec["baseline_code"],
            },
            ensure_ascii=False,
        ),
        update_time=datetime.utcnow(),
    )


async def seed_feature_extended_metrics(session) -> dict[str, object]:
    await session.execute(
        delete(MetricResult).where(
            MetricResult.object_type == "feature",
            MetricResult.object_code.in_(OBJECT_CODES),
            MetricResult.metric_code.in_(list(METRIC_SPECS)),
            MetricResult.stat_date == STAT_DATE,
        )
    )

    rows: list[MetricResult] = []
    for object_code in OBJECT_CODES:
        for scope in SCOPE_ROWS:
            for agg in AGGREGATION_ROWS:
                for metric_code in METRIC_SPECS:
                    rows.append(_build_row(metric_code, object_code, scope, agg))

    session.add_all(rows)
    await session.commit()
    return {"inserted": len(rows)}


async def run_seed():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as session:
        result = await seed_feature_extended_metrics(session)
        counts_r = await session.execute(
            select(MetricResult.metric_code, MetricResult.granularity, func.count())
            .where(
                MetricResult.object_type == "feature",
                MetricResult.metric_code.in_(list(METRIC_SPECS)),
                MetricResult.stat_date == STAT_DATE,
            )
            .group_by(MetricResult.metric_code, MetricResult.granularity)
            .order_by(MetricResult.metric_code)
        )
        counts = counts_r.all()

    print("=== seed_feature_extended_metrics ===")
    print(f"  inserted: {result['inserted']} rows")
    for metric_code, granularity, count in counts:
        print(f"  {metric_code} ({granularity}): {count}")
    return result


if __name__ == "__main__":
    asyncio.run(run_seed())
