"""Rules API endpoints."""
from __future__ import annotations
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from typing import Optional
from fastapi import APIRouter, Depends, Body
from sqlalchemy import select, func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.models import AlertRuleConfig
from app.routers.common import ok, err
from app.services.rule_config_service import (
    RuleValidationError,
    apply_rule_payload,
    build_rule_identity,
    serialize_rule,
    validate_rule_payload,
)
from evaluator.rule_registry import RuleRegistry

router = APIRouter(prefix="/rules", tags=["rules"])


def _normalize_country(country: Optional[str]) -> Optional[str]:
    if country is None:
        return None
    c = country.strip().upper()
    return c or None


async def _get_rule_by_id(db: AsyncSession, rule_id: str) -> AlertRuleConfig | None:
    result = await db.execute(select(AlertRuleConfig).where(AlertRuleConfig.rule_id == rule_id))
    return result.scalar_one_or_none()


async def _ensure_unique_rule_code(db: AsyncSession, rule_code: str, existing_rule_id: str | None = None) -> None:
    result = await db.execute(select(AlertRuleConfig).where(AlertRuleConfig.rule_code == rule_code))
    existing = result.scalar_one_or_none()
    if existing and existing.rule_id != existing_rule_id:
        raise RuleValidationError(f"rule_code 已存在: {rule_code}")


@router.get("/effective")
async def effective_rule(
    object_type: str,
    object_code: str,
    metric_code: str,
    country: str = "ALL",
    scene: str = "ALL",
    os: str = "ALL",
    customer_group: str = "ALL",
    aggregation_level: str = "ALL",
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
            aggregation_level=aggregation_level,
        )
        matched = serialize_rule(result.matched_rule) if result.matched_rule else None
        candidates = [
            {
                "rule_code": c.rule.rule_code,
                "rule_level": c.rule.rule_level,
                "sort_key": list(c.sort_key),
            }
            for c in result.candidates
        ]
        return ok({"matched": matched, "candidates": candidates, "trace": result.trace})
    except Exception as e:
        return err(str(e))


@router.post("/validate")
async def validate_rule(
    payload: dict = Body(...),
    current_country: Optional[str] = None,
):
    try:
        normalized, errors, warnings = validate_rule_payload(payload, current_country=_normalize_country(current_country))
        return ok({"normalized": normalized, "errors": errors, "warnings": warnings, "valid": not errors})
    except Exception as e:
        return err(str(e))


@router.get("/{rule_id}")
async def get_rule_detail(
    rule_id: str,
    db: AsyncSession = Depends(get_db),
):
    try:
        row = await _get_rule_by_id(db, rule_id)
        if row is None:
            return err("rule not found", code=404)
        return ok(serialize_rule(row))
    except Exception as e:
        return err(str(e))


@router.post("")
async def create_rule(
    payload: dict = Body(...),
    current_country: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    try:
        normalized, errors, warnings = validate_rule_payload(payload, current_country=_normalize_country(current_country))
        if errors:
            return err("；".join(errors), code=400)
        await _ensure_unique_rule_code(db, normalized["rule_code"])
        rule = AlertRuleConfig(
            rule_id=build_rule_identity("ruleid"),
            version=1,
            **normalized,
        )
        db.add(rule)
        await db.commit()
        await db.refresh(rule)
        return ok({"rule": serialize_rule(rule), "warnings": warnings})
    except RuleValidationError as e:
        return err(str(e), code=400)
    except Exception as e:
        return err(str(e))


@router.put("/{rule_id}")
async def update_rule(
    rule_id: str,
    payload: dict = Body(...),
    current_country: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    try:
        row = await _get_rule_by_id(db, rule_id)
        if row is None:
            return err("rule not found", code=404)
        normalized, errors, warnings = validate_rule_payload(payload, current_country=_normalize_country(current_country))
        if errors:
            return err("；".join(errors), code=400)
        await _ensure_unique_rule_code(db, normalized["rule_code"], existing_rule_id=row.rule_id)
        apply_rule_payload(row, normalized, increment_version=True)
        await db.commit()
        await db.refresh(row)
        return ok({"rule": serialize_rule(row), "warnings": warnings})
    except RuleValidationError as e:
        return err(str(e), code=400)
    except Exception as e:
        return err(str(e))


@router.patch("/{rule_id}/status")
async def update_rule_status(
    rule_id: str,
    payload: dict = Body(...),
    db: AsyncSession = Depends(get_db),
):
    try:
        row = await _get_rule_by_id(db, rule_id)
        if row is None:
            return err("rule not found", code=404)
        rule_status = str(payload.get("rule_status") or "").strip().lower()
        if rule_status not in {"draft", "active", "disabled"}:
            return err("rule_status 非法", code=400)
        row.rule_status = rule_status
        if "alert_enabled" in payload:
            row.alert_enabled = 1 if int(payload.get("alert_enabled") or 0) else 0
        row.version = int(getattr(row, "version", 0) or 0) + 1
        await db.commit()
        await db.refresh(row)
        return ok(serialize_rule(row))
    except Exception as e:
        return err(str(e))


@router.post("/{rule_id}/clone")
async def clone_rule(
    rule_id: str,
    payload: dict = Body(default={}),
    current_country: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    try:
        row = await _get_rule_by_id(db, rule_id)
        if row is None:
            return err("rule not found", code=404)
        base_payload = serialize_rule(row)
        base_payload.pop("rule_id", None)
        base_payload.pop("created_at", None)
        base_payload.pop("updated_at", None)
        base_payload["rule_code"] = str(payload.get("rule_code") or f"{row.rule_code}_clone")
        base_payload["rule_name"] = str(payload.get("rule_name") or f"{row.rule_name} Clone")
        base_payload["rule_status"] = str(payload.get("rule_status") or "draft")
        merged_payload = {**base_payload, **payload}
        normalized, errors, warnings = validate_rule_payload(merged_payload, current_country=_normalize_country(current_country))
        if errors:
            return err("；".join(errors), code=400)
        await _ensure_unique_rule_code(db, normalized["rule_code"])
        cloned = AlertRuleConfig(
            rule_id=build_rule_identity("ruleid"),
            version=1,
            **normalized,
        )
        db.add(cloned)
        await db.commit()
        await db.refresh(cloned)
        return ok({"rule": serialize_rule(cloned), "warnings": warnings})
    except RuleValidationError as e:
        return err(str(e), code=400)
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
        normalized_country = _normalize_country(country)
        if rule_level:
            filters.append(AlertRuleConfig.rule_level == rule_level)
        if normalized_country:
            filters.append(AlertRuleConfig.country == normalized_country)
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

        total_r = await db.execute(select(func.count()).select_from(AlertRuleConfig).where(*filters))
        total = total_r.scalar() or 0
        offset = (page - 1) * page_size
        rows_r = await db.execute(
            select(AlertRuleConfig).where(*filters)
            .order_by(AlertRuleConfig.country.desc(), AlertRuleConfig.rule_level.desc(), AlertRuleConfig.rule_code)
            .offset(offset).limit(page_size)
        )
        rows = rows_r.scalars().all()
        items = [serialize_rule(r) for r in rows]
        return ok({"total": total, "page": page, "page_size": page_size, "items": items})
    except Exception as e:
        return err(str(e))
