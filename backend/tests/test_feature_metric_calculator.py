import math
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.feature_metric_calculator import (  # noqa: E402
    DistributionError,
    calculate_psi_from_distribution,
)


BUSINESS_BASELINE = [
    {"bin_label": "18-24", "pct": 0.24},
    {"bin_label": "25-34", "pct": 0.36},
    {"bin_label": "35-44", "pct": 0.20},
    {"bin_label": "45-54", "pct": 0.14},
    {"bin_label": "55+", "pct": 0.06},
]

BUSINESS_CURRENT = [
    {"bin_label": "18-24", "pct": 0.16},
    {"bin_label": "25-34", "pct": 0.30},
    {"bin_label": "35-44", "pct": 0.24},
    {"bin_label": "45-54", "pct": 0.18},
    {"bin_label": "55+", "pct": 0.12},
]


def test_calculate_psi_from_pct_business_example():
    result = calculate_psi_from_distribution(BUSINESS_BASELINE, BUSINESS_CURRENT)

    assert result["psi_total"] > 0
    assert len(result["bins"]) == 5
    assert {row["bin_label"] for row in result["bins"]} == {"18-24", "25-34", "35-44", "45-54", "55+"}
    assert all("psi_component" in row for row in result["bins"])
    assert math.isclose(result["psi_total"], sum(row["psi_component"] for row in result["bins"]))


def test_calculate_psi_from_count_input():
    baseline = [
        {"bin_label": "18-24", "count": 240},
        {"bin_label": "25-34", "count": 360},
        {"bin_label": "35-44", "count": 200},
        {"bin_label": "45-54", "count": 140},
        {"bin_label": "55+", "count": 60},
    ]
    current = [
        {"bin_label": "18-24", "count": 160},
        {"bin_label": "25-34", "count": 300},
        {"bin_label": "35-44", "count": 240},
        {"bin_label": "45-54", "count": 180},
        {"bin_label": "55+", "count": 120},
    ]

    result = calculate_psi_from_distribution(baseline, current)

    assert result["psi_total"] > 0
    assert result["bins"][0]["baseline_count"] == 240
    assert result["bins"][0]["current_count"] == 160
    assert math.isclose(result["bins"][0]["baseline_pct"], 0.24)
    assert math.isclose(result["bins"][0]["current_pct"], 0.16)


def test_current_bin_zero_is_smoothed():
    baseline = [
        {"bin_label": "A", "pct": 0.5},
        {"bin_label": "B", "pct": 0.5},
    ]
    current = [
        {"bin_label": "A", "pct": 1.0},
        {"bin_label": "B", "pct": 0.0},
    ]

    result = calculate_psi_from_distribution(baseline, current)
    bin_b = next(row for row in result["bins"] if row["bin_label"] == "B")

    assert bin_b["current_pct"] == 0.0
    assert bin_b["psi_component"] > 0


def test_baseline_bin_zero_is_smoothed():
    baseline = [
        {"bin_label": "A", "pct": 1.0},
        {"bin_label": "B", "pct": 0.0},
    ]
    current = [
        {"bin_label": "A", "pct": 0.5},
        {"bin_label": "B", "pct": 0.5},
    ]

    result = calculate_psi_from_distribution(baseline, current)
    bin_b = next(row for row in result["bins"] if row["bin_label"] == "B")

    assert bin_b["baseline_pct"] == 0.0
    assert bin_b["psi_component"] > 0


def test_current_has_new_bin_missing_from_baseline():
    baseline = [
        {"bin_label": "A", "pct": 0.6},
        {"bin_label": "B", "pct": 0.4},
    ]
    current = [
        {"bin_label": "A", "pct": 0.4},
        {"bin_label": "B", "pct": 0.4},
        {"bin_label": "C", "pct": 0.2},
    ]

    result = calculate_psi_from_distribution(baseline, current)
    bin_c = next(row for row in result["bins"] if row["bin_label"] == "C")

    assert bin_c["baseline_pct"] == 0.0
    assert bin_c["current_pct"] == 0.2


def test_baseline_bin_disappears_from_current():
    baseline = [
        {"bin_label": "A", "pct": 0.5},
        {"bin_label": "B", "pct": 0.3},
        {"bin_label": "C", "pct": 0.2},
    ]
    current = [
        {"bin_label": "A", "pct": 0.7},
        {"bin_label": "B", "pct": 0.3},
    ]

    result = calculate_psi_from_distribution(baseline, current)
    bin_c = next(row for row in result["bins"] if row["bin_label"] == "C")

    assert bin_c["baseline_pct"] == 0.2
    assert bin_c["current_pct"] == 0.0


def test_aligns_by_bin_index_when_available():
    baseline = [
        {"bin_index": 1, "bin_label": "B old", "pct": 0.4},
        {"bin_index": 0, "bin_label": "A old", "pct": 0.6},
    ]
    current = [
        {"bin_index": 0, "bin_label": "A new", "pct": 0.5},
        {"bin_index": 1, "bin_label": "B new", "pct": 0.5},
    ]

    result = calculate_psi_from_distribution(baseline, current)

    assert [row["bin_index"] for row in result["bins"]] == [0, 1]
    assert result["bins"][0]["bin_label"] == "A old"
    assert math.isclose(result["bins"][0]["baseline_pct"], 0.6)
    assert math.isclose(result["bins"][0]["current_pct"], 0.5)


def test_aligns_by_bin_label_without_index():
    baseline = [
        {"bin_label": "B", "pct": 0.4},
        {"bin_label": "A", "pct": 0.6},
    ]
    current = [
        {"bin_label": "A", "pct": 0.5},
        {"bin_label": "B", "pct": 0.5},
    ]

    result = calculate_psi_from_distribution(baseline, current)

    assert [row["bin_label"] for row in result["bins"]] == ["A", "B"]


def test_empty_input_raises():
    with pytest.raises(DistributionError, match="baseline_bins cannot be empty"):
        calculate_psi_from_distribution([], BUSINESS_CURRENT)

    with pytest.raises(DistributionError, match="current_bins cannot be empty"):
        calculate_psi_from_distribution(BUSINESS_BASELINE, [])


def test_duplicate_bin_raises():
    baseline = [
        {"bin_label": "A", "pct": 0.5},
        {"bin_label": "A", "pct": 0.5},
    ]
    current = [
        {"bin_label": "A", "pct": 1.0},
    ]

    with pytest.raises(DistributionError, match="duplicate bin_label"):
        calculate_psi_from_distribution(baseline, current)


def test_all_zero_count_raises():
    baseline = [
        {"bin_label": "A", "count": 0},
        {"bin_label": "B", "count": 0},
    ]
    current = [
        {"bin_label": "A", "count": 1},
        {"bin_label": "B", "count": 1},
    ]

    with pytest.raises(DistributionError, match="baseline count total must be greater than 0"):
        calculate_psi_from_distribution(baseline, current)


def test_obvious_percent_values_are_rejected():
    baseline = [
        {"bin_label": "A", "pct": 22},
        {"bin_label": "B", "pct": 36},
        {"bin_label": "C", "pct": 42},
    ]
    current = [
        {"bin_label": "A", "pct": 0.2},
        {"bin_label": "B", "pct": 0.4},
        {"bin_label": "C", "pct": 0.4},
    ]

    with pytest.raises(DistributionError, match="proportions between 0 and 1"):
        calculate_psi_from_distribution(baseline, current)
