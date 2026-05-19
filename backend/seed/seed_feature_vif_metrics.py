"""LEGACY: generate demo feature VIF metric_result rows (展示型指标，无告警规则).

VIF 只作为展示型指标，本轮不新增 active 告警规则，不生成 alert_event。
维度组合与现有 feature psi/missing_rate 完全对齐：
  - object_code: age, credit_score
  - scope: 6 组具体 scene/os/customer_group
  - aggregation: ALL + app_id + app_id+channel (共 13 组)
  - 合计: 2 objects × 6 scopes × 13 aggregations = 156 条

CH-only runtime must not depend on this output.

Usage:
  cd backend && python3 seed/seed_feature_vif_metrics.py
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

OBJECT_CODES = ["age", "credit_score"]

SCOPE_ROWS = [
    {"scene": "approval", "os": "iOS", "customer_group": "old"},
    {"scene": "approval", "os": "Android", "customer_group": "new"},
    {"scene": "credit", "os": "iOS", "customer_group": "repeat"},
    {"scene": "credit", "os": "Android", "customer_group": "old"},
    {"scene": "pre_credit", "os": "iOS", "customer_group": "new"},
    {"scene": "pre_credit", "os": "Android", "customer_group": "repeat"},
]

APP_IDS = ["app_174", "app_175", "app_176"]
CHANNELS = ["FB", "GG", "TT"]

AGGREGATION_ROWS = (
    [{"aggregation_level": "ALL", "app_id": "ALL", "channel": "ALL"}]
    + [{"aggregation_level": "app_id", "app_id": app_id, "channel": "ALL"} for app_id in APP_IDS]
    + [
        {"aggregation_level": "app_id+channel", "app_id": app_id, "channel": channel}
        for app_id in APP_IDS
        for channel in CHANNELS
    ]
)

# 正常 VIF 基线值（通常 1.0~3.0 表示无/低共线性）
VIF_BASELINE = 1.5000


def _build_row(
    object_code: str,
    scope: dict,
    agg: dict,
) -> MetricResult:
    return MetricResult(
        object_type="feature",
        object_code=object_code,
        metric_code="vif",
        stat_date=STAT_DATE,
        granularity=GRANULARITY,
        country=COUNTRY,
        scene=scope["scene"],
        os=scope["os"],
        customer_group=scope["customer_group"],
        app_id=agg["app_id"],
        channel=agg["channel"],
        aggregation_level=agg["aggregation_level"],
        current_value=VIF_BASELINE,
        baseline_value=VIF_BASELINE,
        delta_value=0.0,
        delta_ratio=0.0,
        extra_json=json.dumps({"data_source": "demo_feature_vif_display"}),
        update_time=datetime.utcnow(),
    )


async def seed_feature_vif_metrics(session) -> dict[str, object]:
    """Delete feature/vif rows and reinsert with full dimension coverage."""
    await session.execute(
        delete(MetricResult).where(
            MetricResult.object_type == "feature",
            MetricResult.metric_code == "vif",
        )
    )
    rows: list[MetricResult] = []
    for object_code in OBJECT_CODES:
        for scope in SCOPE_ROWS:
            for agg in AGGREGATION_ROWS:
                rows.append(_build_row(object_code, scope, agg))

    session.add_all(rows)
    await session.commit()
    return {"inserted": len(rows)}


async def run_seed():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as session:
        result = await seed_feature_vif_metrics(session)
    total_r = await session.execute(
        select(func.count()).select_from(MetricResult).where(
            MetricResult.object_type == "feature",
            MetricResult.metric_code == "vif",
        )
    )
    total = total_r.scalar() or 0
    print("=== seed_feature_vif_metrics ===")
    print(f"  inserted: {result['inserted']} rows")
    print(f"  total feature/vif rows: {total}")
    return result


if __name__ == "__main__":
    asyncio.run(run_seed())
