"""LEGACY: calculate feature PSI metric_result rows from snapshots.

This script only writes metric_result rows for feature PSI. It does not run
evaluation and does not write alert_event. CH-only runtime must not depend on
this output.

Usage:
  cd backend
  python3 seed/calculate_feature_psi_metrics.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Sequence

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import delete, func, select  # noqa: E402

from app.database import AsyncSessionLocal, Base, engine  # noqa: E402
from app.models import AlertEvent, FeatureDistributionSnapshot, MetricResult  # noqa: E402
from app.services.feature_metric_calculator import calculate_psi_from_distribution  # noqa: E402


OBJECT_CODES = ("age", "credit_score")
STAT_DATE = "2025-05-07"
WINDOW_TYPE = "natural_week"
GRANULARITY = "1w"
METRIC_CODE = "psi"
BASELINE_CODE = "prev_natural_week"
EPSILON = 1e-6


@dataclass(frozen=True)
class DistributionGroupKey:
    object_type: str
    object_code: str
    country: str
    scene: str
    os: str
    customer_group: str
    app_id: str
    channel: str
    aggregation_level: str
    window_type: str
    stat_date: str


async def calculate_feature_psi_metrics(session) -> dict[str, object]:
    """Recalculate PSI metric_result rows from feature distribution snapshots."""
    snapshots_r = await session.execute(
        select(FeatureDistributionSnapshot).where(
            FeatureDistributionSnapshot.object_code.in_(OBJECT_CODES),
            FeatureDistributionSnapshot.window_type == WINDOW_TYPE,
            FeatureDistributionSnapshot.stat_date == STAT_DATE,
            FeatureDistributionSnapshot.window_role.in_(["baseline", "current"]),
        )
    )
    snapshots = snapshots_r.scalars().all()
    grouped = _group_snapshots(snapshots)

    metric_rows: list[MetricResult] = []
    warnings: list[str] = []
    for key, role_rows in sorted(grouped.items(), key=lambda item: item[0]):
        baseline_rows = sorted(role_rows.get("baseline", []), key=lambda row: row.bin_index)
        current_rows = sorted(role_rows.get("current", []), key=lambda row: row.bin_index)
        warning = _validate_distribution_group(key, baseline_rows, current_rows)
        if warning:
            warnings.append(warning)
            continue
        metric_rows.append(_build_metric_result(key, baseline_rows, current_rows))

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
    session.add_all(metric_rows)
    await session.commit()
    return {"inserted": len(metric_rows), "warnings": warnings}


def _group_snapshots(
    snapshots: Sequence[FeatureDistributionSnapshot],
) -> dict[tuple[str, ...], dict[str, list[FeatureDistributionSnapshot]]]:
    grouped: dict[tuple[str, ...], dict[str, list[FeatureDistributionSnapshot]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for row in snapshots:
        key = (
            row.object_type,
            row.object_code,
            row.country,
            row.scene,
            row.os,
            row.customer_group,
            row.app_id,
            row.channel,
            row.aggregation_level,
            row.window_type,
            row.stat_date,
        )
        grouped[key][row.window_role].append(row)
    return grouped


def _validate_distribution_group(
    key: tuple[str, ...],
    baseline_rows: Sequence[FeatureDistributionSnapshot],
    current_rows: Sequence[FeatureDistributionSnapshot],
) -> str | None:
    object_code, app_id, channel = key[1], key[6], key[7]
    label = f"{object_code}/{app_id}/{channel}"
    if not baseline_rows or not current_rows:
        return f"skip {label}: missing baseline or current distribution"
    if len(baseline_rows) != len(current_rows):
        return f"skip {label}: baseline/current bin count mismatch"
    if len(baseline_rows) < 5:
        return f"skip {label}: expected at least 5 bins"
    if current_rows[0].sample_count <= 0:
        return f"skip {label}: invalid current sample_count"
    for role, rows in (("baseline", baseline_rows), ("current", current_rows)):
        pct_sum = sum(row.bin_pct for row in rows)
        if abs(pct_sum - 1.0) > 1e-6:
            return f"skip {label}: {role} bin_pct sum is {pct_sum}"
    return None


def _build_metric_result(
    key: tuple[str, ...],
    baseline_rows: Sequence[FeatureDistributionSnapshot],
    current_rows: Sequence[FeatureDistributionSnapshot],
) -> MetricResult:
    group_key = DistributionGroupKey(*key)
    baseline_bins = [_calculator_bin(row) for row in baseline_rows]
    current_bins = [_calculator_bin(row) for row in current_rows]
    psi_result = calculate_psi_from_distribution(baseline_bins, current_bins, epsilon=EPSILON)
    sample_count = current_rows[0].sample_count
    extra_json = _build_extra_json(psi_result, baseline_rows, current_rows)

    return MetricResult(
        object_type=group_key.object_type,
        object_code=group_key.object_code,
        metric_code=METRIC_CODE,
        stat_date=group_key.stat_date,
        granularity=GRANULARITY,
        country=group_key.country,
        scene=group_key.scene,
        os=group_key.os,
        customer_group=group_key.customer_group,
        app_id=group_key.app_id,
        channel=group_key.channel,
        aggregation_level=group_key.aggregation_level,
        current_value=psi_result["psi_total"],
        baseline_value=None,
        delta_value=psi_result["psi_total"],
        delta_ratio=None,
        baseline_code=BASELINE_CODE,
        sample_count=sample_count,
        extra_json=extra_json,
        update_time=datetime.utcnow(),
    )


def _calculator_bin(row: FeatureDistributionSnapshot) -> dict[str, object]:
    return {
        "bin_index": row.bin_index,
        "bin_label": row.bin_label,
        "pct": row.bin_pct,
    }


def _build_extra_json(
    psi_result: dict[str, object],
    baseline_rows: Sequence[FeatureDistributionSnapshot],
    current_rows: Sequence[FeatureDistributionSnapshot],
) -> str:
    baseline_window = {
        "start": baseline_rows[0].window_start,
        "end": baseline_rows[0].window_end,
    }
    current_window = {
        "start": current_rows[0].window_start,
        "end": current_rows[0].window_end,
    }
    payload = {
        "metric_source": "feature_distribution_snapshot",
        "window_type": WINDOW_TYPE,
        "baseline_window": baseline_window,
        "current_window": current_window,
        "distribution": _merge_distribution_counts(psi_result["bins"], baseline_rows, current_rows),
        "calculation": {
            "method": "psi",
            "epsilon": EPSILON,
        },
    }
    return json.dumps(payload, ensure_ascii=False)


def _merge_distribution_counts(
    psi_bins: Sequence[dict[str, object]],
    baseline_rows: Sequence[FeatureDistributionSnapshot],
    current_rows: Sequence[FeatureDistributionSnapshot],
) -> list[dict[str, object]]:
    baseline_by_index = {row.bin_index: row for row in baseline_rows}
    current_by_index = {row.bin_index: row for row in current_rows}
    merged = []
    for bin_row in psi_bins:
        bin_index = bin_row["bin_index"]
        baseline_row = baseline_by_index.get(bin_index)
        current_row = current_by_index.get(bin_index)
        enriched = dict(bin_row)
        enriched["baseline_count"] = baseline_row.bin_count if baseline_row else 0
        enriched["current_count"] = current_row.bin_count if current_row else 0
        merged.append(enriched)
    return merged


async def run_calculate_feature_psi_metrics() -> int:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as session:
        alert_before_r = await session.execute(select(func.count()).select_from(AlertEvent))
        alert_before = alert_before_r.scalar() or 0
        result = await calculate_feature_psi_metrics(session)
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

    print("=== Feature PSI Metric Calculation ===")
    print(f"  inserted metric_result rows: {result['inserted']}")
    print(f"  target psi metric_result rows: {metric_total}")
    print(f"  warnings: {len(result['warnings'])}")
    for warning in result["warnings"]:
        print(f"  warning: {warning}")
    print(f"  alert_event rows before/after: {alert_before}/{alert_after}")
    return int(result["inserted"])


if __name__ == "__main__":
    asyncio.run(run_calculate_feature_psi_metrics())
