"""Whitelist mapping from country context to ClickHouse tables and fields."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from app.core.config import get_clickhouse_settings
from app.services.clickhouse_client import ClickHouseClient, ClickHouseQueryError
from app.services.metadata_catalog import MetadataCatalog, MetadataCatalogUnavailableError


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
            "channel": "utm_source",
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


def resolve_clickhouse_table(country: str | None = "ID", bid: str | None = None) -> ClickHouseTableMapping:
    normalized = _normalize_country(country)
    explicit_bid = (bid or "").strip().lower() or None
    metadata_catalog = MetadataCatalog()
    if metadata_catalog.is_enabled():
        try:
            resolution = metadata_catalog.resolve_country_bids(normalized)
            resolved_bid = explicit_bid or resolution.primary_bid
            if resolved_bid not in resolution.bids:
                raise UnsupportedClickHouseCountry(
                    f"unsupported ClickHouse bid for country {normalized}: {resolved_bid}"
                )
            database = get_clickhouse_settings().database
            preferred_table = f"decision_{resolved_bid}"
            table = preferred_table if _clickhouse_table_exists(database, preferred_table) else _fallback_table_for_country(normalized)
            return ClickHouseTableMapping(
                country=resolution.country,
                bid=resolved_bid,
                database=database,
                table=table,
            )
        except MetadataCatalogUnavailableError:
            pass

    mapping = _MAPPINGS.get(normalized)
    if mapping is None:
        raise UnsupportedClickHouseCountry(f"unsupported ClickHouse country: {normalized or '<empty>'}")
    if explicit_bid and explicit_bid != mapping.bid:
        raise UnsupportedClickHouseCountry(f"unsupported ClickHouse bid for country {normalized}: {explicit_bid}")
    return mapping


def list_supported_clickhouse_countries() -> list[str]:
    countries: list[str] = []
    metadata_catalog = MetadataCatalog()
    if metadata_catalog.is_enabled():
        try:
            for country in metadata_catalog.list_countries():
                if supports_clickhouse_country(country):
                    countries.append(country)
        except MetadataCatalogUnavailableError:
            countries = []
    if countries:
        return countries
    return [country for country in sorted(_MAPPINGS) if supports_clickhouse_country(country)]


@lru_cache(maxsize=64)
def supports_clickhouse_country(country: str | None = "ID") -> bool:
    try:
        mapping = resolve_clickhouse_table(country)
    except UnsupportedClickHouseCountry:
        return False
    return bool(mapping.table and _clickhouse_table_exists(mapping.database, mapping.table))


def get_clickhouse_field_mapping(country: str | None = "ID") -> dict[str, Any]:
    normalized = _normalize_country(country)
    mapping = CLICKHOUSE_FIELD_MAPPINGS.get(normalized) or CLICKHOUSE_FIELD_MAPPINGS.get("ID")
    if mapping is None:
        raise UnsupportedClickHouseCountry(f"unsupported ClickHouse country: {normalized or '<empty>'}")
    return mapping


def get_date_column(country: str | None = "ID") -> str:
    return str(get_clickhouse_field_mapping(country)["date_column"])


def get_dimension_column(country: str | None, logical_name: str, bid: str | None = None) -> str:
    dimensions = get_clickhouse_field_mapping(country).get("dimensions") or {}
    column = dimensions.get(logical_name)
    if not column:
        raise UnsupportedClickHouseLogicalField(f"unsupported ClickHouse dimension field: {logical_name}")
    if logical_name == "channel" and _uses_legacy_feature_table(country, bid):
        return "channel"
    return str(column)


def get_feature_column(country: str | None, object_code: str) -> str:
    features = get_clickhouse_field_mapping(country).get("features") or {}
    column = features.get(object_code)
    if column:
        return str(column)
    if not object_code or not object_code.strip():
        raise UnsupportedClickHouseLogicalField("unsupported ClickHouse feature field: <empty>")
    return str(object_code).strip()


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


@lru_cache(maxsize=64)
def _clickhouse_table_exists(database: str, table: str) -> bool:
    try:
        payload = ClickHouseClient()._execute_sync(
            """
            SELECT count() AS matched
            FROM system.tables
            WHERE database = {database:String}
              AND name = {table:String}
            FORMAT JSON
            """,
            {"database": database, "table": table},
        )
    except ClickHouseQueryError:
        return False
    rows = payload.get("data") or []
    return bool(rows and int(rows[0].get("matched") or 0) > 0)


def _fallback_table_for_country(country: str) -> str:
    mapping = _MAPPINGS.get(country)
    if mapping is not None:
        return mapping.table
    return "feature_id01"


def _uses_legacy_feature_table(country: str | None, bid: str | None = None) -> bool:
    try:
        mapping = resolve_clickhouse_table(country, bid=bid)
    except UnsupportedClickHouseCountry:
        return False
    return mapping.table == "feature_id01"
