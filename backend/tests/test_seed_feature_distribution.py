import os
import sys
from collections import defaultdict

import pytest
from sqlalchemy import select, func

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import AsyncSessionLocal  # noqa: E402
from app.models import AlertEvent, FeatureDistributionSnapshot, MetricResult  # noqa: E402
from seed.seed_feature_distribution import (  # noqa: E402
    APP_IDS,
    CHANNELS,
    STAT_DATE,
    WINDOW_TYPE,
    seed_feature_distribution,
)


async def _count_rows(session, model) -> int:
    result = await session.execute(select(func.count()).select_from(model))
    return result.scalar() or 0


@pytest.mark.asyncio
async def test_seed_feature_distribution_creates_expected_rows():
    async with AsyncSessionLocal() as session:
        inserted = await seed_feature_distribution(session)

    assert inserted == 1560

    async with AsyncSessionLocal() as session:
        result = await session.execute(select(FeatureDistributionSnapshot))
        rows = result.scalars().all()

    seeded_rows = [
        row for row in rows
        if row.stat_date == STAT_DATE
        and row.window_type == WINDOW_TYPE
        and row.object_code in {"age", "credit_score"}
    ]
    assert len(seeded_rows) == 1560
    assert {row.object_code for row in seeded_rows} == {"age", "credit_score"}
    assert {row.window_role for row in seeded_rows} == {"baseline", "current"}
    scope_keys = {(row.scene, row.os, row.customer_group) for row in seeded_rows}
    assert scope_keys == {
        ("approval", "iOS", "old"),
        ("approval", "Android", "new"),
        ("credit", "iOS", "repeat"),
        ("credit", "Android", "old"),
        ("pre_credit", "iOS", "new"),
        ("pre_credit", "Android", "repeat"),
    }
    assert {row.aggregation_level for row in seeded_rows} == {"ALL", "app_id", "app_id+channel"}
    assert {row.app_id for row in seeded_rows if row.app_id != "ALL"} == set(APP_IDS)
    assert {row.channel for row in seeded_rows if row.channel != "ALL"} == set(CHANNELS)


@pytest.mark.asyncio
async def test_each_feature_distribution_group_has_five_bins_and_pct_sum_one():
    async with AsyncSessionLocal() as session:
        await seed_feature_distribution(session)
        result = await session.execute(
            select(FeatureDistributionSnapshot).where(
                FeatureDistributionSnapshot.stat_date == STAT_DATE,
                FeatureDistributionSnapshot.window_type == WINDOW_TYPE,
                FeatureDistributionSnapshot.object_code.in_(["age", "credit_score"]),
            )
        )
        rows = result.scalars().all()

    groups = defaultdict(list)
    for row in rows:
        key = (
            row.object_code,
            row.country,
            row.scene,
            row.os,
            row.customer_group,
            row.app_id,
            row.channel,
            row.aggregation_level,
            row.window_role,
        )
        groups[key].append(row)

    assert len(groups) == 312
    for group_rows in groups.values():
        assert len(group_rows) == 5
        assert {row.bin_index for row in group_rows} == {0, 1, 2, 3, 4}
        assert abs(sum(row.bin_pct for row in group_rows) - 1.0) < 1e-9
        sample_count = group_rows[0].sample_count
        assert sum(row.bin_count for row in group_rows) == sample_count
        assert all(row.sample_count == sample_count for row in group_rows)


@pytest.mark.asyncio
async def test_seed_feature_distribution_is_idempotent():
    async with AsyncSessionLocal() as session:
        first = await seed_feature_distribution(session)
        first_total = await _count_rows(session, FeatureDistributionSnapshot)
        second = await seed_feature_distribution(session)
        second_total = await _count_rows(session, FeatureDistributionSnapshot)

    assert first == 1560
    assert second == 1560
    assert second_total == first_total


@pytest.mark.asyncio
async def test_seed_feature_distribution_does_not_write_metric_result_or_alert_event():
    async with AsyncSessionLocal() as session:
        metric_before = await _count_rows(session, MetricResult)
        alert_before = await _count_rows(session, AlertEvent)
        await seed_feature_distribution(session)
        metric_after = await _count_rows(session, MetricResult)
        alert_after = await _count_rows(session, AlertEvent)

    assert metric_after == metric_before
    assert alert_after == alert_before


@pytest.mark.asyncio
async def test_seed_feature_distribution_contains_drift_scenarios():
    async with AsyncSessionLocal() as session:
        await seed_feature_distribution(session)
        result = await session.execute(
            select(FeatureDistributionSnapshot).where(
                FeatureDistributionSnapshot.stat_date == STAT_DATE,
                FeatureDistributionSnapshot.window_type == WINDOW_TYPE,
                FeatureDistributionSnapshot.window_role == "current",
                FeatureDistributionSnapshot.bin_index == 0,
            )
        )
        rows = result.scalars().all()

    by_key = {
        (
            row.object_code,
            row.scene,
            row.os,
            row.customer_group,
            row.app_id,
            row.channel,
            row.aggregation_level,
        ): row
        for row in rows
    }

    for channel in {"FB", "GG", "TT"}:
        row = by_key[("age", "approval", "iOS", "old", "app_174", channel, "app_id+channel")]
        assert row.bin_pct == 0.10

    app_row = by_key[("age", "approval", "iOS", "old", "app_174", "ALL", "app_id")]
    assert app_row.bin_pct == 0.10

    for app_id in APP_IDS:
        row = by_key[("credit_score", "credit", "Android", "old", app_id, "GG", "app_id+channel")]
        assert row.bin_pct == 0.25
