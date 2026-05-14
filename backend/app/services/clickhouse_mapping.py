"""Whitelist mapping from country context to ClickHouse mock tables."""
from __future__ import annotations

from dataclasses import dataclass


class UnsupportedClickHouseCountry(ValueError):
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


def resolve_clickhouse_table(country: str | None = "ID") -> ClickHouseTableMapping:
    normalized = (country or "ID").strip().upper()
    mapping = _MAPPINGS.get(normalized)
    if mapping is None:
        raise UnsupportedClickHouseCountry(f"unsupported ClickHouse country: {normalized or '<empty>'}")
    return mapping
