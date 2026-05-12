"""Generate demo model_score metric_result rows with specific scope dimensions.

Scope: scene / os / customer_group are always specific values (never ALL).
Locate dimensions: app_id / channel may be ALL (parent aggregation).

Metrics seeded (真实告警指标):
  - auc             : lower_abnormal, P1 < 0.55, P0 < 0.52
  - auc_baseline_drop: higher_abnormal, P1 > 0.05, P0 > 0.10
                      current_value = baseline_auc - current_auc
  - z_score_drift  : higher_abnormal, P1 > 0.1,  P0 > 0.5
                      current_value = abs((μ_current - μ_baseline) / σ_baseline)
  - top10_lift      : higher_abnormal, P1 > 0.6,  P0 > 1.0

Metrics seeded (展示型指标):
  - ks, lift, psi, mean, std, skew
    本轮不新增 active 告警规则，默认不生成 alert_event
    lift.current_value 取 top10_lift 的展示值，top10_lift 触发时 Lift 卡通过映射标红

Usage:
  cd backend && python3 seed/seed_model_score_metrics.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import delete, func, select  # noqa: E402

from app.database import AsyncSessionLocal, Base, engine  # noqa: E402
from app.models import MetricResult  # noqa: E402

STAT_DATE = "2025-05-07"
COUNTRY = "NG"
GRANULARITY = "1d"


SCOPE_ROWS = [
    {"scene": "approval", "os": "iOS", "customer_group": "old"},
    {"scene": "approval", "os": "Android", "customer_group": "new"},
    {"scene": "credit", "os": "iOS", "customer_group": "repeat"},
    {"scene": "credit", "os": "Android", "customer_group": "old"},
    {"scene": "pre_credit", "os": "iOS", "customer_group": "new"},
    {"scene": "pre_credit", "os": "Android", "customer_group": "repeat"},
]

APP_IDS = ["app_174", "app_175", "app_176"]

# Aggregation: ALL + app_id only (aggregation_hierarchy = "ALL>app_id")
AGGREGATION_ROWS = (
    [{"aggregation_level": "ALL", "app_id": "ALL", "channel": "ALL"}]
    + [{"aggregation_level": "app_id", "app_id": app_id, "channel": "ALL"} for app_id in APP_IDS]
)

# ─────────────────────────────────────────────────────────────────────────────
# Reference values for seed injection
# ─────────────────────────────────────────────────────────────────────────────
AUC_BASELINE = 0.76          # normal AUC baseline
AUC_P0 = 0.50                # P0: < 0.52
AUC_P1 = 0.53                # P1: < 0.55

SIGMA_BASELINE = 0.05         # std of AUC distribution for Z-score

TOP10_LIFT_BASELINE = 0.30    # normal top-10% lift baseline
TOP10_LIFT_P0 = 1.2           # P0: > 1.0
TOP10_LIFT_P1 = 0.70           # P1: > 0.6

# 模型分分布图数据（注入到 extra_json.score_distribution，供图表展示使用）
MODEL_SCORE_DISTRIBUTION = {
    "xAxis": ["300-350", "350-400", "400-450", "450-500", "500-550",
              "550-600", "600-650", "650-700", "700-750"],
    "baseline": [1.0, 2.5, 5.8, 9.6, 16.0, 22.5, 20.0, 14.0, 8.6],
    "current":  [1.5, 3.2, 7.1, 12.3, 18.0, 24.0, 18.5, 10.2, 5.2],
    "unit": "%",
}

# ─────────────────────────────────────────────────────────────────────────────
# Injection logic
# ─────────────────────────────────────────────────────────────────────────────

def auc_value(scope: dict, agg: dict) -> tuple[float, float]:
    """Returns (current_value, baseline_value) for auc."""
    if agg["aggregation_level"] == "ALL":
        return AUC_BASELINE, AUC_BASELINE
    key = (scope["scene"], scope["os"], scope["customer_group"], agg["app_id"])
    # P0 injections
    if key in [
        ("approval", "iOS", "old",      "app_174"),
        ("credit",  "Android", "old",   "app_174"),
        ("pre_credit", "iOS", "new",   "app_176"),
    ]:
        return AUC_P0, AUC_BASELINE
    # P1 injections
    if key in [
        ("approval", "iOS", "old",      "app_175"),
        ("credit",  "Android", "old",   "app_175"),
    ]:
        return AUC_P1, AUC_BASELINE
    return AUC_BASELINE, AUC_BASELINE


def auc_baseline_drop_value(scope: dict, agg: dict) -> tuple[float, float]:
    """Returns (current_value=drop, baseline_value) for auc_baseline_drop."""
    # drop = baseline_auc - current_auc
    current_auc, baseline_auc = auc_value(scope, agg)
    drop = round(baseline_auc - current_auc, 4)
    return drop, baseline_auc


def z_score_drift_value(scope: dict, agg: dict) -> tuple[float, float]:
    """Returns (current_value=Z-score, baseline_value) for z_score_drift."""
    if agg["aggregation_level"] == "ALL":
        return 0.0, 0.0
    key = (scope["scene"], scope["os"], scope["customer_group"], agg["app_id"])
    # P0: Z > 0.5
    if key in [
        ("approval", "iOS", "old",      "app_174"),
        ("pre_credit", "iOS", "new",   "app_176"),
    ]:
        z = round(abs((0.60 - AUC_BASELINE) / SIGMA_BASELINE), 4)   # 3.2
        return z, 0.0
    # P1: Z > 0.1
    if key in [
        ("approval", "iOS", "old",      "app_175"),
        ("credit",  "Android", "old",   "app_175"),
    ]:
        z = round(abs((0.68 - AUC_BASELINE) / SIGMA_BASELINE), 4)   # 1.6
        return z, 0.0
    return 0.0, 0.0


def top10_lift_value(scope: dict, agg: dict) -> tuple[float, float]:
    """Returns (current_value, baseline_value) for top10_lift."""
    if agg["aggregation_level"] == "ALL":
        return TOP10_LIFT_BASELINE, TOP10_LIFT_BASELINE
    key = (scope["scene"], scope["os"], scope["customer_group"], agg["app_id"])
    # P0
    if key in [
        ("approval", "iOS", "old",      "app_174"),
        ("credit",  "Android", "old",   "app_175"),
    ]:
        return TOP10_LIFT_P0, TOP10_LIFT_BASELINE
    # P1
    if key in [
        ("pre_credit", "iOS", "new",   "app_176"),
        ("approval", "Android", "new",   "app_175"),
    ]:
        return TOP10_LIFT_P1, TOP10_LIFT_BASELINE
    return TOP10_LIFT_BASELINE, TOP10_LIFT_BASELINE


# ─────────────────────────────────────────────────────────────────────────────
# 展示型指标：current_value 取各指标合理基线值
# 本轮不新增 active 告警规则，不生成 alert_event
# ─────────────────────────────────────────────────────────────────────────────
def ks_value(scope: dict, agg: dict) -> tuple[float, float]:
    """Returns (current_value, baseline_value) for ks — normal ≈ 0.38."""
    return 0.38, 0.38


def lift_value(scope: dict, agg: dict) -> tuple[float, float]:
    """Returns (current_value, baseline_value) for lift.
    current_value 取 top10_lift 的展示值，实现 lift 与 top10_lift 联动展示。
    """
    cv, bv = top10_lift_value(scope, agg)
    return cv, bv


def psi_value(scope: dict, agg: dict) -> tuple[float, float]:
    """Returns (current_value, baseline_value) for psi — normal ≈ 0.01."""
    return 0.01, 0.01


def mean_value(scope: dict, agg: dict) -> tuple[float, float]:
    """Returns (current_value, baseline_value) for mean — normal ≈ 0.65."""
    return 0.65, 0.65


def std_value(scope: dict, agg: dict) -> tuple[float, float]:
    """Returns (current_value, baseline_value) for std — normal ≈ 0.05."""
    return 0.05, 0.05


def skew_value(scope: dict, agg: dict) -> tuple[float, float]:
    """Returns (current_value, baseline_value) for skew — normal ≈ 0.1."""
    return 0.10, 0.10


METRICS = [
    # 真实告警指标
    {"metric_code": "auc",               "unit": "value"},
    {"metric_code": "auc_baseline_drop",  "unit": "value"},
    {"metric_code": "z_score_drift",      "unit": "value"},
    {"metric_code": "top10_lift",         "unit": "value"},
    # 展示型指标（本轮无 active 告警规则，默认不生成 alert_event）
    {"metric_code": "ks",    "unit": "value"},
    {"metric_code": "lift",  "unit": "value"},   # current_value 取 top10_lift 展示值
    {"metric_code": "psi",   "unit": "value"},
    {"metric_code": "mean",  "unit": "value"},
    {"metric_code": "std",   "unit": "value"},
    {"metric_code": "skew",  "unit": "value"},
]


def _build_row(
    metric_code: str,
    current_value: float,
    baseline_value: float,
    scope: dict,
    agg: dict,
) -> MetricResult:
    delta_value = None
    if current_value is not None and baseline_value is not None and metric_code != "z_score_drift":
        delta_value = round(current_value - baseline_value, 4)
    delta_ratio = None
    if delta_value and baseline_value:
        delta_ratio = round(delta_value / abs(baseline_value), 4)
    return MetricResult(
        object_type="model_score",
        object_code="score_ng_old",
        metric_code=metric_code,
        stat_date=STAT_DATE,
        granularity=GRANULARITY,
        country=COUNTRY,
        scene=scope["scene"],
        os=scope["os"],
        customer_group=scope["customer_group"],
        app_id=agg["app_id"],
        channel=agg["channel"],
        aggregation_level=agg["aggregation_level"],
        current_value=current_value,
        baseline_value=baseline_value,
        delta_value=delta_value,
        delta_ratio=delta_ratio,
        extra_json=json.dumps({"data_source": "demo_model_score_metrics", "score_distribution": MODEL_SCORE_DISTRIBUTION}),
        update_time=datetime.utcnow(),
    )


async def seed_model_score_metrics(session) -> dict[str, object]:
    """Delete score_ng_old rows and reinsert with specific scope + true rule values."""
    await session.execute(
        delete(MetricResult).where(
            MetricResult.object_code == "score_ng_old",
        )
    )
    rows: list[MetricResult] = []
    for scope in SCOPE_ROWS:
        for agg in AGGREGATION_ROWS:
            for metric in METRICS:
                mc = metric["metric_code"]
                if mc == "auc":
                    cv, bv = auc_value(scope, agg)
                elif mc == "auc_baseline_drop":
                    cv, bv = auc_baseline_drop_value(scope, agg)
                elif mc == "z_score_drift":
                    cv, bv = z_score_drift_value(scope, agg)
                elif mc == "top10_lift":
                    cv, bv = top10_lift_value(scope, agg)
                elif mc == "ks":
                    cv, bv = ks_value(scope, agg)
                elif mc == "lift":
                    cv, bv = lift_value(scope, agg)
                elif mc == "psi":
                    cv, bv = psi_value(scope, agg)
                elif mc == "mean":
                    cv, bv = mean_value(scope, agg)
                elif mc == "std":
                    cv, bv = std_value(scope, agg)
                elif mc == "skew":
                    cv, bv = skew_value(scope, agg)
                else:
                    cv, bv = 0.0, 0.0
                rows.append(_build_row(mc, cv, bv, scope, agg))

    session.add_all(rows)
    await session.commit()
    return {"inserted": len(rows)}


async def run_seed():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as session:
        result = await seed_model_score_metrics(session)
    total_r = await session.execute(
        select(func.count()).select_from(MetricResult).where(
            MetricResult.object_code == "score_ng_old"
        )
    )
    total = total_r.scalar() or 0
    print("=== seed_model_score_metrics ===")
    print(f"  inserted: {result['inserted']} rows")
    print(f"  total score_ng_old rows: {total}")
    return result


if __name__ == "__main__":
    asyncio.run(run_seed())
