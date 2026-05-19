import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.clickhouse_mapping import get_model_score_config, get_rule_column, resolve_clickhouse_table
from app.services.metric_calculators.base import MetricCalculationRequest
from app.services.metric_calculators.data_provider import ClickHouseDataProvider, UnsafeClickHouseIdentifier


class _FakeClickHouseClient:
    def __init__(self, payload):
        self.payload = payload
        self.queries = []
        self.params = []

    async def execute(self, query, params=None):
        self.queries.append(query)
        self.params.append(params or {})
        return self.payload


def _request(**overrides):
    data = {
        "country": "ID",
        "object_type": "feature",
        "object_code": "credit_score",
        "metric_code": "missing_rate",
        "stat_date": "2026-05-07",
        "granularity": "1d",
        "source_column": "credit_score",
        "scene": "approval",
        "os": "Android",
        "customer_group": "new",
        "app_id": "ALL",
        "channel": "ALL",
        "aggregation_level": "ALL",
        "baseline_type": "current_day",
    }
    data.update(overrides)
    return MetricCalculationRequest(**data)


def _provider(payload):
    return ClickHouseDataProvider(
        client=_FakeClickHouseClient(payload),
        mapping=resolve_clickhouse_table("ID"),
    )


async def test_feature_missing_stats_queries_clickhouse_with_safe_filters():
    provider = _provider({"data": [{"missing_count": 58, "total_count": 60, "non_missing_count": 2}]})

    stats = await provider.get_feature_missing_stats(_request(app_id="app_175", channel="ALL"))

    assert stats == {"missing_count": 58, "total_count": 60, "non_missing_count": 2}
    query = provider.client.queries[0]
    params = provider.client.params[0]
    assert "FROM udp.feature_id01" in query
    assert "isNull(credit_score)" in query
    assert "segment = {customer_group:String}" in query
    assert "app_id = {app_id:String}" in query
    assert "channel = {channel:String}" not in query
    assert params["customer_group"] == "new"
    assert params["app_id"] == "app_175"
    assert "channel" not in params


async def test_score_summary_stats_queries_clickhouse():
    provider = _provider(
        {
            "data": [
                {
                    "mean": 0.51,
                    "std": 0.12,
                    "skew": -0.2,
                    "total_count": 180,
                    "non_null_count": 179,
                    "null_count": 1,
                }
            ]
        }
    )

    stats = await provider.get_score_summary_stats(
        _request(
            object_type="model_score",
            object_code="risk_score_model",
            metric_code="mean",
            source_column="risk_score_model",
        )
    )

    assert stats["mean"] == 0.51
    assert stats["std"] == 0.12
    assert stats["skew"] == -0.2
    assert stats["non_null_count"] == 179
    assert "avg(risk_score_model)" in provider.client.queries[0]


async def test_rule_rate_stats_uses_default_approval_column():
    provider = _provider({"data": [{"rule_column": "rule__approve", "hit_count": 70, "total_count": 100, "rate": 0.7}]})

    stats = await provider.get_rule_rate_stats(
        _request(object_type="rule", object_code="approve", metric_code="approval_rate", source_column=None)
    )

    assert stats["rule_column"] == get_rule_column("ID", "approve")
    assert stats["hit_count"] == 70
    assert stats["total_count"] == 100
    assert stats["rate"] == 0.7
    assert f"countIf({get_rule_column('ID', 'approve')} = 1)" in provider.client.queries[0]


async def test_rule_rate_stats_infers_hit_rate_column_from_object_code():
    provider = _provider({"data": [{"hit_count": 12, "total_count": 100, "rate": 0.12}]})

    stats = await provider.get_rule_rate_stats(
        _request(object_type="rule", object_code="high_risk_reject", metric_code="hit_rate", source_column=None)
    )

    assert stats["rule_column"] == get_rule_column("ID", "high_risk_reject")
    assert f"countIf({get_rule_column('ID', 'high_risk_reject')} = 1)" in provider.client.queries[0]


async def test_score_label_pairs_queries_clickhouse_with_safe_columns_and_filters():
    provider = _provider(
        {
            "data": [
                {"score": 0.83, "label": 1},
                {"score": 0.22, "label": 0},
            ]
        }
    )

    pairs = await provider.get_score_label_pairs(
        _request(
            object_type="model_score",
            object_code="risk_score_model",
            metric_code="auc",
            source_column="risk_score_model",
            extra_params={"label_column": "y_label"},
            app_id="app_175",
        )
    )

    assert pairs == [{"score": 0.83, "label": 1}, {"score": 0.22, "label": 0}]
    query = provider.client.queries[0]
    params = provider.client.params[0]
    assert "FROM udp.feature_id01" in query
    score_column = get_model_score_config("ID", "risk_score_model")["score_column"]
    label_column = get_model_score_config("ID", "risk_score_model")["label_column"]
    assert f"toFloat64({score_column}) AS score" in query
    assert f"toUInt8({label_column}) AS label" in query
    assert f"{score_column} IS NOT NULL" in query
    assert f"{label_column} IS NOT NULL" in query
    assert f"{label_column} IN (0, 1)" in query
    assert "app_id = {app_id:String}" in query
    assert params["app_id"] == "app_175"


async def test_source_column_rejects_unsafe_identifier():
    provider = _provider({"data": []})

    with pytest.raises(UnsafeClickHouseIdentifier):
        await provider.get_feature_missing_stats(_request(source_column="credit_score;DROP"))


async def test_rule_column_rejects_unsafe_identifier():
    provider = _provider({"data": []})

    with pytest.raises(UnsafeClickHouseIdentifier):
        await provider.get_rule_rate_stats(
            _request(
                object_type="rule",
                object_code="high_risk_reject",
                metric_code="hit_rate",
                source_column=None,
                extra_params={"rule_column": "rule__high_risk_reject;DROP"},
            )
        )


async def test_score_label_pairs_rejects_unsafe_source_column():
    provider = _provider({"data": []})

    with pytest.raises(UnsafeClickHouseIdentifier):
        await provider.get_score_label_pairs(
            _request(
                object_type="model_score",
                object_code="risk_score_model",
                metric_code="auc",
                source_column="risk_score_model;DROP",
                extra_params={"label_column": "y_label"},
            )
        )


async def test_score_label_pairs_rejects_unsafe_label_column():
    provider = _provider({"data": []})

    with pytest.raises(UnsafeClickHouseIdentifier):
        await provider.get_score_label_pairs(
            _request(
                object_type="model_score",
                object_code="risk_score_model",
                metric_code="auc",
                source_column="risk_score_model",
                extra_params={"label_column": "y_label;DROP"},
            )
        )
