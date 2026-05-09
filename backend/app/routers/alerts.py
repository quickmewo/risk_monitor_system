"""Alert center API endpoints."""
from __future__ import annotations
import json
from typing import Optional
from fastapi import APIRouter, Depends
from sqlalchemy import select, func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.models import AlertEvent, MonitorObject, AlertRuleConfig, MetricResult
from app.routers.common import ok, err
from app.services.detail_builder import (
    build_kpi_cards,
    pick_distribution,
    serialize_metric_row,
)

router = APIRouter(prefix="/alerts", tags=["alerts"])


@router.get("/center")
async def alerts_center(
    stat_date: str,
    granularity: str = "1d",
    object_type: Optional[str] = None,
    country: Optional[str] = None,
    level: Optional[str] = None,
    keyword: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    db: AsyncSession = Depends(get_db),
):
    try:
        filters = [
            AlertEvent.stat_date == stat_date,
            AlertEvent.granularity == granularity,
            AlertEvent.suppressed_by_event_id == None,  # noqa: E711
        ]
        if object_type:
            filters.append(AlertEvent.object_type == object_type)
        if country:
            filters.append(AlertEvent.country == country)
        if level:
            filters.append(AlertEvent.level == level)
        if keyword:
            kw = f"%{keyword}%"
            filters.append(or_(
                AlertEvent.object_code.like(kw),
                AlertEvent.metric_code.like(kw),
                AlertEvent.rule_code.like(kw),
            ))

        p0_r = await db.execute(select(func.count()).select_from(AlertEvent).where(*filters, AlertEvent.level == "P0"))
        p0_count = p0_r.scalar() or 0
        p1_r = await db.execute(select(func.count()).select_from(AlertEvent).where(*filters, AlertEvent.level == "P1"))
        p1_count = p1_r.scalar() or 0
        obj_r = await db.execute(select(func.count(func.distinct(AlertEvent.object_code))).select_from(AlertEvent).where(*filters))
        total_objects = obj_r.scalar() or 0
        by_type_r = await db.execute(select(AlertEvent.object_type, func.count()).select_from(AlertEvent).where(*filters).group_by(AlertEvent.object_type))
        by_object_type = {row[0]: row[1] for row in by_type_r.all()}

        total_r = await db.execute(select(func.count()).select_from(AlertEvent).where(*filters))
        total = total_r.scalar() or 0
        offset = (page - 1) * page_size
        events_r = await db.execute(
            select(AlertEvent).where(*filters)
            .order_by(AlertEvent.level.asc(), AlertEvent.created_at.desc())
            .offset(offset).limit(page_size)
        )
        events = events_r.scalars().all()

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
            })

        return ok({"summary": {"p0_count": p0_count, "p1_count": p1_count, "total_objects": total_objects, "by_object_type": by_object_type}, "total": total, "page": page, "page_size": page_size, "items": items})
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

        reason_struct = None
        if ev.reason_struct_json:
            try:
                reason_struct = json.loads(ev.reason_struct_json)
            except Exception:
                pass

        rules_r = await db.execute(
            select(AlertRuleConfig).where(
                AlertRuleConfig.rule_status == "active",
                AlertRuleConfig.alert_enabled == 1,
            )
        )
        rules = list(rules_r.scalars().all())

        sibling_r = await db.execute(
            select(MetricResult).where(
                MetricResult.object_type == ev.object_type,
                MetricResult.object_code == ev.object_code,
                MetricResult.stat_date == ev.stat_date,
                MetricResult.granularity == ev.granularity,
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
        chart_type, distribution = pick_distribution(ev.object_type, sibling_rows)
        kpi_cards = build_kpi_cards(ev.object_type, sibling_rows, rules, event=ev)
        sibling_metrics = [serialize_metric_row(row, rules, event=ev) for row in sibling_rows]

        history_r = await db.execute(
            select(AlertEvent)
            .where(AlertEvent.object_type == ev.object_type, AlertEvent.object_code == ev.object_code)
            .order_by(AlertEvent.stat_date.desc(), AlertEvent.created_at.desc())
            .limit(10)
        )
        history = [
            {
                "event_id": h.id,
                "stat_date": h.stat_date,
                "level": h.level,
                "metric_code": h.metric_code,
                "current_value": h.current_value,
                "reason_text": h.reason_text,
            }
            for h in history_r.scalars().all()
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
            },
            "matched_rule": rule_data,
            "rule": rule_data,
            "reason_struct": reason_struct,
            "sibling_metrics": sibling_metrics,
            "kpi_cards": kpi_cards,
            "distribution": distribution,
            "chart_type": chart_type,
            "history": history,
        })
    except Exception as e:
        return err(str(e))
