"""Generate demo model_score metric_result rows with specific scope dimensions.

This script writes metric_result rows for model_score objects (score_ng_old).
Scene/os/customer_group are specific scopes; app_id/channel may be ALL.

Usage:
  cd backend
  python3 seed/seed_model_score_metrics.py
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

# Aggregation: ALL / app_id / app_id+channel
APP_IDS = ["app_174", "app_175", "app_176"]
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

METRICS = [
    {"metric_code": "auc", "baseline": 0.76},
    {"metric_code": "ks", "baseline": 0.36},
    {"metric_code": "lift", "baseline": 3.1},
    {"metric_code": "mean", "baseline": 548.0},
    {"metric_code": "std", "baseline": 82.0},
    {"metric_code": "skew", "baseline": 0.18},
    {"metric_code": "psi", "baseline": 0.08},
]

# ---------------------------------------------------------------------------
# Anomaly injection: auc / ks only (these have active alert rules)
# score_ng_old AUC: P1 < 0.72, P0 < 0.68 (SCORE_NG_OLD_AUC_OVERRIDE)
# score_ng_old KS:  P1 < 0.28, P0 < 0.22 (GLOBAL_MODEL_SCORE_KS)
# ---------------------------------------------------------------------------

def _auc_value(scope: dict, agg: dict) -> float:
    key = (scope["scene"], scope["os"], scope["customer_group"], agg["app_id"], agg["channel"])
    # P0 triggers
    if key in [
        ("approval", "iOS", "old", "app_174", "ALL"),
        ("approval", "iOS", "old", "app_174", "GG"),
        ("pre_credit", "iOS", "new", "app_176", "TT"),
    ]:
        return 0.55  # P0: < 0.68
    # P1 triggers
    if key in [
        ("credit", "Android", "old", "app_175", "GG"),
        ("credit", "iOS", "repeat", "app_174", "FB"),
    ]:
        return 0.68  # P1: < 0.72 (just below P1 threshold)
    return 0.76  # baseline


def _ks_value(scope: dict, agg: dict) -> float:
    key = (scope["scene"], scope["os"], scope["customer_group"], agg["app_id"], agg["channel"])
    # P0 triggers
    if key in [
        ("approval", "iOS", "old", "app_174", "GG"),
        ("pre_credit", "iOS", "new", "app_176", "TT"),
    ]:
        return 0.18  # P0: < 0.22
    # P1 triggers
    if key in [
        ("credit", "iOS", "repeat", "app_174", "FB"),
        ("approval", "Android", "new", "app_175", "GG"),
    ]:
        return 0.25  # P1: < 0.28
    return 0.36  # baseline


def _metric_value(metric_code: str, scope: dict, agg: dict) -> tuple[float, float | None]:
    """Returns (current_value, baseline_value)."""
    if metric_code == "auc":
        v = _auc_value(scope, agg)
        return v, 0.76
    if metric_code == "ks":
        v = _ks_value(scope, agg)
        return v, 0.36
    if metric_code == "lift":
        # No rule — use baseline
        return 3.1, 3.1
    if metric_code == "mean":
        return 548.0, 548.0
    if metric_code == "std":
        return 82.0, 82.0
    if metric_code == "skew":
        return 0.18, 0.18
    if metric_code == "psi":
        return 0.08, 0.08
    return 0.0, None


async def seed_model_score_metrics(session) -> dict[str, object]:
    """Delete score_ng_old rows and reinsert with specific scope."""
    await session.execute(
        delete(MetricResult).where(
            MetricResult.object_code == "score_ng_old",
        )
    )
    rows: list[MetricResult] = []
    for scope in SCOPE_ROWS:
        for agg in AGGREGATION_ROWS:
            for metric in METRICS:
                current_value, baseline_value = _metric_value(metric["metric_code"], scope, agg)
                delta_value = None
                if current_value is not None and baseline_value is not None:
                    delta_value = current_value - baseline_value
                delta_ratio = None
                if delta_value and baseline_value:
                    delta_ratio = round(delta_value / abs(baseline_value), 4)
                rows.append(
                    MetricResult(
                        object_type="model_score",
                        object_code="score_ng_old",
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
                        extra_json=json.dumps({"data_source": "mock"}),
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
        result = await seed_model_score_metrics(session)
    total_r = await session.execute(select(func.count()).select_from(MetricResult).where(MetricResult.object_code == "score_ng_old"))
    total = total_r.scalar() or 0
    print("=== seed_model_score_metrics ===")
    print(f"  inserted: {result['inserted']} rows")
    print(f"  total score_ng_old rows: {total}")
    return result


if __name__ == "__main__":
    asyncio.run(run_seed())
