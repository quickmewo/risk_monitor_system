"""
LEGACY: Top-level batch orchestrator for the old risk monitoring evaluator.
It reads persisted MetricResult rows and writes AlertEvent rows, and is not
used by the CH-only runtime.

Steps:
  1. Load all active rules from DB
  2. Load MetricResults for stat_date from DB (optionally scoped by country)
  3. Evaluate each MetricResult
  4. Generate alerts (idempotent)
  5. Apply suppression
  6. Return summary dict
"""
from __future__ import annotations

import uuid
from collections import Counter
from typing import Optional

from sqlalchemy import select

from app.models import AlertRuleConfig, MetricResult
from evaluator.evaluator import evaluate_one
from evaluator.alert_generator import generate_alerts
from evaluator.suppressor import apply_suppression


async def run_batch(
    stat_date: str,
    session,
    granularity: str = "1d",
    country: Optional[str] = None,
) -> dict:
    """
    Run the full evaluation pipeline for a given stat_date, granularity, and country.

    country semantics (caller is responsible for normalization via _normalize_country):
      - None       → full sweep
      - "NG"/"ID" → scoped to that country
      - "ALL"      → treated as None by caller (normalize returns None)

    Returns a summary dict:
      {
        "stat_date": str,
        "granularity": str,
        "country": str,          # "NG"/"ID"/"BD"/"ALL"
        "event_batch_id": str,
        "metric_results_loaded": int,
        "rules_loaded": int,
        "eval_counts": {...},
        "alerts_created": int,
        "alerts_suppressed": int,
      }
    """
    event_batch_id = str(uuid.uuid4())

    # 1. Load active rules
    rules_result = await session.execute(
        select(AlertRuleConfig).where(
            AlertRuleConfig.rule_status == "active",
            AlertRuleConfig.alert_enabled == 1,
        )
    )
    rules = list(rules_result.scalars().all())

    # 2. Load MetricResults for stat_date + granularity, optionally scoped by country
    mr_filters = [
        MetricResult.stat_date == stat_date,
        MetricResult.granularity == granularity,
    ]
    if country:
        mr_filters.append(MetricResult.country == country)

    mr_result = await session.execute(
        select(MetricResult).where(*mr_filters)
    )
    metric_results = list(mr_result.scalars().all())

    # 3. Evaluate each MetricResult
    eval_results = [evaluate_one(mr, rules) for mr in metric_results]

    # 4. Generate alerts (idempotent)
    new_events = await generate_alerts(eval_results, session, event_batch_id)

    # 5. Apply suppression
    await apply_suppression(new_events, session)

    # 6. Build summary
    level_counts: Counter = Counter(er.level for er in eval_results)
    suppressed_count = sum(
        1 for ev in new_events if ev.suppressed_by_event_id is not None
    )

    return {
        "stat_date": stat_date,
        "granularity": granularity,
        "country": country or "ALL",
        "event_batch_id": event_batch_id,
        "metric_results_loaded": len(metric_results),
        "rules_loaded": len(rules),
        "eval_counts": dict(level_counts),
        "alerts_created": len(new_events),
        "alerts_suppressed": suppressed_count,
    }
