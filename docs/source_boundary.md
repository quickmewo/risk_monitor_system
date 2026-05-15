# Alert Event Source Boundary

Phase A+ keeps legacy seed data and ClickHouse-generated data in the same
`alert_event` table, but exposes an explicit source boundary for validation.

## Sources

### ClickHouse-generated

An event is treated as ClickHouse-generated when any of these markers is
present:

- `reason_struct_json.source = "clickhouse"`
- `dedup_key` starts with `clickhouse|`
- `event_batch_id` starts with `ch_alert_`

API `source_info`:

```json
{
  "source": "clickhouse",
  "source_label": "ClickHouse 生成",
  "source_mode": "realtime_batch",
  "event_batch_id": "...",
  "source_table": "udp.feature_id01",
  "metric_result_persisted": false,
  "history_snapshot": true,
  "generated_by": "stage5_clickhouse_alert_event",
  "is_legacy_seed": false
}
```

### Seed / legacy demo

Events without ClickHouse markers are treated as legacy seed/demo events.

API `source_info`:

```json
{
  "source": "seed",
  "source_label": "Seed 演示数据",
  "source_mode": "legacy_demo",
  "event_batch_id": null,
  "source_table": null,
  "metric_result_persisted": true,
  "history_snapshot": true,
  "generated_by": null,
  "is_legacy_seed": true
}
```

## Alert Center Filter

`GET /api/v1/alerts/center` supports:

- `source=all` default, unchanged behavior
- `source=clickhouse` for CH-only validation
- `source=seed` for legacy seed/demo validation

This does not delete seed data, change rules, or replace the existing `/alerts`
main chain. It only filters already persisted `alert_event` rows.
