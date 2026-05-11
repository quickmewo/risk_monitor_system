import os
import sys

import pytest
from sqlalchemy import delete, func, select

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import AsyncSessionLocal  # noqa: E402
from app.models import AlertEvent, AlertRuleConfig, MetricResult  # noqa: E402
from evaluator.run_batch import run_batch  # noqa: E402
from seed.calculate_feature_missing_rate_metrics import (  # noqa: E402
    BASELINE_CODE,
    GRANULARITY,
    METRIC_CODE,
    OBJECT_CODES,
    STAT_DATE,
    calculate_feature_missing_rate_metrics,
)
from seed.calculate_feature_psi_metrics import BASELINE_CODE as PSI_BASELINE_CODE  # noqa: E402


def _target_metric_filters():
    return (
        MetricResult.object_type == "feature",
        MetricResult.object_code.in_(OBJECT_CODES),
        MetricResult.metric_code == METRIC_CODE,
        MetricResult.stat_date == STAT_DATE,
        MetricResult.granularity == GRANULARITY,
        MetricResult.baseline_code == BASELINE_CODE,
    )


def _target_event_filters():
    return (
        AlertEvent.object_type == "feature",
        AlertEvent.object_code.in_(OBJECT_CODES),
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
async def test_feature_missing_rate_metric_to_alert_event_flow():
    async with AsyncSessionLocal() as session:
        await session.execute(delete(AlertEvent).where(*_target_event_filters()))
        await session.commit()

        rule_r = await session.execute(
            select(AlertRuleConfig).where(AlertRuleConfig.rule_code == "GLOBAL_FEATURE_MISSING_RATE")
        )
        rule = rule_r.scalar_one()
        assert rule.rule_name == "特征_缺失率"
        assert rule.baseline_type == "last_1d"
        assert rule.p1_threshold == 0.9
        assert rule.p0_threshold == 0.95
        assert rule.rule_status == "active"
        assert rule.alert_enabled == 1

        psi_count_before_r = await session.execute(
            select(func.count()).select_from(MetricResult).where(
                MetricResult.object_type == "feature",
                MetricResult.object_code.in_(OBJECT_CODES),
                MetricResult.metric_code == "psi",
                MetricResult.stat_date == STAT_DATE,
                MetricResult.granularity == "1w",
                MetricResult.baseline_code == PSI_BASELINE_CODE,
            )
        )
        psi_count_before = psi_count_before_r.scalar_one()

        first = await calculate_feature_missing_rate_metrics(session)
        first_total_r = await session.execute(select(func.count()).select_from(MetricResult).where(*_target_metric_filters()))
        first_total = first_total_r.scalar_one()
        second = await calculate_feature_missing_rate_metrics(session)
        second_total_r = await session.execute(select(func.count()).select_from(MetricResult).where(*_target_metric_filters()))
        second_total = second_total_r.scalar_one()
        assert first["inserted"] == 156
        assert second["inserted"] == 156
        assert first_total == 156
        assert second_total == 156

        summary = await run_batch(STAT_DATE, session, granularity=GRANULARITY)
        assert summary["granularity"] == "1d"
        assert summary["alerts_created"] > 0
        assert summary["eval_counts"]["P0"] > 0
        assert summary["eval_counts"]["P1"] > 0

        p0_age = await _event(session, "age", "approval", "Android", "new", "app_175", "GG")
        assert p0_age is not None
        assert p0_age.level == "P0"
        p0_age_metric = await _metric(session, "age", "approval", "Android", "new", "app_175", "GG")
        assert p0_age_metric.current_value == 0.96

        p0_score = await _event(session, "credit_score", "pre_credit", "Android", "repeat", "app_176", "TT")
        assert p0_score is not None
        assert p0_score.level == "P0"

        p1_age = await _event(session, "age", "credit", "iOS", "repeat", "app_174", "FB")
        assert p1_age is not None
        assert p1_age.level == "P1"
        p1_age_metric = await _metric(session, "age", "credit", "iOS", "repeat", "app_174", "FB")
        assert p1_age_metric.current_value == 0.92

        p1_score = await _event(session, "credit_score", "approval", "iOS", "old", "app_175", "FB")
        assert p1_score is not None
        assert p1_score.level == "P1"

        normal_age = await _event(session, "age", "approval", "iOS", "old", "app_174", "FB")
        assert normal_age is None
        normal_age_metric = await _metric(session, "age", "approval", "iOS", "old", "app_174", "FB")
        assert normal_age_metric.current_value == 0.12

        normal_score = await _event(session, "credit_score", "credit", "Android", "old", "app_175", "GG")
        assert normal_score is None
        normal_score_metric = await _metric(session, "credit_score", "credit", "Android", "old", "app_175", "GG")
        assert normal_score_metric.current_value == 0.08

        events_r = await session.execute(select(AlertEvent).where(*_target_event_filters()))
        events = events_r.scalars().all()
        assert events
        assert {event.granularity for event in events} == {"1d"}
        assert all(event.object_code != "test_obj" for event in events)

        psi_count_after_r = await session.execute(
            select(func.count()).select_from(MetricResult).where(
                MetricResult.object_type == "feature",
                MetricResult.object_code.in_(OBJECT_CODES),
                MetricResult.metric_code == "psi",
                MetricResult.stat_date == STAT_DATE,
                MetricResult.granularity == "1w",
                MetricResult.baseline_code == PSI_BASELINE_CODE,
            )
        )
        assert psi_count_after_r.scalar_one() == psi_count_before
