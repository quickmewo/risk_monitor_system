"""ClickHouse-only alert generation endpoints."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import AlertRuleConfig
from app.routers.common import err, ok
from app.services.clickhouse_alert_event_generator import (
    build_alert_event_generation_plan,
    insert_alert_events_from_plan,
    make_event_batch_id,
    normalize_occurrence_hour,
)
from app.services.clickhouse_client import ClickHouseClient, ClickHouseQueryError
from app.services.clickhouse_mapping import UnsupportedClickHouseCountry, resolve_clickhouse_table
from app.services.hourly_alert_scheduler import generate_hourly_missing_rate_alerts
from app.services.clickhouse_realtime_metrics import (
    build_expanded_clickhouse_metric_rows,
    build_clickhouse_metric_rows,
    list_clickhouse_objects,
    normalize_stat_date,
)
from app.services.metric_calculators.base import MetricCalculationError
from app.services.metric_calculators.data_provider import DataUnavailableError, UnsafeClickHouseIdentifier
from app.services.realtime_alert_preview import alert_preview_summary, build_alert_previews

router = APIRouter(prefix="/clickhouse/alerts", tags=["clickhouse-alerts"])


def get_clickhouse_client() -> ClickHouseClient:
    return ClickHouseClient()


def _is_visible_candidate(event: dict) -> bool:
    payload = event["payload"]
    return (
        event["would_insert"]
        and not event["duplicate"]
        and payload.get("level") in {"P0", "P1"}
        and payload.get("rule_code")
        and payload.get("current_value") is not None
    )


def _event_summary(event: dict) -> dict:
    payload = event["payload"]
    return {
        "would_insert": event["would_insert"],
        "duplicate": event["duplicate"],
        "dedup_key": event["dedup_key"],
        "alert_identity_key": event.get("alert_identity_key"),
        "occurrence_hour": event.get("occurrence_hour"),
        "object_type": payload["object_type"],
        "object_code": payload["object_code"],
        "metric_code": payload["metric_code"],
        "rule_code": payload["rule_code"],
        "level": payload["level"],
        "current_value": payload["current_value"],
        "stat_date": payload["stat_date"],
        "granularity": payload["granularity"],
        "country": payload["country"],
        "scene": payload["scene"],
        "os": payload["os"],
        "customer_group": payload["customer_group"],
        "app_id": payload["app_id"],
        "channel": payload["channel"],
        "aggregation_level": payload["aggregation_level"],
    }


@router.post("/generate-hourly-missing-rate")
async def generate_hourly_missing_rate_alerts_once(
    stat_date: str | None = Query(None),
    run_at: str | None = Query(None),
    countries: str | None = Query(None),
    max_rows: int | None = Query(None),
    confirm_write: bool = Query(False),
):
    if not confirm_write:
        return err("confirm_write=true is required to write hourly missing_rate alert_event rows", code=400)
    country_list = [item.strip().upper() for item in (countries or "").split(",") if item.strip()] or None
    try:
        result = await generate_hourly_missing_rate_alerts(
            stat_date=stat_date,
            run_at=run_at,
            countries=country_list,
            max_rows=max_rows,
        )
    except ValueError as exc:
        return err(f"hourly missing_rate alert generation failed: {exc}", code=400)
    return ok({"mode": "hourly_missing_rate_alert_generation", **result})


@router.post("/generate")
async def generate_clickhouse_alerts(
    country: str = Query("ID"),
    stat_date: str = Query("2026-05-07"),
    granularity: str = Query("1d"),
    object_type: str | None = Query(None),
    object_code: str | None = Query(None),
    metric_code: str | None = Query(None),
    expand_dimensions: bool = Query(True),
    max_rows: int | None = Query(None),
    confirm_write: bool = Query(False),
    run_at: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    if not confirm_write:
        return err("confirm_write=true is required to write ClickHouse alert_event rows", code=400)

    try:
        mapping = resolve_clickhouse_table(country)
        normalized_stat_date = normalize_stat_date(stat_date)
    except UnsupportedClickHouseCountry as exc:
        return err(f"unsupported clickhouse country: {exc}", code=400)
    except ValueError as exc:
        return err(f"invalid stat_date: {exc}", code=400)

    if granularity != "1d":
        return err("unsupported granularity; supported values: 1d", code=400)
    try:
        occurrence_hour = normalize_occurrence_hour(run_at or datetime.now(timezone.utc))
    except ValueError as exc:
        return err(f"invalid run_at: {exc}", code=400)

    rules_result = await db.execute(
        select(AlertRuleConfig).where(
            AlertRuleConfig.rule_status == "active",
            AlertRuleConfig.alert_enabled == 1,
        )
    )
    rules = list(rules_result.scalars().all())
    client = get_clickhouse_client()

    try:
        if expand_dimensions:
            metric_rows, expansion_meta = await build_expanded_clickhouse_metric_rows(
                rules=rules,
                stat_date=normalized_stat_date,
                granularity=granularity,
                country=mapping.country,
                object_type=object_type,
                object_code=object_code,
                metric_code=metric_code,
                client=client,
                max_rows=max_rows,
            )
        else:
            expansion_meta = {"scope_count": 0, "aggregation_level_counts": {}}
            metric_rows = []
            objects = list_clickhouse_objects(country=mapping.country, object_type=object_type)
            if object_code:
                objects = [item for item in objects if item["object_code"] == object_code]
            for obj in objects:
                rows = await build_clickhouse_metric_rows(
                    object_type=obj["object_type"],
                    object_code=obj["object_code"],
                    stat_date=normalized_stat_date,
                    granularity=granularity,
                    country=mapping.country,
                    client=client,
                )
                if metric_code:
                    rows = [row for row in rows if row.metric_code == metric_code]
                metric_rows.extend(rows)
                if max_rows is not None and len(metric_rows) >= max_rows:
                    metric_rows = metric_rows[:max_rows]
                    break
    except (ClickHouseQueryError, MetricCalculationError, DataUnavailableError, UnsafeClickHouseIdentifier) as exc:
        return err(f"clickhouse alert generation failed: {exc}", code=1)

    preview_batch_id = f"ch_generate_{uuid.uuid4()}"
    previews = build_alert_previews(metric_rows, rules, preview_batch_id)
    event_batch_id = make_event_batch_id(
        country=mapping.country,
        object_code=object_code or object_type or "ALL",
        metric_code=metric_code or "ALL",
        stat_date=normalized_stat_date,
        granularity=granularity,
    )
    plan = await build_alert_event_generation_plan(
        previews=previews,
        rules=rules,
        mapping=mapping,
        event_batch_id=event_batch_id,
        session=db,
        occurrence_hour=occurrence_hour,
    )
    inserted_event_ids = await insert_alert_events_from_plan(plan=plan, session=db)
    await db.commit()

    preview_summary = alert_preview_summary(metric_rows, previews)
    generated_count = len(inserted_event_ids)
    duplicate_count = plan["duplicate_count"]
    suppressed_count = preview_summary["suppressed_preview_count"]
    visible_candidates = [event for event in plan["events"] if _is_visible_candidate(event)]

    return ok(
        {
            "mode": "clickhouse_expanded_alert_event_generation",
            "source": "clickhouse",
            "confirm_write": True,
            "write_to_alert_event": True,
            "write_to_metric_result": False,
            "country": mapping.country,
            "stat_date": normalized_stat_date,
            "granularity": granularity,
            "filters": {
                "object_type": object_type,
                "object_code": object_code,
                "metric_code": metric_code,
                "expand_dimensions": expand_dimensions,
                "max_rows": max_rows,
                "run_at": run_at,
                "occurrence_hour": occurrence_hour,
            },
            "preview_batch_id": preview_batch_id,
            "event_batch_id": event_batch_id,
            "summary": {
                "metric_row_count": len(metric_rows),
                "raw_metric_row_count": len(metric_rows),
                "scope_count": expansion_meta.get("scope_count", 0),
                "aggregation_level_counts": expansion_meta.get("aggregation_level_counts", {}),
                "p0_count": preview_summary["eval_counts"]["P0"],
                "p1_count": preview_summary["eval_counts"]["P1"],
                "normal_count": preview_summary["eval_counts"]["normal"],
                "suppressed_count": suppressed_count,
                "candidate_event_count": plan["candidate_event_count"],
                "visible_candidate_count": len(visible_candidates),
                "generated_count": generated_count,
                "duplicate_count": duplicate_count,
                "skipped_count": duplicate_count + suppressed_count,
            },
            "inserted_event_ids": inserted_event_ids,
            "events": [_event_summary(event) for event in plan["events"]],
        }
    )
