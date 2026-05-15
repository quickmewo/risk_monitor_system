"""Helpers for alert_event source classification."""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import and_, or_

from app.models import AlertEvent


VALID_ALERT_SOURCES = {"all", "clickhouse", "seed"}


def clickhouse_source_condition(model=AlertEvent):
    return or_(
        model.dedup_key.like("clickhouse|%"),
        model.event_batch_id.like("ch_alert_%"),
        model.reason_struct_json.like('%"source"%clickhouse%'),
    )


def seed_source_condition(model=AlertEvent):
    return and_(
        or_(model.dedup_key == None, model.dedup_key.notlike("clickhouse|%")),  # noqa: E711
        or_(model.event_batch_id == None, model.event_batch_id.notlike("ch_alert_%")),  # noqa: E711
        or_(model.reason_struct_json == None, model.reason_struct_json.notlike('%"source"%clickhouse%')),  # noqa: E711
    )


def source_filter_condition(source: str, model=AlertEvent):
    normalized = normalize_source(source)
    if normalized == "clickhouse":
        return clickhouse_source_condition(model)
    if normalized == "seed":
        return seed_source_condition(model)
    return None


def normalize_source(source: str | None) -> str:
    normalized = (source or "all").strip().lower()
    return normalized if normalized in VALID_ALERT_SOURCES else ""


def parse_reason_struct(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def is_clickhouse_generated(event: AlertEvent, reason_struct: dict[str, Any] | None = None) -> bool:
    reason = reason_struct if reason_struct is not None else parse_reason_struct(event.reason_struct_json)
    return (
        reason.get("source") == "clickhouse"
        or bool(event.dedup_key and event.dedup_key.startswith("clickhouse|"))
        or bool(event.event_batch_id and event.event_batch_id.startswith("ch_alert_"))
    )


def build_source_info(event: AlertEvent, *, compact: bool = False) -> dict[str, Any]:
    reason = parse_reason_struct(event.reason_struct_json)
    if is_clickhouse_generated(event, reason):
        info = {
            "source": "clickhouse",
            "source_label": "ClickHouse 生成",
            "source_mode": reason.get("source_mode") or "realtime_batch",
            "event_batch_id": event.event_batch_id,
            "is_legacy_seed": False,
        }
        if not compact:
            info.update(
                {
                    "dedup_key": event.dedup_key,
                    "source_table": reason.get("source_table"),
                    "metric_result_persisted": reason.get("metric_result_persisted", False),
                    "history_snapshot": reason.get("history_snapshot", True),
                    "generated_by": reason.get("generated_by"),
                }
            )
        return info

    info = {
        "source": "seed",
        "source_label": "Seed 演示数据",
        "source_mode": "legacy_demo",
        "event_batch_id": event.event_batch_id,
        "is_legacy_seed": True,
    }
    if not compact:
        info.update(
            {
                "dedup_key": event.dedup_key,
                "source_table": None,
                "metric_result_persisted": True,
                "history_snapshot": True,
                "generated_by": None,
            }
        )
    return info
