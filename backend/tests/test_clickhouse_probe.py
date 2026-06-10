import os
import sys

import pytest
from httpx import ASGITransport, AsyncClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.main import app
from app.routers import clickhouse_probe
from app.services.clickhouse_client import ClickHouseQueryError
from app.services.clickhouse_mapping import UnsupportedClickHouseCountry, list_supported_clickhouse_countries, resolve_clickhouse_table


def test_clickhouse_country_mapping_id():
    mapping = resolve_clickhouse_table("ID")
    assert mapping.country == "ID"
    assert mapping.bid == "id01"
    assert mapping.database == "udp"
    assert mapping.table in {"decision_id01", "feature_id01"}
    assert mapping.full_table in {"udp.decision_id01", "udp.feature_id01"}


def test_clickhouse_country_mapping_lowercase_id():
    mapping = resolve_clickhouse_table("id")
    assert mapping.country == "ID"
    assert mapping.full_table in {"udp.decision_id01", "udp.feature_id01"}


@pytest.mark.parametrize(
    ("country", "bid", "table"),
    [
        ("BD", "bd01", "decision_bd01"),
        ("GH", "gh01", "decision_gh01"),
        ("MX", "mx01", "decision_mx01"),
        ("NG", "ng01", "decision_ng01"),
    ],
)
def test_clickhouse_country_mapping_decision_fallbacks(country, bid, table):
    mapping = resolve_clickhouse_table(country)
    assert mapping.country == country
    assert mapping.bid == bid
    assert mapping.table == table


def test_supported_countries_include_decision_fallbacks():
    assert {"BD", "GH", "ID", "MX", "NG"}.issubset(set(list_supported_clickhouse_countries()))


@pytest.mark.parametrize(
    "country",
    [
        "UNKNOWN",
        "ID; DROP TABLE xxx",
        "udp.feature_id01",
        "feature_id01",
    ],
)
def test_clickhouse_country_mapping_rejects_unsafe_values(country):
    with pytest.raises(UnsupportedClickHouseCountry):
        resolve_clickhouse_table(country)


class _FailingClickHouseClient:
    async def execute(self, query, params=None):
        raise ClickHouseQueryError("connection refused")


async def test_clickhouse_probe_health_failure_does_not_break_app(monkeypatch):
    monkeypatch.setattr(clickhouse_probe, "get_clickhouse_client", lambda: _FailingClickHouseClient())

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/clickhouse/probe/health")

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 1
    assert body["message"] == "clickhouse connection failed"
    assert body["data"]["connected"] is False
