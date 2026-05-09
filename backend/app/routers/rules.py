"""Rules API endpoints."""
from __future__ import annotations
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from typing import Optional
from fastapi import APIRouter, Depends
from sqlalchemy import select, func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.models import AlertRuleConfig
from app.routers.common import ok, err
from evaluator.rule_registry import RuleRegistry

router = APIRouter(prefix="/rules", tags=["rules"])


@router.get("/effective")
async def effective_rule(
    object_type: str,
    object_code: str,
    metric_code: str,
    country: str = "ALL",
    scene: str = "ALL",
    os: str = "ALL",
    customer_group: str = "ALL",
    db: AsyncSession = Depends(get_db),
):
    try:
        rules_r = await db.execute(
            select(AlertRuleConfig).where(
                AlertRuleConfig.rule_status == "active",
                AlertRuleConfig.alert_enabled == 1,
            )
        )
        rules = list(rules_r.scalars().all())
        registry = RuleRegistry(rules)
        result = registry.match(
            object_type=object_type,
            object_code=object_code,
            metric_code=metric_code,
            country=country,
            scene=scene,
            os=os,
            customer_group=customer_group,
        )
        matched = None
        if result.matched_rule:
            r = result.matched_rule
            matched = {
                "rule_code": r.rule_code,
                "rule_name": r.rule_name,
                "rule_level": r.rule_level,
                "direction": r.direction,
                "p1_threshold": r.p1_threshold,
                "p0_threshold": r.p0_threshold,
                "threshold_unit": r.threshold_unit,
                "aggregation_hierarchy": r.aggregation_hierarchy,
            }
        candidates = [
            {"rule_code": c.rule.rule_code, "rule_level": c.rule.rule_level, "sort_key": list(c.sort_key)}
            for c in result.candidates
        ]
        return ok({"matched": matched, "candidates": candidates, "trace": result.trace})
    except Exception as e:
        return err(str(e))


@router.get("")
async def list_rules(
    rule_level: Optional[str] = None,
    country: Optional[str] = None,
    object_type: Optional[str] = None,
    metric_code: Optional[str] = None,
    rule_status: Optional[str] = None,
    keyword: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    db: AsyncSession = Depends(get_db),
):
    try:
        filters = []
        if rule_level:
            filters.append(AlertRuleConfig.rule_level == rule_level)
        if country:
            filters.append(AlertRuleConfig.country == country)
        if object_type:
            filters.append(AlertRuleConfig.object_type == object_type)
        if metric_code:
            filters.append(AlertRuleConfig.metric_code == metric_code)
        if rule_status:
            filters.append(AlertRuleConfig.rule_status == rule_status)
        if keyword:
            kw = f"%{keyword}%"
            filters.append(or_(
                AlertRuleConfig.rule_code.like(kw),
                AlertRuleConfig.rule_name.like(kw),
            ))

        total_r = await db.execute(
            select(func.count()).select_from(AlertRuleConfig).where(*filters)
        )
        total = total_r.scalar() or 0
        offset = (page - 1) * page_size
        rows_r = await db.execute(
            select(AlertRuleConfig).where(*filters)
            .order_by(AlertRuleConfig.rule_level, AlertRuleConfig.rule_code)
            .offset(offset).limit(page_size)
        )
        rows = rows_r.scalars().all()
        items = [{
            "rule_id": r.rule_id,
            "rule_code": r.rule_code,
            "rule_name": r.rule_name,
            "rule_level": r.rule_level,
            "rule_status": r.rule_status,
            "alert_enabled": r.alert_enabled,
            "object_type": r.object_type,
            "object_code": r.object_code,
            "metric_code": r.metric_code,
            "country": r.country,
            "direction": r.direction,
            "compare_type": r.compare_type,
            "baseline_type": r.baseline_type,
            "p1_threshold": r.p1_threshold,
            "p0_threshold": r.p0_threshold,
            "threshold_unit": r.threshold_unit,
            "aggregation_hierarchy": r.aggregation_hierarchy,
            "remark": r.remark,
        } for r in rows]
        return ok({"total": total, "page": page, "page_size": page_size, "items": items})
    except Exception as e:
        return err(str(e))
