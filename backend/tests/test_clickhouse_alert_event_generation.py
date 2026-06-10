import os
import sys
from datetime import datetime

from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, update

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import AsyncSessionLocal
from app.main import app
from app.models import AlertEvent, MetricResult
from app.routers import clickhouse_alerts
from app.routers import clickhouse_probe
from app.schemas.metric_result_dto import MetricResultDTO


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
                AlertEvent.object_type == "feature",
                AlertEvent.object_code == "credit_score",
                AlertEvent.metric_code == "missing_rate",
            )
        )
        await session.commit()


async def _cleanup_clickhouse_id_model_alerts():
    async with AsyncSessionLocal() as session:
        await session.execute(
            delete(AlertEvent).where(
                AlertEvent.country == "ID",
                AlertEvent.dedup_key.like("clickhouse|ID|model_score|risk_score_model|top10_lift|2026-05-07|1d|%"),
            )
        )
        await session.commit()


async def _cleanup_clickhouse_id_generated_alerts():
    async with AsyncSessionLocal() as session:
        await session.execute(
            delete(AlertEvent).where(
                AlertEvent.country == "ID",
                AlertEvent.object_type == "model_score",
                AlertEvent.object_code == "risk_score_model",
                AlertEvent.metric_code == "top10_lift",
            )
        )
        await session.commit()


def _feature_generation_params(**overrides):
    params = {
        "object_type": "feature",
        "object_code": "credit_score",
        "metric_code": "missing_rate",
    }
    params.update(overrides)
    return params


def _clickhouse_objects(country="ID", object_type=None):
    objects = [
        {"object_type": "feature", "object_code": "credit_score"},
        {"object_type": "model_score", "object_code": "risk_score_model"},
    ]
    if object_type:
        objects = [item for item in objects if item["object_type"] == object_type]
    return objects


def _model_top10_lift_dto(value=1.6460067234570317):
    return MetricResultDTO(
        object_type="model_score",
        object_code="risk_score_model",
        metric_code="top10_lift",
        stat_date="2026-05-07",
        granularity="1d",
        country="ID",
        scene="ALL",
        os="ALL",
        customer_group="ALL",
        app_id="ALL",
        channel="ALL",
        aggregation_level="ALL",
        current_value=value,
        sample_count=3152,
        extra_json={
            "source": "clickhouse",
            "source_table": "udp.feature_id01",
            "calculation_status": "ok",
        },
    )


def _scoped_model_top10_lift_dto(
    value,
    *,
    scene="approval",
    os_value="iOS",
    customer_group="old",
    aggregation_level="ALL",
    app_id="ALL",
    channel="ALL",
):
    return _model_top10_lift_dto(value).model_copy(
        update={
            "scene": scene,
            "os": os_value,
            "customer_group": customer_group,
            "aggregation_level": aggregation_level,
            "app_id": app_id,
            "channel": channel,
        }
    )


def _model_metric_dto(value, metric_code, **updates):
    return _model_top10_lift_dto(value).model_copy(update={"metric_code": metric_code, **updates})


def _feature_missing_rate_dto(row):
    return MetricResultDTO(
        object_type="feature",
        object_code="credit_score",
        metric_code="missing_rate",
        stat_date=row["stat_date"],
        granularity="1d",
        country="ID",
        scene=row["scene"],
        os=row["os"],
        customer_group=row["customer_group"],
        app_id=row["app_id"],
        channel=row["channel"],
        aggregation_level=row["aggregation_level"],
        current_value=row["current_value"],
        sample_count=row["total_count"],
        extra_json={
            "source": "clickhouse",
            "source_table": "udp.feature_id01",
            "missing_count": row["missing_count"],
            "total_count": row["total_count"],
            "calculation_status": "ok",
        },
    )


def _feature_missing_rate_dtos(rows=None):
    return [_feature_missing_rate_dto(row) for row in (rows if rows is not None else _alert_rows())]


async def test_generate_alert_events_rejects_invalid_params():
    cases = [
        {"country": "NG"},
        {"granularity": "1w"},
        {"stat_date": "not-a-date"},
        {"demo_mode": "force_missing_rate_alert"},
    ]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for params in cases:
            response = await client.post(
                "/api/v1/clickhouse/probe/generate-alert-events",
                params=_feature_generation_params(**params),
            )
            assert response.status_code == 200
            body = response.json()
            assert body["code"] == 1


async def test_generate_alert_events_dry_run_does_not_write(monkeypatch):
    await _cleanup_clickhouse_id_alerts()
    async def fake_metric_rows(**kwargs):
        return _feature_missing_rate_dtos()

    monkeypatch.setattr(clickhouse_probe, "build_clickhouse_metric_rows", fake_metric_rows)
    monkeypatch.setattr(clickhouse_probe, "list_clickhouse_objects", _clickhouse_objects)
    alert_before = await _count_rows(AlertEvent)
    metric_before = await _count_rows(MetricResult)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/clickhouse/probe/generate-alert-events",
            params=_feature_generation_params(),
        )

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
    async def fake_metric_rows(**kwargs):
        return _feature_missing_rate_dtos(_normal_rows())

    monkeypatch.setattr(clickhouse_probe, "build_clickhouse_metric_rows", fake_metric_rows)
    monkeypatch.setattr(clickhouse_probe, "list_clickhouse_objects", _clickhouse_objects)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/clickhouse/probe/generate-alert-events",
            params=_feature_generation_params(),
        )

    data = response.json()["data"]
    assert data["summary"]["p0_count"] == 0
    assert data["summary"]["p1_count"] == 0
    assert data["summary"]["candidate_event_count"] == 0
    assert data["events"] == []


async def test_generate_alert_events_persists_unsuppressed_events_and_is_idempotent(monkeypatch):
    await _cleanup_clickhouse_id_alerts()
    async def fake_metric_rows(**kwargs):
        return _feature_missing_rate_dtos()

    monkeypatch.setattr(clickhouse_probe, "build_clickhouse_metric_rows", fake_metric_rows)
    monkeypatch.setattr(clickhouse_probe, "list_clickhouse_objects", _clickhouse_objects)
    ng_before = await _count_alerts("NG")
    metric_before = await _count_rows(MetricResult)

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            first = await client.post(
                "/api/v1/clickhouse/probe/generate-alert-events",
                params=_feature_generation_params(dry_run="false"),
            )
            alerts = await client.get("/api/v1/alerts/center", params={"country": "ID", "page_size": 20})
            second = await client.post(
                "/api/v1/clickhouse/probe/generate-alert-events",
                params=_feature_generation_params(dry_run="false"),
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
    async def fake_metric_rows(**kwargs):
        return _feature_missing_rate_dtos()

    monkeypatch.setattr(clickhouse_probe, "build_clickhouse_metric_rows", fake_metric_rows)
    monkeypatch.setattr(clickhouse_probe, "list_clickhouse_objects", _clickhouse_objects)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/clickhouse/probe/generate-alert-events",
            params=_feature_generation_params(),
        )

    event = response.json()["data"]["events"][0]
    payload = event["payload"]
    assert payload["dedup_key"] == event["dedup_key"]
    assert payload["status"] == "open"
    assert payload["suppressed_by_event_id"] is None
    assert payload["reason_struct_json"]
    assert '"source": "clickhouse"' in payload["reason_struct_json"]
    assert '"metric_result_persisted": false' in payload["reason_struct_json"]
    assert '"generated_by": "stage5_clickhouse_alert_event"' in payload["reason_struct_json"]


async def test_generate_alert_events_persists_model_top10_lift_from_realtime_metrics(monkeypatch):
    await _cleanup_clickhouse_id_model_alerts()
    metric_before = await _count_rows(MetricResult)

    async def fake_metric_rows(**kwargs):
        assert kwargs["object_type"] == "model_score"
        assert kwargs["object_code"] == "risk_score_model"
        return [_model_top10_lift_dto()]

    monkeypatch.setattr(clickhouse_probe, "build_clickhouse_metric_rows", fake_metric_rows)
    monkeypatch.setattr(clickhouse_probe, "list_clickhouse_objects", _clickhouse_objects)

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                "/api/v1/clickhouse/probe/generate-alert-events",
                params={
                    "object_type": "model_score",
                    "object_code": "risk_score_model",
                    "metric_code": "top10_lift",
                    "dry_run": "false",
                },
            )
            alerts = await client.get(
                "/api/v1/alerts/center",
                params={"country": "ID", "source": "clickhouse", "object_type": "model_score", "page_size": 20},
            )

        data = response.json()["data"]
        assert data["dry_run"] is False
        assert data["write_to_metric_result"] is False
        assert data["write_to_alert_event"] is True
        assert data["summary"]["candidate_event_count"] == 1
        assert data["summary"]["inserted_count"] == 1
        assert data["summary"]["skipped_duplicate_count"] == 0
        assert data["inserted_event_ids"]

        alert_items = alerts.json()["data"]["items"]
        top10_items = [item for item in alert_items if item["object_code"] == "risk_score_model" and item["metric_code"] == "top10_lift"]
        assert top10_items
        assert top10_items[0]["level"] == "P0"
        assert top10_items[0]["current_value"] == 1.6460067234570317
        assert await _count_rows(MetricResult) == metric_before
    finally:
        await _cleanup_clickhouse_id_model_alerts()


async def test_clickhouse_alert_generate_requires_confirm_write():
    alert_before = await _count_rows(AlertEvent)
    metric_before = await _count_rows(MetricResult)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/clickhouse/alerts/generate",
            params={
                "object_type": "model_score",
                "object_code": "risk_score_model",
                "metric_code": "top10_lift",
                "expand_dimensions": "true",
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 400
    assert "confirm_write=true" in body["message"]
    assert await _count_rows(AlertEvent) == alert_before
    assert await _count_rows(MetricResult) == metric_before


async def test_clickhouse_alert_generate_writes_visible_expanded_alerts_and_is_idempotent(monkeypatch):
    await _cleanup_clickhouse_id_generated_alerts()
    metric_before = await _count_rows(MetricResult)
    rows = [
        _scoped_model_top10_lift_dto(1.7, scene="approval", os_value="iOS", customer_group="old", aggregation_level="ALL"),
        _scoped_model_top10_lift_dto(1.8, scene="approval", os_value="iOS", customer_group="old", aggregation_level="app_id", app_id="app_174"),
        _scoped_model_top10_lift_dto(1.8, scene="approval", os_value="Android", customer_group="new", aggregation_level="app_id", app_id="app_174"),
        _scoped_model_top10_lift_dto(0.0, scene="approval", os_value="Android", customer_group="new", aggregation_level="app_id+channel", app_id="app_174", channel="FB"),
        _model_metric_dto(0.5, "mean", scene="approval", os="Android", customer_group="new"),
        _model_metric_dto(0.1, "psi", scene="approval", os="Android", customer_group="new"),
        _model_metric_dto(None, "auc_baseline_drop", scene="approval", os="Android", customer_group="new"),
    ]

    async def fake_expanded_rows(**kwargs):
        assert kwargs["object_type"] == "model_score"
        assert kwargs["object_code"] == "risk_score_model"
        assert kwargs["metric_code"] == "top10_lift"
        return rows, {"scope_count": 2, "aggregation_level_counts": {"ALL": 1, "app_id": 2, "app_id+channel": 1}}

    monkeypatch.setattr(clickhouse_alerts, "build_expanded_clickhouse_metric_rows", fake_expanded_rows)

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            first = await client.post(
                "/api/v1/clickhouse/alerts/generate",
                params={
                    "object_type": "model_score",
                    "object_code": "risk_score_model",
                    "metric_code": "top10_lift",
                    "expand_dimensions": "true",
                    "confirm_write": "true",
                    "run_at": "2026-05-28T10:00:00",
                },
            )
            center = await client.get(
                "/api/v1/alerts/center",
                params={"country": "ID", "source": "clickhouse", "object_type": "model_score", "page_size": 20},
            )
            second = await client.post(
                "/api/v1/clickhouse/alerts/generate",
                params={
                    "object_type": "model_score",
                    "object_code": "risk_score_model",
                    "metric_code": "top10_lift",
                    "expand_dimensions": "true",
                    "confirm_write": "true",
                    "run_at": "2026-05-28T10:00:00",
                },
            )

        first_data = first.json()["data"]
        assert first_data["write_to_alert_event"] is True
        assert first_data["write_to_metric_result"] is False
        assert first_data["summary"]["generated_count"] == 2
        assert first_data["summary"]["duplicate_count"] == 0
        assert first_data["summary"]["suppressed_count"] == 1
        assert {event["aggregation_level"] for event in first_data["events"] if event["would_insert"]} == {"ALL", "app_id"}
        assert all(event["metric_code"] == "top10_lift" for event in first_data["events"])
        assert all(event["scene"] == "approval" for event in first_data["events"])
        assert all(event["occurrence_hour"] == "2026-05-28T10:00:00" for event in first_data["events"])
        assert all(event["alert_identity_key"] for event in first_data["events"])

        items = center.json()["data"]["items"]
        generated_items = [
            item
            for item in items
            if item["object_code"] == "risk_score_model"
            and item["metric_code"] == "top10_lift"
            and item["dimensions"]["scene"] == "approval"
        ]
        assert generated_items
        assert all(item["level"] == "P0" for item in generated_items)
        assert any(item["dimensions"]["os"] == "iOS" for item in generated_items)
        assert any(item["dimensions"]["os"] == "Android" for item in generated_items)

        second_data = second.json()["data"]
        assert second_data["summary"]["generated_count"] == 0
        assert second_data["summary"]["duplicate_count"] == 2
        assert second_data["inserted_event_ids"] == []
        assert await _count_rows(MetricResult) == metric_before
    finally:
        await _cleanup_clickhouse_id_generated_alerts()


async def test_clickhouse_alert_generate_keeps_hourly_events_but_center_aggregates(monkeypatch):
    await _cleanup_clickhouse_id_alerts()
    metric_before = await _count_rows(MetricResult)
    rows = [
        _feature_missing_rate_dto(
            _row("approval", "Android", "new", "ALL", "ALL", "ALL", 100, 97, 0.97)
        )
    ]

    async def fake_expanded_rows(**kwargs):
        assert kwargs["object_type"] == "feature"
        assert kwargs["object_code"] == "credit_score"
        assert kwargs["metric_code"] == "missing_rate"
        return rows, {"scope_count": 1, "aggregation_level_counts": {"ALL": 1}}

    monkeypatch.setattr(clickhouse_alerts, "build_expanded_clickhouse_metric_rows", fake_expanded_rows)

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            first = await client.post(
                "/api/v1/clickhouse/alerts/generate",
                params={
                    "object_type": "feature",
                    "object_code": "credit_score",
                    "metric_code": "missing_rate",
                    "expand_dimensions": "true",
                    "confirm_write": "true",
                    "run_at": "2026-05-28T10:00:00",
                },
            )
            duplicate = await client.post(
                "/api/v1/clickhouse/alerts/generate",
                params={
                    "object_type": "feature",
                    "object_code": "credit_score",
                    "metric_code": "missing_rate",
                    "expand_dimensions": "true",
                    "confirm_write": "true",
                    "run_at": "2026-05-28T10:00:00",
                },
            )
            next_hour = await client.post(
                "/api/v1/clickhouse/alerts/generate",
                params={
                    "object_type": "feature",
                    "object_code": "credit_score",
                    "metric_code": "missing_rate",
                    "expand_dimensions": "true",
                    "confirm_write": "true",
                    "run_at": "2026-05-28T11:00:00",
                },
            )
            center = await client.get(
                "/api/v1/alerts/center",
                params={"country": "ID", "source": "clickhouse", "object_type": "feature", "keyword": "credit_score", "page_size": 20},
            )

        first_data = first.json()["data"]
        assert first_data["summary"]["generated_count"] == 1
        assert first_data["summary"]["duplicate_count"] == 0
        assert first_data["events"][0]["occurrence_hour"] == "2026-05-28T10:00:00"

        duplicate_data = duplicate.json()["data"]
        assert duplicate_data["summary"]["generated_count"] == 0
        assert duplicate_data["summary"]["duplicate_count"] == 1

        next_hour_data = next_hour.json()["data"]
        assert next_hour_data["summary"]["generated_count"] == 1
        assert next_hour_data["summary"]["duplicate_count"] == 0
        assert next_hour_data["events"][0]["occurrence_hour"] == "2026-05-28T11:00:00"

        async with AsyncSessionLocal() as session:
            await session.execute(
                update(AlertEvent)
                .where(AlertEvent.id == first_data["inserted_event_ids"][0])
                .values(created_at=datetime(2026, 5, 28, 10, 0, 1))
            )
            await session.execute(
                update(AlertEvent)
                .where(AlertEvent.id == next_hour_data["inserted_event_ids"][0])
                .values(created_at=datetime(2026, 5, 28, 11, 0, 2))
            )
            await session.commit()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            refreshed_center = await client.get(
                "/api/v1/alerts/center",
                params={"country": "ID", "source": "clickhouse", "object_type": "feature", "keyword": "credit_score", "page_size": 20},
            )

        center_data = refreshed_center.json()["data"]
        items = [item for item in center_data["items"] if item["object_code"] == "credit_score" and item["metric_code"] == "missing_rate"]
        assert len(items) == 1
        assert items[0]["occurrence_hour"] == "2026-05-28T11:00:00"
        assert items[0]["triggered_at"] == "2026-05-28 19:00:02"
        assert center_data["total"] == 1
        assert await _count_rows(MetricResult) == metric_before
    finally:
        await _cleanup_clickhouse_id_alerts()



def test_stage5_generator_does_not_import_metric_result_or_demo_builder():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "app/services/clickhouse_alert_event_generator.py")
    source = open(path).read()

    assert "MetricResult" not in source
    assert "build_demo_metric_results" not in source
    assert "generate_alerts" not in source
    assert "apply_suppression" not in source
    assert "run_batch" not in source
