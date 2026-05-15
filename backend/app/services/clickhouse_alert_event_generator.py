"""Generate persisted alert_event rows from ClickHouse realtime previews.

This service is intentionally narrow: it consumes AlertPreviewDTO objects that
were evaluated in memory and persists only unsuppressed P0/P1 events. It never
creates metric_result rows and never uses demo-mode preview data.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AlertEvent
from app.schemas.alert_preview_dto import AlertPreviewDTO


SOURCE_PREFIX = "clickhouse"
EVENT_BATCH_PREFIX = "ch_alert"


def make_event_batch_id(
    *,
    country: str,
    object_code: str,
    metric_code: str,
    stat_date: str,
    granularity: str,
    now: datetime | None = None,
) -> str:
    run_ts = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    return f"{EVENT_BATCH_PREFIX}_{country}_{object_code}_{metric_code}_{stat_date}_{granularity}_{run_ts}_{uuid.uuid4().hex[:8]}"


def build_dedup_key(preview: AlertPreviewDTO) -> str:
    mr = preview.metric_result
    rule_code = preview.rule.rule_code if preview.rule else ""
    parts = [
        SOURCE_PREFIX,
        mr.country,
        mr.object_type,
        mr.object_code,
        mr.metric_code,
        mr.stat_date,
        mr.granularity,
        mr.scene,
        mr.os,
        mr.customer_group,
        mr.app_id,
        mr.channel,
        mr.aggregation_level,
        rule_code,
        preview.level,
    ]
    return "|".join(str(part) for part in parts)


def candidate_previews(previews: list[AlertPreviewDTO]) -> list[AlertPreviewDTO]:
    return [
        preview
        for preview in previews
        if preview.would_generate_alert
        and preview.level in {"P0", "P1"}
        and not preview.suppression.suppressed
        and not (preview.metric_result.extra_json or {}).get("simulated")
    ]


async def build_alert_event_generation_plan(
    *,
    previews: list[AlertPreviewDTO],
    rules: list,
    mapping,
    event_batch_id: str,
    session: AsyncSession,
) -> dict:
    candidates = candidate_previews(previews)
    rule_by_code = {rule.rule_code: rule for rule in rules}
    dedup_keys = [build_dedup_key(preview) for preview in candidates]
    existing_keys = await _existing_dedup_keys(session, dedup_keys)

    events = []
    for preview in candidates:
        dedup_key = build_dedup_key(preview)
        duplicate = dedup_key in existing_keys
        payload = _build_alert_event_payload(
            preview=preview,
            rule=rule_by_code.get(preview.rule.rule_code if preview.rule else ""),
            mapping=mapping,
            dedup_key=dedup_key,
            event_batch_id=event_batch_id,
        )
        events.append(
            {
                "would_insert": not duplicate,
                "duplicate": duplicate,
                "dedup_key": dedup_key,
                "payload": payload,
            }
        )
    return {
        "events": events,
        "candidate_event_count": len(candidates),
        "duplicate_count": sum(1 for event in events if event["duplicate"]),
        "would_insert_count": sum(1 for event in events if event["would_insert"]),
    }


async def insert_alert_events_from_plan(
    *,
    plan: dict,
    session: AsyncSession,
) -> list[int]:
    inserted_ids = []
    for event in plan["events"]:
        if not event["would_insert"]:
            continue
        row = AlertEvent(**event["payload"])
        session.add(row)
        await session.flush()
        inserted_ids.append(row.id)
    return inserted_ids


async def _existing_dedup_keys(session: AsyncSession, dedup_keys: list[str]) -> set[str]:
    if not dedup_keys:
        return set()
    result = await session.execute(select(AlertEvent.dedup_key).where(AlertEvent.dedup_key.in_(dedup_keys)))
    return {row[0] for row in result.all()}


def _build_alert_event_payload(
    *,
    preview: AlertPreviewDTO,
    rule: Any,
    mapping,
    dedup_key: str,
    event_batch_id: str,
) -> dict:
    mr = preview.metric_result
    reason_struct = dict(preview.reason_struct or {})
    metric_extra = dict(mr.extra_json or {})
    reason_struct.update(
        {
            "source": SOURCE_PREFIX,
            "source_table": mapping.full_table,
            "source_mode": "realtime_batch",
            "metric_result_persisted": False,
            "history_snapshot": True,
            "generated_by": "stage5_clickhouse_alert_event",
            "metric_extra": metric_extra,
        }
    )
    return {
        "object_type": mr.object_type,
        "object_code": mr.object_code,
        "metric_code": mr.metric_code,
        "stat_date": mr.stat_date,
        "granularity": mr.granularity,
        "country": mr.country,
        "scene": mr.scene,
        "os": mr.os,
        "customer_group": mr.customer_group,
        "app_id": mr.app_id,
        "channel": mr.channel,
        "aggregation_level": mr.aggregation_level,
        "current_value": mr.current_value,
        "baseline_value": mr.baseline_value,
        "delta_value": mr.delta_value,
        "delta_ratio": mr.delta_ratio,
        "level": preview.level,
        "rule_id": getattr(rule, "rule_id", None) or (preview.rule.rule_code if preview.rule else None),
        "rule_code": preview.rule.rule_code if preview.rule else None,
        "rule_name": preview.rule.rule_name if preview.rule else None,
        "threshold_text": preview.threshold_text,
        "reason_text": preview.reason_text,
        "reason_struct_json": json.dumps(reason_struct, ensure_ascii=False),
        "suppressed_by_event_id": None,
        "independent_child_note": preview.suppression.independent_child_note,
        "status": "open",
        "dedup_key": dedup_key,
        "event_batch_id": event_batch_id,
    }
