import os
import sys

import pytest
from sqlalchemy import select, text

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import AsyncSessionLocal  # noqa: E402
from app.models import FeatureDistributionSnapshot  # noqa: E402
from init_db import init_db  # noqa: E402


@pytest.mark.asyncio
async def test_init_db_creates_feature_distribution_snapshot_table():
    await init_db()

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name='feature_distribution_snapshot'")
        )
        assert result.scalar_one_or_none() == "feature_distribution_snapshot"


@pytest.mark.asyncio
async def test_feature_distribution_snapshot_insert_and_query_by_scope_and_role():
    rows = [
        FeatureDistributionSnapshot(
            object_code="age",
            country="NG",
            scene="approval",
            os="iOS",
            customer_group="old",
            app_id="app_174",
            channel="FB",
            aggregation_level="app_id+channel",
            window_type="natural_week",
            window_start="2025-04-28",
            window_end="2025-05-04",
            window_role="baseline",
            bin_index=0,
            bin_label="18-24",
            bin_left=18,
            bin_right=24,
            sample_count=1000,
            bin_count=240,
            bin_pct=0.24,
            stat_date="2025-05-04",
        ),
        FeatureDistributionSnapshot(
            object_code="age",
            country="NG",
            scene="approval",
            os="iOS",
            customer_group="old",
            app_id="app_174",
            channel="FB",
            aggregation_level="app_id+channel",
            window_type="natural_week",
            window_start="2025-05-05",
            window_end="2025-05-11",
            window_role="current",
            bin_index=0,
            bin_label="18-24",
            bin_left=18,
            bin_right=24,
            sample_count=1000,
            bin_count=160,
            bin_pct=0.16,
            stat_date="2025-05-11",
        ),
    ]

    async with AsyncSessionLocal() as session:
        session.add_all(rows)
        await session.commit()

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(FeatureDistributionSnapshot).where(
                FeatureDistributionSnapshot.object_code == "age",
                FeatureDistributionSnapshot.country == "NG",
                FeatureDistributionSnapshot.scene == "approval",
                FeatureDistributionSnapshot.os == "iOS",
                FeatureDistributionSnapshot.customer_group == "old",
                FeatureDistributionSnapshot.app_id == "app_174",
                FeatureDistributionSnapshot.channel == "FB",
                FeatureDistributionSnapshot.aggregation_level == "app_id+channel",
                FeatureDistributionSnapshot.window_type == "natural_week",
                FeatureDistributionSnapshot.window_role == "current",
                FeatureDistributionSnapshot.stat_date == "2025-05-11",
            )
        )
        current_rows = result.scalars().all()

    assert len(current_rows) == 1
    assert current_rows[0].bin_label == "18-24"
    assert current_rows[0].bin_pct == 0.16


@pytest.mark.asyncio
async def test_feature_distribution_snapshot_indexes_exist():
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='feature_distribution_snapshot'")
        )
        index_names = {row[0] for row in result.all()}

    assert "idx_feature_dist_lookup" in index_names
    assert "idx_feature_dist_window" in index_names


@pytest.mark.asyncio
async def test_existing_core_tables_still_exist():
    expected = {
        "monitor_object",
        "alert_rule_config",
        "metric_result",
        "alert_event",
        "feature_distribution_snapshot",
    }

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("SELECT name FROM sqlite_master WHERE type='table'")
        )
        table_names = {row[0] for row in result.all()}

    assert expected.issubset(table_names)
