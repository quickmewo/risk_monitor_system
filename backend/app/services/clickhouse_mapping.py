"""Whitelist mapping from country context to ClickHouse tables and fields."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class UnsupportedClickHouseCountry(ValueError):
    pass


class UnsupportedClickHouseLogicalField(ValueError):
    pass


@dataclass(frozen=True)
class ClickHouseTableMapping:
    country: str
    bid: str
    database: str
    table: str

    @property
    def full_table(self) -> str:
        return f"{self.database}.{self.table}"

    def as_dict(self) -> dict:
        return {
            "country": self.country,
            "bid": self.bid,
            "database": self.database,
            "table": self.table,
            "full_table": self.full_table,
        }


_MAPPINGS = {
    "ID": ClickHouseTableMapping(country="ID", bid="id01", database="udp", table="feature_id01"),
}


CLICKHOUSE_FIELD_MAPPINGS: dict[str, dict[str, Any]] = {
    "ID": {
        "date_column": "ds",
        "dimensions": {
            "scene": "scene",
            "os": "os",
            "customer_group": "segment",
            "app_id": "app_id",
            "channel": "channel",
        },
        "features": {
            "credit_score": "credit_score",
        },
        "model_scores": {
            "risk_score_model": {
                "score_column": "risk_score_model",
                "label_column": "y_label",
                "positive_label": 1,
                "positive_label_meaning": "bad_sample",
                "score_direction": "higher_risk",
            }
        },
        "rules": {
            "approve": "rule__approve",
            "high_risk_reject": "rule__high_risk_reject",
        },
    }
}


def _normalize_country(country: str | None = "ID") -> str:
    return (country or "ID").strip().upper()


def resolve_clickhouse_table(country: str | None = "ID") -> ClickHouseTableMapping:
    normalized = _normalize_country(country)
    mapping = _MAPPINGS.get(normalized)
    if mapping is None:
        raise UnsupportedClickHouseCountry(f"unsupported ClickHouse country: {normalized or '<empty>'}")
    return mapping


def get_clickhouse_field_mapping(country: str | None = "ID") -> dict[str, Any]:
    normalized = _normalize_country(country)
    mapping = CLICKHOUSE_FIELD_MAPPINGS.get(normalized)
    if mapping is None:
        raise UnsupportedClickHouseCountry(f"unsupported ClickHouse country: {normalized or '<empty>'}")
    return mapping


def get_date_column(country: str | None = "ID") -> str:
    return str(get_clickhouse_field_mapping(country)["date_column"])


def get_dimension_column(country: str | None, logical_name: str) -> str:
    dimensions = get_clickhouse_field_mapping(country).get("dimensions") or {}
    column = dimensions.get(logical_name)
    if not column:
        raise UnsupportedClickHouseLogicalField(f"unsupported ClickHouse dimension field: {logical_name}")
    return str(column)


def get_feature_column(country: str | None, object_code: str) -> str:
    features = get_clickhouse_field_mapping(country).get("features") or {}
    column = features.get(object_code)
    if not column:
        raise UnsupportedClickHouseLogicalField(f"unsupported ClickHouse feature field: {object_code}")
    return str(column)


def get_model_score_config(country: str | None, object_code: str) -> dict[str, Any]:
    scores = get_clickhouse_field_mapping(country).get("model_scores") or {}
    config = scores.get(object_code)
    if not config:
        raise UnsupportedClickHouseLogicalField(f"unsupported ClickHouse model score field: {object_code}")
    return dict(config)


def get_rule_column(country: str | None, object_code: str) -> str:
    rules = get_clickhouse_field_mapping(country).get("rules") or {}
    column = rules.get(object_code)
    if not column:
        raise UnsupportedClickHouseLogicalField(f"unsupported ClickHouse rule field: {object_code}")
    return str(column)
