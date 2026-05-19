import os
import sys
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.main import app
from app.routers import clickhouse_probe
from app.schemas.metric_result_dto import MetricResultDTO
from app.services.clickhouse_client import ClickHouseQueryError
from app.services.clickhouse_mapping import get_model_score_config, resolve_clickhouse_table
from app.services.clickhouse_metric_calculator import (
    preview_metric_results,
    preview_credit_score_missing_rate,
    preview_risk_score_model_metric,
    validate_metric_preview_params,
)


class _FakeClickHouseClient:
    def __init__(self, payload=None, error: Exception | None = None):
        self.payload = payload if payload is not None else {"data": _fake_rows()}
        self.error = error
        self.calls = []

    async def execute(self, query, params=None):
        self.calls.append({"query": query, "params": params})
        if self.error:
            raise self.error
        return self.payload


def _fake_rows():
    return [
        {
            "stat_date": "2026-05-07",
            "scene": "approval",
            "os": "iOS",
            "customer_group": "new",
            "app_id": "ALL",
            "channel": "ALL",
            "aggregation_level": "ALL",
            "total_count": 100,
            "missing_count": 12,
            "current_value": 0.12,
        },
        {
            "stat_date": "2026-05-07",
            "scene": "approval",
            "os": "iOS",
            "customer_group": "new",
            "app_id": "app_174",
            "channel": "ALL",
            "aggregation_level": "app_id",
            "total_count": 40,
            "missing_count": 4,
            "current_value": 0.10,
        },
        {
            "stat_date": "2026-05-07",
            "scene": "approval",
            "os": "iOS",
            "customer_group": "new",
            "app_id": "app_174",
            "channel": "FB",
            "aggregation_level": "app_id+channel",
            "total_count": 20,
            "missing_count": 3,
            "current_value": 0.15,
        },
        {
            "stat_date": "2026-05-07",
            "scene": "credit",
            "os": "Android",
            "customer_group": "old",
            "app_id": "app_175",
            "channel": "GG",
            "aggregation_level": "app_id+channel",
            "total_count": 20,
            "missing_count": 1,
            "current_value": 0.05,
        },
    ]


def _fake_risk_score_rows():
    return [
        {
            "stat_date": "2026-05-07",
            "scene": "approval",
            "os": "iOS",
            "customer_group": "new",
            "app_id": "ALL",
            "channel": "ALL",
            "aggregation_level": "ALL",
            "total_count": 100,
            "non_null_count": 97,
            "null_count": 3,
            "mean": 0.56,
            "std": 0.12,
            "skew": -0.2,
        },
        {
            "stat_date": "2026-05-07",
            "scene": "approval",
            "os": "iOS",
            "customer_group": "new",
            "app_id": "app_174",
            "channel": "ALL",
            "aggregation_level": "app_id",
            "total_count": 40,
            "non_null_count": 39,
            "null_count": 1,
            "mean": 0.61,
            "std": 0.10,
            "skew": 0.05,
        },
        {
            "stat_date": "2026-05-07",
            "scene": "approval",
            "os": "iOS",
            "customer_group": "new",
            "app_id": "app_174",
            "channel": "FB",
            "aggregation_level": "app_id+channel",
            "total_count": 20,
            "non_null_count": 19,
            "null_count": 1,
            "mean": 0.63,
            "std": 0.08,
            "skew": None,
        },
    ]


def test_metric_result_dto_fields():
    dto = MetricResultDTO(
        object_type="feature",
        object_code="credit_score",
        metric_code="missing_rate",
        stat_date="2026-05-07",
        granularity="1d",
        country="ID",
        scene="approval",
        os="iOS",
        customer_group="new",
        app_id="ALL",
        channel="ALL",
        aggregation_level="ALL",
        current_value=0.12,
        sample_count=100,
        extra_json={
            "source": "clickhouse",
            "source_table": "udp.feature_id01",
            "raw_segment": "new",
            "missing_count": 12,
            "total_count": 100,
            "calculation_mode": "realtime_query",
            "history_snapshot": False,
        },
    )

    data = dto.model_dump()
    assert data["object_type"] == "feature"
    assert data["object_code"] == "credit_score"
    assert data["metric_code"] == "missing_rate"
    assert data["baseline_value"] is None
    assert data["extra_json"]["history_snapshot"] is False
    assert data["extra_json"]["calculation_mode"] == "realtime_query"


async def test_calculator_maps_segment_and_aggregation_levels():
    client = _FakeClickHouseClient()
    mapping = resolve_clickhouse_table("ID")

    items = await preview_credit_score_missing_rate(client, mapping, "2026-05-07")

    assert len(items) == 4
    assert client.calls[0]["params"] == {"stat_date": "2026-05-07"}
    assert "nullIf(total_count, 0)" in client.calls[0]["query"]
    assert "{stat_date:String}" in client.calls[0]["query"]
    assert {item.aggregation_level for item in items} == {"ALL", "app_id", "app_id+channel"}

    all_item = next(item for item in items if item.aggregation_level == "ALL")
    app_item = next(item for item in items if item.aggregation_level == "app_id")
    channel_item = next(item for item in items if item.aggregation_level == "app_id+channel")

    assert all_item.customer_group == "new"
    assert all_item.extra_json["raw_segment"] == "new"
    assert all_item.app_id == "ALL"
    assert all_item.channel == "ALL"
    assert app_item.app_id == "app_174"
    assert app_item.channel == "ALL"
    assert channel_item.app_id == "app_174"
    assert channel_item.channel == "FB"


@pytest.mark.parametrize(
    ("metric_code", "expected"),
    [
        ("mean", 0.56),
        ("std", 0.12),
        ("skew", -0.2),
    ],
)
async def test_risk_score_model_metric_dto(metric_code, expected):
    client = _FakeClickHouseClient(payload={"data": _fake_risk_score_rows()})
    mapping = resolve_clickhouse_table("ID")

    items = await preview_risk_score_model_metric(client, mapping, "2026-05-07", metric_code)

    assert len(items) == 3
    assert client.calls[0]["params"] == {"stat_date": "2026-05-07"}
    score_column = get_model_score_config("ID", "risk_score_model")["score_column"]
    assert f"avg({score_column}) AS mean" in client.calls[0]["query"]
    assert f"stddevSamp({score_column}) AS std" in client.calls[0]["query"]
    assert f"skewSamp({score_column}) AS skew" in client.calls[0]["query"]
    assert "{stat_date:String}" in client.calls[0]["query"]

    first = items[0]
    assert first.object_type == "model_score"
    assert first.object_code == "risk_score_model"
    assert first.metric_code == metric_code
    assert first.current_value == expected
    assert first.sample_count == 97
    assert first.extra_json["source_column"] == get_model_score_config("ID", "risk_score_model")["score_column"]
    assert first.extra_json["metric_family"] == "score_distribution_summary"
    assert first.extra_json["total_count"] == 100
    assert first.extra_json["non_null_count"] == 97
    assert first.extra_json["null_count"] == 3
    assert first.extra_json["history_snapshot"] is False
    assert first.extra_json["calculation_mode"] == "realtime_query"


async def test_risk_score_model_current_value_allows_null():
    client = _FakeClickHouseClient(payload={"data": _fake_risk_score_rows()})
    mapping = resolve_clickhouse_table("ID")

    items = await preview_risk_score_model_metric(client, mapping, "2026-05-07", "skew")
    channel_item = next(item for item in items if item.aggregation_level == "app_id+channel")

    assert channel_item.current_value is None
    assert channel_item.sample_count == 19


async def test_preview_metric_results_dispatches_risk_score_model():
    client = _FakeClickHouseClient(payload={"data": _fake_risk_score_rows()})
    mapping = resolve_clickhouse_table("ID")

    items = await preview_metric_results(client, mapping, "risk_score_model", "mean", "2026-05-07")

    assert items[0].object_type == "model_score"
    assert items[0].metric_code == "mean"


@pytest.mark.parametrize(
    ("object_code", "metric_code", "granularity", "stat_date"),
    [
        ("device_risk", "missing_rate", "1d", "2026-05-07"),
        ("credit_score", "psi", "1d", "2026-05-07"),
        ("credit_score", "mean", "1d", "2026-05-07"),
        ("risk_score_model", "missing_rate", "1d", "2026-05-07"),
        ("risk_score_model", "score_summary", "1d", "2026-05-07"),
        ("credit_score", "missing_rate", "1w", "2026-05-07"),
        ("credit_score", "missing_rate", "1d", "2026-05-07;DROP TABLE x"),
        ("credit_score", "missing_rate", "1d", "2026-99-99"),
    ],
)
def test_validate_metric_preview_params_rejects_invalid_values(object_code, metric_code, granularity, stat_date):
    with pytest.raises(ValueError):
        validate_metric_preview_params(object_code, metric_code, granularity, stat_date)


async def test_metric_results_preview_response(monkeypatch):
    fake_client = _FakeClickHouseClient()
    monkeypatch.setattr(clickhouse_probe, "get_clickhouse_client", lambda: fake_client)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/clickhouse/probe/metric-results-preview")

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["mode"] == "realtime_preview"
    assert data["history_snapshot_enabled"] is False
    assert data["country"] == "ID"
    assert data["object_type"] == "feature"
    assert data["object_code"] == "credit_score"
    assert data["metric_code"] == "missing_rate"
    assert data["granularity"] == "1d"
    assert data["stat_date"] == "2026-05-07"
    assert data["count"] == len(data["items"])
    assert data["count"] == 4
    assert {item["aggregation_level"] for item in data["items"]} == {"ALL", "app_id", "app_id+channel"}
    assert data["summary"]["aggregation_level_counts"]["ALL"] == 1
    assert data["summary"]["aggregation_level_counts"]["app_id"] == 1
    assert data["summary"]["aggregation_level_counts"]["app_id+channel"] == 2
    assert data["summary"]["scene_count"] == 2
    assert data["summary"]["customer_group_count"] == 2
    assert data["summary"]["os_count"] == 2
    assert data["summary"]["app_count"] == 2
    assert data["summary"]["channel_count"] == 2
    assert data["items"][0]["extra_json"]["history_snapshot"] is False
    assert data["items"][0]["extra_json"]["calculation_mode"] == "realtime_query"


async def test_metric_results_preview_risk_score_model_response(monkeypatch):
    fake_client = _FakeClickHouseClient(payload={"data": _fake_risk_score_rows()})
    monkeypatch.setattr(clickhouse_probe, "get_clickhouse_client", lambda: fake_client)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(
            "/api/v1/clickhouse/probe/metric-results-preview",
            params={"object_code": "risk_score_model", "metric_code": "std"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["object_type"] == "model_score"
    assert data["object_code"] == "risk_score_model"
    assert data["metric_code"] == "std"
    assert data["count"] == len(data["items"])
    assert data["summary"]["aggregation_level_counts"]["ALL"] == 1
    assert data["summary"]["aggregation_level_counts"]["app_id"] == 1
    assert data["summary"]["aggregation_level_counts"]["app_id+channel"] == 1
    assert data["items"][0]["sample_count"] == 97
    assert data["items"][0]["extra_json"]["source_column"] == "risk_score_model"
    assert data["items"][0]["extra_json"]["metric_family"] == "score_distribution_summary"


@pytest.mark.parametrize(
    "params",
    [
        {"country": "NG"},
        {"object_code": "device_risk"},
        {"metric_code": "psi"},
        {"object_code": "risk_score_model", "metric_code": "missing_rate"},
        {"object_code": "credit_score", "metric_code": "mean"},
        {"object_code": "risk_score_model", "metric_code": "score_summary"},
        {"granularity": "1w"},
        {"stat_date": "not-a-date"},
    ],
)
async def test_metric_results_preview_rejects_invalid_request(params):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/clickhouse/probe/metric-results-preview", params=params)

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 1
    assert body["data"]["error"]


async def test_metric_results_preview_clickhouse_error(monkeypatch):
    monkeypatch.setattr(
        clickhouse_probe,
        "get_clickhouse_client",
        lambda: _FakeClickHouseClient(error=ClickHouseQueryError("connection refused")),
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/clickhouse/probe/metric-results-preview")

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 1
    assert body["message"] == "clickhouse query failed"
    assert body["data"]["connected"] is False
    assert body["data"]["error"] == "connection refused"


def test_stage3_sources_do_not_import_forbidden_runtime_dependencies():
    root = Path(__file__).resolve().parents[1]
    source = "\n".join(
        [
            (root / "app/services/clickhouse_metric_calculator.py").read_text(),
            (root / "app/schemas/metric_result_dto.py").read_text(),
        ]
    )

    assert "from app.models import MetricResult" not in source
    assert "from app.models import AlertEvent" not in source
    assert "RuleEvaluator" not in source
    assert "AsyncSession" not in source
    assert "get_db" not in source
