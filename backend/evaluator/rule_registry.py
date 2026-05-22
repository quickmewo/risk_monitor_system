"""Rule registry: loads active rules from DB and matches them to metric rows."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Optional, Any

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models import AlertRuleConfig
from evaluator.scope_parser import parse_scope_expr, scope_match

RULE_LEVEL_RANK = {"object": 3, "country": 2, "global": 1}


@dataclass
class RuleCandidate:
    rule: Any
    sort_key: tuple
    scope_dict: dict[str, str]


@dataclass
class MatchResult:
    matched_rule: Optional[Any]
    candidates: list[RuleCandidate]
    trace: str
    sort_key: Optional[tuple]


def _get(obj: Any, attr: str, default=None):
    if isinstance(obj, dict):
        return obj.get(attr, default)
    return getattr(obj, attr, default)


def _hierarchy_levels(rule: Any) -> list[str]:
    hierarchy = _get(rule, "aggregation_hierarchy") or "ALL"
    return [lvl.strip() for lvl in hierarchy.split(">") if lvl.strip()]


class RuleRegistry:
    def __init__(self, rules: list) -> None:
        self._rules = rules
        self._parsed_scopes: dict[int, dict[str, str] | None] = {}
        for rule in rules:
            try:
                self._parsed_scopes[rule.id] = parse_scope_expr(_get(rule, "analysis_scope_expr") or "ALL")
            except ValueError:
                self._parsed_scopes[rule.id] = None

    @classmethod
    async def from_db(cls) -> "RuleRegistry":
        async with AsyncSessionLocal() as session:
            result = await session.execute(
                select(AlertRuleConfig).where(AlertRuleConfig.rule_status == "active")
            )
            rules = result.scalars().all()
        return cls(list(rules))

    def _eligible_candidates(
        self,
        *,
        object_type: str,
        object_code: str,
        metric_code: str,
        country: str,
        scene: str = "ALL",
        os: str = "ALL",
        customer_group: str = "ALL",
        aggregation_level: str = "ALL",
    ) -> list[RuleCandidate]:
        metric_dims = {
            "scene": scene,
            "os": os,
            "customer_group": customer_group,
        }
        candidates: list[RuleCandidate] = []
        for rule in self._rules:
            if _get(rule, "rule_status") != "active":
                continue
            if int(_get(rule, "alert_enabled", 0) or 0) != 1:
                continue
            if _get(rule, "object_type") != object_type:
                continue
            if _get(rule, "metric_code") != metric_code:
                continue
            if (_get(rule, "country") or "ALL") not in (country, "ALL"):
                continue
            if (_get(rule, "object_code") or "ALL") not in (object_code, "ALL"):
                continue

            scope_dict = self._parsed_scopes.get(_get(rule, "id"))
            if scope_dict is None:
                continue
            if not scope_match(scope_dict, metric_dims):
                continue
            if aggregation_level not in _hierarchy_levels(rule):
                continue

            sort_key = (
                RULE_LEVEL_RANK.get(_get(rule, "rule_level"), 0),
                1 if (_get(rule, "country") or "ALL") != "ALL" else 0,
                1 if (_get(rule, "object_code") or "ALL") != "ALL" else 0,
                max(len(_hierarchy_levels(rule)) - 1, 0),
                len(scope_dict),
            )
            candidates.append(RuleCandidate(rule=rule, sort_key=sort_key, scope_dict=scope_dict))
        return candidates

    def match(
        self,
        object_type: str,
        object_code: str,
        metric_code: str,
        country: str,
        scene: str = "ALL",
        os: str = "ALL",
        customer_group: str = "ALL",
        aggregation_level: str = "ALL",
    ) -> MatchResult:
        candidates = self._eligible_candidates(
            object_type=object_type,
            object_code=object_code,
            metric_code=metric_code,
            country=country or "ALL",
            scene=scene,
            os=os,
            customer_group=customer_group,
            aggregation_level=aggregation_level or "ALL",
        )
        if not candidates:
            return MatchResult(matched_rule=None, candidates=[], trace="未找到匹配规则。", sort_key=None)

        winner = max(candidates, key=lambda c: c.sort_key)
        rule = winner.rule
        n = len(candidates)
        level_rank = RULE_LEVEL_RANK.get(_get(rule, "rule_level"), 0)
        if level_rank == 3:
            trace = (
                f"最终命中：特殊对象规则 [{_get(rule, 'rule_code')}]。"
                f"原因：该规则精确匹配 object_code={_get(rule, 'object_code')}，"
                f"优先级高于国家默认规则和全局默认规则。候选规则共 {n} 条。"
            )
        elif level_rank == 2:
            trace = (
                f"最终命中：国家默认规则 [{_get(rule, 'rule_code')}]。"
                f"原因：{_get(rule, 'country')} 国家规则覆盖全局默认规则。候选规则共 {n} 条。"
            )
        else:
            trace = f"最终命中：全局默认规则 [{_get(rule, 'rule_code')}]。候选规则共 {n} 条。"
        return MatchResult(matched_rule=rule, candidates=candidates, trace=trace, sort_key=winner.sort_key)


def find_rule(metric_result, rules: list):
    result, _ = find_rule_for_result(metric_result, rules)
    return result


def find_rule_for_result(metric_result, rules: list) -> tuple:
    registry = RuleRegistry(rules)
    result = registry.match(
        object_type=_get(metric_result, "object_type"),
        object_code=_get(metric_result, "object_code"),
        metric_code=_get(metric_result, "metric_code"),
        country=_get(metric_result, "country") or "ALL",
        scene=_get(metric_result, "scene") or "ALL",
        os=_get(metric_result, "os") or "ALL",
        customer_group=_get(metric_result, "customer_group") or "ALL",
        aggregation_level=_get(metric_result, "aggregation_level") or "ALL",
    )
    if result.matched_rule is None:
        return None, "no_rule"
    return result.matched_rule, _get(result.matched_rule, "rule_level") or "no_rule"
