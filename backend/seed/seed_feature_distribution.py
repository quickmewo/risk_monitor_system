"""Seed feature_distribution_snapshot demo data.

This script only writes feature_distribution_snapshot rows. It does not write
metric_result, alert_event, monitor_object, or alert_rule_config.

Usage:
  cd backend
  python3 seed/seed_feature_distribution.py
"""
from __future__ import annotations

import asyncio
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Sequence

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import delete, select, func  # noqa: E402

from app.database import AsyncSessionLocal, Base, engine  # noqa: E402
from app.models import FeatureDistributionSnapshot  # noqa: E402


STAT_DATE = "2025-05-07"
WINDOW_TYPE = "natural_week"
BASELINE_WINDOW_START = "2025-04-21"
BASELINE_WINDOW_END = "2025-04-27"
CURRENT_WINDOW_START = "2025-04-28"
CURRENT_WINDOW_END = "2025-05-04"
COUNTRY = "NG"

SCOPE_ROWS = [
    {"scene": "approval", "os": "iOS", "customer_group": "old"},
    {"scene": "approval", "os": "Android", "customer_group": "new"},
    {"scene": "credit", "os": "iOS", "customer_group": "repeat"},
    {"scene": "credit", "os": "Android", "customer_group": "old"},
    {"scene": "pre_credit", "os": "iOS", "customer_group": "new"},
    {"scene": "pre_credit", "os": "Android", "customer_group": "repeat"},
]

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


@dataclass(frozen=True)
class BinSpec:
    label: str
    left: float | None
    right: float | None


FEATURE_BINS = {
    "age": [
        BinSpec("18-24", 18, 24),
        BinSpec("25-34", 25, 34),
        BinSpec("35-44", 35, 44),
        BinSpec("45-54", 45, 54),
        BinSpec("55+", 55, None),
    ],
    "credit_score": [
        BinSpec("<500", None, 499),
        BinSpec("500-599", 500, 599),
        BinSpec("600-699", 600, 699),
        BinSpec("700-799", 700, 799),
        BinSpec("800+", 800, None),
    ],
}

BASELINE_PCTS = {
    "age": [0.24, 0.36, 0.20, 0.14, 0.06],
    "credit_score": [0.10, 0.20, 0.38, 0.24, 0.08],
}

CURRENT_PCT_TEMPLATES = {
    "age": {
        "strong": [0.10, 0.24, 0.27, 0.22, 0.17],
        "medium": [0.12, 0.27, 0.26, 0.21, 0.14],
        "light": [0.23, 0.35, 0.21, 0.15, 0.06],
    },
    "credit_score": {
        "strong": [0.25, 0.30, 0.28, 0.12, 0.05],
        "medium": [0.22, 0.28, 0.31, 0.14, 0.05],
        "light": [0.11, 0.21, 0.37, 0.23, 0.08],
    },
}

SAMPLE_COUNTS = {
    "ALL": 20000,
    "app_id": 10000,
    "app_id+channel": 5000,
}


async def seed_feature_distribution(session) -> int:
    """Delete and reinsert this script's feature distribution snapshots."""
    await session.execute(
        delete(FeatureDistributionSnapshot).where(
            FeatureDistributionSnapshot.stat_date == STAT_DATE,
            FeatureDistributionSnapshot.window_type == WINDOW_TYPE,
            FeatureDistributionSnapshot.object_code.in_(["age", "credit_score"]),
        )
    )

    rows = build_distribution_rows()
    session.add_all(rows)
    await session.commit()
    return len(rows)


def build_distribution_rows() -> list[FeatureDistributionSnapshot]:
    rows: list[FeatureDistributionSnapshot] = []
    for object_code in ("age", "credit_score"):
        for scope in SCOPE_ROWS:
            for agg in AGGREGATION_ROWS:
                baseline_pcts = BASELINE_PCTS[object_code]
                current_pcts = _current_pcts_for(object_code, scope, agg)
                sample_count = SAMPLE_COUNTS[agg["aggregation_level"]]
                rows.extend(_snapshot_rows(object_code, scope, agg, "baseline", baseline_pcts, sample_count))
                rows.extend(_snapshot_rows(object_code, scope, agg, "current", current_pcts, sample_count))
    return rows


def _current_pcts_for(object_code: str, scope: dict[str, str], agg: dict[str, str]) -> list[float]:
    drift_level = _drift_level_for(object_code, scope, agg)
    return CURRENT_PCT_TEMPLATES[object_code][drift_level]


def _drift_level_for(object_code: str, scope: dict[str, str], agg: dict[str, str]) -> str:
    scope_key = (scope["scene"], scope["os"], scope["customer_group"])
    app_id = agg["app_id"]
    channel = agg["channel"]
    aggregation_level = agg["aggregation_level"]

    # app_174 has all channels strongly shifted within the same analysis scope.
    if object_code == "age" and scope_key == ("approval", "iOS", "old"):
        if app_id == "app_174":
            return "strong"
        if aggregation_level == "ALL":
            return "medium"

    # channel=GG is strongly shifted for all apps in this scope. A channel-only
    # parent row is intentionally not generated because current aggregation
    # levels are limited to ALL/app_id/app_id+channel.
    if (
        object_code == "credit_score"
        and scope_key == ("credit", "Android", "old")
        and aggregation_level == "app_id+channel"
        and channel == "GG"
    ):
        return "strong"

    if (
        object_code == "age"
        and scope_key == ("approval", "Android", "new")
        and app_id == "app_175"
        and channel == "GG"
    ):
        return "medium"

    if (
        object_code == "credit_score"
        and scope_key == ("pre_credit", "iOS", "new")
        and app_id == "app_176"
        and channel == "TT"
    ):
        return "medium"

    if (
        object_code == "age"
        and scope_key == ("credit", "iOS", "repeat")
        and app_id == "app_176"
        and channel == "FB"
    ):
        return "light"

    if (
        object_code == "credit_score"
        and scope_key == ("approval", "iOS", "old")
        and app_id == "app_174"
        and channel == "GG"
    ):
        return "light"

    return "light"


def _snapshot_rows(
    object_code: str,
    scope: dict[str, str],
    agg: dict[str, str],
    window_role: str,
    pcts: Sequence[float],
    sample_count: int,
) -> list[FeatureDistributionSnapshot]:
    bins = FEATURE_BINS[object_code]
    counts = _counts_from_pcts(pcts, sample_count)
    if window_role == "baseline":
        window_start = BASELINE_WINDOW_START
        window_end = BASELINE_WINDOW_END
    else:
        window_start = CURRENT_WINDOW_START
        window_end = CURRENT_WINDOW_END

    now = datetime.utcnow()
    return [
        FeatureDistributionSnapshot(
            object_type="feature",
            object_code=object_code,
            country=COUNTRY,
            scene=scope["scene"],
            os=scope["os"],
            customer_group=scope["customer_group"],
            app_id=agg["app_id"],
            channel=agg["channel"],
            aggregation_level=agg["aggregation_level"],
            window_type=WINDOW_TYPE,
            window_start=window_start,
            window_end=window_end,
            window_role=window_role,
            bin_index=idx,
            bin_label=bin_spec.label,
            bin_left=bin_spec.left,
            bin_right=bin_spec.right,
            sample_count=sample_count,
            bin_count=counts[idx],
            bin_pct=pcts[idx],
            stat_date=STAT_DATE,
            update_time=now,
        )
        for idx, bin_spec in enumerate(bins)
    ]


def _counts_from_pcts(pcts: Sequence[float], sample_count: int) -> list[int]:
    counts = [round(pct * sample_count) for pct in pcts[:-1]]
    counts.append(sample_count - sum(counts))
    return counts


async def run_seed_feature_distribution() -> int:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as session:
        inserted = await seed_feature_distribution(session)
        total_r = await session.execute(select(func.count()).select_from(FeatureDistributionSnapshot))
        total = total_r.scalar() or 0

    print("=== Feature Distribution Seed ===")
    print(f"  inserted rows: {inserted}")
    print(f"  feature_distribution_snapshot total rows: {total}")
    return inserted


if __name__ == "__main__":
    asyncio.run(run_seed_feature_distribution())
