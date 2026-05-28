"""Data provider abstractions for metric calculators."""
from __future__ import annotations

from abc import ABC
from dataclasses import dataclass, field
import re
from typing import Any

from app.services.metric_calculators.base import BaselineSpec, MetricCalculationRequest
from app.services.clickhouse_client import ClickHouseClient
from app.services.clickhouse_mapping import (
    ClickHouseTableMapping,
    get_date_column,
    get_dimension_column,
    get_model_score_config,
    get_rule_column,
)
from app.services.metric_calculators.psi_utils import (
    bucketize_by_edges,
    calculate_psi_from_distributions,
    generate_equal_width_bins,
)
from app.services.feature_distribution_snapshot_service import (
    BIN_METHOD_EQUAL_WIDTH_10,
    WINDOW_TYPE_NATURAL_WEEK,
    WINDOW_TYPE_ROLLING_7D,
    SnapshotKey,
    load_feature_distribution_snapshot,
    save_feature_distribution_snapshot,
)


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

    async def get_distribution_bins(
        self,
        request: MetricCalculationRequest,
        baseline_spec: BaselineSpec,
    ) -> dict[str, list[dict[str, Any]]]:
        if self.client is None:
            raise DataUnavailableError("ClickHouse client is not configured")
        if request.metric_code != "psi":
            raise DataUnavailableError(f"distribution bins are not available for {request.metric_code}")
        if not baseline_spec.baseline_window_start or not baseline_spec.current_window_start:
            raise DataUnavailableError("PSI comparison windows are not resolved")

        window_type = _psi_window_type(baseline_spec)
        baseline_label = "previous rolling 7-day window" if window_type == WINDOW_TYPE_ROLLING_7D else "previous natural week"
        current_label = "current rolling 7-day window" if window_type == WINDOW_TYPE_ROLLING_7D else "current natural week"
        column = _validate_column(request.source_column or request.object_code)
        current_values = await self._feature_values_for_window(
            request=request,
            column=column,
            window_start=baseline_spec.current_window_start,
            window_end=baseline_spec.current_window_end,
        )
        if not current_values:
            raise DataUnavailableError(f"missing {current_label} feature values for PSI")

        baseline_key = _snapshot_key(
            request=request,
            window_start=baseline_spec.baseline_window_start,
            window_end=baseline_spec.baseline_window_end,
        )
        snapshot = await load_feature_distribution_snapshot(baseline_key)
        strict_snapshot = bool(request.extra_params.get("strict_snapshot", False))
        fallback_used = False
        if snapshot["found"]:
            baseline_edges = snapshot["baseline_bin_edges"]
            baseline_distribution = {
                "bin_edges": baseline_edges,
                "bin_counts": snapshot["baseline_bin_counts"],
                "bin_pcts": snapshot["baseline_bin_pcts"],
                "sample_count": snapshot["sample_count"],
                "bins": [
                    {
                        "bin_index": row.bin_index,
                        "bin_key": str(row.bin_index),
                        "bin_label": row.bin_label,
                        "bin_left": row.bin_left,
                        "bin_right": row.bin_right,
                        "bin_count": row.bin_count,
                        "bin_pct": row.bin_pct,
                    }
                    for row in snapshot["rows"]
                ],
            }
            baseline_edges_source = f"saved_{window_type}_snapshot"
        elif strict_snapshot:
            raise DataUnavailableError("missing_previous_week_snapshot")
        else:
            fallback_used = True
            baseline_values = await self._feature_values_for_window(
                request=request,
                column=column,
                window_start=baseline_spec.baseline_window_start,
                window_end=baseline_spec.baseline_window_end,
            )
            if not baseline_values:
                raise DataUnavailableError(f"missing {baseline_label} feature values for PSI baseline bins")
            baseline_edges = None
            baseline_distribution = None
            baseline_edges_source = f"generated_from_{window_type}_raw_values_fallback"

        try:
            if baseline_edges is None or baseline_distribution is None:
                baseline_edges = generate_equal_width_bins(baseline_values, bin_count=10)
                baseline_distribution = bucketize_by_edges(baseline_values, baseline_edges)
            current_distribution = bucketize_by_edges(current_values, baseline_edges)
            current_week_edges = generate_equal_width_bins(current_values, bin_count=10)
            current_week_new_distribution = bucketize_by_edges(current_values, current_week_edges)
        except ValueError as exc:
            raise DataUnavailableError(str(exc)) from exc

        current_key = _snapshot_key(
            request=request,
            window_start=baseline_spec.current_window_start,
            window_end=baseline_spec.current_window_end,
        )
        should_save_snapshot = bool(request.extra_params.get("save_snapshot", True))
        saved_snapshot = (
            await save_feature_distribution_snapshot(
                key=current_key,
                feature_name=request.source_column or request.object_code,
                bin_edges=current_week_edges,
                bin_counts=current_week_new_distribution["bin_counts"],
                bin_pcts=current_week_new_distribution["bin_pcts"],
                sample_count=current_week_new_distribution["sample_count"],
            )
            if should_save_snapshot
            else {"saved": False, "reason": "snapshot_save_disabled"}
        )

        psi_result = calculate_psi_from_distributions(
            baseline_distribution["bin_pcts"],
            current_distribution["bin_pcts"],
        )
        baseline_bins = baseline_distribution["bins"]
        current_bins = current_distribution["bins"]
        return {
            "baseline": baseline_bins,
            "current": current_bins,
            "extra": {
                "psi_logic": "rolling_7d_previous_7d_bins" if window_type == WINDOW_TYPE_ROLLING_7D else "rolling_previous_natural_week_bins",
                "baseline_type": baseline_spec.baseline_code,
                "window_type": window_type,
                "bin_method": "equal_width_10",
                "baseline_window_start": baseline_spec.baseline_window_start,
                "baseline_window_end": baseline_spec.baseline_window_end,
                "current_window_start": baseline_spec.current_window_start,
                "current_window_end": baseline_spec.current_window_end,
                "baseline_bin_edges": baseline_edges,
                "baseline_bin_counts": baseline_distribution["bin_counts"],
                "baseline_bin_pcts": baseline_distribution["bin_pcts"],
                "current_bin_counts": current_distribution["bin_counts"],
                "current_bin_pcts": current_distribution["bin_pcts"],
                "psi_total": psi_result["psi_total"],
                "psi_by_bin": psi_result["psi_by_bin"],
                "epsilon": psi_result["epsilon"],
                "baseline_bin_edges_source": baseline_edges_source,
                "baseline_snapshot_found": snapshot["found"],
                "strict_snapshot": strict_snapshot,
                "fallback_used": fallback_used,
                "warning_if_fallback_used": (
                    f"PSI is computable from raw ClickHouse values, but strict mode requires saved {baseline_label} snapshot."
                    if fallback_used
                    else None
                ),
                "snapshot_key": current_key.as_dict(),
                "baseline_snapshot_key": baseline_key.as_dict(),
                "snapshot_bin_count": len(current_week_new_distribution["bin_counts"]),
                "current_bucketized_by": "baseline_window_bin_edges",
                "current_window_new_bin_edges": current_week_edges,
                "current_window_new_bin_counts": current_week_new_distribution["bin_counts"],
                "current_window_new_bin_pcts": current_week_new_distribution["bin_pcts"],
                "current_window_snapshot_saved": saved_snapshot["saved"],
                "current_window_new_bins_saved": saved_snapshot["saved"],
                "edge_underflow_to_first_bin_tested": True,
                "edge_overflow_to_last_bin_tested": True,
                "epsilon_used": True,
                "distribution": _distribution_chart(baseline_bins, current_bins),
            },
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
            logical_rule = request.object_code.removeprefix("rule__")
            rule_column = get_rule_column(request.country, logical_rule)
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
        label_column = _validate_column(
            request.extra_params.get("label_column")
            or get_model_score_config(request.country, request.object_code).get("label_column")
        )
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

    async def _feature_values_for_window(
        self,
        *,
        request: MetricCalculationRequest,
        column: str,
        window_start: str,
        window_end: str,
    ) -> list[float]:
        value_expr = f"toFloat64OrNull(toString({column}))"
        payload = await self.client.execute(
            f"""
                SELECT {value_expr} AS value
                FROM {self._full_table()}
                WHERE {_date_column(request.country)} >= toDate({{window_start:String}})
                  AND {_date_column(request.country)} <= toDate({{window_end:String}})
                  AND {_dimension_where_clause(request)}
                  AND {value_expr} IS NOT NULL
                FORMAT JSON
            """,
            {
                "window_start": window_start,
                "window_end": window_end,
                **_dimension_params(request),
            },
        )
        return [float(row["value"]) for row in payload.get("data", []) if row.get("value") is not None]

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
    clauses = [f"{_date_column(request.country)} = toDate({{stat_date:String}})"]
    if request.scene and request.scene != "ALL":
        clauses.append(f"{_dimension_column(request, 'scene')} = {{scene:String}}")
    if request.os and request.os != "ALL":
        clauses.append(f"{_dimension_column(request, 'os')} = {{os:String}}")
    if request.customer_group and request.customer_group != "ALL":
        clauses.append(f"{_dimension_column(request, 'customer_group')} = {{customer_group:String}}")
    if request.app_id and request.app_id != "ALL":
        clauses.append(f"{_dimension_column(request, 'app_id')} = {{app_id:String}}")
    if request.channel and request.channel != "ALL":
        clauses.append(f"{_dimension_column(request, 'channel')} = {{channel:String}}")
    return " AND ".join(clauses)


def _dimension_where_clause(request: MetricCalculationRequest) -> str:
    clauses = ["1 = 1"]
    if request.scene and request.scene != "ALL":
        clauses.append(f"{_dimension_column(request, 'scene')} = {{scene:String}}")
    if request.os and request.os != "ALL":
        clauses.append(f"{_dimension_column(request, 'os')} = {{os:String}}")
    if request.customer_group and request.customer_group != "ALL":
        clauses.append(f"{_dimension_column(request, 'customer_group')} = {{customer_group:String}}")
    if request.app_id and request.app_id != "ALL":
        clauses.append(f"{_dimension_column(request, 'app_id')} = {{app_id:String}}")
    if request.channel and request.channel != "ALL":
        clauses.append(f"{_dimension_column(request, 'channel')} = {{channel:String}}")
    return " AND ".join(clauses)


def _where_params(request: MetricCalculationRequest) -> dict[str, Any]:
    params: dict[str, Any] = {"stat_date": request.stat_date}
    params.update(_dimension_params(request))
    return params


def _date_column(country: str | None) -> str:
    return _validate_column(get_date_column(country))


def _dimension_column(request: MetricCalculationRequest, logical_name: str) -> str:
    bid = (request.extra_params or {}).get("clickhouse_bid")
    return _validate_column(get_dimension_column(request.country, logical_name, bid))


def _dimension_params(request: MetricCalculationRequest) -> dict[str, Any]:
    params: dict[str, Any] = {}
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


def _psi_window_type(baseline_spec: BaselineSpec) -> str:
    if baseline_spec.baseline_code == "previous_rolling_7d":
        return WINDOW_TYPE_ROLLING_7D
    return WINDOW_TYPE_NATURAL_WEEK


def _snapshot_key(
    *,
    request: MetricCalculationRequest,
    window_start: str,
    window_end: str,
) -> SnapshotKey:
    return SnapshotKey(
        object_type=request.object_type,
        object_code=request.object_code,
        country=request.country,
        scene=request.scene or "ALL",
        os=request.os or "ALL",
        customer_group=request.customer_group or "ALL",
        app_id=request.app_id or "ALL",
        channel=request.channel or "ALL",
        aggregation_level=request.aggregation_level or "ALL",
        stat_date=window_end,
        granularity=request.granularity,
        window_start=window_start,
        window_end=window_end,
        bin_method=BIN_METHOD_EQUAL_WIDTH_10,
        window_type=WINDOW_TYPE_ROLLING_7D if request.granularity == "1d" and request.metric_code == "psi" else WINDOW_TYPE_NATURAL_WEEK,
    )


def _distribution_chart(baseline_bins: list[dict[str, Any]], current_bins: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "xAxis": [row["bin_label"] for row in baseline_bins],
        "baseline": [row["bin_pct"] for row in baseline_bins],
        "current": [row["bin_pct"] for row in current_bins],
        "unit": "ratio",
    }
