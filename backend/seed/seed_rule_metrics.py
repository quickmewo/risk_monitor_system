"""LEGACY: generate demo rule metric_result rows with specific scope dimensions.

This script writes metric_result rows for rule objects (rule_reject_age_gt_60).
Scene/os/customer_group are specific scopes; app_id/channel may be ALL.
CH-only runtime must not depend on this output.

Usage:
  cd backend
  python3 seed/seed_rule_metrics.py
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

STAT_DATE = "2025-05-07"
COUNTRY = "NG"
GRANULARITY = "1d"


SCOPE_ROWS = [
    {"scene": "approval", "os": "iOS", "customer_group": "old"},
    {"scene": "approval", "os": "Android", "customer_group": "new"},
    {"scene": "credit", "os": "iOS", "customer_group": "repeat"},
    {"scene": "credit", "os": "Android", "customer_group": "old"},
    {"scene": "pre_credit", "os": "iOS", "customer_group": "new"},
    {"scene": "pre_credit", "os": "Android", "customer_group": "repeat"},
]

APP_IDS = ["app_173", "app_174", "app_175", "app_176"]
CHANNELS = ["FB", "GG", "TT"]

AGGREGATION_ROWS = (
    [{"aggregation_level": "ALL", "app_id": "ALL", "channel": "ALL"}]
    + [{"aggregation_level": "app_id", "app_id": app_id, "channel": "ALL"} for app_id in APP_IDS]
    + [
        {"aggregation_level": "app_id+channel", "app_id": app_id, "channel": channel}
        for app_id in APP_IDS
        for channel in CHANNELS
    ]
)

# rule_reject_age_gt_60 hit_rate thresholds (GLOBAL_RULE_HIT_RATE):
#   P1 > 0.20, P0 > 0.40 (baseline_both_shift_abnormal / last_7d_avg)
HIT_RATE_BASELINE = 0.15
HIT_RATE_P1 = 0.20
HIT_RATE_P0 = 0.40

METRICS = [
    {"metric_code": "hit_rate", "baseline": HIT_RATE_BASELINE, "unit": "ratio"},
    {"metric_code": "hit_count", "baseline": 120, "unit": "count"},
]


def _hit_rate_value(scope: dict, agg: dict) -> float:
    key = (scope["scene"], scope["os"], scope["customer_group"], agg["app_id"], agg["channel"])
    # P0 triggers
    if key in [
        ("approval", "iOS", "old", "app_173", "ALL"),
        ("pre_credit", "iOS", "new", "app_176", "TT"),
    ]:
        return 0.52  # P0: > 0.40
    # P1 triggers
    if key in [
        ("credit", "Android", "old", "app_174", "GG"),
        ("approval", "Android", "new", "app_175", "FB"),
    ]:
        return 0.31  # P1: > 0.20
    return HIT_RATE_BASELINE  # normal


def _hit_count_value(hit_rate: float, agg: dict) -> int:
    """Return a plausible hit_count based on hit_rate and aggregation."""
    # Base denominator per aggregation level
    if agg["aggregation_level"] == "ALL":
        base = 1000
    elif agg["aggregation_level"] == "app_id":
        base = 300
    else:  # app_id+channel
        base = 100
    count = round(base * hit_rate)
    return max(count, 1)


async def seed_rule_metrics(session) -> dict[str, object]:
    """Delete rule_reject_age_gt_60 rows and reinsert with specific scope."""
    await session.execute(
        delete(MetricResult).where(
            MetricResult.object_code == "rule_reject_age_gt_60",
        )
    )
    rows: list[MetricResult] = []
    for scope in SCOPE_ROWS:
        for agg in AGGREGATION_ROWS:
            for metric in METRICS:
                if metric["metric_code"] == "hit_rate":
                    current_value = _hit_rate_value(scope, agg)
                    baseline_value = HIT_RATE_BASELINE
                else:  # hit_count
                    hit_rate = _hit_rate_value(scope, agg)
                    current_value = float(_hit_count_value(hit_rate, agg))
                    baseline_value = float(_hit_count_value(HIT_RATE_BASELINE, agg))

                delta_value = None
                if current_value is not None and baseline_value is not None:
                    delta_value = current_value - baseline_value
                delta_ratio = None
                if delta_value and baseline_value:
                    delta_ratio = round(delta_value / abs(baseline_value), 4)

                rows.append(
                    MetricResult(
                        object_type="rule",
                        object_code="rule_reject_age_gt_60",
                        metric_code=metric["metric_code"],
                        stat_date=STAT_DATE,
                        granularity=GRANULARITY,
                        country=COUNTRY,
                        scene=scope["scene"],
                        os=scope["os"],
                        customer_group=scope["customer_group"],
                        app_id=agg["app_id"],
                        channel=agg["channel"],
                        aggregation_level=agg["aggregation_level"],
                        current_value=current_value,
                        baseline_value=baseline_value,
                        delta_value=delta_value,
                        delta_ratio=delta_ratio,
                        extra_json=json.dumps({"data_source": "mock", "group_compare": {"xAxis": ["G1", "G2", "G3", "G4"], "baseline": [6.5, 8.0, 4.2, 9.5], "current": [24.0, 38.0, 15.1, 41.0], "unit": "%"}}),
                        update_time=datetime.utcnow(),
                    )
                )
    session.add_all(rows)
    await session.commit()
    return {"inserted": len(rows)}


async def run_seed():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as session:
        result = await seed_rule_metrics(session)
    total_r = await session.execute(select(func.count()).select_from(MetricResult).where(MetricResult.object_code == "rule_reject_age_gt_60"))
    total = total_r.scalar() or 0
    print("=== seed_rule_metrics ===")
    print(f"  inserted: {result['inserted']} rows")
    print(f"  total rule_reject_age_gt_60 rows: {total}")
    return result


if __name__ == "__main__":
    asyncio.run(run_seed())
