import math
import os
import sys

import pytest
from sqlalchemy import delete

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import AsyncSessionLocal
from app.models import FeatureDistributionSnapshot
from app.services.feature_distribution_snapshot_service import (
    BIN_METHOD_EQUAL_WIDTH_10,
    SnapshotKey,
    load_feature_distribution_snapshot,
    save_feature_distribution_snapshot,
)
from app.services.metric_calculators.base import MetricCalculationRequest
from app.services.metric_calculators.baseline_resolver import BaselineResolver
from app.services.metric_calculators.data_provider import ClickHouseDataProvider
from app.services.metric_calculators.feature_psi_calculator import FeaturePsiCalculator
from app.services.metric_calculators.psi_utils import (
    bucketize_by_edges,
    calculate_psi_from_distributions,
    generate_equal_width_bins,
)


class _FakeMapping:
    country = "ID"
    full_table = "udp.feature_id01"


class _FakeClient:
    def __init__(self):
        self.calls = []

    async def execute(self, query, params=None):
        self.calls.append((query, params))
        if params["window_start"] == "2026-04-27":
            values = [300, 320, 340, 360, 380, 400, 420, 440, 460, 480]
        else:
            values = [280, 360, 420, 500, 520, 540, 560, 580, 600, 620]
        return {"data": [{"value": value} for value in values]}


async def _cleanup_snapshots():
    async with AsyncSessionLocal() as session:
        await session.execute(delete(FeatureDistributionSnapshot).where(FeatureDistributionSnapshot.country == "ID"))
        await session.commit()


def test_generate_equal_width_bins_returns_11_edges():
    edges = generate_equal_width_bins([0, 10], bin_count=10)

    assert len(edges) == 11
    widths = [edges[index + 1] - edges[index] for index in range(10)]
    assert all(width == pytest.approx(1.0) for width in widths)


def test_generate_equal_width_bins_rejects_constant_values():
    with pytest.raises(ValueError, match="min == max"):
        generate_equal_width_bins([5, 5, 5], bin_count=10)


def test_bucketize_by_edges_clamps_underflow_and_overflow():
    result = bucketize_by_edges([-1, 0, 0.5, 1, 9.9, 10, 99], [0, 1, 10])

    assert result["bin_counts"] == [3, 4]
    assert sum(result["bin_counts"]) == result["sample_count"] == 7


def test_calculate_psi_identical_distribution_is_zeroish():
    result = calculate_psi_from_distributions([0.2, 0.8], [0.2, 0.8])

    assert result["psi_total"] == pytest.approx(0.0)


def test_calculate_psi_uses_epsilon_for_zero_pct():
    result = calculate_psi_from_distributions([1.0, 0.0], [0.5, 0.5], epsilon=1e-6)

    assert math.isfinite(result["psi_total"])
    assert result["psi_total"] > 0


async def test_feature_psi_calculator_uses_previous_week_edges_for_current_bucketizing():
    await _cleanup_snapshots()
    request = MetricCalculationRequest(
        country="ID",
        object_type="feature",
        object_code="credit_score",
        metric_code="psi",
        stat_date="2026-05-07",
        granularity="1w",
        source_column="credit_score",
        baseline_type="previous_natural_week_distribution",
        scene="approval",
        os="Android",
        customer_group="new",
    )
    provider = ClickHouseDataProvider(client=_FakeClient(), mapping=_FakeMapping())

    result = await FeaturePsiCalculator().calculate(request, provider, BaselineResolver())

    extra = result.extra_json
    assert result.current_value is not None
    assert result.granularity == "1w"
    assert extra["psi_logic"] == "rolling_previous_natural_week_bins"
    assert extra["baseline_type"] == "previous_natural_week"
    assert extra["bin_method"] == "equal_width_10"
    assert extra["baseline_window_start"] == "2026-04-27"
    assert extra["baseline_window_end"] == "2026-05-03"
    assert extra["current_window_start"] == "2026-05-04"
    assert extra["current_window_end"] == "2026-05-10"
    assert len(extra["baseline_bin_edges"]) == 11
    assert extra["current_bucketized_by"] == "previous_week_bin_edges"
    assert extra["current_week_new_bin_edges"] != extra["baseline_bin_edges"]
    assert extra["current_week_new_bins_saved"] is True
    assert extra["baseline_bin_edges_source"] == "generated_from_previous_week_raw_values_fallback"
    assert sum(extra["current_bin_counts"]) == 10


async def test_snapshot_save_load_is_keyed_by_full_dimension_scope():
    await _cleanup_snapshots()
    key = SnapshotKey(
        object_type="feature",
        object_code="credit_score",
        country="ID",
        scene="approval",
        os="iOS",
        customer_group="old",
        app_id="app_174",
        channel="FB",
        aggregation_level="app_id+channel",
        stat_date="2026-05-03",
        granularity="1w",
        window_start="2026-04-27",
        window_end="2026-05-03",
        bin_method=BIN_METHOD_EQUAL_WIDTH_10,
    )
    await save_feature_distribution_snapshot(
        key=key,
        feature_name="credit_score",
        bin_edges=[0, 1, 2],
        bin_counts=[4, 6],
        bin_pcts=[0.4, 0.6],
        sample_count=10,
    )
    await save_feature_distribution_snapshot(
        key=key,
        feature_name="credit_score",
        bin_edges=[0, 1, 2],
        bin_counts=[5, 5],
        bin_pcts=[0.5, 0.5],
        sample_count=10,
    )

    loaded = await load_feature_distribution_snapshot(key)
    different_scope = await load_feature_distribution_snapshot(SnapshotKey(**{**key.as_dict(), "scene": "credit"}))

    assert loaded["found"] is True
    assert loaded["baseline_bin_edges"] == [0, 1, 2]
    assert loaded["baseline_bin_counts"] == [5, 5]
    assert loaded["snapshot_bin_count"] == 2
    assert different_scope["found"] is False


async def test_feature_psi_strict_mode_requires_saved_previous_week_snapshot():
    await _cleanup_snapshots()
    request = MetricCalculationRequest(
        country="ID",
        object_type="feature",
        object_code="credit_score",
        metric_code="psi",
        stat_date="2026-05-07",
        granularity="1w",
        source_column="credit_score",
        baseline_type="previous_natural_week_distribution",
        scene="approval",
        os="Android",
        customer_group="new",
        extra_params={"strict_snapshot": True},
    )
    provider = ClickHouseDataProvider(client=_FakeClient(), mapping=_FakeMapping())

    result = await FeaturePsiCalculator().calculate(request, provider, BaselineResolver())

    assert result.current_value is None
    assert result.extra_json["unavailable_reason"] == "missing_previous_week_snapshot"


async def test_feature_psi_reads_saved_previous_week_snapshot_and_strict_mode_succeeds():
    await _cleanup_snapshots()
    baseline_values = [300, 320, 340, 360, 380, 400, 420, 440, 460, 480]
    baseline_edges = generate_equal_width_bins(baseline_values, bin_count=10)
    baseline_distribution = bucketize_by_edges(baseline_values, baseline_edges)
    baseline_key = SnapshotKey(
        object_type="feature",
        object_code="credit_score",
        country="ID",
        scene="approval",
        os="Android",
        customer_group="new",
        app_id="ALL",
        channel="ALL",
        aggregation_level="ALL",
        stat_date="2026-05-03",
        granularity="1w",
        window_start="2026-04-27",
        window_end="2026-05-03",
    )
    await save_feature_distribution_snapshot(
        key=baseline_key,
        feature_name="credit_score",
        bin_edges=baseline_edges,
        bin_counts=baseline_distribution["bin_counts"],
        bin_pcts=baseline_distribution["bin_pcts"],
        sample_count=baseline_distribution["sample_count"],
    )
    request = MetricCalculationRequest(
        country="ID",
        object_type="feature",
        object_code="credit_score",
        metric_code="psi",
        stat_date="2026-05-07",
        granularity="1w",
        source_column="credit_score",
        baseline_type="previous_natural_week_distribution",
        scene="approval",
        os="Android",
        customer_group="new",
        extra_params={"strict_snapshot": True},
    )
    provider = ClickHouseDataProvider(client=_FakeClient(), mapping=_FakeMapping())

    result = await FeaturePsiCalculator().calculate(request, provider, BaselineResolver())
    current_snapshot = await load_feature_distribution_snapshot(
        SnapshotKey(
            **{
                **baseline_key.as_dict(),
                "stat_date": "2026-05-10",
                "window_start": "2026-05-04",
                "window_end": "2026-05-10",
            }
        )
    )

    assert result.current_value is not None
    assert result.extra_json["calculation_status"] == "ok"
    assert result.extra_json["strict_snapshot"] is True
    assert result.extra_json["previous_week_snapshot_found"] is True
    assert result.extra_json["baseline_bin_edges_source"] == "saved_previous_week_snapshot"
    assert result.extra_json["current_bucketized_by"] == "previous_week_bin_edges"
    assert result.extra_json["current_week_snapshot_saved"] is True
    assert result.extra_json["snapshot_bin_count"] == 10
    assert result.extra_json["baseline_bin_edges"] == baseline_edges
    assert current_snapshot["found"] is True
