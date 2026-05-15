import json
import os
import sys
import uuid

from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import AsyncSessionLocal
from app.main import app
from app.models import AlertEvent


async def _cleanup_source_filter_events():
    async with AsyncSessionLocal() as session:
        await session.execute(delete(AlertEvent).where(AlertEvent.object_code.like("source_filter_%")))
        await session.commit()


async def _create_source_filter_events():
    await _cleanup_source_filter_events()
    unique = uuid.uuid4().hex
    ch_reason = {
        "source": "clickhouse",
        "source_table": "udp.feature_id01",
        "source_mode": "realtime_batch",
        "metric_result_persisted": False,
        "history_snapshot": True,
        "generated_by": "stage5_clickhouse_alert_event",
    }
    async with AsyncSessionLocal() as session:
        ch_event = AlertEvent(
            object_type="feature",
            object_code="source_filter_credit_score",
            metric_code="missing_rate",
            stat_date="2026-05-07",
            granularity="1d",
            country="ID",
            scene="approval",
            os="iOS",
            customer_group="old",
            app_id="ALL",
            channel="ALL",
            aggregation_level="ALL",
            current_value=0.97,
            level="P0",
            rule_code="GLOBAL_FEATURE_MISSING_RATE",
            rule_name="特征_缺失率",
            reason_struct_json=json.dumps(ch_reason),
            status="open",
            dedup_key=f"clickhouse|ID|feature|source_filter_credit_score|missing_rate|{unique}",
            event_batch_id=f"ch_alert_ID_source_filter_{unique}",
        )
        seed_event = AlertEvent(
            object_type="feature",
            object_code="source_filter_seed_feature",
            metric_code="psi",
            stat_date="2025-05-07",
            granularity="1w",
            country="NG",
            scene="approval",
            os="iOS",
            customer_group="old",
            app_id="ALL",
            channel="ALL",
            aggregation_level="ALL",
            current_value=0.31,
            level="P0",
            rule_code="GLOBAL_FEATURE_PSI",
            rule_name="特征_PSI",
            status="open",
            dedup_key=f"seed|NG|feature|source_filter_seed_feature|psi|{unique}",
            event_batch_id=f"seed_batch_{unique}",
        )
        session.add(ch_event)
        session.add(seed_event)
        await session.commit()
        await session.refresh(ch_event)
        await session.refresh(seed_event)
        return ch_event.id, seed_event.id


async def test_alert_center_source_filters_and_source_info():
    ch_id, seed_id = await _create_source_filter_events()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            all_response = await client.get("/api/v1/alerts/center", params={"keyword": "source_filter", "source": "all", "page_size": 20})
            ch_response = await client.get("/api/v1/alerts/center", params={"country": "ID", "keyword": "source_filter", "source": "clickhouse", "page_size": 20})
            ng_ch_response = await client.get("/api/v1/alerts/center", params={"country": "NG", "keyword": "source_filter", "source": "clickhouse", "page_size": 20})
            seed_response = await client.get("/api/v1/alerts/center", params={"country": "NG", "keyword": "source_filter", "source": "seed", "page_size": 20})
            invalid_response = await client.get("/api/v1/alerts/center", params={"source": "production"})

        all_data = all_response.json()["data"]
        assert all_response.json()["code"] == 0
        assert all_data["total"] == 2
        assert {item["event_id"] for item in all_data["items"]} == {ch_id, seed_id}

        ch_data = ch_response.json()["data"]
        assert ch_response.json()["code"] == 0
        assert ch_data["total"] == 1
        assert ch_data["items"][0]["event_id"] == ch_id
        assert ch_data["items"][0]["source_info"]["source"] == "clickhouse"
        assert ch_data["items"][0]["source_info"]["source_label"] == "ClickHouse 生成"

        ng_ch_data = ng_ch_response.json()["data"]
        assert ng_ch_response.json()["code"] == 0
        assert ng_ch_data["total"] == 0

        seed_data = seed_response.json()["data"]
        assert seed_response.json()["code"] == 0
        assert seed_data["total"] == 1
        assert seed_data["items"][0]["event_id"] == seed_id
        assert seed_data["items"][0]["source_info"]["source"] == "seed"
        assert seed_data["items"][0]["source_info"]["is_legacy_seed"] is True

        assert invalid_response.json()["code"] == 400
    finally:
        await _cleanup_source_filter_events()


async def test_alert_detail_returns_full_source_info_for_clickhouse_and_seed():
    ch_id, seed_id = await _create_source_filter_events()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ch_response = await client.get(f"/api/v1/alerts/{ch_id}")
            seed_response = await client.get(f"/api/v1/alerts/{seed_id}")

        ch_data = ch_response.json()["data"]
        assert ch_data["event"]["source_info"]["source"] == "clickhouse"
        assert ch_data["source_info"]["source_table"] == "udp.feature_id01"
        assert ch_data["source_info"]["metric_result_persisted"] is False
        assert ch_data["source_info"]["generated_by"] == "stage5_clickhouse_alert_event"

        seed_data = seed_response.json()["data"]
        assert seed_data["event"]["source_info"]["source"] == "seed"
        assert seed_data["source_info"]["source"] == "seed"
        assert seed_data["source_info"]["metric_result_persisted"] is True
        assert seed_data["source_info"]["is_legacy_seed"] is True
    finally:
        await _cleanup_source_filter_events()
