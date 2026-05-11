"""
Seed script for Phase 1 mock data.
Idempotent: safe to run multiple times.
Usage: cd backend && python3 seed/seed_data.py
"""
import asyncio
import json
import os
import sys
from datetime import date, timedelta

# Ensure backend/ is on the path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text
from app.database import engine, AsyncSessionLocal, Base
from app.models import MonitorObject, AlertRuleConfig, MetricResult

STAT_DATE = "2025-05-07"
EXTRA_JSON = json.dumps({"data_source": "mock", "pending_confirmation": True})

TREND_START_DATE = "2025-04-08"

FEATURE_DISTRIBUTION = {
    "xAxis": ["460", "490", "515", "535", "550", "562", "572", "582", "591", "600", "609", "618", "628", "640", "654", "668", "685", "705", "730", "760"],
    "current": [0.5, 0.8, 1.0, 1.9, 3.3, 4.9, 6.2, 7.4, 7.9, 8.2, 8.4, 8.1, 7.6, 7.0, 6.2, 5.4, 4.5, 3.6, 2.8, 2.1],
    "baseline": [0.6, 0.9, 1.5, 2.8, 4.5, 5.8, 7.2, 7.8, 8.1, 8.4, 8.0, 7.2, 6.5, 5.6, 4.8, 3.9, 3.1, 2.3, 1.6, 1.0],
    "unit": "%",
}

RULE_GROUP_COMPARE = {
    "xAxis": ["G1", "G2", "G3", "G4"],
    "baseline": [6.5, 8.0, 4.2, 9.5],
    "current": [24.0, 38.0, 15.1, 41.0],
    "unit": "%",
}

MODEL_SCORE_DISTRIBUTION = {
    "xAxis": ["300-350", "350-400", "400-450", "450-500", "500-550", "550-600", "600-650", "650-700", "700-750"],
    "baseline": [1.0, 2.5, 5.8, 9.6, 16.0, 22.5, 20.0, 14.0, 8.6],
    "current": [1.5, 3.2, 7.1, 12.3, 18.0, 24.0, 18.5, 10.2, 5.2],
    "unit": "%",
}


def _extra(**chart_payload):
    payload = {"data_source": "mock", "pending_confirmation": True}
    payload.update(chart_payload)
    return json.dumps(payload)

# ---------------------------------------------------------------------------
# Monitor objects
# ---------------------------------------------------------------------------
MONITOR_OBJECTS = [
    # (object_code, object_type, country, description)
    ("credit_score",          "feature",     "NG",  "信用评分特征 [DEMO/待风控确认]"),
    ("device_risk",           "feature",     "NG",  "设备风险特征 [DEMO/待风控确认]"),
    ("income_level",          "feature",     "ID",  "收入等级特征 [DEMO/待风控确认]"),
    ("age",                   "feature",     "ALL", "年龄特征 [DEMO/待风控确认]"),
    ("salary_fortnightly",    "feature",     "ALL", "双周薪资特征 [DEMO/待风控确认]"),
    ("gender",                "feature",     "ALL", "性别特征 [DEMO/待风控确认]"),
    ("score_ng_old",          "model_score", "NG",  "NG核心模型分 [DEMO/待风控确认]"),
    ("score_id_old",          "model_score", "ID",  "ID核心模型分 [DEMO/待风控确认]"),
    ("rule_reject_age_gt_60", "rule",        "ALL", "年龄拒绝规则 [DEMO/待风控确认]"),
    ("rule_device_blacklist", "rule",        "NG",  "设备黑名单规则 [DEMO/待风控确认]"),
    ("rule_multi_apply",      "rule",        "ALL", "多头申请规则 [DEMO/待风控确认]"),
    ("rule_overdue_cnt",      "rule",        "ALL", "逾期次数规则 [DEMO/待风控确认]"),
]


# ---------------------------------------------------------------------------
# Alert rule configs
# ---------------------------------------------------------------------------
def _rule(rule_code, rule_level, object_type, object_code, metric_code,
          country, direction, compare_type, baseline_type,
          p1, p0, threshold_unit, aggregation_hierarchy,
          rule_status="active", remark="", rule_name=None,
          analysis_scope_dimensions=None, locate_dimensions=None,
          rule_id=None):
    return {
        "rule_id": rule_id or f"RULE_{rule_code}",
        "rule_code": rule_code,
        "rule_name": rule_name or rule_code.replace("_", " ").title(),
        "rule_level": rule_level,
        "rule_status": rule_status,
        "alert_enabled": 1,
        "object_type": object_type,
        "object_code": object_code,
        "metric_code": metric_code,
        "country": country,
        "analysis_scope_dimensions": analysis_scope_dimensions,
        "analysis_scope_expr": "ALL",
        "locate_dimensions": locate_dimensions,
        "aggregation_hierarchy": aggregation_hierarchy,
        "direction": direction,
        "compare_type": compare_type,
        "baseline_type": baseline_type,
        "p1_threshold": p1,
        "p0_threshold": p0,
        "threshold_unit": threshold_unit,
        "version": 1,
        "remark": remark,
    }


ALERT_RULES = [
    _rule("GLOBAL_FEATURE_PSI",
          "global", "feature", "ALL", "psi",
          "ALL", "higher_abnormal", "fixed_threshold", "last_two_natural_weeks",
          0.20, 0.30, "value", "ALL>app_id>app_id+channel",
          rule_name="特征_PSI",
          analysis_scope_dimensions="scene,os,customer_group",
          locate_dimensions="app_id,channel",
          rule_id="GLOBAL_FEATURE_PSI",
          remark="[demo] 最近两个自然周之间对比计算；P1 > 0.2，P0 > 0.3"),

    _rule("GLOBAL_FEATURE_MISSING_RATE",
          "global", "feature", "ALL", "missing_rate",
          "ALL", "higher_abnormal", "fixed_threshold", "last_1d",
          0.90, 0.95, "ratio", "ALL>app_id>app_id+channel",
          rule_name="特征_缺失率",
          analysis_scope_dimensions="scene,os,customer_group",
          locate_dimensions="app_id,channel",
          remark="[demo] 最近一天计算；P1 > 0.9，P0 > 0.95"),

    _rule("GLOBAL_MODEL_SCORE_AUC",
          "global", "model_score", "ALL", "auc",
          "ALL", "lower_abnormal", "fixed_threshold", "not_applicable",
          0.68, 0.62, "value", "ALL>app_id",
          remark="[MOCK阈值/待风控确认] AUC全局默认规则 demo"),

    _rule("GLOBAL_MODEL_SCORE_KS",
          "global", "model_score", "ALL", "ks",
          "ALL", "lower_abnormal", "fixed_threshold", "not_applicable",
          0.28, 0.22, "value", "ALL>app_id",
          remark="[MOCK阈值/待风控确认] KS全局默认规则 demo"),

    _rule("GLOBAL_RULE_HIT_RATE",
          "global", "rule", "ALL", "hit_rate",
          "ALL", "baseline_both_shift_abnormal", "historical_baseline", "last_7d_avg",
          0.20, 0.40, "ratio", "ALL>app_id>app_id+channel",
          remark="[MOCK阈值/待风控确认] 命中率全局默认规则 demo"),

    _rule("NG_MODEL_SCORE_AUC",
          "country", "model_score", "ALL", "auc",
          "NG", "lower_abnormal", "fixed_threshold", "not_applicable",
          0.70, 0.65, "value", "ALL>app_id",
          remark="[MOCK阈值/待风控确认] NG国家AUC规则 demo"),

    _rule("ID_MODEL_SCORE_AUC",
          "country", "model_score", "ALL", "auc",
          "ID", "lower_abnormal", "fixed_threshold", "not_applicable",
          0.67, 0.61, "value", "ALL>app_id",
          remark="[MOCK阈值/待风控确认] ID国家AUC规则 demo"),

    _rule("SCORE_NG_OLD_AUC_OVERRIDE",
          "object", "model_score", "score_ng_old", "auc",
          "NG", "lower_abnormal", "fixed_threshold", "not_applicable",
          0.72, 0.68, "value", "ALL>app_id",
          remark="[MOCK阈值/待风控确认] score_ng_old特殊对象AUC规则，比NG国家规则更严格 demo"),

    _rule("CREDIT_SCORE_PSI_OVERRIDE",
          "object", "feature", "credit_score", "psi",
          "NG", "higher_abnormal", "fixed_threshold", "not_applicable",
          0.08, 0.18, "value", "ALL>app_id>app_id+channel",
          rule_status="disabled",
          remark="[MOCK阈值/待风控确认] credit_score特殊对象PSI规则 demo"),

    _rule("FEATURE_VIF_DISPLAY_ONLY",
          "global", "feature", "ALL", "vif",
          "ALL", "display_only", "fixed_threshold", "not_applicable",
          None, None, None, None,
          remark="[MOCK/待风控确认] VIF仅展示规则 display_only demo"),

    _rule("MODEL_SCORE_MU_DISPLAY_ONLY",
          "global", "model_score", "ALL", "mean",
          "ALL", "display_only", "fixed_threshold", "not_applicable",
          None, None, None, None,
          remark="[MOCK/待风控确认] 模型分均值仅展示 display_only demo"),

    _rule("MODEL_SCORE_SIGMA_DISPLAY_ONLY",
          "global", "model_score", "ALL", "std",
          "ALL", "display_only", "fixed_threshold", "not_applicable",
          None, None, None, None,
          remark="[MOCK/待风控确认] 模型分标准差仅展示 display_only demo"),

    _rule("MODEL_SCORE_SKEW_DISPLAY_ONLY",
          "global", "model_score", "ALL", "skew",
          "ALL", "display_only", "fixed_threshold", "not_applicable",
          None, None, None, None,
          remark="[MOCK/待风控确认] 模型分偏度仅展示 display_only demo"),

    _rule("GLOBAL_FEATURE_PSI_PENDING",
          "global", "feature", "ALL", "psi_7d",
          "ALL", "pending", "fixed_threshold", "not_applicable",
          None, None, None, None,
          rule_status="draft",
          remark="[MOCK/待风控确认] PSI 7日滑动窗口规则待确认 pending demo"),
]


# ---------------------------------------------------------------------------
# Metric results
# ---------------------------------------------------------------------------
def _mr(object_type, object_code, metric_code, country,
        agg_level, app_id, channel,
        current_value, baseline_value=None, delta_ratio=None,
        granularity="1d", stat_date=STAT_DATE, extra_json=None):
    delta_value = None
    if current_value is not None and baseline_value is not None:
        delta_value = current_value - baseline_value
    return {
        "object_type": object_type,
        "object_code": object_code,
        "metric_code": metric_code,
        "stat_date": stat_date,
        "granularity": granularity,
        "country": country,
        "scene": "ALL",
        "os": "ALL",
        "customer_group": "ALL",
        "app_id": app_id,
        "channel": channel,
        "aggregation_level": agg_level,
        "current_value": current_value,
        "baseline_value": baseline_value,
        "delta_value": delta_value,
        "delta_ratio": delta_ratio,
        "extra_json": extra_json or EXTRA_JSON,
    }


def _date_range(start_date: str, end_date: str):
    start = date.fromisoformat(start_date)
    end = date.fromisoformat(end_date)
    current = start
    while current <= end:
        yield current.isoformat()
        current += timedelta(days=1)


def _trend_rows(object_type, object_code, metric_code, country, start_value, end_value,
                baseline_value, agg_level="ALL", app_id="ALL", channel="ALL"):
    dates = list(_date_range(TREND_START_DATE, STAT_DATE))
    rows = []
    steps = len(dates) - 1
    for idx, stat_date in enumerate(dates):
        if stat_date == STAT_DATE:
            continue
        progress = idx / steps
        wave = ((idx % 5) - 2) * 0.003
        value = round(start_value + (end_value - start_value) * progress + wave, 4)
        delta_ratio = None
        if baseline_value not in (None, 0):
            delta_ratio = round((value - baseline_value) / abs(baseline_value), 4)
        rows.append(_mr(
            object_type, object_code, metric_code, country,
            agg_level, app_id, channel, value,
            baseline_value=baseline_value,
            delta_ratio=delta_ratio,
            stat_date=stat_date,
        ))
    return rows


METRIC_RESULTS = [
    # Scenario 1: credit_score PSI triggers P0, with sibling feature metrics.
    _mr("feature", "credit_score", "missing_rate", "NG",
        "ALL", "ALL", "ALL", 0.006, baseline_value=0.050, delta_ratio=-0.88,
        extra_json=_extra(distribution=FEATURE_DISTRIBUTION)),
    _mr("feature", "credit_score", "psi", "NG",
        "ALL", "ALL", "ALL", 0.28, baseline_value=0.10, delta_ratio=1.80,
        extra_json=_extra(distribution=FEATURE_DISTRIBUTION)),
    _mr("feature", "credit_score", "vif", "NG",
        "ALL", "ALL", "ALL", 2.1, baseline_value=2.0, delta_ratio=0.05),
    _mr("feature", "credit_score", "missing_rate", "NG",
        "app_id", "app_174", "ALL", 0.011, baseline_value=0.050, delta_ratio=-0.78),
    _mr("feature", "credit_score", "psi", "NG",
        "app_id", "app_174", "ALL", 0.31, baseline_value=0.10, delta_ratio=2.10,
        extra_json=_extra(distribution=FEATURE_DISTRIBUTION)),
    _mr("feature", "credit_score", "vif", "NG",
        "app_id", "app_174", "ALL", 2.4, baseline_value=2.0, delta_ratio=0.20),
    _mr("feature", "credit_score", "missing_rate", "NG",
        "app_id+channel", "app_174", "GG", 0.014, baseline_value=0.050, delta_ratio=-0.72),
    _mr("feature", "credit_score", "psi", "NG",
        "app_id+channel", "app_174", "GG", 0.35, baseline_value=0.10, delta_ratio=2.50,
        extra_json=_extra(distribution=FEATURE_DISTRIBUTION)),
    _mr("feature", "credit_score", "vif", "NG",
        "app_id+channel", "app_174", "GG", 2.7, baseline_value=2.0, delta_ratio=0.35),

    # Scenario 2: income_level missing_rate triggers P1.
    _mr("feature", "income_level", "missing_rate", "ID",
        "ALL", "ALL", "ALL", 0.08, baseline_value=0.05, delta_ratio=0.60,
        extra_json=_extra(distribution=FEATURE_DISTRIBUTION)),

    # Scenario 3: score_ng_old AUC triggers P0, with full model score KPI set.
    _mr("model_score", "score_ng_old", "auc", "NG",
        "ALL", "ALL", "ALL", 0.69, baseline_value=0.76, delta_ratio=-0.0921,
        extra_json=_extra(score_distribution=MODEL_SCORE_DISTRIBUTION)),
    _mr("model_score", "score_ng_old", "ks", "NG",
        "ALL", "ALL", "ALL", 0.34, baseline_value=0.36, delta_ratio=-0.0556),
    _mr("model_score", "score_ng_old", "lift", "NG",
        "ALL", "ALL", "ALL", 2.8, baseline_value=3.1, delta_ratio=-0.0968),
    _mr("model_score", "score_ng_old", "psi", "NG",
        "ALL", "ALL", "ALL", 0.17, baseline_value=0.08, delta_ratio=1.125,
        extra_json=_extra(score_distribution=MODEL_SCORE_DISTRIBUTION)),
    _mr("model_score", "score_ng_old", "mean", "NG",
        "ALL", "ALL", "ALL", 520.3, baseline_value=548.0, delta_ratio=-0.0505),
    _mr("model_score", "score_ng_old", "std", "NG",
        "ALL", "ALL", "ALL", 85.2, baseline_value=82.0, delta_ratio=0.0390),
    _mr("model_score", "score_ng_old", "skew", "NG",
        "ALL", "ALL", "ALL", 0.32, baseline_value=0.18, delta_ratio=0.7778),
    _mr("model_score", "score_ng_old", "auc", "NG",
        "app_id", "app_174", "ALL", 0.71, baseline_value=0.76, delta_ratio=-0.0658,
        extra_json=_extra(score_distribution=MODEL_SCORE_DISTRIBUTION)),
    _mr("model_score", "score_ng_old", "ks", "NG",
        "app_id", "app_174", "ALL", 0.33, baseline_value=0.36, delta_ratio=-0.0833),
    _mr("model_score", "score_ng_old", "lift", "NG",
        "app_id", "app_174", "ALL", 2.7, baseline_value=3.1, delta_ratio=-0.1290),
    _mr("model_score", "score_ng_old", "psi", "NG",
        "app_id", "app_174", "ALL", 0.15, baseline_value=0.08, delta_ratio=0.8750),
    _mr("model_score", "score_ng_old", "mean", "NG",
        "app_id", "app_174", "ALL", 516.8, baseline_value=548.0, delta_ratio=-0.0569),
    _mr("model_score", "score_ng_old", "std", "NG",
        "app_id", "app_174", "ALL", 87.6, baseline_value=82.0, delta_ratio=0.0683),
    _mr("model_score", "score_ng_old", "skew", "NG",
        "app_id", "app_174", "ALL", 0.36, baseline_value=0.18, delta_ratio=1.0),

    # Scenario 4: rule_reject_age_gt_60 hit_rate triggers P1, with hit_count.
    _mr("rule", "rule_reject_age_gt_60", "hit_rate", "ALL",
        "ALL", "ALL", "ALL", 0.35, baseline_value=0.20, delta_ratio=0.75,
        extra_json=_extra(group_compare=RULE_GROUP_COMPARE)),
    _mr("rule", "rule_reject_age_gt_60", "hit_count", "ALL",
        "ALL", "ALL", "ALL", 1260, baseline_value=720, delta_ratio=0.75),
    _mr("rule", "rule_reject_age_gt_60", "hit_rate", "ALL",
        "app_id", "app_173", "ALL", 0.42, baseline_value=0.20, delta_ratio=1.10,
        extra_json=_extra(group_compare=RULE_GROUP_COMPARE)),
    _mr("rule", "rule_reject_age_gt_60", "hit_count", "ALL",
        "app_id", "app_173", "ALL", 432, baseline_value=206, delta_ratio=1.0971),

    # Scenario 5: score_id_old AUC - country rule (ID) overrides global.
    _mr("model_score", "score_id_old", "auc", "ID",
        "ALL", "ALL", "ALL", 0.63, baseline_value=0.72, delta_ratio=-0.125,
        extra_json=_extra(score_distribution=MODEL_SCORE_DISTRIBUTION)),

    # Scenario 8: device_risk PSI - parent P1, child P0, with sibling metrics.
    _mr("feature", "device_risk", "missing_rate", "NG",
        "ALL", "ALL", "ALL", 0.018, baseline_value=0.030, delta_ratio=-0.40),
    _mr("feature", "device_risk", "psi", "NG",
        "ALL", "ALL", "ALL", 0.12, baseline_value=0.10, delta_ratio=0.20,
        extra_json=_extra(distribution=FEATURE_DISTRIBUTION)),
    _mr("feature", "device_risk", "vif", "NG",
        "ALL", "ALL", "ALL", 1.8, baseline_value=1.7, delta_ratio=0.0588),
    _mr("feature", "device_risk", "missing_rate", "NG",
        "app_id", "app_174", "ALL", 0.026, baseline_value=0.030, delta_ratio=-0.1333),
    _mr("feature", "device_risk", "psi", "NG",
        "app_id", "app_174", "ALL", 0.27, baseline_value=0.10, delta_ratio=1.70,
        extra_json=_extra(distribution=FEATURE_DISTRIBUTION)),
    _mr("feature", "device_risk", "vif", "NG",
        "app_id", "app_174", "ALL", 2.2, baseline_value=1.7, delta_ratio=0.2941),

    # Scenario 10: normal object.
    _mr("feature", "gender", "psi", "ALL",
        "ALL", "ALL", "ALL", 0.03, baseline_value=0.04, delta_ratio=-0.25),

    # Scenario 11: pending rule.
    _mr("feature", "credit_score", "psi_7d", "NG",
        "ALL", "ALL", "ALL", 0.22, baseline_value=0.11, delta_ratio=1.0),
]

METRIC_RESULTS.extend(_trend_rows("feature", "credit_score", "psi", "NG", 0.07, 0.28, 0.10))
METRIC_RESULTS.extend(_trend_rows("feature", "credit_score", "missing_rate", "NG", 0.011, 0.006, 0.05))
METRIC_RESULTS.extend(_trend_rows("feature", "credit_score", "vif", "NG", 1.9, 2.1, 2.0))
METRIC_RESULTS.extend(_trend_rows("feature", "device_risk", "psi", "NG", 0.06, 0.12, 0.10))
METRIC_RESULTS.extend(_trend_rows("model_score", "score_ng_old", "auc", "NG", 0.77, 0.69, 0.76))
METRIC_RESULTS.extend(_trend_rows("rule", "rule_reject_age_gt_60", "hit_rate", "ALL", 0.18, 0.35, 0.20))


# ---------------------------------------------------------------------------
# Seed functions
# ---------------------------------------------------------------------------
async def seed_monitor_objects(session):
    print("  Seeding monitor_object...")
    for (code, otype, country, desc) in MONITOR_OBJECTS:
        await session.execute(
            text("""
                INSERT OR IGNORE INTO monitor_object
                    (object_code, object_type, object_name, country, description,
                     is_active, created_at, updated_at)
                VALUES
                    (:code, :otype, :code, :country, :desc,
                     1, datetime('now'), datetime('now'))
            """),
            {"code": code, "otype": otype, "country": country, "desc": desc},
        )
    await session.commit()
    result = await session.execute(text("SELECT COUNT(*) FROM monitor_object"))
    count = result.scalar()
    print(f"    monitor_object rows: {count}")
    return count


async def seed_alert_rules(session):
    print("  Seeding alert_rule_config...")
    for r in ALERT_RULES:
        await session.execute(
            text("""
                UPDATE alert_rule_config
                SET rule_id = :rule_id,
                    rule_name = :rule_name,
                    rule_level = :rule_level,
                    rule_status = :rule_status,
                    alert_enabled = :alert_enabled,
                    object_type = :object_type,
                    object_code = :object_code,
                    metric_code = :metric_code,
                    country = :country,
                    analysis_scope_dimensions = :analysis_scope_dimensions,
                    analysis_scope_expr = :analysis_scope_expr,
                    locate_dimensions = :locate_dimensions,
                    aggregation_hierarchy = :aggregation_hierarchy,
                    direction = :direction,
                    compare_type = :compare_type,
                    baseline_type = :baseline_type,
                    p1_threshold = :p1_threshold,
                    p0_threshold = :p0_threshold,
                    threshold_unit = :threshold_unit,
                    version = :version,
                    remark = :remark,
                    updated_at = datetime('now')
                WHERE rule_code = :rule_code
            """),
            r,
        )
        await session.execute(
            text("""
                INSERT OR IGNORE INTO alert_rule_config
                    (rule_id, rule_code, rule_name, rule_level, rule_status,
                     alert_enabled, object_type, object_code, metric_code,
                     country, analysis_scope_dimensions, analysis_scope_expr,
                     locate_dimensions, aggregation_hierarchy,
                     direction, compare_type, baseline_type,
                     p1_threshold, p0_threshold, threshold_unit,
                     version, remark, created_at, updated_at)
                VALUES
                    (:rule_id, :rule_code, :rule_name, :rule_level, :rule_status,
                     :alert_enabled, :object_type, :object_code, :metric_code,
                     :country, :analysis_scope_dimensions, :analysis_scope_expr,
                     :locate_dimensions, :aggregation_hierarchy,
                     :direction, :compare_type, :baseline_type,
                     :p1_threshold, :p0_threshold, :threshold_unit,
                     :version, :remark, datetime('now'), datetime('now'))
            """),
            r,
        )
    await session.commit()
    result = await session.execute(text("SELECT COUNT(*) FROM alert_rule_config"))
    count = result.scalar()
    print(f"    alert_rule_config rows: {count}")
    return count


async def seed_metric_results(session):
    print("  Seeding metric_result (delete+reinsert mock data for {}..{})...".format(TREND_START_DATE, STAT_DATE))
    await session.execute(text("DELETE FROM metric_result"))
    for mr in METRIC_RESULTS:
        await session.execute(
            text("""
                INSERT INTO metric_result
                    (object_type, object_code, metric_code, stat_date, granularity,
                     country, scene, os, customer_group, app_id, channel,
                     aggregation_level, current_value, baseline_value, delta_value,
                     delta_ratio, extra_json, update_time)
                VALUES
                    (:object_type, :object_code, :metric_code, :stat_date, :granularity,
                     :country, :scene, :os, :customer_group, :app_id, :channel,
                     :aggregation_level, :current_value, :baseline_value, :delta_value,
                     :delta_ratio, :extra_json, datetime('now'))
            """),
            mr,
        )
    await session.commit()
    result = await session.execute(text("SELECT COUNT(*) FROM metric_result"))
    count = result.scalar()
    print(f"    metric_result rows: {count}")
    return count


async def run_seed():
    print("=== Phase 1 Seed ===")
    print("Ensuring tables exist...")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as session:
        mo_count = await seed_monitor_objects(session)
        ar_count = await seed_alert_rules(session)
        mr_count = await seed_metric_results(session)

    print()
    print("=== Seed complete ===")
    print(f"  monitor_object:    {mo_count} rows")
    print(f"  alert_rule_config: {ar_count} rows")
    print(f"  metric_result:     {mr_count} rows")
    return mo_count, ar_count, mr_count


if __name__ == "__main__":
    asyncio.run(run_seed())
