import os
import sys
from dataclasses import dataclass

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import AsyncSessionLocal
from app.main import app
from app.models import AlertEvent, MetricResult
from app.routers import clickhouse_probe
from app.schemas.metric_result_dto import MetricResultDTO
from app.services.clickhouse_client import ClickHouseQueryError
from app.services.realtime_alert_preview import build_alert_previews, build_demo_metric_results
from evaluator.evaluator import evaluate_one


@dataclass
class _Rule:
    id: int = 1
    rule_id: str = "GLOBAL_FEATURE_MISSING_RATE"
    rule_code: str = "GLOBAL_FEATURE_MISSING_RATE"
    rule_name: str = "特征_缺失率"
    rule_level: str = "global"
    rule_status: str = "active"
    alert_enabled: int = 1
    object_type: str = "feature"
    object_code: str = "ALL"
    metric_code: str = "missing_rate"
    country: str = "ALL"
    direction: str = "higher_abnormal"
    p1_threshold: float = 0.9
    p0_threshold: float = 0.95
    threshold_unit: str = "ratio"
    aggregation_hierarchy: str = "ALL>app_id>app_id+channel"


class _FakeClickHouseClient:
    def __init__(self, payload=None, error: Exception | None = None):
        self.payload = payload if payload is not None else {"data": _metric_rows(0.1)}
        self.error = error

    async def execute(self, query, params=None):
        if self.error:
            raise self.error
        return self.payload


def _metric_rows(current_value: float):
    return [
        {
            "stat_date": "2026-05-07",
            "scene": "approval",
            "os": "iOS",
            "customer_group": "old",
            "app_id": "ALL",
            "channel": "ALL",
            "aggregation_level": "ALL",
            "total_count": 100,
            "missing_count": int(current_value * 100),
            "current_value": current_value,
        },
        {
            "stat_date": "2026-05-07",
            "scene": "approval",
            "os": "iOS",
            "customer_group": "old",
            "app_id": "app_174",
            "channel": "ALL",
            "aggregation_level": "app_id",
            "total_count": 40,
            "missing_count": int(current_value * 40),
            "current_value": current_value,
        },
        {
            "stat_date": "2026-05-07",
            "scene": "approval",
            "os": "iOS",
            "customer_group": "old",
            "app_id": "app_174",
            "channel": "FB",
            "aggregation_level": "app_id+channel",
            "total_count": 20,
            "missing_count": int(current_value * 20),
            "current_value": current_value,
        },
    ]


def _dto(value: float, aggregation_level="ALL", app_id="ALL", channel="ALL", metric_code="missing_rate"):
    return MetricResultDTO(
        object_type="feature",
        object_code="credit_score",
        metric_code=metric_code,
        stat_date="2026-05-07",
        granularity="1d",
        country="ID",
        scene="approval",
        os="iOS",
        customer_group="old",
        app_id=app_id,
        channel=channel,
        aggregation_level=aggregation_level,
        current_value=value,
        sample_count=100,
        extra_json={
            "source": "clickhouse",
            "source_table": "udp.feature_id01",
            "raw_segment": "old",
            "missing_count": int(value * 100),
            "total_count": 100,
            "calculation_mode": "realtime_query",
            "history_snapshot": False,
        },
    )


async def _count_rows(model):
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(func.count()).select_from(model))
        return result.scalar() or 0


@pytest.mark.parametrize(
    "params",
    [
        {"country": "NG"},
        {"object_code": "device_risk"},
        {"metric_code": "psi"},
        {"granularity": "1w"},
        {"stat_date": "not-a-date"},
    ],
)
async def test_alert_preview_endpoint_rejects_invalid_params(params):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/clickhouse/probe/alert-preview", params=params)

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 1
    assert body["data"]["error"]


def test_metric_result_dto_enters_evaluate_one_and_matches_global_rule():
    result = evaluate_one(_dto(0.1), [_Rule()])

    assert result.match_reason == "global"
    assert result.rule.rule_code == "GLOBAL_FEATURE_MISSING_RATE"
    assert result.level == "normal"


def test_preview_levels_and_would_generate_alert_flags():
    rules = [_Rule()]
    normal = build_alert_previews([_dto(0.1)], rules, "batch")[0]
    p1 = build_alert_previews([_dto(0.91)], rules, "batch")[0]
    p0 = build_alert_previews([_dto(0.96)], rules, "batch")[0]

    assert normal.level == "normal"
    assert normal.would_generate_alert is False
    assert p1.level == "P1"
    assert p1.would_generate_alert is True
    assert p0.level == "P0"
    assert p0.would_generate_alert is True


def test_no_rule_preview_is_not_error():
    item = build_alert_previews([_dto(0.1, metric_code="unknown_metric")], [_Rule()], "batch")[0]

    assert item.level == "no_rule"
    assert item.would_generate_alert is False
    assert item.rule is None
    assert item.reason_text == "no active rule matched this MetricResultDTO"


def test_preview_suppressor_parent_p0_suppresses_child_p0_and_p1():
    rules = [_Rule()]
    parent = _dto(0.96, "ALL", "ALL", "ALL")
    child_p1 = _dto(0.91, "app_id", "app_174", "ALL")
    child_p0 = _dto(0.96, "app_id+channel", "app_174", "FB")

    items = build_alert_previews([parent, child_p1, child_p0], rules, "batch")

    assert items[1].suppression.suppressed is True
    assert items[1].suppression.suppressed_by_preview_id == items[0].preview_id
    assert items[2].suppression.suppressed is True
    assert items[2].suppression.suppressed_by_preview_id == items[0].preview_id


def test_preview_suppressor_parent_p1_suppresses_child_p1_not_child_p0():
    rules = [_Rule()]
    parent = _dto(0.91, "ALL", "ALL", "ALL")
    child_p1 = _dto(0.91, "app_id", "app_174", "ALL")
    child_p0 = _dto(0.96, "app_id+channel", "app_174", "FB")

    items = build_alert_previews([parent, child_p1, child_p0], rules, "batch")

    assert items[1].suppression.suppressed is True
    assert items[1].suppression.suppressed_by_preview_id == items[0].preview_id
    assert items[2].suppression.suppressed is False
    assert items[1].suppression.independent_child_note is not None


async def test_alert_preview_endpoint_response_and_no_db_writes(monkeypatch):
    monkeypatch.setattr(clickhouse_probe, "get_clickhouse_client", lambda: _FakeClickHouseClient())
    alert_before = await _count_rows(AlertEvent)
    metric_before = await _count_rows(MetricResult)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/clickhouse/probe/alert-preview")

    alert_after = await _count_rows(AlertEvent)
    metric_after = await _count_rows(MetricResult)

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["mode"] == "realtime_alert_preview"
    assert data["history_snapshot_enabled"] is False
    assert data["write_to_metric_result"] is False
    assert data["write_to_alert_event"] is False
    assert "demo_mode" not in data
    assert "simulated" not in data
    assert data["summary"]["metric_result_count"] == 3
    assert data["summary"]["eval_counts"]["normal"] == 3
    assert data["summary"]["would_generate_alert_count"] == 0
    assert data["items"][0]["match_reason"] == "global"
    assert data["items"][0]["rule"]["rule_code"] == "GLOBAL_FEATURE_MISSING_RATE"
    assert alert_after == alert_before
    assert metric_after == metric_before


async def test_alert_preview_endpoint_rejects_invalid_demo_mode():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/clickhouse/probe/alert-preview", params={"demo_mode": "force_panic"})

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 1
    assert "demo_mode" in body["data"]["error"]


def test_build_demo_metric_results_marks_simulated_items():
    items = build_demo_metric_results([_dto(0.1)])

    assert len(items) == 5
    assert {item.current_value for item in items} == {0.10, 0.92, 0.97}
    assert all(item.extra_json["simulated"] is True for item in items)
    assert all(item.extra_json["not_from_raw_clickhouse"] is True for item in items)
    assert all("original_current_value" in item.extra_json for item in items)
    assert all(item.extra_json["simulation_reason"] == "force_missing_rate_alert_demo" for item in items)


async def test_alert_preview_demo_mode_returns_p0_p1_suppression_and_no_db_writes(monkeypatch):
    monkeypatch.setattr(clickhouse_probe, "get_clickhouse_client", lambda: _FakeClickHouseClient())
    alert_before = await _count_rows(AlertEvent)
    metric_before = await _count_rows(MetricResult)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(
            "/api/v1/clickhouse/probe/alert-preview",
            params={"demo_mode": "force_missing_rate_alert"},
        )

    alert_after = await _count_rows(AlertEvent)
    metric_after = await _count_rows(MetricResult)

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["demo_mode"] == "force_missing_rate_alert"
    assert data["simulated"] is True
    assert data["not_from_raw_clickhouse"] is True
    assert data["write_to_metric_result"] is False
    assert data["write_to_alert_event"] is False
    assert data["summary"]["eval_counts"]["P0"] == 2
    assert data["summary"]["eval_counts"]["P1"] == 2
    assert data["summary"]["eval_counts"]["normal"] == 1
    assert data["summary"]["would_generate_alert_count"] == 4
    assert data["summary"]["suppressed_preview_count"] == 1

    items = data["items"]
    assert all(item["metric_result"]["extra_json"]["simulated"] is True for item in items)
    assert all("original_current_value" in item["metric_result"]["extra_json"] for item in items)

    normal_items = [item for item in items if item["level"] == "normal"]
    p1_items = [item for item in items if item["level"] == "P1"]
    p0_items = [item for item in items if item["level"] == "P0"]
    assert normal_items and normal_items[0]["would_generate_alert"] is False
    assert all(item["would_generate_alert"] is True for item in p1_items + p0_items)

    suppressed = [item for item in items if item["suppression"]["suppressed"]]
    assert len(suppressed) == 1
    assert suppressed[0]["level"] == "P1"
    assert suppressed[0]["suppression"]["suppressed_by_preview_id"] == items[0]["preview_id"]

    independent_parent = next(
        item
        for item in items
        if item["level"] == "P1" and item["metric_result"]["os"] == "Android"
    )
    independent_child = next(
        item
        for item in items
        if item["level"] == "P0" and item["metric_result"]["os"] == "Android"
    )
    assert independent_child["suppression"]["suppressed"] is False
    assert independent_parent["suppression"]["independent_child_note"] is not None

    assert alert_after == alert_before
    assert metric_after == metric_before


async def test_alert_preview_endpoint_clickhouse_error(monkeypatch):
    monkeypatch.setattr(
        clickhouse_probe,
        "get_clickhouse_client",
        lambda: _FakeClickHouseClient(error=ClickHouseQueryError("connection refused")),
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/clickhouse/probe/alert-preview")

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 1
    assert body["message"] == "clickhouse query failed"


def test_stage4_sources_do_not_import_persistent_alert_flow():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    paths = [
        "app/services/realtime_alert_preview.py",
        "app/schemas/alert_preview_dto.py",
    ]
    source = "\n".join(open(os.path.join(root, path)).read() for path in paths)

    assert "from app.models import AlertEvent" not in source
    assert "from app.models import MetricResult" not in source
    assert "generate_alerts" not in source
    assert "apply_suppression" not in source
    assert "run_batch" not in source
    assert ".add(" not in source
    assert ".commit(" not in source
    assert ".flush(" not in source
    assert "UPDATE " not in source
    assert "INSERT " not in source
