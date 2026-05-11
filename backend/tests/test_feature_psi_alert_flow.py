import os
import sys

import pytest
from sqlalchemy import delete, func, select

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import AsyncSessionLocal  # noqa: E402
from app.models import AlertEvent, AlertRuleConfig, MetricResult  # noqa: E402
from evaluator.run_batch import run_batch  # noqa: E402
from seed.calculate_feature_psi_metrics import (  # noqa: E402
    BASELINE_CODE,
    GRANULARITY,
    METRIC_CODE,
    STAT_DATE,
    calculate_feature_psi_metrics,
)
from seed.seed_feature_distribution import seed_feature_distribution  # noqa: E402


def _target_metric_filters():
    return (
        MetricResult.object_type == "feature",
        MetricResult.object_code.in_(["age", "credit_score"]),
        MetricResult.metric_code == METRIC_CODE,
        MetricResult.stat_date == STAT_DATE,
        MetricResult.granularity == GRANULARITY,
        MetricResult.baseline_code == BASELINE_CODE,
    )


def _target_event_filters():
    return (
        AlertEvent.object_type == "feature",
        AlertEvent.object_code.in_(["age", "credit_score"]),
        AlertEvent.metric_code == METRIC_CODE,
        AlertEvent.stat_date == STAT_DATE,
        AlertEvent.granularity == GRANULARITY,
    )


async def _metric(session, object_code, scene, os_name, customer_group, app_id, channel):
    result = await session.execute(
        select(MetricResult).where(
            *_target_metric_filters(),
            MetricResult.object_code == object_code,
            MetricResult.scene == scene,
            MetricResult.os == os_name,
            MetricResult.customer_group == customer_group,
            MetricResult.app_id == app_id,
            MetricResult.channel == channel,
        )
    )
    return result.scalar_one()


async def _event(session, object_code, scene, os_name, customer_group, app_id, channel):
    result = await session.execute(
        select(AlertEvent).where(
            *_target_event_filters(),
            AlertEvent.object_code == object_code,
            AlertEvent.scene == scene,
            AlertEvent.os == os_name,
            AlertEvent.customer_group == customer_group,
            AlertEvent.app_id == app_id,
            AlertEvent.channel == channel,
        )
    )
    return result.scalar_one_or_none()


@pytest.mark.asyncio
async def test_feature_psi_distribution_to_alert_event_flow():
    async with AsyncSessionLocal() as session:
        await session.execute(delete(AlertEvent).where(*_target_event_filters()))
        await session.commit()

        rule_r = await session.execute(
            select(AlertRuleConfig).where(AlertRuleConfig.rule_code == "GLOBAL_FEATURE_PSI")
        )
        rule = rule_r.scalar_one()
        assert rule.rule_name == "特征_PSI"
        assert rule.rule_level == "global"
        assert rule.object_code == "ALL"
        assert rule.metric_code == "psi"
        assert rule.direction == "higher_abnormal"
        assert rule.compare_type == "fixed_threshold"
        assert rule.baseline_type == "last_two_natural_weeks"
        assert rule.p1_threshold == 0.2
        assert rule.p0_threshold == 0.3
        assert rule.rule_status == "active"
        assert rule.alert_enabled == 1

        override_r = await session.execute(
            select(AlertRuleConfig).where(AlertRuleConfig.rule_code == "CREDIT_SCORE_PSI_OVERRIDE")
        )
        override = override_r.scalar_one()
        assert override.rule_status == "disabled"

        await seed_feature_distribution(session)
        calc_result = await calculate_feature_psi_metrics(session)
        assert calc_result["inserted"] == 156

        metric_count_r = await session.execute(select(func.count()).select_from(MetricResult).where(*_target_metric_filters()))
        assert metric_count_r.scalar_one() == 156

        summary = await run_batch(STAT_DATE, session, granularity=GRANULARITY)
        assert summary["granularity"] == "1w"
        assert summary["alerts_created"] > 0
        assert summary["eval_counts"]["P0"] > 0
        assert summary["eval_counts"]["P1"] > 0

        events_r = await session.execute(select(AlertEvent).where(*_target_event_filters()))
        events = events_r.scalars().all()
        assert events
        assert {event.granularity for event in events} == {"1w"}
        assert {event.level for event in events} == {"P0", "P1"}
        assert all(event.object_code != "test_obj" for event in events)
        assert all("PSI" in event.rule_name or event.metric_code == "psi" for event in events)
        assert all("P1≥0.2value" in event.threshold_text for event in events)
        assert all("P0≥0.3value" in event.threshold_text for event in events)

        level_counts = {level: 0 for level in ("P0", "P1")}
        for event in events:
            level_counts[event.level] += 1
        assert level_counts["P0"] >= 5
        assert level_counts["P1"] >= 2

        strong = await _event(session, "age", "approval", "iOS", "old", "app_174", "FB")
        assert strong is not None
        assert strong.level == "P0"
        strong_metric = await _metric(session, "age", "approval", "iOS", "old", "app_174", "FB")
        assert strong_metric.current_value > 0.3

        medium = await _event(session, "age", "approval", "Android", "new", "app_175", "GG")
        assert medium is not None
        assert medium.level == "P1"
        medium_metric = await _metric(session, "age", "approval", "Android", "new", "app_175", "GG")
        assert 0.2 < medium_metric.current_value <= 0.3

        light = await _event(session, "age", "credit", "iOS", "repeat", "app_176", "FB")
        assert light is None
        light_metric = await _metric(session, "age", "credit", "iOS", "repeat", "app_176", "FB")
        assert light_metric.current_value < 0.2

        parent = await _event(session, "age", "approval", "iOS", "old", "app_174", "ALL")
        assert parent is not None
        assert parent.level == "P0"
        for channel in ("FB", "GG", "TT"):
            child = await _event(session, "age", "approval", "iOS", "old", "app_174", channel)
            assert child is not None
            assert child.suppressed_by_event_id == parent.id

        channel_parent_r = await session.execute(
            select(AlertEvent).where(
                *_target_event_filters(),
                AlertEvent.scene == "credit",
                AlertEvent.os == "Android",
                AlertEvent.customer_group == "old",
                AlertEvent.app_id == "ALL",
                AlertEvent.channel == "GG",
            )
        )
        assert channel_parent_r.scalar_one_or_none() is None
