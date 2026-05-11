import json
import os
import sys

import pytest
from sqlalchemy import func, select

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import AsyncSessionLocal  # noqa: E402
from app.models import AlertEvent, MetricResult  # noqa: E402
from seed.calculate_feature_psi_metrics import (  # noqa: E402
    BASELINE_CODE,
    GRANULARITY,
    METRIC_CODE,
    STAT_DATE,
    calculate_feature_psi_metrics,
)
from seed.seed_feature_distribution import seed_feature_distribution  # noqa: E402


async def _count_rows(session, model) -> int:
    result = await session.execute(select(func.count()).select_from(model))
    return result.scalar() or 0


def _target_metric_where():
    return (
        MetricResult.object_type == "feature",
        MetricResult.object_code.in_(["age", "credit_score"]),
        MetricResult.metric_code == METRIC_CODE,
        MetricResult.stat_date == STAT_DATE,
        MetricResult.granularity == GRANULARITY,
        MetricResult.baseline_code == BASELINE_CODE,
    )


async def _get_metric(session, object_code, scene, os_name, customer_group, app_id, channel):
    result = await session.execute(
        select(MetricResult).where(
            *_target_metric_where(),
            MetricResult.object_code == object_code,
            MetricResult.scene == scene,
            MetricResult.os == os_name,
            MetricResult.customer_group == customer_group,
            MetricResult.app_id == app_id,
            MetricResult.channel == channel,
        )
    )
    return result.scalar_one()


@pytest.mark.asyncio
async def test_calculate_feature_psi_metrics_writes_expected_metric_results():
    async with AsyncSessionLocal() as session:
        await seed_feature_distribution(session)
        result = await calculate_feature_psi_metrics(session)

    assert result["inserted"] == 156
    assert result["warnings"] == []

    async with AsyncSessionLocal() as session:
        metrics_r = await session.execute(select(MetricResult).where(*_target_metric_where()))
        metrics = metrics_r.scalars().all()

    assert len(metrics) == 156
    assert {row.object_code for row in metrics} == {"age", "credit_score"}
    assert {row.metric_code for row in metrics} == {"psi"}
    assert {row.granularity for row in metrics} == {"1w"}
    assert {row.aggregation_level for row in metrics} == {"ALL", "app_id", "app_id+channel"}
    assert {(row.scene, row.os, row.customer_group) for row in metrics} == {
        ("approval", "iOS", "old"),
        ("approval", "Android", "new"),
        ("credit", "iOS", "repeat"),
        ("credit", "Android", "old"),
        ("pre_credit", "iOS", "new"),
        ("pre_credit", "Android", "repeat"),
    }
    assert all(row.current_value is not None and row.current_value >= 0 for row in metrics)
    assert all(row.baseline_value is None for row in metrics)
    assert all(row.delta_value == row.current_value for row in metrics)


@pytest.mark.asyncio
async def test_feature_psi_metric_extra_json_contains_distribution_payload():
    async with AsyncSessionLocal() as session:
        await seed_feature_distribution(session)
        await calculate_feature_psi_metrics(session)
        metric = await _get_metric(
            session,
            "age",
            "approval",
            "iOS",
            "old",
            "app_174",
            "FB",
        )

    payload = json.loads(metric.extra_json)
    assert payload["metric_source"] == "feature_distribution_snapshot"
    assert payload["window_type"] == "natural_week"
    assert payload["baseline_window"] == {"start": "2025-04-21", "end": "2025-04-27"}
    assert payload["current_window"] == {"start": "2025-04-28", "end": "2025-05-04"}
    assert payload["calculation"]["method"] == "psi"
    assert payload["calculation"]["epsilon"] == 1e-6
    assert len(payload["distribution"]) == 5
    first_bin = payload["distribution"][0]
    assert first_bin["bin_index"] == 0
    assert first_bin["bin_label"] == "18-24"
    assert "baseline_pct" in first_bin
    assert "current_pct" in first_bin
    assert "psi_component" in first_bin


@pytest.mark.asyncio
async def test_feature_psi_drift_ordering_examples():
    async with AsyncSessionLocal() as session:
        await seed_feature_distribution(session)
        await calculate_feature_psi_metrics(session)

        age_strong_fb = await _get_metric(session, "age", "approval", "iOS", "old", "app_174", "FB")
        age_strong_gg = await _get_metric(session, "age", "approval", "iOS", "old", "app_174", "GG")
        age_strong_tt = await _get_metric(session, "age", "approval", "iOS", "old", "app_174", "TT")
        age_strong_app = await _get_metric(session, "age", "approval", "iOS", "old", "app_174", "ALL")
        age_medium = await _get_metric(session, "age", "approval", "Android", "new", "app_175", "GG")
        age_light = await _get_metric(session, "age", "credit", "iOS", "repeat", "app_176", "FB")

        credit_strong = await _get_metric(session, "credit_score", "credit", "Android", "old", "app_175", "GG")
        credit_medium = await _get_metric(session, "credit_score", "pre_credit", "iOS", "new", "app_176", "TT")
        credit_light = await _get_metric(session, "credit_score", "approval", "iOS", "old", "app_174", "GG")

    strong_values = [
        age_strong_fb.current_value,
        age_strong_gg.current_value,
        age_strong_tt.current_value,
        age_strong_app.current_value,
    ]
    assert min(strong_values) > age_medium.current_value > age_light.current_value
    assert credit_strong.current_value > credit_medium.current_value > credit_light.current_value


@pytest.mark.asyncio
async def test_calculate_feature_psi_metrics_is_idempotent_and_does_not_write_alert_event():
    async with AsyncSessionLocal() as session:
        await seed_feature_distribution(session)
        alert_before = await _count_rows(session, AlertEvent)
        first = await calculate_feature_psi_metrics(session)
        first_total_r = await session.execute(select(func.count()).select_from(MetricResult).where(*_target_metric_where()))
        first_total = first_total_r.scalar() or 0
        second = await calculate_feature_psi_metrics(session)
        second_total_r = await session.execute(select(func.count()).select_from(MetricResult).where(*_target_metric_where()))
        second_total = second_total_r.scalar() or 0
        alert_after = await _count_rows(session, AlertEvent)

    assert first["inserted"] == 156
    assert second["inserted"] == 156
    assert first_total == 156
    assert second_total == 156
    assert alert_after == alert_before
