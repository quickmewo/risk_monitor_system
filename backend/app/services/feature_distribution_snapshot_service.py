"""Persistence helpers for feature distribution snapshots."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import delete, select, text

from app.database import AsyncSessionLocal
from app.models import FeatureDistributionSnapshot


BIN_METHOD_EQUAL_WIDTH_10 = "equal_width_10"
WINDOW_TYPE_NATURAL_WEEK = "natural_week"
WINDOW_TYPE_ROLLING_7D = "rolling_7d"
WINDOW_ROLE_BASELINE = "baseline"


@dataclass(frozen=True)
class SnapshotKey:
    object_type: str
    object_code: str
    country: str
    scene: str
    os: str
    customer_group: str
    app_id: str
    channel: str
    aggregation_level: str
    stat_date: str
    granularity: str
    window_start: str
    window_end: str
    bin_method: str = BIN_METHOD_EQUAL_WIDTH_10
    window_type: str = WINDOW_TYPE_NATURAL_WEEK
    window_role: str = WINDOW_ROLE_BASELINE

    def as_dict(self) -> dict[str, str]:
        return self.__dict__.copy()


async def ensure_feature_distribution_snapshot_schema() -> None:
    """Add dev SQLite columns that create_all cannot add to existing tables."""
    columns = {
        "feature_name": "VARCHAR",
        "granularity": "VARCHAR NOT NULL DEFAULT '1w'",
        "bin_method": "VARCHAR NOT NULL DEFAULT 'equal_width_10'",
        "created_at": "DATETIME",
    }
    async with AsyncSessionLocal() as session:
        result = await session.execute(text("PRAGMA table_info(feature_distribution_snapshot)"))
        existing = {row[1] for row in result.all()}
        for column, ddl in columns.items():
            if column not in existing:
                await session.execute(text(f"ALTER TABLE feature_distribution_snapshot ADD COLUMN {column} {ddl}"))
        await session.commit()


async def load_feature_distribution_snapshot(key: SnapshotKey) -> dict[str, Any]:
    async with AsyncSessionLocal() as session:
        rows = await _load_snapshot_rows(session, key)
    if not rows:
        return {"found": False, "reason": "missing_previous_week_snapshot", "snapshot_key": key.as_dict()}
    edges = _edges_from_rows(rows)
    return {
        "found": True,
        "snapshot_key": key.as_dict(),
        "baseline_bin_edges": edges,
        "baseline_bin_counts": [row.bin_count for row in rows],
        "baseline_bin_pcts": [row.bin_pct for row in rows],
        "sample_count": rows[0].sample_count,
        "snapshot_bin_count": len(rows),
        "rows": rows,
    }


async def save_feature_distribution_snapshot(
    *,
    key: SnapshotKey,
    feature_name: str,
    bin_edges: list[float],
    bin_counts: list[int],
    bin_pcts: list[float],
    sample_count: int,
) -> dict[str, Any]:
    if len(bin_edges) != len(bin_counts) + 1 or len(bin_counts) != len(bin_pcts):
        raise ValueError("bin_edges must be one longer than bin_counts/bin_pcts")
    now = datetime.utcnow()
    async with AsyncSessionLocal() as session:
        await session.execute(delete(FeatureDistributionSnapshot).where(*_snapshot_filters(key)))
        session.add_all(
            [
                FeatureDistributionSnapshot(
                    object_type=key.object_type,
                    object_code=key.object_code,
                    feature_name=feature_name,
                    country=key.country,
                    scene=key.scene,
                    os=key.os,
                    customer_group=key.customer_group,
                    app_id=key.app_id,
                    channel=key.channel,
                    aggregation_level=key.aggregation_level,
                    stat_date=key.stat_date,
                    granularity=key.granularity,
                    window_type=key.window_type,
                    window_start=key.window_start,
                    window_end=key.window_end,
                    window_role=key.window_role,
                    bin_method=key.bin_method,
                    bin_index=index,
                    bin_label=f"[{bin_edges[index]}, {bin_edges[index + 1]}{']' if index == len(bin_counts) - 1 else ')'}",
                    bin_left=bin_edges[index],
                    bin_right=bin_edges[index + 1],
                    bin_count=bin_counts[index],
                    bin_pct=bin_pcts[index],
                    sample_count=sample_count,
                    created_at=now,
                    update_time=now,
                )
                for index in range(len(bin_counts))
            ]
        )
        await session.commit()
    return {"saved": True, "bin_count": len(bin_counts), "snapshot_key": key.as_dict()}


async def _load_snapshot_rows(session, key: SnapshotKey) -> list[FeatureDistributionSnapshot]:
    result = await session.execute(
        select(FeatureDistributionSnapshot)
        .where(*_snapshot_filters(key))
        .order_by(FeatureDistributionSnapshot.bin_index)
    )
    return list(result.scalars().all())


def _snapshot_filters(key: SnapshotKey) -> list[Any]:
    return [
        FeatureDistributionSnapshot.object_type == key.object_type,
        FeatureDistributionSnapshot.object_code == key.object_code,
        FeatureDistributionSnapshot.country == key.country,
        FeatureDistributionSnapshot.scene == key.scene,
        FeatureDistributionSnapshot.os == key.os,
        FeatureDistributionSnapshot.customer_group == key.customer_group,
        FeatureDistributionSnapshot.app_id == key.app_id,
        FeatureDistributionSnapshot.channel == key.channel,
        FeatureDistributionSnapshot.aggregation_level == key.aggregation_level,
        FeatureDistributionSnapshot.stat_date == key.stat_date,
        FeatureDistributionSnapshot.granularity == key.granularity,
        FeatureDistributionSnapshot.window_start == key.window_start,
        FeatureDistributionSnapshot.window_end == key.window_end,
        FeatureDistributionSnapshot.window_type == key.window_type,
        FeatureDistributionSnapshot.window_role == key.window_role,
        FeatureDistributionSnapshot.bin_method == key.bin_method,
    ]


def _edges_from_rows(rows: list[FeatureDistributionSnapshot]) -> list[float]:
    if not rows:
        return []
    edges = [rows[0].bin_left]
    edges.extend(row.bin_right for row in rows)
    if any(edge is None for edge in edges):
        raise ValueError("snapshot bin_left/bin_right must be complete")
    return [float(edge) for edge in edges]
