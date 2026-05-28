import json
import os
import sys
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import AsyncSessionLocal
from app.main import app
from app.models import AlertEvent


async def _create_clickhouse_alert_event() -> int:
    dedup_key = f"clickhouse|ID|feature|credit_score|missing_rate|2026-05-07|1d|approval|Android|new|app_175|ALL|app_id|GLOBAL_FEATURE_MISSING_RATE|P0|{uuid.uuid4().hex}"
    reason_struct = {
        "source": "clickhouse",
        "source_table": "udp.feature_id01",
        "source_mode": "realtime_batch",
        "metric_result_persisted": False,
        "history_snapshot": True,
        "generated_by": "stage5_clickhouse_alert_event",
        "metric_extra": {
            "source": "clickhouse",
            "source_table": "udp.feature_id01",
            "raw_segment": "new",
            "missing_count": 59,
            "total_count": 60,
            "calculation_mode": "realtime_query",
            "history_snapshot": False,
        },
    }
    async with AsyncSessionLocal() as session:
        event = AlertEvent(
            object_type="feature",
            object_code="credit_score",
            metric_code="missing_rate",
            stat_date="2026-05-07",
            granularity="1d",
            country="ID",
            scene="approval",
            os="Android",
            customer_group="new",
            app_id="app_175",
            channel="ALL",
            aggregation_level="app_id",
            current_value=59 / 60,
            level="P0",
            rule_id="GLOBAL_FEATURE_MISSING_RATE",
            rule_code="GLOBAL_FEATURE_MISSING_RATE",
            rule_name="特征_缺失率",
            threshold_text="P1≥0.9ratio, P0≥0.95ratio",
            reason_text="P0 alert generated from ClickHouse mock source.",
            reason_struct_json=json.dumps(reason_struct, ensure_ascii=False),
            status="open",
            dedup_key=dedup_key,
            event_batch_id="ch_alert_ID_credit_score_missing_rate_2026-05-07_1d_test",
        )
        session.add(event)
        await session.commit()
        await session.refresh(event)
        return event.id


async def _delete_event(event_id: int):
    async with AsyncSessionLocal() as session:
        await session.execute(delete(AlertEvent).where(AlertEvent.id == event_id))
        await session.commit()


async def test_clickhouse_alert_detail_returns_full_feature_kpis_and_chart_blocks():
    event_id = await _create_clickhouse_alert_event()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get(f"/api/v1/alerts/{event_id}")

        assert response.status_code == 200
        body = response.json()
        assert body["code"] == 0
        data = body["data"]

        cards = data["kpi_cards"]
        assert len(cards) == 7
        assert [card["metric_code"] for card in cards] == [
            "psi",
            "psi_std_4w",
            "missing_rate",
            "missing_rate_std_4w",
            "new_cate_ratio",
            "lift_deviation",
            "vif",
        ]

        missing = next(card for card in cards if card["metric_code"] == "missing_rate")
        assert missing["has_value"] is True
        assert missing["status"] == "P0"
        assert missing["severity"] == "P0"
        assert missing["formatted_value"] == "98.33%"
        assert missing["threshold_text"]
        assert missing["sample_count"] == 60
        assert missing["extra"]["missing_count"] == 59
        assert missing["extra"]["total_count"] == 60
        assert missing["is_alert_metric"] is True
        assert missing["is_display_only"] is False

        unavailable_codes = {
            "psi",
            "psi_std_4w",
            "missing_rate_std_4w",
            "new_cate_ratio",
            "lift_deviation",
            "vif",
        }
        for card in cards:
            if card["metric_code"] in unavailable_codes:
                assert card["has_value"] is False
                assert card["formatted_value"] == "暂无数据"
                assert card["status"] == "unavailable"
                assert card["unavailable_reason"]

        blocks = data["chart_blocks"]
        assert len(blocks) == 1
        block = blocks[0]
        assert block["block_type"] == "object_value_distribution"
        assert block["object_code"] == "credit_score"
        assert block["metric_context"] == "missing_rate"
        assert block["has_data"] is True
        ratio_chart = block["charts"][0]
        assert ratio_chart["chart_type"] == "missing_non_missing_ratio"
        assert ratio_chart["xAxis"] == ["缺失", "非缺失"]
        assert ratio_chart["current"] == pytest.approx([59 / 60, 1 / 60])
        assert ratio_chart["unit"] == "ratio"
        value_bins = block["charts"][1]
        assert value_bins["chart_type"] == "value_bins"
        assert value_bins["has_data"] is False
        assert value_bins["unavailable_reason"]
        assert block["baseline"]["has_baseline"] is False
        assert block["baseline"]["unavailable_reason"]

        assert data["distribution"] is None
        assert data["chart_type"] == "distribution"
        assert data["event"]["alert_identity_key"]
        assert data["history"]
        assert all(item["metric_code"] == "missing_rate" for item in data["history"])
    finally:
        await _delete_event(event_id)
