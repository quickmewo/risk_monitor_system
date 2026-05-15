# Metric Calculation Framework

## Purpose

The risk monitoring demo now has a working minimum chain:

ClickHouse mock source -> MetricResultDTO -> RuleEvaluator -> alert_event -> `/alerts`.

The next step is to make metric calculation extensible before connecting
production ClickHouse data. The framework separates data access, baseline
resolution, metric calculation, and rule evaluation.

## Layer Boundaries

`alert_rule_config` declares how a metric is judged:

- object type and metric code
- direction
- compare type
- baseline type
- P1/P0 thresholds
- country/object rule level

It does not calculate baseline values.

Metric calculators compute:

- `current_value`
- `baseline_value`
- distribution or series inputs
- `delta_value` / `delta_ratio`
- metric-specific `extra_json`

They return `MetricResultDTO` only and do not write SQLite rows or alert events.

RuleEvaluator consumes a prepared `MetricResultDTO` and active rules. It does
not query ClickHouse, calculate PSI/AUC/Lift, or resolve baseline windows.

## Core Types

`MetricCalculationRequest` describes one calculation request, including country,
object type/code, metric code, date, granularity, dimensions, source column and
baseline type.

`MetricCalculationSpec` describes a supported metric. It records whether a
metric is alerting or display-only, which fields it needs, whether it needs
labels, distributions, metric series, historical category sets, or baseline
config.

`BaselineSpec` describes resolved current/baseline windows and whether a
distribution, metric series, historical category set, or config lookup is
required.

`BaselineResult` is reserved for concrete baseline values or distributions once
production baseline sources are connected.

## DataProvider

Calculators read data through a `DataProvider` interface. The first version
includes:

- `FakeDataProvider` for tests
- `ClickHouseDataProvider` skeleton for future production ClickHouse SQL

Production integration should implement the provider methods after field mapping
is confirmed.

## BaselineResolver

The first resolver supports:

- `none`
- `current_day`
- `previous_natural_week_distribution`
- `last_4_week_metric_std`
- `historical_category_set`
- `model_online_auc`
- `baseline_score_mean_std`

Natural week means Monday through Sunday. For a `stat_date`, the current window
is the natural week containing that date and the baseline window is the previous
natural week.

`last_4_week_metric_std` resolves the previous four completed natural weeks.
The data provider supplies the metric series for those windows.

`historical_category_set` resolves the previous four completed natural weeks as
the default known-category baseline for `new_cate_ratio`.

## Supported Metrics

Runnable calculators:

- `feature / missing_rate`
- `feature / missing_rate_std_4w` when a four-week missing-rate series is provided
- `model_score / mean`
- `model_score / std`
- `model_score / skew`
- `feature / psi` when distribution bins are provided
- `feature / psi_std_4w` when a four-week PSI series is provided
- `feature / new_cate_ratio` when current categories and historical known categories are provided
- `model_score / z_score_drift` when summary and baseline config are provided
- `model_score / auc_baseline_drop` when current/baseline AUC are provided
- `feature / vif` when a provider supplies VIF
- `rule / approval_rate` when rule rate stats are provided
- `rule / hit_rate` when rule rate stats are provided

Registered placeholders:

- `model_score / auc`
- `model_score / top10_lift`
- `model_score / ks`
- `feature / lift_deviation`
- `rule / reject_rate`

## First Two Batches

Batch 1 metrics do not require labels or complex baselines:

- `feature / missing_rate`
- `model_score / mean`
- `model_score / std`
- `model_score / skew`
- `rule / approval_rate`
- `rule / hit_rate`

Batch 2 metrics require windows, distributions, metric series, category
baselines, or baseline config, but not labels:

- `feature / psi`
- `feature / missing_rate_std_4w`
- `feature / psi_std_4w`
- `feature / new_cate_ratio`
- `model_score / z_score_drift`

Label-dependent metrics remain placeholders until production label fields and
business definitions are confirmed:

- `model_score / auc`
- `model_score / ks`
- `model_score / top10_lift`
- `feature / lift_deviation`

## Display-Only Metrics

Display-only metrics can produce `MetricResultDTO` values for KPI cards, but
they must not generate P0/P1 alerts or `alert_event` rows.

Current display-only metrics:

- `feature / vif`
- `model_score / ks`
- `model_score / mean`
- `model_score / std`
- `model_score / skew`

DTO `extra_json` marks these with:

- `is_display_only = true`
- `is_alert_metric = false`
- `should_generate_alert = false`

## Readiness Checker

`readiness_checker.py` checks whether a request/spec/provider combination has
the required inputs. It reports:

- missing source or label fields
- missing distribution bins
- missing metric series
- missing historical categories
- missing baseline config

The checker is for integration diagnostics. It does not calculate metrics and
does not write persistence.

## Production ClickHouse Integration

When production fields are available, add a concrete ClickHouse provider that
maps:

- country -> bid -> table
- source feature columns
- model score columns
- label columns
- current/baseline windows
- baseline config sources
- distribution snapshots or real-time binning
- rule hit columns such as `rule__approve`
- historical category sources for new-category monitoring

The existing RuleEvaluator can stay unchanged because calculators return
ready-to-evaluate `MetricResultDTO` objects.

## Phase B0 ClickHouse Provider Preview

Phase B0 adds a first real-SQL `ClickHouseDataProvider` for label-free metrics.
It is still read-only and does not write `metric_result` or `alert_event`.

Currently supported provider methods:

- `get_feature_missing_stats()` for `feature / missing_rate`
- `get_score_summary_stats()` for `model_score / mean`, `std`, `skew`
- `get_rule_rate_stats()` for `rule / approval_rate` and `hit_rate`

SQL safety rules:

- table names come only from the country -> bid -> table whitelist;
- users cannot pass a table name;
- source columns and rule columns must pass a strict identifier check;
- dimension values are sent as ClickHouse HTTP parameters;
- `customer_group` maps to the ClickHouse `segment` column;
- `app_id=ALL` and `channel=ALL` do not add filters.

The diagnostic endpoint is:

```text
GET /api/v1/clickhouse/probe/framework-metric-preview
```

It constructs a `MetricCalculationRequest`, uses the registry to find a
calculator, reads from `ClickHouseDataProvider`, and returns a `MetricResultDTO`
plus readiness metadata. It does not call `RuleEvaluator`, does not generate
alerts, and does not persist anything. This endpoint is intended to validate the
provider + registry path before wiring `/query` or detail KPI enrichment to
ClickHouse realtime calculation.
