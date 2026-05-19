import importlib.util
import os
import sys

import pytest


BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT_PATH = os.path.join(BACKEND_DIR, "scripts", "check_clickhouse_real_table_readiness.py")

sys.path.insert(0, BACKEND_DIR)

spec = importlib.util.spec_from_file_location("check_clickhouse_real_table_readiness", SCRIPT_PATH)
readiness = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(readiness)


def test_parse_args_defaults():
    args = readiness.parse_args(["--country", "id", "--stat-date", "2026-05-07"])

    assert args.country == "ID"
    assert args.stat_date == "2026-05-07"
    assert args.date_column == "ds"
    assert args.feature_column == "credit_score"
    assert args.score_column == "risk_score_model"
    assert args.label_column == "y_label"
    assert args.lookback_days == 14
    assert args.pretty is False


def test_parse_args_cli_override_requires_database_and_table():
    with pytest.raises(SystemExit):
        readiness.parse_args(["--country", "ID", "--stat-date", "2026-05-07", "--database", "udp"])


@pytest.mark.parametrize("value", ["ds", "segment", "risk_score_model", "rule__approve"])
def test_validate_identifier_accepts_safe_names(value):
    assert readiness.validate_identifier(value) == value


@pytest.mark.parametrize("value", ["", "ds;DROP", "udp.feature_id01", "score-value", "1bad"])
def test_validate_identifier_rejects_unsafe_names(value):
    with pytest.raises(Exception):
        readiness.validate_identifier(value)


def test_resolve_table_target_uses_cli_override():
    args = readiness.parse_args(
        [
            "--country",
            "ID",
            "--stat-date",
            "2026-05-07",
            "--database",
            "realdb",
            "--table",
            "real_table",
        ]
    )

    target = readiness.resolve_table_target(args)

    assert target["full_table"] == "realdb.real_table"
    assert target["table_source"] == "cli_override"


def test_aggregate_status_failed_when_describe_fails():
    status = readiness.aggregate_status(
        schema={"table_exists": False, "missing_required_columns": []},
        date_range={"has_stat_date": False, "has_current_week_data": False},
        feature_readiness={"exists": False},
        score_readiness={"exists": False},
        label_readiness={"exists": False},
        permission_checks={"describe_ok": False, "aggregation_ok": False},
    )

    assert status == "failed"


def test_aggregate_status_warning_when_non_date_required_column_missing():
    status = readiness.aggregate_status(
        schema={
            "table_exists": True,
            "missing_required_columns": ["y_label"],
            "required_date_column": "ds",
        },
        date_range={"has_stat_date": True, "has_current_week_data": True},
        feature_readiness={"exists": True},
        score_readiness={"exists": True},
        label_readiness={"exists": False},
        permission_checks={"describe_ok": True, "aggregation_ok": True},
    )

    assert status == "warning"


def test_aggregate_status_ok_when_core_checks_pass():
    status = readiness.aggregate_status(
        schema={
            "table_exists": True,
            "missing_required_columns": [],
            "required_date_column": "ds",
        },
        date_range={"has_stat_date": True, "has_current_week_data": True},
        feature_readiness={"exists": True},
        score_readiness={"exists": True},
        label_readiness={"exists": True},
        permission_checks={"describe_ok": True, "aggregation_ok": True},
    )

    assert status == "ok"
