import os
import sys

import pytest
from httpx import ASGITransport, AsyncClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.main import app
from app.routers import clickhouse_probe
from app.services.clickhouse_mapping import get_rule_column


class _FakeClickHouseClient:
    def __init__(self, payload):
        self.payload = payload

    async def execute(self, query, params=None):
        return self.payload


async def _get(path: str, monkeypatch, payload: dict):
    monkeypatch.setattr(clickhouse_probe, "get_clickhouse_client", lambda: _FakeClickHouseClient(payload))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(path)


async def test_framework_metric_preview_missing_rate(monkeypatch):
    response = await _get(
        "/api/v1/clickhouse/probe/framework-metric-preview"
        "?country=ID&object_type=feature&object_code=credit_score&metric_code=missing_rate"
        "&stat_date=2026-05-07&granularity=1d&scene=approval&os=Android"
        "&customer_group=new&app_id=app_175&channel=ALL",
        monkeypatch,
        {"data": [{"missing_count": 58, "total_count": 60, "non_missing_count": 2}]},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["mode"] == "framework_preview"
    assert data["write_to_metric_result"] is False
    assert data["write_to_alert_event"] is False
    metric_result = data["metric_result"]
    assert metric_result["object_type"] == "feature"
    assert metric_result["metric_code"] == "missing_rate"
    assert metric_result["current_value"] == pytest.approx(58 / 60)
    assert metric_result["sample_count"] == 60
    assert metric_result["extra_json"]["missing_count"] == 58


@pytest.mark.parametrize(("metric_code", "value"), [("mean", 0.52), ("std", 0.13), ("skew", -0.1)])
async def test_framework_metric_preview_model_score_display_only(metric_code, value, monkeypatch):
    response = await _get(
        f"/api/v1/clickhouse/probe/framework-metric-preview"
        f"?country=ID&object_type=model_score&object_code=risk_score_model&metric_code={metric_code}"
        f"&stat_date=2026-05-07&granularity=1d",
        monkeypatch,
        {
            "data": [
                {
                    "mean": 0.52,
                    "std": 0.13,
                    "skew": -0.1,
                    "total_count": 180,
                    "non_null_count": 180,
                    "null_count": 0,
                }
            ]
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    metric_result = body["data"]["metric_result"]
    assert metric_result["current_value"] == value
    assert metric_result["extra_json"]["is_display_only"] is True
    assert metric_result["extra_json"]["should_generate_alert"] is False


async def test_framework_metric_preview_rule_approval_rate(monkeypatch):
    response = await _get(
        "/api/v1/clickhouse/probe/framework-metric-preview"
        "?country=ID&object_type=rule&object_code=approve&metric_code=approval_rate"
        "&stat_date=2026-05-07&granularity=1d&scene=approval",
        monkeypatch,
        {"data": [{"hit_count": 72, "total_count": 100, "rate": 0.72}]},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    metric_result = body["data"]["metric_result"]
    assert metric_result["current_value"] == 0.72
    assert metric_result["extra_json"]["rule_column"] == get_rule_column("ID", "approve")


async def test_framework_metric_preview_rule_hit_rate(monkeypatch):
    response = await _get(
        "/api/v1/clickhouse/probe/framework-metric-preview"
        "?country=ID&object_type=rule&object_code=high_risk_reject&metric_code=hit_rate"
        "&stat_date=2026-05-07&granularity=1d&scene=approval",
        monkeypatch,
        {"data": [{"hit_count": 13, "total_count": 100, "rate": 0.13}]},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    metric_result = body["data"]["metric_result"]
    assert metric_result["current_value"] == 0.13
    assert metric_result["extra_json"]["rule_column"] == get_rule_column("ID", "high_risk_reject")


async def test_framework_metric_preview_rejects_invalid_country(monkeypatch):
    response = await _get(
        "/api/v1/clickhouse/probe/framework-metric-preview"
        "?country=NG&object_type=feature&object_code=credit_score&metric_code=missing_rate"
        "&stat_date=2026-05-07&granularity=1d",
        monkeypatch,
        {"data": []},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 1
    assert body["message"] == "unsupported clickhouse country"


async def test_framework_metric_preview_rejects_invalid_metric(monkeypatch):
    response = await _get(
        "/api/v1/clickhouse/probe/framework-metric-preview"
        "?country=ID&object_type=feature&object_code=credit_score&metric_code=unknown"
        "&stat_date=2026-05-07&granularity=1d",
        monkeypatch,
        {"data": []},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 1
    assert body["message"] == "unsupported framework metric preview parameter"


async def test_framework_metric_preview_rejects_unsafe_column(monkeypatch):
    response = await _get(
        "/api/v1/clickhouse/probe/framework-metric-preview"
        "?country=ID&object_type=feature&object_code=credit_score;DROP&metric_code=missing_rate"
        "&stat_date=2026-05-07&granularity=1d",
        monkeypatch,
        {"data": []},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 1
    assert body["message"] == "unsafe clickhouse identifier"
