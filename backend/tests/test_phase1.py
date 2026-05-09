"""
Phase 1 comprehensive tests.
Run: cd backend && python3 -m pytest tests/test_phase1.py -v
"""
import os
import sys
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from seed.validators import validate_aggregation_level, validate_aggregation_hierarchy
from seed.rule_importer import (
    validate_l1, validate_l2, validate_l3, ImportReport,
)


# ===========================================================================
# Aggregation level validator tests
# ===========================================================================

def test_agg_level_all_valid():
    ok, msg = validate_aggregation_level("ALL", "ALL", "ALL")
    assert ok, msg


def test_agg_level_all_invalid_app_id():
    ok, msg = validate_aggregation_level("ALL", "app_174", "ALL")
    assert not ok
    assert "app_id" in msg


def test_agg_level_all_invalid_channel():
    ok, msg = validate_aggregation_level("ALL", "ALL", "GG")
    assert not ok
    assert "channel" in msg


def test_agg_level_app_id_valid():
    ok, msg = validate_aggregation_level("app_id", "app_174", "ALL")
    assert ok, msg


def test_agg_level_app_id_channel_not_all():
    """app_id level with channel != ALL should fail."""
    ok, msg = validate_aggregation_level("app_id", "app_174", "GG")
    assert not ok
    assert "channel" in msg


def test_agg_level_app_id_channel_app_id_is_all():
    """app_id+channel level with app_id=ALL should fail."""
    ok, msg = validate_aggregation_level("app_id+channel", "ALL", "GG")
    assert not ok
    assert "app_id" in msg


def test_agg_level_app_id_channel_valid():
    ok, msg = validate_aggregation_level("app_id+channel", "app_174", "GG")
    assert ok, msg


# ===========================================================================
# Aggregation hierarchy validator tests
# ===========================================================================

def test_hierarchy_all_valid():
    ok, msg = validate_aggregation_hierarchy("ALL")
    assert ok, msg


def test_hierarchy_all_app_id_valid():
    ok, msg = validate_aggregation_hierarchy("ALL>app_id")
    assert ok, msg


def test_hierarchy_full_valid():
    ok, msg = validate_aggregation_hierarchy("ALL>app_id>app_id+channel")
    assert ok, msg


def test_hierarchy_standalone_channel_rejected():
    ok, msg = validate_aggregation_hierarchy("ALL>channel")
    assert not ok


def test_hierarchy_invalid_string_rejected():
    ok, msg = validate_aggregation_hierarchy("country>app_id")
    assert not ok


# ===========================================================================
# L1 validation tests
# ===========================================================================

def _base_row(**overrides):
    """Return a minimal valid row dict."""
    row = {
        "rule_code": "TEST_RULE",
        "rule_level": "global",
        "rule_name": "Test Rule",
        "country": "ALL",
        "object_type": "feature",
        "object_code": "ALL",
        "metric_code": "psi",
        "direction": "higher_abnormal",
        "compare_type": "fixed_threshold",
        "baseline_type": "not_applicable",
        "alert_enabled": "1",
        "rule_status": "active",
        "p1_threshold": "0.10",
        "p0_threshold": "0.25",
        "aggregation_hierarchy": "ALL>app_id",
    }
    row.update(overrides)
    return row


def test_l1_missing_required_field():
    report = ImportReport()
    row = _base_row(rule_name="")
    result = validate_l1(row, 1, report)
    assert not result
    assert report.rejected == 1
    assert any("rule_name" in e["message"] for e in report.errors)


def test_l1_invalid_rule_level():
    report = ImportReport()
    row = _base_row(rule_level="regional")
    result = validate_l1(row, 1, report)
    assert not result
    assert report.rejected == 1


def test_l1_global_with_country():
    """global rule must have country=ALL."""
    report = ImportReport()
    row = _base_row(rule_level="global", country="NG")
    result = validate_l1(row, 1, report)
    assert not result
    assert report.rejected == 1


def test_l1_country_rule_with_object_code():
    """country rule must have object_code=ALL."""
    report = ImportReport()
    row = _base_row(rule_level="country", country="NG", object_code="credit_score")
    result = validate_l1(row, 1, report)
    assert not result
    assert report.rejected == 1


def test_l1_object_rule_without_object_code():
    """object rule must have object_code!=ALL."""
    report = ImportReport()
    row = _base_row(rule_level="object", country="NG", object_code="ALL")
    result = validate_l1(row, 1, report)
    assert not result
    assert report.rejected == 1


def test_l1_invalid_direction():
    report = ImportReport()
    row = _base_row(direction="sideways")
    result = validate_l1(row, 1, report)
    assert not result
    assert report.rejected == 1


def test_l1_invalid_aggregation_hierarchy():
    report = ImportReport()
    row = _base_row(aggregation_hierarchy="ALL>channel")
    result = validate_l1(row, 1, report)
    assert not result
    assert report.rejected == 1


# ===========================================================================
# L2 validation tests
# ===========================================================================

def test_l2_display_only_no_thresholds_ok():
    report = ImportReport()
    row = _base_row(direction="display_only", p1_threshold="", p0_threshold="")
    result = validate_l2(row, 1, report)
    assert result
    assert len(report.warnings) == 0


def test_l2_pending_no_thresholds_ok():
    report = ImportReport()
    row = _base_row(direction="pending", p1_threshold="", p0_threshold="")
    result = validate_l2(row, 1, report)
    assert result
    assert len(report.warnings) == 0


def test_l2_higher_abnormal_missing_threshold():
    report = ImportReport()
    row = _base_row(direction="higher_abnormal", p1_threshold="", p0_threshold="")
    result = validate_l2(row, 1, report)
    assert not result
    assert len(report.warnings) >= 1


def test_l2_higher_abnormal_p0_less_than_p1():
    """higher_abnormal: p0 must be > p1."""
    report = ImportReport()
    row = _base_row(direction="higher_abnormal", p1_threshold="0.30", p0_threshold="0.10")
    result = validate_l2(row, 1, report)
    assert not result
    assert len(report.warnings) >= 1


def test_l2_lower_abnormal_p0_greater_than_p1():
    """lower_abnormal: p0 must be < p1."""
    report = ImportReport()
    row = _base_row(direction="lower_abnormal", p1_threshold="0.65", p0_threshold="0.70")
    result = validate_l2(row, 1, report)
    assert not result
    assert len(report.warnings) >= 1


def test_l2_fixed_threshold_wrong_baseline_type():
    """fixed_threshold must have baseline_type=not_applicable."""
    report = ImportReport()
    row = _base_row(compare_type="fixed_threshold", baseline_type="last_7d_avg")
    result = validate_l2(row, 1, report)
    assert not result
    assert len(report.warnings) >= 1


def test_l2_historical_baseline_wrong_baseline_type():
    """historical_baseline must have baseline_type in {last_7d_avg, ...}."""
    report = ImportReport()
    row = _base_row(
        direction="baseline_both_shift_abnormal",
        compare_type="historical_baseline",
        baseline_type="not_applicable",
        p1_threshold="0.20",
        p0_threshold="0.40",
    )
    result = validate_l2(row, 1, report)
    assert not result
    assert len(report.warnings) >= 1


# ===========================================================================
# L3 validation tests
# ===========================================================================

def test_l3_duplicate_rule_code():
    report = ImportReport()
    rows = [
        {"row_num": 1, **_base_row(rule_code="DUP_RULE", analysis_scope_expr="ALL")},
        {"row_num": 2, **_base_row(rule_code="DUP_RULE", analysis_scope_expr="ALL")},
    ]
    valid = validate_l3(rows, report)
    assert len(valid) == 1
    assert len(report.warnings) >= 1


def test_l3_duplicate_composite_key():
    report = ImportReport()
    rows = [
        {"row_num": 1, **_base_row(rule_code="RULE_A", analysis_scope_expr="ALL")},
        {"row_num": 2, **_base_row(rule_code="RULE_B", analysis_scope_expr="ALL")},
    ]
    valid = validate_l3(rows, report)
    assert len(valid) == 1
    assert len(report.warnings) >= 1


# ===========================================================================
# Async DB tests (require seed to have run via conftest)
# ===========================================================================

@pytest.mark.asyncio
async def test_seed_monitor_objects_exist():
    from sqlalchemy import select, func
    from app.database import AsyncSessionLocal
    from app.models import MonitorObject
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(func.count()).select_from(MonitorObject))
        count = result.scalar()
    assert count >= 10, f"Expected >= 10 monitor_object rows, got {count}"


@pytest.mark.asyncio
async def test_seed_rules_exist():
    from sqlalchemy import select, func
    from app.database import AsyncSessionLocal
    from app.models import AlertRuleConfig
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(func.count()).select_from(AlertRuleConfig))
        count = result.scalar()
    assert count >= 13, f"Expected >= 13 alert_rule_config rows, got {count}"


@pytest.mark.asyncio
async def test_seed_metric_results_exist():
    from sqlalchemy import select, func
    from app.database import AsyncSessionLocal
    from app.models import MetricResult
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(func.count()).select_from(MetricResult))
        count = result.scalar()
    assert count >= 15, f"Expected >= 15 metric_result rows, got {count}"


@pytest.mark.asyncio
async def test_seed_metric_result_chart_json_exists():
    from sqlalchemy import select, func
    from app.database import AsyncSessionLocal
    from app.models import MetricResult
    async with AsyncSessionLocal() as session:
        distribution = await session.execute(
            select(func.count()).select_from(MetricResult).where(MetricResult.extra_json.like("%distribution%"))
        )
        group_compare = await session.execute(
            select(func.count()).select_from(MetricResult).where(MetricResult.extra_json.like("%group_compare%"))
        )
        score_distribution = await session.execute(
            select(func.count()).select_from(MetricResult).where(MetricResult.extra_json.like("%score_distribution%"))
        )
    assert (distribution.scalar() or 0) > 0
    assert (group_compare.scalar() or 0) > 0
    assert (score_distribution.scalar() or 0) > 0


@pytest.mark.asyncio
async def test_seed_aggregation_level_constraints():
    from sqlalchemy import select
    from app.database import AsyncSessionLocal
    from app.models import MetricResult
    from seed.validators import validate_aggregation_level
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(MetricResult))
        rows = result.scalars().all()
    for row in rows:
        ok, msg = validate_aggregation_level(row.aggregation_level, row.app_id, row.channel)
        assert ok, f"Row id={row.id} {row.object_code}/{row.metric_code}: {msg}"


@pytest.mark.asyncio
async def test_seed_mock_labels():
    from sqlalchemy import select
    from app.database import AsyncSessionLocal
    from app.models import AlertRuleConfig
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(AlertRuleConfig))
        rows = result.scalars().all()
    for row in rows:
        remark = row.remark or ""
        assert ("MOCK" in remark or "demo" in remark or "pending" in remark), (
            f"Rule {row.rule_code} remark does not contain MOCK/demo/pending: {remark!r}"
        )


@pytest.mark.asyncio
async def test_seed_display_only_rules_exist():
    from sqlalchemy import select
    from app.database import AsyncSessionLocal
    from app.models import AlertRuleConfig
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(AlertRuleConfig).where(AlertRuleConfig.direction == "display_only")
        )
        rows = result.scalars().all()
    assert len(rows) >= 3, f"Expected >= 3 display_only rules, got {len(rows)}"


@pytest.mark.asyncio
async def test_seed_pending_rules_exist():
    from sqlalchemy import select, or_
    from app.database import AsyncSessionLocal
    from app.models import AlertRuleConfig
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(AlertRuleConfig).where(
                or_(
                    AlertRuleConfig.direction == "pending",
                    AlertRuleConfig.rule_status == "draft",
                )
            )
        )
        rows = result.scalars().all()
    assert len(rows) >= 1, f"Expected >= 1 pending/draft rule, got {len(rows)}"
