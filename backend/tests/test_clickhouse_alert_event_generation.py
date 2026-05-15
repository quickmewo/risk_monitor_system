import os
import sys

from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import AsyncSessionLocal
from app.main import app
from app.models import AlertEvent, MetricResult
from app.routers import clickhouse_probe


class _FakeClickHouseClient:
    def __init__(self, rows=None):
        self.rows = rows if rows is not None else _alert_rows()

    async def execute(self, query, params=None):
        return {"data": self.rows}


def _alert_rows():
    return [
        _row("approval", "iOS", "old", "ALL", "ALL", "ALL", 180, 175, 0.97),
        _row("approval", "iOS", "old", "app_174", "ALL", "app_id", 60, 55, 0.92),
        _row("approval", "Android", "new", "ALL", "ALL", "ALL", 180, 166, 0.92),
        _row("approval", "Android", "new", "app_175", "ALL", "app_id", 60, 58, 0.97),
        _row("credit", "iOS", "repeat", "ALL", "ALL", "ALL", 180, 18, 0.10),
    ]


def _normal_rows():
    return [
        _row("approval", "iOS", "old", "ALL", "ALL", "ALL", 180, 18, 0.10),
        _row("approval", "iOS", "old", "app_174", "ALL", "app_id", 60, 6, 0.10),
    ]


def _row(scene, os_value, customer_group, app_id, channel, aggregation_level, total, missing, value):
    return {
        "stat_date": "2026-05-07",
        "scene": scene,
        "os": os_value,
        "customer_group": customer_group,
        "app_id": app_id,
        "channel": channel,
        "aggregation_level": aggregation_level,
        "total_count": total,
        "missing_count": missing,
        "current_value": value,
    }


async def _count_rows(model):
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(func.count()).select_from(model))
        return result.scalar() or 0


async def _count_alerts(country):
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(func.count()).select_from(AlertEvent).where(AlertEvent.country == country)
        )
        return result.scalar() or 0


async def _cleanup_clickhouse_id_alerts():
    async with AsyncSessionLocal() as session:
        await session.execute(
            delete(AlertEvent).where(
                AlertEvent.country == "ID",
                AlertEvent.dedup_key.like("clickhouse|ID|feature|credit_score|missing_rate|2026-05-07|1d|%"),
            )
        )
        await session.commit()


async def test_generate_alert_events_rejects_invalid_params():
    cases = [
        {"country": "NG"},
        {"object_code": "risk_score_model"},
        {"metric_code": "psi"},
        {"granularity": "1w"},
        {"stat_date": "not-a-date"},
        {"demo_mode": "force_missing_rate_alert"},
    ]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for params in cases:
            response = await client.post("/api/v1/clickhouse/probe/generate-alert-events", params=params)
            assert response.status_code == 200
            body = response.json()
            assert body["code"] == 1


async def test_generate_alert_events_dry_run_does_not_write(monkeypatch):
    await _cleanup_clickhouse_id_alerts()
    monkeypatch.setattr(clickhouse_probe, "get_clickhouse_client", lambda: _FakeClickHouseClient())
    alert_before = await _count_rows(AlertEvent)
    metric_before = await _count_rows(MetricResult)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/v1/clickhouse/probe/generate-alert-events")

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["dry_run"] is True
    assert data["write_to_metric_result"] is False
    assert data["write_to_alert_event"] is False
    assert data["summary"]["evaluated_count"] == 5
    assert data["summary"]["p0_count"] == 2
    assert data["summary"]["p1_count"] == 2
    assert data["summary"]["suppressed_count"] == 1
    assert data["summary"]["candidate_event_count"] == 3
    assert data["summary"]["would_insert_count"] == 3
    assert data["summary"]["duplicate_count"] == 0
    assert len(data["events"]) == 3
    assert all(event["would_insert"] for event in data["events"])
    assert all(event["dedup_key"].startswith("clickhouse|ID|feature|credit_score") for event in data["events"])
    assert all(event["payload"]["event_batch_id"].startswith("ch_alert_ID_credit_score_missing_rate") for event in data["events"])
    assert alert_before == await _count_rows(AlertEvent)
    assert metric_before == await _count_rows(MetricResult)


async def test_generate_alert_events_normal_results_do_not_create_candidates(monkeypatch):
    await _cleanup_clickhouse_id_alerts()
    monkeypatch.setattr(clickhouse_probe, "get_clickhouse_client", lambda: _FakeClickHouseClient(_normal_rows()))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/v1/clickhouse/probe/generate-alert-events")

    data = response.json()["data"]
    assert data["summary"]["p0_count"] == 0
    assert data["summary"]["p1_count"] == 0
    assert data["summary"]["candidate_event_count"] == 0
    assert data["events"] == []


async def test_generate_alert_events_persists_unsuppressed_events_and_is_idempotent(monkeypatch):
    await _cleanup_clickhouse_id_alerts()
    monkeypatch.setattr(clickhouse_probe, "get_clickhouse_client", lambda: _FakeClickHouseClient())
    ng_before = await _count_alerts("NG")
    metric_before = await _count_rows(MetricResult)

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            first = await client.post(
                "/api/v1/clickhouse/probe/generate-alert-events",
                params={"dry_run": "false"},
            )
            alerts = await client.get("/api/v1/alerts/center", params={"country": "ID", "page_size": 20})
            second = await client.post(
                "/api/v1/clickhouse/probe/generate-alert-events",
                params={"dry_run": "false"},
            )

        first_data = first.json()["data"]
        assert first_data["dry_run"] is False
        assert first_data["write_to_metric_result"] is False
        assert first_data["write_to_alert_event"] is True
        assert first_data["event_batch_id"].startswith("ch_alert_ID_credit_score_missing_rate")
        assert first_data["summary"]["candidate_event_count"] == 3
        assert first_data["summary"]["inserted_count"] == 3
        assert first_data["summary"]["skipped_duplicate_count"] == 0
        assert len(first_data["inserted_event_ids"]) == 3

        alert_data = alerts.json()["data"]
        assert alerts.json()["code"] == 0
        assert alert_data["total"] >= 3
        assert {item["object_code"] for item in alert_data["items"]} == {"credit_score"}
        assert {item["dimensions"]["country"] for item in alert_data["items"]} == {"ID"}

        second_data = second.json()["data"]
        assert second_data["summary"]["inserted_count"] == 0
        assert second_data["summary"]["skipped_duplicate_count"] == 3
        assert second_data["inserted_event_ids"] == []

        assert await _count_alerts("NG") == ng_before
        assert await _count_rows(MetricResult) == metric_before
    finally:
        await _cleanup_clickhouse_id_alerts()


async def test_generate_alert_events_payload_contains_source_metadata(monkeypatch):
    await _cleanup_clickhouse_id_alerts()
    monkeypatch.setattr(clickhouse_probe, "get_clickhouse_client", lambda: _FakeClickHouseClient())

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/v1/clickhouse/probe/generate-alert-events")

    event = response.json()["data"]["events"][0]
    payload = event["payload"]
    assert payload["dedup_key"] == event["dedup_key"]
    assert payload["status"] == "open"
    assert payload["suppressed_by_event_id"] is None
    assert payload["reason_struct_json"]
    assert '"source": "clickhouse"' in payload["reason_struct_json"]
    assert '"metric_result_persisted": false' in payload["reason_struct_json"]
    assert '"generated_by": "stage5_clickhouse_alert_event"' in payload["reason_struct_json"]


def test_stage5_generator_does_not_import_metric_result_or_demo_builder():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "app/services/clickhouse_alert_event_generator.py")
    source = open(path).read()

    assert "MetricResult" not in source
    assert "build_demo_metric_results" not in source
    assert "generate_alerts" not in source
    assert "apply_suppression" not in source
    assert "run_batch" not in source
