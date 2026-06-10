import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services import hourly_alert_scheduler as scheduler


async def test_generate_hourly_missing_rate_alerts_iterates_countries_and_aggregates(monkeypatch):
    calls = []

    def fake_countries():
        return ["BD", "ID"]

    async def fake_country_run(**kwargs):
        calls.append(kwargs)
        return {
            "country": kwargs["country"],
            "stat_date": kwargs["stat_date"],
            "run_at": kwargs["run_at"],
            "metric_row_count": 1,
            "scope_count": 1,
            "aggregation_level_counts": {},
            "p0_count": 1,
            "p1_count": 0,
            "candidate_event_count": 1,
            "generated_count": 1 if kwargs["country"] == "BD" else 0,
            "duplicate_count": 0 if kwargs["country"] == "BD" else 1,
            "inserted_event_ids": [123] if kwargs["country"] == "BD" else [],
        }

    monkeypatch.setattr(scheduler, "list_supported_clickhouse_countries", fake_countries)
    monkeypatch.setattr(scheduler, "generate_missing_rate_alerts_for_country", fake_country_run)

    result = await scheduler.generate_hourly_missing_rate_alerts(
        stat_date="2026-05-28",
        run_at="2026-05-28T10:15:00",
    )

    assert [call["country"] for call in calls] == ["BD", "ID"]
    assert {call["run_at"] for call in calls} == {"2026-05-28T10:00:00"}
    assert result["country_count"] == 2
    assert result["success_count"] == 2
    assert result["generated_count"] == 1
    assert result["duplicate_count"] == 1


async def test_hourly_scheduler_runs_until_stopped(monkeypatch):
    run_count = 0

    async def fake_generate():
        nonlocal run_count
        run_count += 1

    monkeypatch.setattr(scheduler, "generate_hourly_missing_rate_alerts", fake_generate)
    job = scheduler.HourlyAlertScheduler(interval_seconds=3600)
    job.start()
    await job.stop()

    assert run_count <= 1
