"""Alert center API endpoints."""
from __future__ import annotations
import json
from datetime import timedelta
from typing import Optional
from fastapi import APIRouter, Depends
from sqlalchemy import select, func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.models import AlertEvent, MonitorObject, AlertRuleConfig
from app.routers.common import ok, err
from app.services.detail_builder import (
    build_active_metric_alerts,
    pick_distribution,
    serialize_metric_row,
)
from app.services.alert_source_utils import (
    build_source_info,
    is_clickhouse_generated,
    normalize_source,
    parse_reason_struct,
    source_filter_condition,
)
from app.services.clickhouse_alert_event_generator import alert_identity_key_for_event, occurrence_hour_for_event
from app.services.clickhouse_realtime_metrics import build_clickhouse_metric_rows
from app.services.metadata_catalog import MetadataCatalog, MetadataCatalogUnavailableError
from app.services.kpi_card_builder import build_detail_kpi_cards, enrich_kpi_cards_with_chart_blocks
from app.services.object_distribution_builder import build_chart_blocks

router = APIRouter(prefix="/alerts", tags=["alerts"])

LEGACY_SOURCE_DEPRECATED_MESSAGE = (
    "legacy source is deprecated; use source=seed only for explicit legacy/debug access."
)


def _latest_events_by_identity(events: list[AlertEvent]) -> list[AlertEvent]:
    latest: dict[str, AlertEvent] = {}
    for event in events:
        key = alert_identity_key_for_event(event)
        if key not in latest:
            latest[key] = event
    return list(latest.values())


def _format_event_time(ev: AlertEvent) -> str:
    if ev.created_at:
        return (ev.created_at + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")
    occurrence_hour = occurrence_hour_for_event(ev)
    if occurrence_hour:
        raw = occurrence_hour.replace("T", " ").replace("Z", "")[:19]
        return _format_utc_text_as_beijing(raw)
    return ev.stat_date


def _format_utc_text_as_beijing(value: str) -> str:
    from datetime import datetime

    try:
        return (datetime.strptime(value, "%Y-%m-%d %H:%M:%S") + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        try:
            return (datetime.strptime(value, "%Y-%m-%d %H:%M") + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            return value


def _monitored_feature_count(country: str | None) -> int | None:
    if not country:
        return None
    catalog = MetadataCatalog()
    if not catalog.is_enabled():
        return None
    try:
        return catalog.count_monitored_features(country)
    except MetadataCatalogUnavailableError:
        return None


def _identity_filters(ev: AlertEvent) -> list:
    return [
        AlertEvent.suppressed_by_event_id == None,  # noqa: E711
        AlertEvent.country == ev.country,
        AlertEvent.object_type == ev.object_type,
        AlertEvent.object_code == ev.object_code,
        AlertEvent.metric_code == ev.metric_code,
        AlertEvent.granularity == ev.granularity,
        AlertEvent.scene == ev.scene,
        AlertEvent.os == ev.os,
        AlertEvent.customer_group == ev.customer_group,
        AlertEvent.app_id == ev.app_id,
        AlertEvent.channel == ev.channel,
        AlertEvent.aggregation_level == ev.aggregation_level,
        AlertEvent.rule_code == ev.rule_code,
    ]


TEST_OBJECT_FILTERS = (
    lambda model: [
        model.object_code != "test_obj",
        model.object_code.notlike("obj_%"),
        model.object_code.notlike("dedup_obj_%"),
        model.object_code.notlike("stable_obj_%"),
    ]
)


@router.get("/center")
async def alerts_center(
    stat_date: Optional[str] = None,
    mode: str = "latest",
    granularity: str = "all",
    object_type: Optional[str] = None,
    country: Optional[str] = None,
    level: Optional[str] = None,
    keyword: Optional[str] = None,
    source: str = "all",
    page: int = 1,
    page_size: int = 20,
    db: AsyncSession = Depends(get_db),
):
    try:
        mode = mode if mode in {"date", "latest"} else "latest"
        raw_source = (source or "clickhouse").strip().lower()
        if raw_source == "legacy":
            return err(LEGACY_SOURCE_DEPRECATED_MESSAGE, code=400)
        source = normalize_source(source)
        if not source:
            return err("source must be one of: all, clickhouse, seed", code=400)
        # base_filters: shared conditions, does NOT include object_type
        base_filters = [
            AlertEvent.suppressed_by_event_id == None,  # noqa: E711
            *TEST_OBJECT_FILTERS(AlertEvent),
        ]
        source_condition = source_filter_condition(source, AlertEvent)
        if source_condition is not None:
            base_filters.append(source_condition)
        if mode == "date":
            if not stat_date:
                return err("stat_date is required when mode=date", code=400)
            base_filters.append(AlertEvent.stat_date == stat_date)
        if granularity != "all":
            base_filters.append(AlertEvent.granularity == granularity)
        if country:
            base_filters.append(AlertEvent.country == country)
        if keyword:
            kw = f"%{keyword}%"
            base_filters.append(or_(
                AlertEvent.object_code.like(kw),
                AlertEvent.metric_code.like(kw),
                AlertEvent.rule_code.like(kw),
            ))

        summary_events_r = await db.execute(
            select(AlertEvent).where(*base_filters)
            .order_by(AlertEvent.created_at.desc(), AlertEvent.stat_date.desc(), AlertEvent.id.desc())
        )
        summary_events = _latest_events_by_identity(summary_events_r.scalars().all())
        p0_count = sum(1 for ev in summary_events if ev.level == "P0")
        p1_count = sum(1 for ev in summary_events if ev.level == "P1")
        total_objects = len({ev.object_code for ev in summary_events})
        by_object_type: dict[str, int] = {}
        for ev in summary_events:
            by_object_type[ev.object_type] = by_object_type.get(ev.object_type, 0) + 1
        p0_target_count = p0_count
        p1_target_count = p1_count

        # Summary cards for the default runtime are alert-identity based so hourly
        # ClickHouse event rows do not inflate active alert counts.
        monitored_feature_count = _monitored_feature_count(country)
        feature_target_count = monitored_feature_count if monitored_feature_count is not None else by_object_type.get("feature", 0)
        model_target_count = by_object_type.get("model_score", 0)
        rule_target_count = by_object_type.get("rule", 0)
        monitor_target_count = feature_target_count + model_target_count + rule_target_count
        monitor_target_by_object_type = {
            "feature": feature_target_count,
            "model_score": model_target_count,
            "rule": rule_target_count,
        }
        normal_target_count = max(monitor_target_count - p0_target_count - p1_target_count, 0)

        # items: use item_filters = base_filters + object_type (tab 过滤作用于列表)
        item_filters = base_filters.copy()
        if object_type:
            item_filters.append(AlertEvent.object_type == object_type)
        item_events_r = await db.execute(
            select(AlertEvent).where(*item_filters)
            .order_by(AlertEvent.created_at.desc(), AlertEvent.stat_date.desc(), AlertEvent.id.desc())
        )
        aggregated_events = _latest_events_by_identity(item_events_r.scalars().all())
        if level:
            aggregated_events = [ev for ev in aggregated_events if ev.level == level]
        total = len(aggregated_events)
        offset = (page - 1) * page_size
        events = aggregated_events[offset:offset + page_size]

        items = []
        for ev in events:
            obj2_r = await db.execute(select(MonitorObject).where(MonitorObject.object_code == ev.object_code))
            obj2 = obj2_r.scalars().first()
            object_name = obj2.object_name if obj2 else ev.object_code
            ch_r = await db.execute(select(func.count()).select_from(AlertEvent).where(AlertEvent.suppressed_by_event_id == ev.id))
            children_count = ch_r.scalar() or 0
            items.append({
                "event_id": ev.id,
                "object_type": ev.object_type,
                "object_code": ev.object_code,
                "object_name": object_name,
                "metric_code": ev.metric_code,
                "level": ev.level,
                "current_value": ev.current_value,
                "baseline_value": ev.baseline_value,
                "delta_value": ev.delta_value,
                "delta_ratio": ev.delta_ratio,
                "threshold_text": ev.threshold_text,
                "reason_text": ev.reason_text,
                "dimensions": {"country": ev.country, "scene": ev.scene, "os": ev.os, "customer_group": ev.customer_group, "app_id": ev.app_id, "channel": ev.channel},
                "aggregation_level": ev.aggregation_level,
                "has_children": children_count > 0,
                "children_count": children_count,
                "independent_child_note": ev.independent_child_note,
                "stat_date": ev.stat_date,
                "granularity": ev.granularity,
                "source_info": build_source_info(ev, compact=True),
                "alert_identity_key": alert_identity_key_for_event(ev),
                "occurrence_hour": occurrence_hour_for_event(ev),
                "triggered_at": _format_event_time(ev),
            })

        return ok({
            "summary": {
                "p0_count": p0_count,
                "p1_count": p1_count,
                "total_objects": total_objects,
                "by_object_type": by_object_type,
                "summary_basis": "monitor_target",
                "monitor_target_count": monitor_target_count,
                "monitor_target_by_object_type": monitor_target_by_object_type,
                "p0_target_count": p0_target_count,
                "p1_target_count": p1_target_count,
                "normal_target_count": normal_target_count,
            },
            "total": total,
            "page": page,
            "page_size": page_size,
            "items": items,
        })
    except Exception as e:
        return err(str(e))


@router.get("/{event_id}/children")
async def alert_children(event_id: int, db: AsyncSession = Depends(get_db)):
    try:
        ch_r = await db.execute(select(AlertEvent).where(AlertEvent.suppressed_by_event_id == event_id))
        children = ch_r.scalars().all()
        items = [{"event_id": ev.id, "level": ev.level, "object_code": ev.object_code, "metric_code": ev.metric_code, "aggregation_level": ev.aggregation_level, "app_id": ev.app_id, "channel": ev.channel, "current_value": ev.current_value, "reason_text": ev.reason_text} for ev in children]
        return ok({"parent_event_id": event_id, "total": len(items), "children": items})
    except Exception as e:
        return err(str(e))


@router.get("/{event_id}")
async def alert_detail(event_id: int, db: AsyncSession = Depends(get_db)):
    try:
        ev_r = await db.execute(select(AlertEvent).where(AlertEvent.id == event_id))
        ev = ev_r.scalars().first()
        if ev is None:
            return err(f"AlertEvent id={event_id} not found", code=404)

        rule_data = None
        if ev.rule_code:
            rule_r = await db.execute(select(AlertRuleConfig).where(AlertRuleConfig.rule_code == ev.rule_code))
            rule = rule_r.scalars().first()
            if rule:
                rule_data = {"rule_code": rule.rule_code, "rule_name": rule.rule_name, "rule_level": rule.rule_level, "direction": rule.direction, "compare_type": rule.compare_type, "baseline_type": rule.baseline_type, "p1_threshold": rule.p1_threshold, "p0_threshold": rule.p0_threshold, "threshold_unit": rule.threshold_unit, "aggregation_hierarchy": rule.aggregation_hierarchy, "remark": rule.remark}

        reason_struct = parse_reason_struct(ev.reason_struct_json) or None

        rules_r = await db.execute(
            select(AlertRuleConfig).where(
                AlertRuleConfig.rule_status == "active",
                AlertRuleConfig.alert_enabled == 1,
            )
        )
        rules = list(rules_r.scalars().all())

        if is_clickhouse_generated(ev, reason_struct):
            try:
                sibling_rows = await build_clickhouse_metric_rows(
                    object_type=ev.object_type,
                    object_code=ev.object_code,
                    stat_date=ev.stat_date,
                    granularity=ev.granularity,
                    country=ev.country,
                    scene=ev.scene,
                    os=ev.os,
                    customer_group=ev.customer_group,
                    app_id=ev.app_id,
                    channel=ev.channel,
                    aggregation_level=ev.aggregation_level,
                )
            except Exception as exc:
                return err(
                    "ClickHouse sibling metrics failed",
                    {"event_id": event_id, "source": "clickhouse", "error": str(exc)},
                )
        else:
            # LEGACY: seed/debug event detail continues to read persisted
            # metric_result sibling rows until the legacy demo path is fully
            # isolated from the main product runtime.
            from app.models import MetricResult

            # NOTE(current): sibling metrics are matched on the same object +
            # stat_date + scope + locate dimensions, but *not* on granularity.
            # This allows the feature object page to show missing_rate/1d and
            # psi/1w side by side on the same card set.
            sibling_r = await db.execute(
                select(MetricResult).where(
                    MetricResult.object_type == ev.object_type,
                    MetricResult.object_code == ev.object_code,
                    MetricResult.stat_date == ev.stat_date,
                    MetricResult.country == ev.country,
                    MetricResult.scene == ev.scene,
                    MetricResult.os == ev.os,
                    MetricResult.customer_group == ev.customer_group,
                    MetricResult.aggregation_level == ev.aggregation_level,
                    MetricResult.app_id == ev.app_id,
                    MetricResult.channel == ev.channel,
                ).order_by(MetricResult.metric_code)
            )
            sibling_rows = sibling_r.scalars().all()

        # Peer events: visible alert_events sharing the same dimension key
        # (without granularity filter) so that KPI card status reflects the
        # full alert state of this object at this dimension.
        peer_r = await db.execute(
            select(AlertEvent).where(
                AlertEvent.object_type == ev.object_type,
                AlertEvent.object_code == ev.object_code,
                AlertEvent.stat_date == ev.stat_date,
                AlertEvent.country == ev.country,
                AlertEvent.scene == ev.scene,
                AlertEvent.os == ev.os,
                AlertEvent.customer_group == ev.customer_group,
                AlertEvent.aggregation_level == ev.aggregation_level,
                AlertEvent.app_id == ev.app_id,
                AlertEvent.channel == ev.channel,
                AlertEvent.suppressed_by_event_id == None,  # noqa: E711
            )
        )
        peer_events = list(peer_r.scalars().all())

        chart_type, distribution = pick_distribution(ev.object_type, sibling_rows, focus_metric_code=ev.metric_code)
        window_info = pick_window_info(sibling_rows, focus_metric_code=ev.metric_code)
        chart_blocks = await build_chart_blocks(ev, reason_struct)
        kpi_cards = build_detail_kpi_cards(ev.object_type, sibling_rows, rules, event=ev, peer_events=peer_events)
        kpi_cards = enrich_kpi_cards_with_chart_blocks(kpi_cards, chart_blocks)
        active_metric_alerts = build_active_metric_alerts(peer_events)
        sibling_metrics = [serialize_metric_row(row, rules, event=ev) for row in sibling_rows]

        identity_key = alert_identity_key_for_event(ev)
        history_filters = _identity_filters(ev)
        history_r = await db.execute(
            select(AlertEvent)
            .where(*history_filters)
            .order_by(AlertEvent.created_at.desc(), AlertEvent.stat_date.desc(), AlertEvent.id.desc())
            .limit(20)
        )
        history = [
            {
                "event_id": h.id,
                "stat_date": h.stat_date,
                "level": h.level,
                "metric_code": h.metric_code,
                "current_value": h.current_value,
                "threshold_text": h.threshold_text,
                "reason_text": h.reason_text,
                "status": h.status,
                "created_at": h.created_at.isoformat() if h.created_at else None,
                "occurrence_hour": occurrence_hour_for_event(h),
                "alert_identity_key": alert_identity_key_for_event(h),
            }
            for h in history_r.scalars().all()
            if alert_identity_key_for_event(h) == identity_key
        ]

        return ok({
            "event": {
                "event_id": ev.id, "object_type": ev.object_type, "object_code": ev.object_code,
                "metric_code": ev.metric_code, "stat_date": ev.stat_date, "granularity": ev.granularity,
                "level": ev.level, "status": ev.status,
                "current_value": ev.current_value, "baseline_value": ev.baseline_value,
                "delta_value": ev.delta_value, "delta_ratio": ev.delta_ratio,
                "threshold_text": ev.threshold_text, "reason_text": ev.reason_text,
                "dimensions": {"country": ev.country, "scene": ev.scene, "os": ev.os, "customer_group": ev.customer_group, "app_id": ev.app_id, "channel": ev.channel},
                "aggregation_level": ev.aggregation_level,
                "suppressed_by_event_id": ev.suppressed_by_event_id,
                "independent_child_note": ev.independent_child_note,
                "rule_code": ev.rule_code, "rule_name": ev.rule_name,
                "event_batch_id": ev.event_batch_id,
                "source_info": build_source_info(ev, compact=False),
                "alert_identity_key": identity_key,
                "occurrence_hour": occurrence_hour_for_event(ev),
            },
            "matched_rule": rule_data,
            "rule": rule_data,
            "reason_struct": reason_struct,
            "source_info": build_source_info(ev, compact=False),
            "sibling_metrics": sibling_metrics,
            "kpi_cards": kpi_cards,
            "active_metric_alerts": active_metric_alerts,
            "distribution": distribution,
            "chart_type": chart_type,
            "chart_blocks": chart_blocks,
            "window_info": window_info,
            "history": history,
        })
    except Exception as e:
        return err(str(e))


def pick_window_info(metric_rows: list, focus_metric_code: str | None = None) -> dict | None:
    """Extract window info, preferring the row matching focus_metric_code."""
    ordered = list(metric_rows)
    if focus_metric_code:
        focus_rows = [r for r in metric_rows if getattr(r, "metric_code", None) == focus_metric_code]
        other_rows = [r for r in metric_rows if getattr(r, "metric_code", None) != focus_metric_code]
        ordered = focus_rows + other_rows
    for row in ordered:
        raw = getattr(row, "extra_json", None)
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except Exception:
            continue
        current_window = payload.get("current_window")
        baseline_window = payload.get("baseline_window")
        if current_window or baseline_window:
            return {
                "window_type": payload.get("window_type"),
                "current_window": current_window,
                "baseline_window": baseline_window,
            }
    return None
