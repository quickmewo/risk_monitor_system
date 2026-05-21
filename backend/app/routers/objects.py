"""Monitor objects API endpoints."""
from __future__ import annotations
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from typing import Optional
from fastapi import APIRouter, Depends
from sqlalchemy import select, func, or_, and_
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.models import MonitorObject, MetricResult, AlertEvent, AlertRuleConfig
from app.routers.common import ok, err
from evaluator.rule_registry import find_rule_for_result
from evaluator.direction_handlers import evaluate_direction
from app.services.detail_builder import (
    build_kpi_cards,
    format_dimension_display,
    latest_status_for_cards,
    metric_display,
    metric_label,
    pick_distribution,
    rule_for_metric,
    serialize_metric_row,
)
from app.services.clickhouse_mapping import UnsupportedClickHouseCountry
from app.services.clickhouse_realtime_metrics import (
    build_clickhouse_metric_rows,
    build_clickhouse_trend,
    get_clickhouse_date_coverage,
    get_clickhouse_object,
    list_clickhouse_objects,
    normalize_stat_date,
)

router = APIRouter(prefix="/objects", tags=["objects"])

LEGACY_SOURCE_DEPRECATED_MESSAGE = (
    "legacy source is deprecated; use source=seed only for explicit legacy/debug access."
)


def _normalize_source(source: Optional[str]) -> str | None:
    if source is None:
        return None
    normalized = source.strip().lower()
    if normalized in {"clickhouse", "seed"}:
        return normalized
    return None


def _default_source_for_request(
    *,
    object_type: Optional[str],
    object_code: Optional[str] = None,
    country: Optional[str] = None,
    keyword: Optional[str] = None,
) -> str:
    normalized_country, _ = _country_filter(country)
    if object_type != "feature":
        return "seed"
    if object_code:
        return "clickhouse" if get_clickhouse_object("feature", object_code, normalized_country or "ID") else "seed"
    if list_clickhouse_objects(country=normalized_country or "ID", object_type="feature", keyword=keyword):
        return "clickhouse"
    return "seed"


def _country_filter(country: Optional[str]) -> tuple[Optional[str], list]:
    """
    Normalize country parameter for filtering.

    Returns (normalized_country, filters):
      - country is None/""/"ALL" → (None, [])          # no filter, full sweep
      - country is "ng"/"NG"  → ("NG", [Model.country == "NG"])
    """
    if not country:
        return None, []
    c = country.strip().upper()
    if c == "ALL":
        return None, []
    return c, []


@router.get("")
async def list_objects(
    object_type: Optional[str] = None,
    country: Optional[str] = None,
    keyword: Optional[str] = None,
    source: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    db: AsyncSession = Depends(get_db),
):
    try:
        raw_source = (source or _default_source_for_request(object_type=object_type, country=country, keyword=keyword)).strip().lower()
        if raw_source == "legacy":
            return err(LEGACY_SOURCE_DEPRECATED_MESSAGE, code=400)
        source = _normalize_source(raw_source)
        if source is None:
            return err("source must be one of: clickhouse, seed", code=400)
        if source == "clickhouse":
            rows = list_clickhouse_objects(country=country, object_type=object_type, keyword=keyword)
            total = len(rows)
            offset = (page - 1) * page_size
            return ok({"total": total, "page": page, "page_size": page_size, "items": rows[offset:offset + page_size]})

        c, _ = _country_filter(country)
        # LEGACY: source=seed remains available only for explicit debug/demo
        # access until the legacy router is split from the product runtime.
        filters = []
        if object_type:
            filters.append(MonitorObject.object_type == object_type)
        if keyword:
            kw = f"%{keyword}%"
            filters.append(or_(MonitorObject.object_code.like(kw), MonitorObject.object_name.like(kw)))
        if c:
            filters.append(or_(MonitorObject.country == c, MonitorObject.country == "ALL"))

        total_r = await db.execute(select(func.count()).select_from(MonitorObject).where(*filters))
        total = total_r.scalar() or 0
        offset = (page - 1) * page_size
        rows_r = await db.execute(
            select(MonitorObject).where(*filters)
            .order_by(MonitorObject.object_type, MonitorObject.object_code)
            .offset(offset).limit(page_size)
        )
        rows = rows_r.scalars().all()
        items = [{"object_id": r.id, "object_type": r.object_type, "object_code": r.object_code, "object_name": r.object_name, "country": r.country, "description": r.description, "is_active": r.is_active} for r in rows]
        return ok({"total": total, "page": page, "page_size": page_size, "items": items})
    except Exception as e:
        return err(str(e))


@router.get("/{object_type}/{object_code}/trend")
async def object_trend(
    object_type: str,
    object_code: str,
    start_date: str,
    end_date: str,
    metric_code: Optional[str] = None,
    granularity: str = "1d",
    aggregation_level: str = "ALL",
    country: Optional[str] = None,
    scene: str = "ALL",
    os: str = "ALL",
    customer_group: str = "ALL",
    app_id: str = "ALL",
    channel: str = "ALL",
    source: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    try:
        raw_source = (source or _default_source_for_request(object_type=object_type, object_code=object_code, country=country)).strip().lower()
        if raw_source == "legacy":
            return err(LEGACY_SOURCE_DEPRECATED_MESSAGE, code=400)
        source = _normalize_source(raw_source)
        if source is None:
            return err("source must be one of: clickhouse, seed", code=400)
        c, _ = _country_filter(country)
        rules_r = await db.execute(select(AlertRuleConfig).where(AlertRuleConfig.rule_status == "active", AlertRuleConfig.alert_enabled == 1))
        rules = list(rules_r.scalars().all())

        if source == "clickhouse":
            metric_for_threshold = metric_code.split(",")[0].strip() if metric_code else None
            points = await build_clickhouse_trend(
                object_type=object_type,
                object_code=object_code,
                metric_code=metric_for_threshold or "",
                start_date=start_date,
                end_date=end_date,
                country=c or "ID",
            )
            threshold_rule = rule_for_metric(
                {
                    "object_type": object_type,
                    "object_code": object_code,
                    "metric_code": metric_for_threshold,
                    "country": c or "ID",
                    "scene": scene,
                    "os": os,
                    "customer_group": customer_group,
                    "aggregation_level": aggregation_level,
                },
                rules,
            )
            if threshold_rule and threshold_rule.direction in {"display_only", "pending"}:
                threshold_rule = None
            return ok({
                "granularity": granularity,
                "metric_code": metric_for_threshold,
                "metric_label": metric_label(metric_for_threshold),
                "p1Threshold": threshold_rule.p1_threshold if threshold_rule else None,
                "p0Threshold": threshold_rule.p0_threshold if threshold_rule else None,
                "thresholdUnit": threshold_rule.threshold_unit if threshold_rule else None,
                "series": [{"metric_code": metric_for_threshold, "points": points}] if points else [],
            })

        filters = [
            MetricResult.object_type == object_type,
            MetricResult.object_code == object_code,
            MetricResult.stat_date >= start_date,
            MetricResult.stat_date <= end_date,
            MetricResult.aggregation_level == aggregation_level,
        ]
        if c:
            filters.append(MetricResult.country == c)
        filters.extend([
            MetricResult.scene == scene,
            MetricResult.os == os,
            MetricResult.customer_group == customer_group,
            MetricResult.app_id == app_id,
            MetricResult.channel == channel,
        ])
        if metric_code:
            codes = [co.strip() for co in metric_code.split(",")]
            filters.append(MetricResult.metric_code.in_(codes))

        mr_r = await db.execute(select(MetricResult).where(*filters).order_by(MetricResult.metric_code, MetricResult.stat_date))
        rows = mr_r.scalars().all()
        if not rows and c:
            fallback_filters = [
                MetricResult.object_type == object_type,
                MetricResult.object_code == object_code,
                MetricResult.stat_date >= start_date,
                MetricResult.stat_date <= end_date,
                MetricResult.aggregation_level == aggregation_level,
                or_(MetricResult.country == c, MetricResult.country == "ALL"),
            ]
            fallback_filters.extend([
                MetricResult.scene == scene,
                MetricResult.os == os,
                MetricResult.customer_group == customer_group,
                MetricResult.app_id == app_id,
                MetricResult.channel == channel,
            ])
            if metric_code:
                codes = [co.strip() for co in metric_code.split(",")]
                fallback_filters.append(MetricResult.metric_code.in_(codes))
            fallback_r = await db.execute(select(MetricResult).where(*fallback_filters).order_by(MetricResult.metric_code, MetricResult.stat_date))
            rows = fallback_r.scalars().all()

        # Group by metric_code
        from collections import defaultdict
        series_map: dict = defaultdict(list)
        for mr in rows:
            rule, _ = find_rule_for_result(mr, rules)
            if rule is None:
                level = "no_rule"
            else:
                level = evaluate_direction(rule=rule, current_value=mr.current_value, baseline_value=mr.baseline_value, delta_value=mr.delta_value, delta_ratio=mr.delta_ratio)
            series_map[mr.metric_code].append({"stat_date": mr.stat_date, "value": mr.current_value, "baseline": mr.baseline_value, "level": level})

        series = [{"metric_code": mc, "points": pts} for mc, pts in series_map.items()]
        threshold_rule = None
        metric_for_threshold = metric_code.split(",")[0].strip() if metric_code else (series[0]["metric_code"] if series else None)
        if rows:
            threshold_rule = rule_for_metric(rows[0], rules)
        elif metric_for_threshold:
            threshold_rule = rule_for_metric({
                "object_type": object_type,
                "object_code": object_code,
                "metric_code": metric_for_threshold,
                "country": c or "ALL",
                "scene": scene,
                "os": os,
                "customer_group": customer_group,
                "aggregation_level": aggregation_level,
            }, rules)
        if threshold_rule and threshold_rule.direction in {"display_only", "pending"}:
            threshold_rule = None

        return ok({
            "granularity": granularity,
            "metric_code": metric_for_threshold,
            "metric_label": metric_label(metric_for_threshold),
            "p1Threshold": threshold_rule.p1_threshold if threshold_rule else None,
            "p0Threshold": threshold_rule.p0_threshold if threshold_rule else None,
            "thresholdUnit": threshold_rule.threshold_unit if threshold_rule else None,
            "series": series,
        })
    except Exception as e:
        return err(str(e))


@router.get("/{object_type}/{object_code}/alerts")
async def object_alerts(
    object_type: str,
    object_code: str,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    granularity: Optional[str] = None,
    level: Optional[str] = None,
    country: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    db: AsyncSession = Depends(get_db),
):
    try:
        c, _ = _country_filter(country)
        filters = [AlertEvent.object_type == object_type, AlertEvent.object_code == object_code]
        if start_date:
            filters.append(AlertEvent.stat_date >= start_date)
        if end_date:
            filters.append(AlertEvent.stat_date <= end_date)
        if granularity:
            filters.append(AlertEvent.granularity == granularity)
        if level:
            filters.append(AlertEvent.level == level)
        if c:
            filters.append(AlertEvent.country == c)

        total_r = await db.execute(select(func.count()).select_from(AlertEvent).where(*filters))
        total = total_r.scalar() or 0
        offset = (page - 1) * page_size
        ev_r = await db.execute(select(AlertEvent).where(*filters).order_by(AlertEvent.stat_date.desc(), AlertEvent.created_at.desc()).offset(offset).limit(page_size))
        events = ev_r.scalars().all()
        items = [
            {
                "event_id": ev.id,
                "metric_code": ev.metric_code,
                "level": ev.level,
                "stat_date": ev.stat_date,
                "granularity": ev.granularity,
                "current_value": ev.current_value,
                "threshold_text": ev.threshold_text,
                "reason_text": ev.reason_text,
                "suppressed_by_event_id": ev.suppressed_by_event_id,
                "metric_display": metric_display(ev.metric_code, ev.current_value),
                "dimension_display": format_dimension_display(ev),
            }
            for ev in events
        ]
        return ok({"total": total, "page": page, "page_size": page_size, "items": items})
    except Exception as e:
        return err(str(e))


@router.get("/{object_type}/{object_code}")
async def object_detail(
    object_type: str,
    object_code: str,
    stat_date: Optional[str] = None,
    granularity: str = "1d",
    country: Optional[str] = None,
    aggregation_level: str = "ALL",
    scene: str = "ALL",
    os: str = "ALL",
    customer_group: str = "ALL",
    app_id: str = "ALL",
    channel: str = "ALL",
    source: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    try:
        raw_source = (source or _default_source_for_request(object_type=object_type, object_code=object_code, country=country)).strip().lower()
        if raw_source == "legacy":
            return err(LEGACY_SOURCE_DEPRECATED_MESSAGE, code=400)
        source = _normalize_source(raw_source)
        if source is None:
            return err("source must be one of: clickhouse, seed", code=400)
        c, _ = _country_filter(country)
        if source == "clickhouse":
            obj = get_clickhouse_object(object_type, object_code, c or "ID")
            if obj is None:
                return err(f"ClickHouse object {object_type}/{object_code} not found", code=404)
            requested_stat_date = normalize_stat_date(stat_date)
            coverage = await get_clickhouse_date_coverage(country=c or "ID")
            query_available_dates = coverage.get("query_available_dates_1d") or []
            effective_stat_date = requested_stat_date
            query_unavailable_reason = None
            if granularity == "1d" and query_available_dates and requested_stat_date not in query_available_dates:
                effective_stat_date = coverage.get("query_latest_date_1d") or query_available_dates[-1]
                query_unavailable_reason = (
                    f"所选日期 {requested_stat_date} 在当前国家下没有真实日级查询数据，已回退到最近可用日期 {effective_stat_date}。"
                )
            rules_r = await db.execute(select(AlertRuleConfig).where(AlertRuleConfig.rule_status == "active", AlertRuleConfig.alert_enabled == 1))
            rules = list(rules_r.scalars().all())
            metric_rows = await build_clickhouse_metric_rows(
                object_type=object_type,
                object_code=object_code,
                stat_date=effective_stat_date,
                granularity=granularity,
                country=c or "ID",
                scene=scene,
                os=os,
                customer_group=customer_group,
                app_id=app_id,
                channel=channel,
                aggregation_level=aggregation_level,
            )
            kpi_cards = build_kpi_cards(object_type, metric_rows, rules)
            latest_metrics = [serialize_metric_row(row, rules) for row in metric_rows]
            overall_status = latest_status_for_cards(kpi_cards)
            chart_type, distribution = pick_distribution(object_type, metric_rows)

            alerts_filters = [AlertEvent.object_type == object_type, AlertEvent.object_code == object_code]
            if c:
                alerts_filters.append(AlertEvent.country == c)
            alerts_r = await db.execute(select(AlertEvent).where(*alerts_filters).order_by(AlertEvent.created_at.desc()).limit(10))
            latest_alerts = [
                {
                    "event_id": ev.id,
                    "metric_code": ev.metric_code,
                    "level": ev.level,
                    "stat_date": ev.stat_date,
                    "current_value": ev.current_value,
                    "reason_text": ev.reason_text,
                    "suppressed_by_event_id": ev.suppressed_by_event_id,
                    "metric_display": metric_display(ev.metric_code, ev.current_value),
                    "dimension_display": format_dimension_display(ev),
                }
                for ev in alerts_r.scalars().all()
            ]
            return ok({
                "object": obj,
                "latest_status": overall_status,
                "kpi_cards": kpi_cards,
                "latest_metrics": latest_metrics,
                "latest_alerts": latest_alerts,
                "distribution": distribution,
                "chart_type": chart_type,
                "requested_stat_date": requested_stat_date,
                "effective_stat_date": effective_stat_date,
                "query_unavailable_reason": query_unavailable_reason,
                "query_available_dates_1d": query_available_dates,
            })

        obj_filters = [
            MonitorObject.object_type == object_type,
            MonitorObject.object_code == object_code,
        ]
        if c:
            obj_filters.append(or_(MonitorObject.country == c, MonitorObject.country == "ALL"))
        obj_r = await db.execute(select(MonitorObject).where(*obj_filters))
        obj = obj_r.scalars().first()
        if obj is None:
            return err(f"MonitorObject {object_type}/{object_code} not found", code=404)

        if stat_date is None:
            latest_r = await db.execute(select(func.max(MetricResult.stat_date)).where(MetricResult.object_type == object_type, MetricResult.object_code == object_code, MetricResult.granularity == granularity))
            stat_date = latest_r.scalar()

        rules_r = await db.execute(select(AlertRuleConfig).where(AlertRuleConfig.rule_status == "active", AlertRuleConfig.alert_enabled == 1))
        rules = list(rules_r.scalars().all())

        mr_filters = [
            MetricResult.object_type == object_type,
            MetricResult.object_code == object_code,
            MetricResult.aggregation_level == aggregation_level,
        ]
        if stat_date:
            mr_filters.append(MetricResult.stat_date == stat_date)
        if c:
            mr_filters.append(MetricResult.country == c)

        mr_r = await db.execute(select(MetricResult).where(*mr_filters).order_by(MetricResult.metric_code))
        metric_rows = mr_r.scalars().all()
        if not metric_rows and c:
            fallback_filters = [
                MetricResult.object_type == object_type,
                MetricResult.object_code == object_code,
                MetricResult.aggregation_level == aggregation_level,
                or_(MetricResult.country == c, MetricResult.country == "ALL"),
            ]
            if stat_date:
                fallback_filters.append(MetricResult.stat_date == stat_date)
            fallback_r = await db.execute(select(MetricResult).where(*fallback_filters).order_by(MetricResult.metric_code))
            metric_rows = fallback_r.scalars().all()

        kpi_cards = build_kpi_cards(object_type, metric_rows, rules)
        latest_metrics = [serialize_metric_row(row, rules) for row in metric_rows]
        overall_status = latest_status_for_cards(kpi_cards)
        chart_type, distribution = pick_distribution(object_type, metric_rows)

        # latest_alerts: scope matches the detail query's country filter
        alerts_filters = [AlertEvent.object_type == object_type, AlertEvent.object_code == object_code]
        if c:
            alerts_filters.append(AlertEvent.country == c)
        alerts_r = await db.execute(select(AlertEvent).where(*alerts_filters).order_by(AlertEvent.created_at.desc()).limit(10))
        latest_alerts = [
            {
                "event_id": ev.id,
                "metric_code": ev.metric_code,
                "level": ev.level,
                "stat_date": ev.stat_date,
                "current_value": ev.current_value,
                "reason_text": ev.reason_text,
                "suppressed_by_event_id": ev.suppressed_by_event_id,
                "metric_display": metric_display(ev.metric_code, ev.current_value),
                "dimension_display": format_dimension_display(ev),
            }
            for ev in alerts_r.scalars().all()
        ]

        return ok({
            "object": {"object_id": obj.id, "object_type": obj.object_type, "object_code": obj.object_code, "object_name": obj.object_name, "country": obj.country, "description": obj.description, "is_active": obj.is_active},
            "latest_status": overall_status,
            "kpi_cards": kpi_cards,
            "latest_metrics": latest_metrics,
            "latest_alerts": latest_alerts,
            "distribution": distribution,
            "chart_type": chart_type,
        })
    except UnsupportedClickHouseCountry as e:
        return err(str(e), code=400)
    except Exception as e:
        return err(str(e))
