"""Hourly ClickHouse alert scheduler."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models import AlertRuleConfig
from app.services.clickhouse_alert_event_generator import (
    build_alert_event_generation_plan,
    insert_alert_events_from_plan,
    make_event_batch_id,
    normalize_occurrence_hour,
)
from app.services.clickhouse_client import ClickHouseClient, ClickHouseQueryError
from app.services.clickhouse_mapping import UnsupportedClickHouseCountry, list_supported_clickhouse_countries, resolve_clickhouse_table
from app.services.clickhouse_realtime_metrics import build_expanded_clickhouse_metric_rows, normalize_stat_date
from app.services.metric_calculators.base import MetricCalculationError
from app.services.metric_calculators.data_provider import DataUnavailableError, UnsafeClickHouseIdentifier
from app.services.realtime_alert_preview import alert_preview_summary, build_alert_previews

HOURLY_ALERT_GRANULARITY = "1d"
HOURLY_ALERT_OBJECT_TYPE = "feature"
HOURLY_ALERT_METRIC_CODE = "missing_rate"


async def generate_missing_rate_alerts_for_country(
    *,
    country: str,
    stat_date: str,
    run_at: str | datetime,
    max_rows: int | None = None,
) -> dict[str, Any]:
    mapping = resolve_clickhouse_table(country)
    normalized_stat_date = normalize_stat_date(stat_date)
    occurrence_hour = normalize_occurrence_hour(run_at)

    async with AsyncSessionLocal() as session:
        rules_result = await session.execute(
            select(AlertRuleConfig).where(
                AlertRuleConfig.rule_status == "active",
                AlertRuleConfig.alert_enabled == 1,
            )
        )
        rules = list(rules_result.scalars().all())
        client = ClickHouseClient()
        metric_rows, expansion_meta = await build_expanded_clickhouse_metric_rows(
            rules=rules,
            stat_date=normalized_stat_date,
            granularity=HOURLY_ALERT_GRANULARITY,
            country=mapping.country,
            object_type=HOURLY_ALERT_OBJECT_TYPE,
            object_code=None,
            metric_code=HOURLY_ALERT_METRIC_CODE,
            client=client,
            max_rows=max_rows,
        )
        preview_batch_id = f"hourly_missing_rate_{mapping.country}_{occurrence_hour}"
        previews = build_alert_previews(metric_rows, rules, preview_batch_id)
        event_batch_id = make_event_batch_id(
            country=mapping.country,
            object_code=HOURLY_ALERT_OBJECT_TYPE,
            metric_code=HOURLY_ALERT_METRIC_CODE,
            stat_date=normalized_stat_date,
            granularity=HOURLY_ALERT_GRANULARITY,
        )
        plan = await build_alert_event_generation_plan(
            previews=previews,
            rules=rules,
            mapping=mapping,
            event_batch_id=event_batch_id,
            session=session,
            occurrence_hour=occurrence_hour,
        )
        inserted_event_ids = await insert_alert_events_from_plan(plan=plan, session=session)
        await session.commit()
        preview_summary = alert_preview_summary(metric_rows, previews)
        return {
            "country": mapping.country,
            "stat_date": normalized_stat_date,
            "run_at": occurrence_hour,
            "metric_row_count": len(metric_rows),
            "scope_count": expansion_meta.get("scope_count", 0),
            "aggregation_level_counts": expansion_meta.get("aggregation_level_counts", {}),
            "p0_count": preview_summary["eval_counts"]["P0"],
            "p1_count": preview_summary["eval_counts"]["P1"],
            "candidate_event_count": plan["candidate_event_count"],
            "generated_count": len(inserted_event_ids),
            "duplicate_count": plan["duplicate_count"],
            "inserted_event_ids": inserted_event_ids,
        }


async def generate_hourly_missing_rate_alerts(
    *,
    stat_date: str | None = None,
    run_at: str | datetime | None = None,
    countries: list[str] | None = None,
    max_rows: int | None = None,
) -> dict[str, Any]:
    now = run_at or datetime.now(timezone.utc)
    occurrence_hour = normalize_occurrence_hour(now)
    target_stat_date = stat_date or datetime.now(timezone.utc).date().isoformat()
    target_countries = countries or list_supported_clickhouse_countries()
    results = []
    errors = []
    for country in target_countries:
        try:
            results.append(
                await generate_missing_rate_alerts_for_country(
                    country=country,
                    stat_date=target_stat_date,
                    run_at=occurrence_hour,
                    max_rows=max_rows,
                )
            )
        except (
            UnsupportedClickHouseCountry,
            ClickHouseQueryError,
            MetricCalculationError,
            DataUnavailableError,
            UnsafeClickHouseIdentifier,
            ValueError,
        ) as exc:
            errors.append({"country": country, "error": str(exc)})
    return {
        "run_at": occurrence_hour,
        "stat_date": target_stat_date,
        "country_count": len(target_countries),
        "success_count": len(results),
        "error_count": len(errors),
        "generated_count": sum(item["generated_count"] for item in results),
        "duplicate_count": sum(item["duplicate_count"] for item in results),
        "results": results,
        "errors": errors,
    }


class HourlyAlertScheduler:
    def __init__(self, *, interval_seconds: int = 3600):
        self.interval_seconds = interval_seconds
        self._task: asyncio.Task | None = None
        self._stopped = asyncio.Event()

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stopped.clear()
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        self._stopped.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _run(self) -> None:
        while not self._stopped.is_set():
            await generate_hourly_missing_rate_alerts()
            try:
                await asyncio.wait_for(self._stopped.wait(), timeout=self.interval_seconds)
            except asyncio.TimeoutError:
                continue
