"""
Rule registry: loads active rules from DB and matches them to metric rows.
"""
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
    rule: Any          # AlertRuleConfig ORM row
    sort_key: tuple
    scope_dict: dict


@dataclass
class MatchResult:
    matched_rule: Optional[Any]
    candidates: list
    trace: str
    sort_key: Optional[tuple]


class RuleRegistry:
    def __init__(self, rules: list) -> None:
        """Initialize with a list of active AlertRuleConfig ORM objects."""
        self._rules = rules
        # Pre-parse scope expressions
        self._parsed_scopes: dict[int, dict] = {}
        for rule in rules:
            try:
                self._parsed_scopes[rule.id] = parse_scope_expr(rule.analysis_scope_expr)
            except ValueError:
                self._parsed_scopes[rule.id] = {}

    @classmethod
    async def from_db(cls) -> "RuleRegistry":
        """Load all active rules from DB."""
        async with AsyncSessionLocal() as session:
            result = await session.execute(
                select(AlertRuleConfig).where(AlertRuleConfig.rule_status == "active")
            )
            rules = result.scalars().all()
        return cls(list(rules))

    def match(
        self,
        object_type: str,
        object_code: str,
        metric_code: str,
        country: str,
        scene: str = "ALL",
        os: str = "ALL",
        customer_group: str = "ALL",
    ) -> MatchResult:
        """Find the best matching rule using v3 sort_key."""
        metric_dims = {
            "scene": scene,
            "os": os,
            "customer_group": customer_group,
        }

        candidates: list[RuleCandidate] = []

        for rule in self._rules:
            # Hard filters
            if rule.object_type != object_type:
                continue
            if rule.metric_code != metric_code:
                continue
            if rule.country not in (country, "ALL"):
                continue
            if rule.object_code not in (object_code, "ALL"):
                continue

            scope_dict = self._parsed_scopes.get(rule.id, {})
            if not scope_match(scope_dict, metric_dims):
                continue

            sort_key = (
                RULE_LEVEL_RANK.get(rule.rule_level, 0),
                1 if rule.country != "ALL" else 0,
                1 if rule.object_code != "ALL" else 0,
                len(scope_dict),
            )
            candidates.append(
                RuleCandidate(rule=rule, sort_key=sort_key, scope_dict=scope_dict)
            )

        if not candidates:
            return MatchResult(
                matched_rule=None,
                candidates=[],
                trace="未找到匹配规则。",
                sort_key=None,
            )

        winner = max(candidates, key=lambda c: c.sort_key)
        rule = winner.rule
        n = len(candidates)

        level_rank = RULE_LEVEL_RANK.get(rule.rule_level, 0)
        if level_rank == 3:
            trace = (
                f"最终命中：特殊对象规则 [{rule.rule_code}]。"
                f"原因：该规则精确匹配 object_code={rule.object_code}，"
                f"优先级高于国家默认规则和全局默认规则。"
                f"候选规则共 {n} 条。"
            )
        elif level_rank == 2:
            trace = (
                f"最终命中：国家默认规则 [{rule.rule_code}]。"
                f"原因：{rule.country} 国家规则覆盖全局默认规则。"
                f"候选规则共 {n} 条。"
            )
        else:
            trace = (
                f"最终命中：全局默认规则 [{rule.rule_code}]。"
                f"候选规则共 {n} 条。"
            )

        return MatchResult(
            matched_rule=rule,
            candidates=candidates,
            trace=trace,
            sort_key=winner.sort_key,
        )


# ---------------------------------------------------------------------------
# Phase 2 spec functions
# ---------------------------------------------------------------------------

def _hierarchy_levels(rule) -> list[str]:
    """Extract list of aggregation levels from a rule's aggregation_hierarchy."""
    if not rule.aggregation_hierarchy:
        return []
    return [lvl.strip() for lvl in rule.aggregation_hierarchy.split(">")]


def find_rule(metric_result, rules: list):
    """
    Match a MetricResult to the best applicable AlertRuleConfig.

    Priority (highest wins):
      3 – object level: rule_level="object", object_code matches, country matches
      2 – country level: rule_level="country", object_code="ALL", country matches
      1 – global level: rule_level="global", object_code="ALL", country="ALL"

    Only considers rules where:
      - rule_status="active"
      - alert_enabled=1
      - object_type matches
      - metric_code matches
      - aggregation_hierarchy is not None and metric_result.aggregation_level is in it

    Returns the best matching AlertRuleConfig or None.
    """
    result, _ = find_rule_for_result(metric_result, rules)
    return result


def find_rule_for_result(metric_result, rules: list) -> tuple:
    """
    Returns (rule, match_reason) where match_reason is
    'object' / 'country' / 'global' / 'no_rule'.
    """
    # Normalise attribute access for both ORM objects and dicts
    def _get(obj, attr):
        if isinstance(obj, dict):
            return obj.get(attr)
        return getattr(obj, attr, None)

    mr_object_type = _get(metric_result, "object_type")
    mr_object_code = _get(metric_result, "object_code")
    mr_metric_code = _get(metric_result, "metric_code")
    mr_country = _get(metric_result, "country") or "ALL"
    mr_agg_level = _get(metric_result, "aggregation_level") or "ALL"

    best_rule = None
    best_priority = 0
    best_reason = "no_rule"

    for rule in rules:
        # Basic eligibility
        if rule.rule_status != "active":
            continue
        if rule.alert_enabled != 1:
            continue
        if rule.object_type != mr_object_type:
            continue
        if rule.metric_code != mr_metric_code:
            continue
        if not rule.aggregation_hierarchy:
            continue
        if mr_agg_level not in _hierarchy_levels(rule):
            continue

        # Determine priority by rule_level
        rl = rule.rule_level
        if rl == "object":
            if rule.object_code != mr_object_code:
                continue
            if rule.country not in (mr_country, "ALL"):
                continue
            priority = 3
            reason = "object"
        elif rl == "country":
            if rule.object_code != "ALL":
                continue
            if rule.country != mr_country:
                continue
            priority = 2
            reason = "country"
        elif rl == "global":
            if rule.object_code != "ALL":
                continue
            if rule.country != "ALL":
                continue
            priority = 1
            reason = "global"
        else:
            continue

        if priority > best_priority:
            best_priority = priority
            best_rule = rule
            best_reason = reason

    return best_rule, best_reason
