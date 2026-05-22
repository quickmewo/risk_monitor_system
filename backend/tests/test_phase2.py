"""
Phase 2 comprehensive tests.
Run: cd backend && python3 -m pytest tests/test_phase2.py -v
"""
import os
import sys
import uuid
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from types import SimpleNamespace

from evaluator.scope_parser import parse_scope
from evaluator.rule_registry import find_rule_for_result
from evaluator.direction_handlers import evaluate_direction
from evaluator.evaluator import EvalResult, evaluate_one
from evaluator.alert_generator import make_dedup_key, generate_alerts
from evaluator.suppressor import apply_suppression
from app.models import AlertEvent


# ===========================================================================
# Helpers
# ===========================================================================

def _make_rule(rule_level, object_type, object_code, metric_code, country,
               rule_status="active", alert_enabled=1,
               aggregation_hierarchy="ALL>app_id>app_id+channel",
               direction="higher_abnormal", p1=0.10, p0=0.25, **kwargs):
    return SimpleNamespace(
        id=kwargs.get("id", 1),
        rule_id=f"RULE_{rule_level.upper()}",
        rule_code=f"RULE_{rule_level.upper()}",
        rule_name=f"Rule {rule_level}",
        rule_level=rule_level,
        rule_status=rule_status,
        alert_enabled=alert_enabled,
        object_type=object_type,
        object_code=object_code,
        metric_code=metric_code,
        country=country,
        analysis_scope_expr="ALL",
        aggregation_hierarchy=aggregation_hierarchy,
        direction=direction,
        p1_threshold=p1,
        p0_threshold=p0,
        threshold_unit="value",
        baseline_type="not_applicable",
        compare_type="fixed_threshold",
    )


def _make_mr(object_type, object_code, metric_code, country,
             aggregation_level="ALL", app_id="ALL", channel="ALL",
             current_value=0.0, baseline_value=None, **kwargs):
    return SimpleNamespace(
        id=kwargs.get("id", 1),
        object_type=object_type,
        object_code=object_code,
        metric_code=metric_code,
        country=country,
        aggregation_level=aggregation_level,
        app_id=app_id,
        channel=channel,
        current_value=current_value,
        baseline_value=baseline_value,
        delta_value=None,
        delta_ratio=None,
        stat_date="2025-05-07",
        granularity="1d",
        scene="ALL",
        os="ALL",
        customer_group="ALL",
    )


def _make_event(**kwargs):
    ev = AlertEvent(
        object_type=kwargs.get("object_type", "feature"),
        object_code=kwargs.get("object_code", "test_obj"),
        metric_code=kwargs.get("metric_code", "psi"),
        stat_date=kwargs.get("stat_date", "2025-05-07"),
        granularity="1d",
        country=kwargs.get("country", "NG"),
        scene="ALL", os="ALL", customer_group="ALL",
        app_id=kwargs.get("app_id", "ALL"),
        channel=kwargs.get("channel", "ALL"),
        aggregation_level=kwargs.get("aggregation_level", "ALL"),
        current_value=kwargs.get("current_value", 0.3),
        level=kwargs.get("level", "P0"),
        rule_id="RULE_TEST",
        rule_code=kwargs.get("rule_code", "TEST_RULE"),
        rule_name="Test Rule",
        threshold_text="P1>=0.10, P0>=0.25",
        reason_text="test",
        status="open",
        dedup_key=str(uuid.uuid4()),
        event_batch_id=kwargs.get("event_batch_id", str(uuid.uuid4())),
    )
    return ev


# ===========================================================================
# 1. scope_parser tests
# ===========================================================================

def test_scope_all():
    assert parse_scope("ALL") == {}


def test_scope_single_dim():
    assert parse_scope("scene=apply") == {"scene": "apply"}


def test_scope_multi_dim():
    assert parse_scope("scene=apply;os=Android") == {"scene": "apply", "os": "Android"}


def test_scope_invalid_dsl():
    with pytest.raises(ValueError):
        parse_scope("scene:apply")


def test_scope_invalid_dim():
    with pytest.raises(ValueError):
        parse_scope("country=NG")


# ===========================================================================
# 2. RuleRegistry tests
# ===========================================================================

def test_registry_global_match():
    rule = _make_rule("global", "feature", "ALL", "psi", "ALL")
    mr = _make_mr("feature", "credit_score", "psi", "NG")
    matched, reason = find_rule_for_result(mr, [rule])
    assert matched is rule
    assert reason == "global"


def test_registry_country_overrides_global():
    global_rule = _make_rule("global", "feature", "ALL", "psi", "ALL", id=1)
    country_rule = _make_rule("country", "feature", "ALL", "psi", "NG", id=2)
    mr = _make_mr("feature", "credit_score", "psi", "NG")
    matched, reason = find_rule_for_result(mr, [global_rule, country_rule])
    assert matched is country_rule
    assert reason == "country"


def test_registry_object_overrides_country():
    country_rule = _make_rule("country", "feature", "ALL", "psi", "NG", id=1)
    object_rule = _make_rule("object", "feature", "credit_score", "psi", "NG", id=2)
    mr = _make_mr("feature", "credit_score", "psi", "NG")
    matched, reason = find_rule_for_result(mr, [country_rule, object_rule])
    assert matched is object_rule
    assert reason == "object"


def test_registry_draft_not_matched():
    rule = _make_rule("global", "feature", "ALL", "psi", "ALL", rule_status="draft")
    mr = _make_mr("feature", "credit_score", "psi", "NG")
    matched, reason = find_rule_for_result(mr, [rule])
    assert matched is None
    assert reason == "no_rule"


def test_registry_disabled_not_matched():
    rule = _make_rule("global", "feature", "ALL", "psi", "ALL", alert_enabled=0)
    mr = _make_mr("feature", "credit_score", "psi", "NG")
    matched, reason = find_rule_for_result(mr, [rule])
    assert matched is None
    assert reason == "no_rule"


def test_registry_no_rule():
    mr = _make_mr("feature", "credit_score", "psi", "NG")
    matched, reason = find_rule_for_result(mr, [])
    assert matched is None
    assert reason == "no_rule"


def test_registry_agg_level_filter():
    # hierarchy only has ALL>app_id, so app_id+channel should NOT match
    rule = _make_rule("global", "feature", "ALL", "psi", "ALL",
                      aggregation_hierarchy="ALL>app_id")
    mr = _make_mr("feature", "credit_score", "psi", "NG",
                  aggregation_level="app_id+channel")
    matched, reason = find_rule_for_result(mr, [rule])
    assert matched is None
    assert reason == "no_rule"


def test_registry_scope_specificity_overrides_wider_rule():
    global_rule = _make_rule("global", "feature", "ALL", "psi", "ALL", id=1)
    scoped_rule = _make_rule("global", "feature", "ALL", "psi", "ALL", id=2)
    scoped_rule.analysis_scope_expr = "scene=apply"
    mr = _make_mr("feature", "credit_score", "psi", "NG")
    mr.scene = "apply"
    matched, reason = find_rule_for_result(mr, [global_rule, scoped_rule])
    assert matched is scoped_rule
    assert reason == "global"


# ===========================================================================
# 3. Evaluator tests
# ===========================================================================

def test_eval_higher_abnormal_p0():
    rule = _make_rule("global", "feature", "ALL", "psi", "ALL",
                      direction="higher_abnormal", p1=0.10, p0=0.25)
    mr = _make_mr("feature", "credit_score", "psi", "NG", current_value=0.30)
    result = evaluate_one(mr, [rule])
    assert result.level == "P0"


def test_eval_higher_abnormal_p1():
    rule = _make_rule("global", "feature", "ALL", "psi", "ALL",
                      direction="higher_abnormal", p1=0.10, p0=0.25)
    mr = _make_mr("feature", "credit_score", "psi", "NG", current_value=0.12)
    result = evaluate_one(mr, [rule])
    assert result.level == "P1"


def test_eval_higher_abnormal_normal():
    rule = _make_rule("global", "feature", "ALL", "psi", "ALL",
                      direction="higher_abnormal", p1=0.10, p0=0.25)
    mr = _make_mr("feature", "credit_score", "psi", "NG", current_value=0.05)
    result = evaluate_one(mr, [rule])
    assert result.level == "normal"


def test_eval_lower_abnormal_p0():
    rule = _make_rule("global", "feature", "ALL", "psi", "ALL",
                      direction="lower_abnormal", p1=0.68, p0=0.62)
    mr = _make_mr("feature", "credit_score", "psi", "NG", current_value=0.60)
    result = evaluate_one(mr, [rule])
    assert result.level == "P0"


def test_eval_lower_abnormal_p1():
    rule = _make_rule("global", "feature", "ALL", "psi", "ALL",
                      direction="lower_abnormal", p1=0.68, p0=0.62)
    mr = _make_mr("feature", "credit_score", "psi", "NG", current_value=0.65)
    result = evaluate_one(mr, [rule])
    assert result.level == "P1"


def test_eval_baseline_increase_abnormal():
    rule = _make_rule("global", "feature", "ALL", "psi", "ALL",
                      direction="baseline_increase_abnormal", p1=0.3, p0=0.6)
    mr = _make_mr("feature", "credit_score", "psi", "NG",
                  current_value=1.5, baseline_value=1.0)
    result = evaluate_one(mr, [rule])
    # delta = 0.5, p1=0.3, p0=0.6 → P1
    assert result.level == "P1"


def test_eval_baseline_decrease_abnormal():
    rule = _make_rule("global", "feature", "ALL", "psi", "ALL",
                      direction="baseline_decrease_abnormal", p1=0.3, p0=0.6)
    mr = _make_mr("feature", "credit_score", "psi", "NG",
                  current_value=0.5, baseline_value=1.0)
    result = evaluate_one(mr, [rule])
    # delta = -0.5, abs decrease = 0.5 >= p1=0.3 → P1
    assert result.level == "P1"


def test_eval_baseline_both_shift_abnormal():
    rule = _make_rule("global", "feature", "ALL", "psi", "ALL",
                      direction="baseline_both_shift_abnormal", p1=0.3, p0=0.6)
    mr = _make_mr("feature", "credit_score", "psi", "NG",
                  current_value=1.5, baseline_value=1.0)
    result = evaluate_one(mr, [rule])
    # abs_delta = 0.5 >= p1=0.3 → P1
    assert result.level == "P1"


def test_eval_display_only():
    rule = _make_rule("global", "feature", "ALL", "psi", "ALL",
                      direction="display_only")
    mr = _make_mr("feature", "credit_score", "psi", "NG", current_value=0.99)
    result = evaluate_one(mr, [rule])
    assert result.level == "display_only"


def test_eval_pending():
    rule = _make_rule("global", "feature", "ALL", "psi", "ALL",
                      direction="pending")
    mr = _make_mr("feature", "credit_score", "psi", "NG", current_value=0.99)
    result = evaluate_one(mr, [rule])
    assert result.level == "pending"


def test_eval_no_rule():
    mr = _make_mr("feature", "credit_score", "psi", "NG", current_value=0.99)
    result = evaluate_one(mr, [])
    assert result.level == "no_rule"


# ===========================================================================
# 4. Alert Generator tests (async, use DB)
# ===========================================================================

def _make_eval_result(level, mr=None, rule=None):
    if mr is None:
        mr = _make_mr("feature", "credit_score", "psi", "NG",
                      current_value=0.30, id=abs(hash(level)) % 10000)
    if rule is None and level in ("P0", "P1"):
        rule = _make_rule("global", "feature", "ALL", "psi", "ALL")
    return EvalResult(
        metric_result_id=mr.id,
        rule=rule,
        match_reason="global" if rule else "no_rule",
        level=level,
        current_value=mr.current_value,
        baseline_value=mr.baseline_value,
        _metric_result=mr,
    )


@pytest.mark.asyncio
async def test_alert_generator_only_p0_p1():
    from app.database import AsyncSessionLocal
    batch_id = str(uuid.uuid4())

    # Build unique metric results per level to avoid dedup collisions
    levels = ["P0", "P1", "normal", "display_only", "pending", "no_rule"]
    eval_results = []
    for i, level in enumerate(levels):
        mr = _make_mr("feature", f"obj_{batch_id[:8]}_{i}", "psi", "NG",
                      current_value=0.30, id=i + 1)
        rule = _make_rule("global", "feature", "ALL", "psi", "ALL") if level in ("P0", "P1") else None
        er = EvalResult(
            metric_result_id=mr.id,
            rule=rule,
            match_reason="global" if rule else "no_rule",
            level=level,
            current_value=mr.current_value,
            baseline_value=mr.baseline_value,
            _metric_result=mr,
        )
        eval_results.append(er)

    async with AsyncSessionLocal() as session:
        created = await generate_alerts(eval_results, session, batch_id)
        await session.commit()

    assert len(created) == 2
    assert all(e.level in ("P0", "P1") for e in created)


@pytest.mark.asyncio
async def test_alert_generator_dedup():
    from app.database import AsyncSessionLocal
    batch_id = str(uuid.uuid4())
    suffix = batch_id[:8]

    mr = _make_mr("feature", f"dedup_obj_{suffix}", "psi", "NG",
                  current_value=0.30, id=42)
    rule = _make_rule("global", "feature", "ALL", "psi", "ALL")
    er = EvalResult(
        metric_result_id=mr.id,
        rule=rule,
        match_reason="global",
        level="P0",
        current_value=mr.current_value,
        baseline_value=mr.baseline_value,
        _metric_result=mr,
    )

    async with AsyncSessionLocal() as session:
        first = await generate_alerts([er], session, batch_id)
        await session.commit()

    async with AsyncSessionLocal() as session:
        second = await generate_alerts([er], session, batch_id + "_2")
        await session.commit()

    assert len(first) == 1
    assert len(second) == 0


@pytest.mark.asyncio
async def test_alert_generator_dedup_key_stable():
    suffix = str(uuid.uuid4())[:8]
    mr = _make_mr("feature", f"stable_obj_{suffix}", "psi", "NG",
                  current_value=0.30, id=99)
    rule_code = "RULE_GLOBAL"
    key1 = make_dedup_key(mr, rule_code)
    key2 = make_dedup_key(mr, rule_code)
    assert key1 == key2
    assert len(key1) == 32


# ===========================================================================
# 5. Suppressor tests (async, use DB)
# ===========================================================================

@pytest.mark.asyncio
async def test_suppressor_parent_p0_suppresses_child_p1():
    from app.database import AsyncSessionLocal
    batch_id = str(uuid.uuid4())
    async with AsyncSessionLocal() as session:
        parent = _make_event(aggregation_level="ALL", level="P0",
                             app_id="ALL", event_batch_id=batch_id)
        child = _make_event(aggregation_level="app_id", level="P1",
                            app_id="app_174", event_batch_id=batch_id)
        session.add(parent)
        session.add(child)
        await session.flush()
        await apply_suppression([parent, child], session)

    assert child.suppressed_by_event_id == parent.id


@pytest.mark.asyncio
async def test_suppressor_parent_p0_suppresses_child_p0():
    from app.database import AsyncSessionLocal
    batch_id = str(uuid.uuid4())
    async with AsyncSessionLocal() as session:
        parent = _make_event(aggregation_level="ALL", level="P0",
                             app_id="ALL", event_batch_id=batch_id)
        child = _make_event(aggregation_level="app_id", level="P0",
                            app_id="app_174", event_batch_id=batch_id)
        session.add(parent)
        session.add(child)
        await session.flush()
        await apply_suppression([parent, child], session)

    assert child.suppressed_by_event_id == parent.id


@pytest.mark.asyncio
async def test_suppressor_parent_p1_suppresses_child_p1():
    from app.database import AsyncSessionLocal
    batch_id = str(uuid.uuid4())
    async with AsyncSessionLocal() as session:
        parent = _make_event(aggregation_level="ALL", level="P1",
                             app_id="ALL", event_batch_id=batch_id)
        child = _make_event(aggregation_level="app_id", level="P1",
                            app_id="app_174", event_batch_id=batch_id)
        session.add(parent)
        session.add(child)
        await session.flush()
        await apply_suppression([parent, child], session)

    assert child.suppressed_by_event_id == parent.id


@pytest.mark.asyncio
async def test_suppressor_parent_p1_does_not_suppress_child_p0():
    from app.database import AsyncSessionLocal
    batch_id = str(uuid.uuid4())
    async with AsyncSessionLocal() as session:
        parent = _make_event(aggregation_level="ALL", level="P1",
                             app_id="ALL", event_batch_id=batch_id)
        child = _make_event(aggregation_level="app_id", level="P0",
                            app_id="app_174", event_batch_id=batch_id)
        session.add(parent)
        session.add(child)
        await session.flush()
        await apply_suppression([parent, child], session)

    assert child.suppressed_by_event_id is None
    assert parent.independent_child_note is not None


@pytest.mark.asyncio
async def test_suppressor_independent_child_note():
    from app.database import AsyncSessionLocal
    batch_id = str(uuid.uuid4())
    async with AsyncSessionLocal() as session:
        parent = _make_event(aggregation_level="ALL", level="P1",
                             app_id="ALL", event_batch_id=batch_id)
        child = _make_event(aggregation_level="app_id", level="P0",
                            app_id="app_174", event_batch_id=batch_id)
        session.add(parent)
        session.add(child)
        await session.flush()
        await apply_suppression([parent, child], session)

    assert parent.independent_child_note is not None
    assert len(parent.independent_child_note) > 0


@pytest.mark.asyncio
async def test_suppressor_channel_child_matches_by_app_id():
    from app.database import AsyncSessionLocal
    batch_id = str(uuid.uuid4())
    async with AsyncSessionLocal() as session:
        parent = _make_event(aggregation_level="app_id", level="P0",
                             app_id="app_174", event_batch_id=batch_id)
        child_match = _make_event(aggregation_level="app_id+channel", level="P1",
                                  app_id="app_174", channel="GG",
                                  event_batch_id=batch_id)
        child_no_match = _make_event(aggregation_level="app_id+channel", level="P1",
                                     app_id="app_999", channel="GG",
                                     event_batch_id=batch_id)
        session.add(parent)
        session.add(child_match)
        session.add(child_no_match)
        await session.flush()
        await apply_suppression([parent, child_match, child_no_match], session)

    assert child_match.suppressed_by_event_id == parent.id
    assert child_no_match.suppressed_by_event_id is None
