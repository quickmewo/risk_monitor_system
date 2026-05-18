"""Data provider abstractions for metric calculators."""
from __future__ import annotations

from abc import ABC
from dataclasses import dataclass, field
import re
from typing import Any

from app.services.metric_calculators.base import BaselineSpec, MetricCalculationRequest
from app.services.clickhouse_client import ClickHouseClient
from app.services.clickhouse_mapping import ClickHouseTableMapping


class DataUnavailableError(ValueError):
    pass


class UnsafeClickHouseIdentifier(ValueError):
    pass


class DataProvider(ABC):
    async def get_feature_missing_stats(self, request: MetricCalculationRequest) -> dict[str, Any]:
        raise DataUnavailableError("feature missing stats are not available")

    async def get_score_summary_stats(self, request: MetricCalculationRequest) -> dict[str, Any]:
        raise DataUnavailableError("score summary stats are not available")

    async def get_distribution_bins(
        self,
        request: MetricCalculationRequest,
        baseline_spec: BaselineSpec,
    ) -> dict[str, list[dict[str, Any]]]:
        raise DataUnavailableError("distribution bins are not available")

    async def get_metric_series(
        self,
        request: MetricCalculationRequest,
        baseline_spec: BaselineSpec,
    ) -> list[dict[str, Any]]:
        raise DataUnavailableError("metric series is not available")

    async def get_current_and_known_categories(
        self,
        request: MetricCalculationRequest,
        baseline_spec: BaselineSpec,
    ) -> dict[str, Any]:
        raise DataUnavailableError("category baseline data is not available")

    async def get_rule_rate_stats(self, request: MetricCalculationRequest) -> dict[str, Any]:
        raise DataUnavailableError("rule rate stats are not available")

    async def get_score_label_pairs(self, request: MetricCalculationRequest) -> list[dict[str, Any]]:
        raise DataUnavailableError("score/label pairs are not available")

    async def get_baseline_config(
        self,
        request: MetricCalculationRequest,
        baseline_spec: BaselineSpec,
    ) -> dict[str, Any]:
        raise DataUnavailableError("baseline config is not available")

    async def get_feature_vif(self, request: MetricCalculationRequest) -> dict[str, Any]:
        raise DataUnavailableError("feature VIF is not available")

    async def get_model_ks(self, request: MetricCalculationRequest) -> dict[str, Any]:
        raise DataUnavailableError("model KS is not available")


@dataclass
class FakeDataProvider(DataProvider):
    missing_stats: dict[str, Any] = field(default_factory=dict)
    score_summary_stats: dict[str, Any] = field(default_factory=dict)
    distributions: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    metric_series: list[dict[str, Any]] = field(default_factory=list)
    category_data: dict[str, Any] = field(default_factory=dict)
    rule_rate_stats: dict[str, Any] = field(default_factory=dict)
    baseline_config: dict[str, Any] = field(default_factory=dict)
    feature_vif: dict[str, Any] = field(default_factory=dict)
    model_ks: dict[str, Any] = field(default_factory=dict)
    score_label_pairs: list[dict[str, Any]] = field(default_factory=list)

    async def get_feature_missing_stats(self, request: MetricCalculationRequest) -> dict[str, Any]:
        if not self.missing_stats:
            raise DataUnavailableError("feature missing stats are not available")
        return self.missing_stats

    async def get_score_summary_stats(self, request: MetricCalculationRequest) -> dict[str, Any]:
        if not self.score_summary_stats:
            raise DataUnavailableError("score summary stats are not available")
        return self.score_summary_stats

    async def get_distribution_bins(
        self,
        request: MetricCalculationRequest,
        baseline_spec: BaselineSpec,
    ) -> dict[str, list[dict[str, Any]]]:
        if not self.distributions:
            raise DataUnavailableError("distribution bins are not available")
        return self.distributions

    async def get_metric_series(
        self,
        request: MetricCalculationRequest,
        baseline_spec: BaselineSpec,
    ) -> list[dict[str, Any]]:
        if not self.metric_series:
            raise DataUnavailableError("metric series is not available")
        return self.metric_series

    async def get_current_and_known_categories(
        self,
        request: MetricCalculationRequest,
        baseline_spec: BaselineSpec,
    ) -> dict[str, Any]:
        if not self.category_data:
            raise DataUnavailableError("category baseline data is not available")
        return self.category_data

    async def get_rule_rate_stats(self, request: MetricCalculationRequest) -> dict[str, Any]:
        if not self.rule_rate_stats:
            raise DataUnavailableError("rule rate stats are not available")
        return self.rule_rate_stats

    async def get_score_label_pairs(self, request: MetricCalculationRequest) -> list[dict[str, Any]]:
        if not self.score_label_pairs:
            raise DataUnavailableError("score/label pairs are not available")
        return self.score_label_pairs

    async def get_baseline_config(
        self,
        request: MetricCalculationRequest,
        baseline_spec: BaselineSpec,
    ) -> dict[str, Any]:
        if not self.baseline_config:
            raise DataUnavailableError("baseline config is not available")
        return self.baseline_config

    async def get_feature_vif(self, request: MetricCalculationRequest) -> dict[str, Any]:
        if not self.feature_vif:
            raise DataUnavailableError("feature VIF is not available")
        return self.feature_vif

    async def get_model_ks(self, request: MetricCalculationRequest) -> dict[str, Any]:
        if not self.model_ks:
            raise DataUnavailableError("model KS is not available")
        return self.model_ks


class ClickHouseDataProvider(DataProvider):
    """Skeleton for the future production ClickHouse-backed provider.

    First production-like implementation for label-free metrics. Table names are
    provided by country whitelisting, and column identifiers are validated before
    SQL interpolation.
    """

    def __init__(self, client: ClickHouseClient | None = None, mapping: ClickHouseTableMapping | None = None):
        self.client = client
        self.mapping = mapping

    async def get_feature_missing_stats(self, request: MetricCalculationRequest) -> dict[str, Any]:
        column = _validate_column(request.source_column or request.object_code)
        row = await self._first_row(
            f"""
                SELECT
                    count() AS total_count,
                    countIf(isNull({column})) AS missing_count,
                    total_count - missing_count AS non_missing_count
                FROM {self._full_table()}
                WHERE {_where_clause(request)}
                FORMAT JSON
            """,
            _where_params(request),
        )
        return {
            "missing_count": int(row.get("missing_count") or 0),
            "total_count": int(row.get("total_count") or 0),
            "non_missing_count": int(row.get("non_missing_count") or 0),
        }

    async def get_score_summary_stats(self, request: MetricCalculationRequest) -> dict[str, Any]:
        column = _validate_column(request.source_column or request.object_code)
        row = await self._first_row(
            f"""
                SELECT
                    count() AS total_count,
                    countIf({column} IS NOT NULL) AS non_null_count,
                    countIf({column} IS NULL) AS null_count,
                    avg({column}) AS mean,
                    stddevSamp({column}) AS std,
                    skewSamp({column}) AS skew
                FROM {self._full_table()}
                WHERE {_where_clause(request)}
                FORMAT JSON
            """,
            _where_params(request),
        )
        return {
            "mean": row.get("mean"),
            "std": row.get("std"),
            "skew": row.get("skew"),
            "total_count": int(row.get("total_count") or 0),
            "non_null_count": int(row.get("non_null_count") or 0),
            "null_count": int(row.get("null_count") or 0),
        }

    async def get_rule_rate_stats(self, request: MetricCalculationRequest) -> dict[str, Any]:
        rule_column = request.extra_params.get("rule_column")
        if not rule_column:
            if request.metric_code == "approval_rate":
                rule_column = "rule__approve"
            else:
                rule_column = request.object_code if request.object_code.startswith("rule__") else f"rule__{request.object_code}"
        column = _validate_column(rule_column)
        row = await self._first_row(
            f"""
                SELECT
                    count() AS total_count,
                    countIf({column} = 1) AS hit_count,
                    hit_count / nullIf(total_count, 0) AS rate
                FROM {self._full_table()}
                WHERE {_where_clause(request)}
                FORMAT JSON
            """,
            _where_params(request),
        )
        return {
            "rule_column": column,
            "hit_count": int(row.get("hit_count") or 0),
            "total_count": int(row.get("total_count") or 0),
            "rate": row.get("rate"),
        }

    async def get_score_label_pairs(self, request: MetricCalculationRequest) -> list[dict[str, Any]]:
        if self.client is None:
            raise DataUnavailableError("ClickHouse client is not configured")
        score_column = _validate_column(request.source_column or request.object_code)
        label_column = _validate_column(request.extra_params.get("label_column"))
        payload = await self.client.execute(
            f"""
                SELECT
                    toFloat64({score_column}) AS score,
                    toUInt8({label_column}) AS label
                FROM {self._full_table()}
                WHERE {_where_clause(request)}
                  AND {score_column} IS NOT NULL
                  AND {label_column} IS NOT NULL
                  AND {label_column} IN (0, 1)
                FORMAT JSON
            """,
            _where_params(request),
        )
        return [
            {"score": float(row["score"]), "label": int(row["label"])}
            for row in payload.get("data", [])
        ]

    async def _first_row(self, query: str, params: dict[str, Any]) -> dict[str, Any]:
        if self.client is None:
            raise DataUnavailableError("ClickHouse client is not configured")
        payload = await self.client.execute(query, params=params)
        rows = payload.get("data") or []
        return rows[0] if rows else {}

    def _full_table(self) -> str:
        if self.mapping is None:
            raise DataUnavailableError("ClickHouse table mapping is not configured")
        return self.mapping.full_table


_SAFE_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _validate_column(column: str | None) -> str:
    if not column or not _SAFE_IDENTIFIER.fullmatch(column):
        raise UnsafeClickHouseIdentifier(f"unsafe ClickHouse column: {column or '<empty>'}")
    return column


def _where_clause(request: MetricCalculationRequest) -> str:
    clauses = ["ds = toDate({stat_date:String})"]
    if request.scene and request.scene != "ALL":
        clauses.append("scene = {scene:String}")
    if request.os and request.os != "ALL":
        clauses.append("os = {os:String}")
    if request.customer_group and request.customer_group != "ALL":
        clauses.append("segment = {customer_group:String}")
    if request.app_id and request.app_id != "ALL":
        clauses.append("app_id = {app_id:String}")
    if request.channel and request.channel != "ALL":
        clauses.append("channel = {channel:String}")
    return " AND ".join(clauses)


def _where_params(request: MetricCalculationRequest) -> dict[str, Any]:
    params: dict[str, Any] = {"stat_date": request.stat_date}
    if request.scene and request.scene != "ALL":
        params["scene"] = request.scene
    if request.os and request.os != "ALL":
        params["os"] = request.os
    if request.customer_group and request.customer_group != "ALL":
        params["customer_group"] = request.customer_group
    if request.app_id and request.app_id != "ALL":
        params["app_id"] = request.app_id
    if request.channel and request.channel != "ALL":
        params["channel"] = request.channel
    return params
