"""Realtime ClickHouse metric preview calculators.

Stage 3 intentionally returns DTOs only. It does not import ORM models,
open SQLite sessions, run alert evaluation, or write alert events.
"""
from __future__ import annotations

from datetime import datetime

from app.schemas.metric_result_dto import MetricResultDTO
from app.services.clickhouse_client import ClickHouseClient
from app.services.clickhouse_mapping import ClickHouseTableMapping


FEATURE_OBJECT_CODE = "credit_score"
FEATURE_METRIC_CODE = "missing_rate"
MODEL_SCORE_OBJECT_CODE = "risk_score_model"
MODEL_SCORE_METRIC_CODES = {"mean", "std", "skew"}
SUPPORTED_GRANULARITY = "1d"


class UnsupportedMetricPreviewParameter(ValueError):
    pass


def validate_metric_preview_params(
    object_code: str,
    metric_code: str,
    granularity: str,
    stat_date: str,
) -> str:
    if granularity != SUPPORTED_GRANULARITY:
        raise UnsupportedMetricPreviewParameter("only granularity=1d is supported in Stage 3 preview")
    if object_code == FEATURE_OBJECT_CODE:
        if metric_code != FEATURE_METRIC_CODE:
            raise UnsupportedMetricPreviewParameter("credit_score only supports metric_code=missing_rate")
    elif object_code == MODEL_SCORE_OBJECT_CODE:
        if metric_code not in MODEL_SCORE_METRIC_CODES:
            raise UnsupportedMetricPreviewParameter("risk_score_model only supports metric_code=mean, std, or skew")
    else:
        raise UnsupportedMetricPreviewParameter("only object_code=credit_score or risk_score_model is supported in Stage 3 preview")
    try:
        parsed = datetime.strptime(stat_date, "%Y-%m-%d")
    except ValueError as exc:
        raise UnsupportedMetricPreviewParameter("stat_date must be a valid YYYY-MM-DD date") from exc
    return parsed.strftime("%Y-%m-%d")


async def preview_metric_results(
    client: ClickHouseClient,
    mapping: ClickHouseTableMapping,
    object_code: str,
    metric_code: str,
    stat_date: str,
) -> list[MetricResultDTO]:
    if object_code == FEATURE_OBJECT_CODE and metric_code == FEATURE_METRIC_CODE:
        return await preview_credit_score_missing_rate(client, mapping, stat_date)
    if object_code == MODEL_SCORE_OBJECT_CODE and metric_code in MODEL_SCORE_METRIC_CODES:
        return await preview_risk_score_model_metric(client, mapping, stat_date, metric_code)
    raise UnsupportedMetricPreviewParameter("unsupported object_code and metric_code combination")


async def preview_credit_score_missing_rate(
    client: ClickHouseClient,
    mapping: ClickHouseTableMapping,
    stat_date: str,
) -> list[MetricResultDTO]:
    sql = _build_missing_rate_sql(mapping.full_table)
    payload = await client.execute(sql, params={"stat_date": stat_date})
    rows = payload.get("data") or []
    return [_row_to_dto(row, mapping, stat_date) for row in rows]


async def preview_risk_score_model_metric(
    client: ClickHouseClient,
    mapping: ClickHouseTableMapping,
    stat_date: str,
    metric_code: str,
) -> list[MetricResultDTO]:
    sql = _build_risk_score_model_sql(mapping.full_table)
    payload = await client.execute(sql, params={"stat_date": stat_date})
    rows = payload.get("data") or []
    return [_risk_score_row_to_dto(row, mapping, stat_date, metric_code) for row in rows]


def _build_missing_rate_sql(full_table: str) -> str:
    return f"""
        SELECT
            toString(ds) AS stat_date,
            scene,
            os,
            segment AS customer_group,
            'ALL' AS app_id,
            'ALL' AS channel,
            'ALL' AS aggregation_level,
            count() AS total_count,
            countIf(isNull(credit_score)) AS missing_count,
            missing_count / nullIf(total_count, 0) AS current_value
        FROM {full_table}
        WHERE ds = toDate({{stat_date:String}})
        GROUP BY ds, scene, os, segment

        UNION ALL

        SELECT
            toString(ds) AS stat_date,
            scene,
            os,
            segment AS customer_group,
            app_id,
            'ALL' AS channel,
            'app_id' AS aggregation_level,
            count() AS total_count,
            countIf(isNull(credit_score)) AS missing_count,
            missing_count / nullIf(total_count, 0) AS current_value
        FROM {full_table}
        WHERE ds = toDate({{stat_date:String}})
        GROUP BY ds, scene, os, segment, app_id

        UNION ALL

        SELECT
            toString(ds) AS stat_date,
            scene,
            os,
            segment AS customer_group,
            app_id,
            channel,
            'app_id+channel' AS aggregation_level,
            count() AS total_count,
            countIf(isNull(credit_score)) AS missing_count,
            missing_count / nullIf(total_count, 0) AS current_value
        FROM {full_table}
        WHERE ds = toDate({{stat_date:String}})
        GROUP BY ds, scene, os, segment, app_id, channel

        ORDER BY
            aggregation_level,
            scene,
            os,
            customer_group,
            app_id,
            channel
        FORMAT JSON
    """


def _build_risk_score_model_sql(full_table: str) -> str:
    return f"""
        SELECT
            toString(ds) AS stat_date,
            scene,
            os,
            segment AS customer_group,
            'ALL' AS app_id,
            'ALL' AS channel,
            'ALL' AS aggregation_level,
            count() AS total_count,
            countIf(risk_score_model IS NOT NULL) AS non_null_count,
            countIf(risk_score_model IS NULL) AS null_count,
            avg(risk_score_model) AS mean,
            stddevSamp(risk_score_model) AS std,
            skewSamp(risk_score_model) AS skew
        FROM {full_table}
        WHERE ds = toDate({{stat_date:String}})
        GROUP BY ds, scene, os, segment

        UNION ALL

        SELECT
            toString(ds) AS stat_date,
            scene,
            os,
            segment AS customer_group,
            app_id,
            'ALL' AS channel,
            'app_id' AS aggregation_level,
            count() AS total_count,
            countIf(risk_score_model IS NOT NULL) AS non_null_count,
            countIf(risk_score_model IS NULL) AS null_count,
            avg(risk_score_model) AS mean,
            stddevSamp(risk_score_model) AS std,
            skewSamp(risk_score_model) AS skew
        FROM {full_table}
        WHERE ds = toDate({{stat_date:String}})
        GROUP BY ds, scene, os, segment, app_id

        UNION ALL

        SELECT
            toString(ds) AS stat_date,
            scene,
            os,
            segment AS customer_group,
            app_id,
            channel,
            'app_id+channel' AS aggregation_level,
            count() AS total_count,
            countIf(risk_score_model IS NOT NULL) AS non_null_count,
            countIf(risk_score_model IS NULL) AS null_count,
            avg(risk_score_model) AS mean,
            stddevSamp(risk_score_model) AS std,
            skewSamp(risk_score_model) AS skew
        FROM {full_table}
        WHERE ds = toDate({{stat_date:String}})
        GROUP BY ds, scene, os, segment, app_id, channel

        ORDER BY
            aggregation_level,
            scene,
            os,
            customer_group,
            app_id,
            channel
        FORMAT JSON
    """


def _row_to_dto(row: dict, mapping: ClickHouseTableMapping, stat_date: str) -> MetricResultDTO:
    customer_group = row["customer_group"]
    total_count = int(row.get("total_count") or 0)
    missing_count = int(row.get("missing_count") or 0)
    return MetricResultDTO(
        object_type="feature",
        object_code=FEATURE_OBJECT_CODE,
        metric_code=FEATURE_METRIC_CODE,
        stat_date=str(row.get("stat_date") or stat_date),
        granularity=SUPPORTED_GRANULARITY,
        country=mapping.country,
        scene=row["scene"],
        os=row["os"],
        customer_group=customer_group,
        app_id=row["app_id"],
        channel=row["channel"],
        aggregation_level=row["aggregation_level"],
        current_value=row.get("current_value"),
        baseline_value=None,
        delta_value=None,
        delta_ratio=None,
        baseline_code=None,
        sample_count=total_count,
        extra_json={
            "source": "clickhouse",
            "source_table": mapping.full_table,
            "raw_segment": customer_group,
            "missing_count": missing_count,
            "total_count": total_count,
            "calculation_mode": "realtime_query",
            "history_snapshot": False,
        },
    )


def _risk_score_row_to_dto(
    row: dict,
    mapping: ClickHouseTableMapping,
    stat_date: str,
    metric_code: str,
) -> MetricResultDTO:
    customer_group = row["customer_group"]
    total_count = int(row.get("total_count") or 0)
    non_null_count = int(row.get("non_null_count") or 0)
    null_count = int(row.get("null_count") or 0)
    return MetricResultDTO(
        object_type="model_score",
        object_code=MODEL_SCORE_OBJECT_CODE,
        metric_code=metric_code,
        stat_date=str(row.get("stat_date") or stat_date),
        granularity=SUPPORTED_GRANULARITY,
        country=mapping.country,
        scene=row["scene"],
        os=row["os"],
        customer_group=customer_group,
        app_id=row["app_id"],
        channel=row["channel"],
        aggregation_level=row["aggregation_level"],
        current_value=row.get(metric_code),
        baseline_value=None,
        delta_value=None,
        delta_ratio=None,
        baseline_code=None,
        sample_count=non_null_count,
        extra_json={
            "source": "clickhouse",
            "source_table": mapping.full_table,
            "source_column": "risk_score_model",
            "raw_segment": customer_group,
            "metric_family": "score_distribution_summary",
            "total_count": total_count,
            "non_null_count": non_null_count,
            "null_count": null_count,
            "calculation_mode": "realtime_query",
            "history_snapshot": False,
        },
    )
