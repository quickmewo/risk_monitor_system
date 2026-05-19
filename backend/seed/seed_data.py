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
from app.services.feature_distribution_snapshot_service import ensure_feature_distribution_snapshot_schema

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
    # ── feature ──────────────────────────────────────────────────────────────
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

    _rule("FEATURE_PSI_STD_4W",
          "global", "feature", "ALL", "psi_std_4w",
          "ALL", "higher_abnormal", "fixed_threshold", "last_4_natural_weeks_std",
          0.10, 0.17, "value", "ALL>app_id>app_id+channel",
          rule_status="disabled",
          rule_name="特征_PSI_多周比较",
          analysis_scope_dimensions="scene,os,customer_group",
          locate_dimensions="app_id,channel",
          rule_id="FEATURE_PSI_STD_4W",
          remark="[disabled] CH mock 数据不足 4 周；真实规则：最近4个自然周PSI波动率；P1 > 0.1，P0 > 0.17"),

    _rule("FEATURE_MISSING_RATE_STD_4W",
          "global", "feature", "ALL", "missing_rate_std_4w",
          "ALL", "higher_abnormal", "fixed_threshold", "last_4_natural_weeks_std",
          0.05, 0.10, "ratio", "ALL>app_id>app_id+channel",
          rule_status="disabled",
          rule_name="特征_缺失率_多周比较",
          analysis_scope_dimensions="scene,os,customer_group",
          locate_dimensions="app_id,channel",
          rule_id="FEATURE_MISSING_RATE_STD_4W",
          remark="[disabled] CH mock 数据不足 4 周；真实规则：最近4个自然周缺失率波动率；P1 > 0.05，P0 > 0.10"),

    _rule("FEATURE_NEW_CATE_RATIO",
          "global", "feature", "ALL", "new_cate_ratio",
          "ALL", "higher_abnormal", "fixed_threshold", "last_1d",
          0.01, 0.05, "ratio", "ALL>app_id>app_id+channel",
          rule_status="disabled",
          rule_name="特征_新类别监控",
          analysis_scope_dimensions="scene,os,customer_group",
          locate_dimensions="app_id,channel",
          rule_id="FEATURE_NEW_CATE_RATIO",
          remark="[disabled] credit_score 数值型 mock 缺少类别集；真实规则：新类别占比；P1 > 0.01，P0 > 0.05"),

    _rule("FEATURE_LIFT_DEVIATION",
          "global", "feature", "ALL", "lift_deviation",
          "ALL", "higher_abnormal", "fixed_threshold", "current_week_weighted_lift_deviation",
          0.20, 0.40, "value", "ALL>app_id>app_id+channel",
          rule_status="disabled",
          rule_name="离散特征_Lift偏差",
          analysis_scope_dimensions="scene,os,customer_group",
          locate_dimensions="app_id,channel",
          rule_id="FEATURE_LIFT_DEVIATION",
          remark="[disabled] 缺 category_lift_baseline / feature bins；真实规则：当前周加权Lift偏差；P1 > 0.2，P0 > 0.4"),

    _rule("FEATURE_VIF_DISPLAY_ONLY",
          "global", "feature", "ALL", "vif",
          "ALL", "display_only", "fixed_threshold", "not_applicable",
          None, None, None, None,
          remark="[demo] VIF仅展示规则 display_only"),

    _rule("MODEL_SCORE_PSI_DISPLAY_ONLY",
          "global", "model_score", "ALL", "psi",
          "ALL", "display_only", "fixed_threshold", "not_applicable",
          None, None, None, None,
          remark="[展示配置] 模型分 PSI 仅展示，不生成告警"),

    _rule("CREDIT_SCORE_PSI_OVERRIDE",
          "object", "feature", "credit_score", "psi",
          "NG", "higher_abnormal", "fixed_threshold", "not_applicable",
          0.08, 0.18, "value", "ALL>app_id>app_id+channel",
          rule_status="disabled",
          remark="[demo] credit_score特殊对象PSI规则 demo"),

    _rule("GLOBAL_FEATURE_PSI_PENDING",
          "global", "feature", "ALL", "psi_7d",
          "ALL", "pending", "fixed_threshold", "not_applicable",
          None, None, None, None,
          rule_status="draft",
          remark="[demo] PSI 7日滑动窗口规则待确认 pending demo"),

    # ── model_score ────────────────────────────────────────────────────────────
    # SCORE_NG_OLD_AUC_OVERRIDE — 真实规则：P1 < 0.55，P0 < 0.52
    _rule("SCORE_NG_OLD_AUC_OVERRIDE",
          "object", "model_score", "score_ng_old", "auc",
          "NG", "lower_abnormal", "fixed_threshold", "not_applicable",
          0.55, 0.52, "value", "ALL>app_id",
          rule_name="NG模型分_AUC",
          analysis_scope_dimensions="scene,os,customer_group",
          locate_dimensions="app_id,channel",
          rule_id="SCORE_NG_OLD_AUC_OVERRIDE",
          remark="[demo] 真实规则：越低越异常；P1 < 0.55，P0 < 0.52"),

    # 模型分_AUC较基准下降：delta = baseline - current，P1 > 0.05，P0 > 0.10
    _rule("MODEL_SCORE_AUC_BASELINE_DROP",
          "object", "model_score", "score_ng_old", "auc_baseline_drop",
          "NG", "higher_abnormal", "fixed_threshold", "not_applicable",
          0.05, 0.10, "value", "ALL>app_id",
          rule_status="disabled",
          rule_name="模型分_AUC较基准下降",
          analysis_scope_dimensions="scene,os,customer_group",
          locate_dimensions="app_id,channel",
          rule_id="MODEL_SCORE_AUC_BASELINE_DROP",
          remark="[disabled] 缺 baseline_auc；真实规则：delta = baseline_auc - current_auc；P1 > 0.05，P0 > 0.10"),

    # 模型分_ZScore_Drift：Z = abs((μc - μb) / σb)，P1 > 0.1，P0 > 0.5
    _rule("MODEL_SCORE_Z_SCORE_DRIFT",
          "object", "model_score", "score_ng_old", "z_score_drift",
          "NG", "higher_abnormal", "fixed_threshold", "not_applicable",
          0.1, 0.5, "value", "ALL>app_id",
          rule_status="disabled",
          rule_name="模型分_分布偏差",
          analysis_scope_dimensions="scene,os,customer_group",
          locate_dimensions="app_id,channel",
          rule_id="MODEL_SCORE_Z_SCORE_DRIFT",
          remark="[disabled] 缺 baseline_score_mean/std；真实规则：Z = abs((μc-μb)/σb)；P1 > 0.1，P0 > 0.5"),

    # 模型分_Top10L Lift：P1 > 0.6，P0 > 1.0
    _rule("MODEL_SCORE_TOP10_LIFT",
          "global", "model_score", "ALL", "top10_lift",
          "ALL", "higher_abnormal", "fixed_threshold", "not_applicable",
          0.6, 1.0, "value", "ALL>app_id>app_id+channel",
          rule_name="模型分_top10%风险偏差",
          analysis_scope_dimensions="scene,os,customer_group",
          locate_dimensions="app_id,channel",
          rule_id="MODEL_SCORE_TOP10_LIFT",
          remark="[global default] Applies to all countries and model_score objects；越高越异常；top10%样本lift；P1 > 0.6，P0 > 1.0"),

    # ── 以下旧规则已 DISABLE，保留便于可复现 ───────────────────────────────
    _rule("GLOBAL_MODEL_SCORE_AUC",
          "global", "model_score", "ALL", "auc",
          "ALL", "lower_abnormal", "fixed_threshold", "not_applicable",
          0.55, 0.52, "value", "ALL>app_id>app_id+channel",
          rule_status="active",
          rule_name="GLOBAL_MODEL_SCORE_AUC",
          remark="[global default] Applies to all countries and model_score objects；越低越异常；P1 < 0.55，P0 < 0.52"),

    _rule("NG_MODEL_SCORE_AUC",
          "country", "model_score", "ALL", "auc",
          "NG", "lower_abnormal", "fixed_threshold", "not_applicable",
          0.70, 0.65, "value", "ALL>app_id",
          rule_status="disabled",
          rule_name="NG_MODEL_SCORE_AUC",
          remark="[已禁用] 阈值已被 SCORE_NG_OLD_AUC_OVERRIDE 替代"),

    _rule("ID_MODEL_SCORE_AUC",
          "country", "model_score", "ALL", "auc",
          "ID", "lower_abnormal", "fixed_threshold", "not_applicable",
          0.67, 0.61, "value", "ALL>app_id",
          rule_status="disabled",
          rule_name="ID_MODEL_SCORE_AUC",
          remark="[已禁用] ID国家不参与 NG Demo"),

    _rule("GLOBAL_MODEL_SCORE_KS",
          "global", "model_score", "ALL", "ks",
          "ALL", "lower_abnormal", "fixed_threshold", "not_applicable",
          0.28, 0.22, "value", "ALL>app_id",
          rule_status="disabled",
          remark="[已禁用] KS 暂不纳入真实规则链路"),

    _rule("MODEL_SCORE_MU_DISPLAY_ONLY",
          "global", "model_score", "ALL", "mean",
          "ALL", "display_only", "fixed_threshold", "not_applicable",
          None, None, None, None,
          rule_status="disabled",
          remark="[已禁用] 展示型指标移出告警链路"),

    _rule("MODEL_SCORE_SIGMA_DISPLAY_ONLY",
          "global", "model_score", "ALL", "std",
          "ALL", "display_only", "fixed_threshold", "not_applicable",
          None, None, None, None,
          rule_status="disabled",
          remark="[已禁用] 展示型指标移出告警链路"),

    _rule("MODEL_SCORE_SKEW_DISPLAY_ONLY",
          "global", "model_score", "ALL", "skew",
          "ALL", "display_only", "fixed_threshold", "not_applicable",
          None, None, None, None,
          rule_status="disabled",
          remark="[已禁用] 展示型指标移出告警链路"),

    # ── rule ────────────────────────────────────────────────────────────────
    _rule("GLOBAL_RULE_HIT_RATE",
          "global", "rule", "ALL", "hit_rate",
          "ALL", "baseline_both_shift_abnormal", "historical_baseline", "last_7d_avg",
          0.20, 0.40, "ratio", "ALL>app_id>app_id+channel",
          rule_status="disabled",
          rule_name="GLOBAL_RULE_HIT_RATE",
          remark="[已禁用] 真实规则表暂不覆盖 rule 对象，本轮不生成 hit_rate 事件"),
]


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
    # metric_result seeding is handled by per-type seed scripts.
    result = await session.execute(text("SELECT COUNT(*) FROM metric_result"))
    count = result.scalar()
    print(f"  metric_result rows (handled by per-type seed scripts): {count}")
    return count


async def run_seed():
    print("=== Phase 1 Seed ===")
    print("Ensuring tables exist...")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await ensure_feature_distribution_snapshot_schema()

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
