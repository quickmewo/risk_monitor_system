"""Object value distribution blocks for alert details."""
from __future__ import annotations

import json
from typing import Any

from app.services.clickhouse_client import ClickHouseClient, ClickHouseQueryError
from app.services.clickhouse_mapping import UnsupportedClickHouseCountry, resolve_clickhouse_table


async def build_chart_blocks(event: Any, reason_struct: dict | None = None) -> list[dict]:
    reason_struct = reason_struct or _parse_reason_struct(event)
    if _value(event, "object_type") == "feature" and _value(event, "metric_code") == "missing_rate":
        return [await _build_feature_missing_rate_block(event, reason_struct)]
    return []


async def _build_feature_missing_rate_block(event: Any, reason_struct: dict) -> dict:
    counts = _counts_from_metric_extra(reason_struct)
    data_source = "alert_snapshot"
    if counts is None:
        counts = await _counts_from_clickhouse(event, reason_struct)
        data_source = "clickhouse_realtime" if counts is not None else "unavailable"

    base = {
        "block_type": "object_value_distribution",
        "title": f"{_value(event, 'object_code')} 取值分布",
        "object_code": _value(event, "object_code"),
        "metric_context": _value(event, "metric_code"),
        "data_source": data_source,
        "baseline": {
            "has_baseline": False,
            "unavailable_reason": "ClickHouse mock source 暂未提供 baseline distribution",
        },
    }
    if counts is None:
        return {
            **base,
            "has_data": False,
            "unavailable_reason": f"当前未返回 {_value(event, 'object_code')} 的取值分布数据",
            "charts": [],
        }

    total_count = counts["total_count"]
    missing_count = counts["missing_count"]
    missing_rate = missing_count / total_count if total_count else None
    non_missing_rate = 1 - missing_rate if missing_rate is not None else None
    return {
        **base,
        "has_data": True,
        "charts": [
            {
                "chart_type": "missing_non_missing_ratio",
                "xAxis": ["缺失", "非缺失"],
                "current": [missing_rate, non_missing_rate],
                "unit": "ratio",
                "extra": {
                    "missing_count": missing_count,
                    "non_missing_count": total_count - missing_count,
                    "total_count": total_count,
                },
            },
            {
                "chart_type": "value_bins",
                "has_data": False,
                "unavailable_reason": f"当前接口尚未回查 {_value(event, 'object_code')} 非缺失分箱",
            },
        ],
    }


def _counts_from_metric_extra(reason_struct: dict) -> dict | None:
    metric_extra = reason_struct.get("metric_extra")
    if not isinstance(metric_extra, dict):
        return None
    total_count = metric_extra.get("total_count")
    missing_count = metric_extra.get("missing_count")
    if total_count is None or missing_count is None:
        return None
    return {"total_count": int(total_count), "missing_count": int(missing_count)}


async def _counts_from_clickhouse(event: Any, reason_struct: dict) -> dict | None:
    if reason_struct.get("source") != "clickhouse":
        return None
    if _value(event, "country") != "ID" or _value(event, "object_code") != "credit_score":
        return None
    try:
        mapping = resolve_clickhouse_table(_value(event, "country"))
    except UnsupportedClickHouseCountry:
        return None
    source_table = reason_struct.get("source_table")
    if source_table and source_table != mapping.full_table:
        return None

    where_parts = [
        f"ds = toDate('{_escape(_value(event, 'stat_date'))}')",
        f"scene = '{_escape(_value(event, 'scene'))}'",
        f"segment = '{_escape(_value(event, 'customer_group'))}'",
        f"os = '{_escape(_value(event, 'os'))}'",
    ]
    if _value(event, "aggregation_level") in {"app_id", "app_id+channel"}:
        where_parts.append(f"app_id = '{_escape(_value(event, 'app_id'))}'")
    if _value(event, "aggregation_level") == "app_id+channel":
        where_parts.append(f"channel = '{_escape(_value(event, 'channel'))}'")

    query = f"""
        SELECT
            count() AS total_count,
            countIf(isNull(credit_score)) AS missing_count
        FROM {mapping.full_table}
        WHERE {' AND '.join(where_parts)}
        FORMAT JSON
    """
    try:
        payload = await ClickHouseClient().execute(query)
    except ClickHouseQueryError:
        return None
    rows = payload.get("data") or []
    if not rows:
        return None
    return {
        "total_count": int(rows[0].get("total_count") or 0),
        "missing_count": int(rows[0].get("missing_count") or 0),
    }


def _parse_reason_struct(event: Any) -> dict:
    raw = _value(event, "reason_struct_json")
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _escape(value: Any) -> str:
    return str(value or "").replace("'", "''")


def _value(obj: Any, attr: str, default=None):
    if isinstance(obj, dict):
        return obj.get(attr, default)
    return getattr(obj, attr, default)
