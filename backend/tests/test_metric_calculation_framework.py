import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.metric_calculators.base import CalculationStatus, MetricCalculationError, MetricCalculationRequest
from app.services.metric_calculators.baseline_resolver import BaselineResolver
from app.services.metric_calculators.data_provider import FakeDataProvider
from app.services.metric_calculators.feature_psi_calculator import calculate_psi_from_bins
from app.services.metric_calculators.model_score_drift_calculator import calculate_z_score_drift
from app.services.metric_calculators.model_score_performance_calculator import (
    AucCalculator,
    Top10LiftCalculator,
    UnsupportedPerformanceCalculator,
    calculate_auc_baseline_drop,
    calculate_auc_from_pairs,
    calculate_top10_lift_from_pairs,
)
from app.services.metric_calculators.readiness_checker import check_metric_readiness
from app.services.metric_calculators.registry import build_default_registry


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
        "os": "iOS",
        "customer_group": "old",
        "app_id": "ALL",
        "channel": "ALL",
        "aggregation_level": "ALL",
        "baseline_type": "current_day",
    }
    data.update(overrides)
    return MetricCalculationRequest(**data)


def test_registry_finds_supported_specs():
    registry = build_default_registry()

    for object_type, metric_code in [
        ("feature", "missing_rate"),
        ("feature", "missing_rate_std_4w"),
        ("feature", "new_cate_ratio"),
        ("feature", "psi"),
        ("feature", "psi_std_4w"),
        ("feature", "vif"),
        ("feature", "lift_deviation"),
        ("model_score", "mean"),
        ("model_score", "std"),
        ("model_score", "skew"),
        ("model_score", "ks"),
        ("model_score", "auc"),
        ("model_score", "auc_baseline_drop"),
        ("model_score", "z_score_drift"),
        ("model_score", "top10_lift"),
        ("rule", "approval_rate"),
        ("rule", "hit_rate"),
        ("rule", "reject_rate"),
    ]:
        assert registry.get_spec(object_type, metric_code).metric_code == metric_code
        assert registry.get_calculator(object_type, metric_code).spec.metric_code == metric_code


def test_registry_unsupported_metric_returns_structured_error():
    registry = build_default_registry()

    with pytest.raises(MetricCalculationError) as exc:
        registry.get_calculator("feature", "unknown_metric")

    assert exc.value.status == CalculationStatus.UNSUPPORTED
    assert "unsupported metric calculator" in str(exc.value)


async def test_missing_rate_calculator_builds_dto():
    registry = build_default_registry()
    calculator = registry.get_calculator("feature", "missing_rate")
    provider = FakeDataProvider(missing_stats={"missing_count": 9, "total_count": 100})

    dto = await calculator.calculate(_request(), provider, BaselineResolver())

    assert dto.current_value == 0.09
    assert dto.sample_count == 100
    assert dto.extra_json["missing_count"] == 9
    assert dto.extra_json["total_count"] == 100
    assert dto.extra_json["non_missing_count"] == 91
    assert dto.extra_json["calculation_method"] == "missing_count / total_count"
    assert dto.extra_json["calculation_mode"] == "metric_calculator_framework"
    assert dto.extra_json["is_alert_metric"] is True
    assert dto.extra_json["is_display_only"] is False


async def test_missing_rate_total_count_zero_does_not_divide_by_zero():
    registry = build_default_registry()
    calculator = registry.get_calculator("feature", "missing_rate")
    provider = FakeDataProvider(missing_stats={"missing_count": 0, "total_count": 0})

    dto = await calculator.calculate(_request(), provider, BaselineResolver())

    assert dto.current_value is None
    assert dto.sample_count == 0
    assert dto.extra_json["calculation_status"] == "unavailable"
    assert "total_count is 0" in dto.extra_json["unavailable_reason"]


@pytest.mark.parametrize(("metric_code", "expected"), [("mean", 0.55), ("std", 0.11), ("skew", -0.2)])
async def test_model_score_summary_display_only(metric_code, expected):
    registry = build_default_registry()
    calculator = registry.get_calculator("model_score", metric_code)
    provider = FakeDataProvider(
        score_summary_stats={
            "mean": 0.55,
            "std": 0.11,
            "skew": -0.2,
            "total_count": 100,
            "non_null_count": 97,
            "null_count": 3,
        }
    )
    request = _request(
        object_type="model_score",
        object_code="risk_score_model",
        metric_code=metric_code,
        source_column="risk_score_model",
        baseline_type="none",
    )

    dto = await calculator.calculate(request, provider, BaselineResolver())

    assert dto.current_value == expected
    assert dto.sample_count == 97
    assert dto.extra_json["metric_family"] == "score_summary"
    assert dto.extra_json["is_display_only"] is True
    assert dto.extra_json["is_alert_metric"] is False
    assert dto.extra_json["should_generate_alert"] is False


async def test_feature_vif_display_only_with_value():
    registry = build_default_registry()
    calculator = registry.get_calculator("feature", "vif")
    provider = FakeDataProvider(feature_vif={"vif": 2.3, "sample_count": 88})
    request = _request(metric_code="vif", baseline_type="none")

    dto = await calculator.calculate(request, provider, BaselineResolver())

    assert dto.current_value == 2.3
    assert dto.sample_count == 88
    assert dto.extra_json["metric_family"] == "feature_diagnostics"
    assert dto.extra_json["is_display_only"] is True
    assert dto.extra_json["should_generate_alert"] is False


async def test_ks_registered_as_display_only_placeholder():
    registry = build_default_registry()
    spec = registry.get_spec("model_score", "ks")
    calculator = registry.get_calculator("model_score", "ks")
    request = _request(object_type="model_score", object_code="risk_score_model", metric_code="ks")

    dto = await calculator.calculate(request, FakeDataProvider(), BaselineResolver())

    assert spec.is_display_only is True
    assert spec.should_generate_alert is False
    assert dto.current_value is None
    assert dto.extra_json["is_display_only"] is True
    assert dto.extra_json["should_generate_alert"] is False
    assert dto.extra_json["unavailable_reason"] == "calculator placeholder / not implemented"


def test_auc_from_pairs_treats_label_one_as_bad_sample():
    result = calculate_auc_from_pairs(
        [
            {"score": 0.95, "label": 1},
            {"score": 0.85, "label": 1},
            {"score": 0.30, "label": 0},
            {"score": 0.10, "label": 0},
        ],
        positive_label=1,
    )

    assert result["status"] == CalculationStatus.OK
    assert result["auc"] > 0.5


def test_auc_from_pairs_single_label_class_unavailable():
    result = calculate_auc_from_pairs(
        [{"score": 0.95, "label": 1}, {"score": 0.85, "label": 1}],
        positive_label=1,
    )

    assert result["status"] == CalculationStatus.UNAVAILABLE
    assert result["unavailable_reason"] == "only one label class present"


async def test_auc_calculator_builds_dto_from_score_label_pairs():
    registry = build_default_registry()
    calculator = registry.get_calculator("model_score", "auc")
    provider = FakeDataProvider(
        score_label_pairs=[
            {"score": 0.95, "label": 1},
            {"score": 0.85, "label": 1},
            {"score": 0.30, "label": 0},
            {"score": 0.10, "label": 0},
        ]
    )
    request = _request(
        object_type="model_score",
        object_code="risk_score_model",
        metric_code="auc",
        source_column="risk_score_model",
        baseline_type="none",
        extra_params={
            "label_column": "y_label",
            "positive_label": 1,
            "positive_label_meaning": "bad_sample",
            "score_direction": "higher_risk",
        },
    )

    dto = await calculator.calculate(request, provider, BaselineResolver())

    assert dto.current_value > 0.5
    assert dto.sample_count == 4
    assert dto.extra_json["positive_label_meaning"] == "bad_sample"
    assert dto.extra_json["score_direction"] == "higher_risk"


def test_top10_lift_from_pairs_uses_highest_risk_scores():
    pairs = [{"score": 0.99, "label": 1}] + [
        {"score": 0.5 - idx * 0.01, "label": 0 if idx < 8 else 1}
        for idx in range(9)
    ]
    result = calculate_top10_lift_from_pairs(pairs, positive_label=1)

    assert result["status"] == CalculationStatus.OK
    assert result["top10_lift"] > 1
    assert result["top10_bad_rate"] == 1


def test_top10_lift_overall_bad_rate_zero_unavailable():
    result = calculate_top10_lift_from_pairs(
        [{"score": 0.8, "label": 0}, {"score": 0.3, "label": 0}],
        positive_label=1,
    )

    assert result["status"] == CalculationStatus.UNAVAILABLE
    assert result["unavailable_reason"] == "overall_bad_rate is 0"


async def test_top10_lift_calculator_builds_dto():
    registry = build_default_registry()
    calculator = registry.get_calculator("model_score", "top10_lift")
    provider = FakeDataProvider(
        score_label_pairs=[{"score": 0.99, "label": 1}]
        + [{"score": 0.5 - idx * 0.01, "label": 0 if idx < 8 else 1} for idx in range(9)]
    )
    request = _request(
        object_type="model_score",
        object_code="risk_score_model",
        metric_code="top10_lift",
        source_column="risk_score_model",
        baseline_type="none",
        extra_params={"label_column": "y_label", "positive_label": 1},
    )

    dto = await calculator.calculate(request, provider, BaselineResolver())

    assert dto.current_value > 1
    assert dto.sample_count == 10
    assert dto.extra_json["top10_bad_rate"] == 1


def test_psi_pure_function_calculates_and_aligns_bins():
    result = calculate_psi_from_bins(
        current_bins=[
            {"bin_label": "A", "pct": 0.70},
            {"bin_label": "B", "pct": 0.30},
        ],
        baseline_bins=[
            {"bin_label": "B", "pct": 0.50},
            {"bin_label": "A", "pct": 0.50},
        ],
    )

    assert result["psi_total"] > 0
    assert {row["bin_label"] for row in result["psi_components"]} == {"A", "B"}


def test_psi_pure_function_uses_epsilon_for_zero_pct():
    result = calculate_psi_from_bins(
        current_bins=[{"bin_label": "A", "pct": 1.0}, {"bin_label": "B", "pct": 0.0}],
        baseline_bins=[{"bin_label": "A", "pct": 0.5}, {"bin_label": "B", "pct": 0.5}],
        epsilon=1e-6,
    )

    assert result["psi_total"] > 0
    assert any(row["baseline_pct"] == 0.5 and row["current_pct"] == 0.0 for row in result["psi_components"])


async def test_feature_psi_calculator_uses_distribution_provider():
    registry = build_default_registry()
    calculator = registry.get_calculator("feature", "psi")
    provider = FakeDataProvider(
        distributions={
            "current": [{"bin_label": "A", "pct": 0.7, "count": 70}, {"bin_label": "B", "pct": 0.3, "count": 30}],
            "baseline": [{"bin_label": "A", "pct": 0.5, "count": 50}, {"bin_label": "B", "pct": 0.5, "count": 50}],
        }
    )
    request = _request(metric_code="psi", granularity="1w", baseline_type="previous_natural_week_distribution")

    dto = await calculator.calculate(request, provider, BaselineResolver())

    assert dto.current_value and dto.current_value > 0
    assert dto.sample_count == 100
    assert dto.baseline_code == "previous_natural_week"
    assert dto.extra_json["current_distribution_bins"]
    assert dto.extra_json["baseline_distribution_bins"]
    assert dto.extra_json["psi_components"]
    assert dto.extra_json["epsilon"] == 1e-6
    assert dto.extra_json["current_window"]["start"] == "2026-05-04"
    assert dto.extra_json["baseline_window"]["end"] == "2026-05-03"


async def test_feature_psi_missing_distribution_returns_pending():
    registry = build_default_registry()
    calculator = registry.get_calculator("feature", "psi")
    request = _request(metric_code="psi", granularity="1w", baseline_type="previous_natural_week_distribution")

    dto = await calculator.calculate(request, FakeDataProvider(), BaselineResolver())

    assert dto.current_value is None
    assert dto.extra_json["calculation_status"] == "pending"


def test_previous_natural_week_distribution_window_resolution():
    spec = BaselineResolver().resolve(
        _request(stat_date="2026-05-07", baseline_type="previous_natural_week_distribution")
    )

    assert spec.current_window_start == "2026-05-04"
    assert spec.current_window_end == "2026-05-10"
    assert spec.baseline_window_start == "2026-04-27"
    assert spec.baseline_window_end == "2026-05-03"
    assert spec.requires_distribution is True


def test_last_4_week_metric_std_returns_pending_spec():
    spec = BaselineResolver().resolve(_request(baseline_type="last_4_week_metric_std"))

    assert spec.status == CalculationStatus.OK
    assert spec.baseline_code == "last_4_natural_weeks"
    assert len(spec.series_windows) == 4
    assert spec.series_windows[0]["window_start"] == "2026-04-06"
    assert spec.series_windows[-1]["window_end"] == "2026-05-03"


def test_historical_category_set_window_resolution():
    spec = BaselineResolver().resolve(_request(baseline_type="historical_category_set"))

    assert spec.baseline_code == "last_4_natural_weeks_category_set"
    assert spec.historical_window_start == "2026-04-06"
    assert spec.historical_window_end == "2026-05-03"
    assert spec.requires_historical_categories is True


async def test_missing_rate_std_4w_calculator_builds_dto():
    registry = build_default_registry()
    calculator = registry.get_calculator("feature", "missing_rate_std_4w")
    provider = FakeDataProvider(
        metric_series=[
            {"week": "w1", "value": 0.10},
            {"week": "w2", "value": 0.12},
            {"week": "w3", "value": 0.09},
            {"week": "w4", "value": 0.11},
        ]
    )
    request = _request(metric_code="missing_rate_std_4w", granularity="1w", baseline_type="last_4_week_metric_std")

    dto = await calculator.calculate(request, provider, BaselineResolver())

    assert dto.current_value == pytest.approx(0.012909944, rel=1e-6)
    assert dto.sample_count == 4
    assert dto.extra_json["series_metric_code"] == "missing_rate"
    assert dto.extra_json["std_method"] == "stddevSamp"


async def test_missing_rate_std_4w_insufficient_series_pending():
    registry = build_default_registry()
    calculator = registry.get_calculator("feature", "missing_rate_std_4w")
    provider = FakeDataProvider(metric_series=[{"value": 0.10}, {"value": 0.12}])
    request = _request(metric_code="missing_rate_std_4w", granularity="1w", baseline_type="last_4_week_metric_std")

    dto = await calculator.calculate(request, provider, BaselineResolver())

    assert dto.current_value is None
    assert dto.extra_json["calculation_status"] == "pending"
    assert "insufficient_window" in dto.extra_json["unavailable_reason"]


async def test_psi_std_4w_calculator_builds_dto():
    registry = build_default_registry()
    calculator = registry.get_calculator("feature", "psi_std_4w")
    provider = FakeDataProvider(
        metric_series=[
            {"value": 0.20},
            {"value": 0.25},
            {"value": 0.21},
            {"value": 0.30},
        ]
    )
    request = _request(metric_code="psi_std_4w", granularity="1w", baseline_type="last_4_week_metric_std")

    dto = await calculator.calculate(request, provider, BaselineResolver())

    assert dto.current_value == pytest.approx(0.045460606, rel=1e-6)
    assert dto.extra_json["series_metric_code"] == "psi"


async def test_psi_std_4w_insufficient_series_pending():
    registry = build_default_registry()
    calculator = registry.get_calculator("feature", "psi_std_4w")
    provider = FakeDataProvider(metric_series=[{"value": 0.20}])
    request = _request(metric_code="psi_std_4w", granularity="1w", baseline_type="last_4_week_metric_std")

    dto = await calculator.calculate(request, provider, BaselineResolver())

    assert dto.current_value is None
    assert dto.extra_json["calculation_status"] == "pending"


async def test_new_cate_ratio_calculator_builds_dto():
    registry = build_default_registry()
    calculator = registry.get_calculator("feature", "new_cate_ratio")
    provider = FakeDataProvider(
        category_data={
            "current_category_counts": {"A": 50, "B": 30, "C": 20},
            "known_categories": {"A", "B"},
        }
    )
    request = _request(metric_code="new_cate_ratio", baseline_type="historical_category_set")

    dto = await calculator.calculate(request, provider, BaselineResolver())

    assert dto.current_value == 0.20
    assert dto.sample_count == 100
    assert dto.extra_json["new_categories"] == ["C"]
    assert dto.extra_json["known_categories_count"] == 2
    assert dto.extra_json["new_category_sample_count"] == 20


async def test_new_cate_ratio_missing_known_categories_pending():
    registry = build_default_registry()
    calculator = registry.get_calculator("feature", "new_cate_ratio")
    provider = FakeDataProvider(category_data={"current_category_counts": {"A": 50}})
    request = _request(metric_code="new_cate_ratio", baseline_type="historical_category_set")

    dto = await calculator.calculate(request, provider, BaselineResolver())

    assert dto.current_value is None
    assert dto.extra_json["calculation_status"] == "pending"


async def test_approval_rate_calculator_builds_dto():
    registry = build_default_registry()
    calculator = registry.get_calculator("rule", "approval_rate")
    provider = FakeDataProvider(rule_rate_stats={"hit_count": 75, "total_count": 100, "rule_column": "rule__approve"})
    request = _request(object_type="rule", object_code="approve", metric_code="approval_rate", baseline_type="none")

    dto = await calculator.calculate(request, provider, BaselineResolver())

    assert dto.current_value == 0.75
    assert dto.extra_json["rule_column"] == "rule__approve"
    assert dto.extra_json["hit_count"] == 75


async def test_hit_rate_calculator_builds_dto():
    registry = build_default_registry()
    calculator = registry.get_calculator("rule", "hit_rate")
    provider = FakeDataProvider(rule_rate_stats={"rule_count": 8, "total_count": 80})
    request = _request(
        object_type="rule",
        object_code="high_risk_reject",
        metric_code="hit_rate",
        baseline_type="none",
        extra_params={"rule_column": "rule__high_risk_reject"},
    )

    dto = await calculator.calculate(request, provider, BaselineResolver())

    assert dto.current_value == 0.10
    assert dto.extra_json["rule_column"] == "rule__high_risk_reject"


async def test_rule_rate_total_count_zero_unavailable():
    registry = build_default_registry()
    calculator = registry.get_calculator("rule", "hit_rate")
    provider = FakeDataProvider(rule_rate_stats={"hit_count": 0, "total_count": 0})
    request = _request(object_type="rule", object_code="rule__x", metric_code="hit_rate", baseline_type="none")

    dto = await calculator.calculate(request, provider, BaselineResolver())

    assert dto.current_value is None
    assert dto.extra_json["calculation_status"] == "unavailable"


def test_z_score_drift_pure_function():
    result = calculate_z_score_drift(current_mean=0.62, baseline_mean=0.50, baseline_std=0.20)

    assert result["status"] == CalculationStatus.OK
    assert round(result["signed_z"], 4) == 0.6
    assert round(result["abs_z"], 4) == 0.6


def test_z_score_drift_baseline_std_zero_unavailable():
    result = calculate_z_score_drift(current_mean=0.62, baseline_mean=0.50, baseline_std=0.0)

    assert result["status"] == CalculationStatus.UNAVAILABLE
    assert result["abs_z"] is None
    assert "baseline_std is 0" in result["unavailable_reason"]


async def test_z_score_drift_calculator_builds_dto():
    registry = build_default_registry()
    calculator = registry.get_calculator("model_score", "z_score_drift")
    provider = FakeDataProvider(
        score_summary_stats={"mean": 0.62, "total_count": 100, "non_null_count": 100},
        baseline_config={"baseline_score_mean": 0.50, "baseline_score_std": 0.20},
    )
    request = _request(
        object_type="model_score",
        object_code="risk_score_model",
        metric_code="z_score_drift",
        baseline_type="baseline_score_mean_std",
    )

    dto = await calculator.calculate(request, provider, BaselineResolver())

    assert round(dto.current_value, 4) == 0.6
    assert dto.baseline_value == 0.50
    assert dto.extra_json["signed_z"] == pytest.approx(0.6)
    assert dto.extra_json["baseline_std"] == 0.20


def test_auc_baseline_drop_pure_function():
    result = calculate_auc_baseline_drop(current_auc=0.66, baseline_auc=0.72)

    assert result["current_auc"] == 0.66
    assert result["baseline_auc"] == 0.72
    assert result["auc_drop"] == pytest.approx(0.06)


async def test_auc_baseline_drop_calculator_builds_dto():
    registry = build_default_registry()
    calculator = registry.get_calculator("model_score", "auc_baseline_drop")
    provider = FakeDataProvider(
        baseline_config={"current_auc": 0.66, "baseline_auc": 0.72, "sample_count": 1000}
    )
    request = _request(
        object_type="model_score",
        object_code="risk_score_model",
        metric_code="auc_baseline_drop",
        baseline_type="model_online_auc",
    )

    dto = await calculator.calculate(request, provider, BaselineResolver())

    assert dto.current_value == pytest.approx(0.06)
    assert dto.baseline_value == 0.72
    assert dto.sample_count == 1000
    assert dto.extra_json["should_generate_alert"] is True


async def test_auc_baseline_drop_missing_baseline_auc_unavailable():
    registry = build_default_registry()
    calculator = registry.get_calculator("model_score", "auc_baseline_drop")
    request = _request(
        object_type="model_score",
        object_code="risk_score_model",
        metric_code="auc_baseline_drop",
        source_column="risk_score_model",
        baseline_type="model_online_auc",
        extra_params={"label_column": "y_label", "positive_label": 1},
    )

    dto = await calculator.calculate(request, FakeDataProvider(), BaselineResolver())

    assert dto.current_value is None
    assert dto.extra_json["unavailable_reason"] == "missing baseline_auc"


async def test_z_score_drift_missing_baseline_config_reason_is_specific():
    registry = build_default_registry()
    calculator = registry.get_calculator("model_score", "z_score_drift")
    provider = FakeDataProvider(score_summary_stats={"mean": 0.62, "non_null_count": 100})
    request = _request(
        object_type="model_score",
        object_code="risk_score_model",
        metric_code="z_score_drift",
        source_column="risk_score_model",
        baseline_type="baseline_score_mean_std",
    )

    dto = await calculator.calculate(request, provider, BaselineResolver())

    assert dto.current_value is None
    assert dto.extra_json["unavailable_reason"] == "missing baseline_score_mean/baseline_score_std"


def test_display_only_and_placeholder_specs():
    registry = build_default_registry()

    for object_type, metric_code in [
        ("feature", "vif"),
        ("model_score", "ks"),
        ("model_score", "mean"),
        ("model_score", "std"),
        ("model_score", "skew"),
    ]:
        spec = registry.get_spec(object_type, metric_code)
        assert spec.is_display_only is True
        assert spec.should_generate_alert is False

    for object_type, metric_code in [
        ("feature", "lift_deviation"),
        ("rule", "reject_rate"),
    ]:
        spec = registry.get_spec(object_type, metric_code)
        assert spec.is_display_only is False
        assert spec.should_generate_alert is True
        assert spec.notes

    assert isinstance(registry.get_calculator("model_score", "auc"), AucCalculator)
    assert isinstance(registry.get_calculator("model_score", "top10_lift"), Top10LiftCalculator)
    assert isinstance(registry.get_calculator("model_score", "ks"), UnsupportedPerformanceCalculator)


def test_readiness_checker_first_batch_ready():
    registry = build_default_registry()
    request = _request()
    provider = FakeDataProvider(missing_stats={"missing_count": 1, "total_count": 10})

    result = check_metric_readiness(
        request,
        registry.get_spec("feature", "missing_rate"),
        data_provider=provider,
        baseline_resolver=BaselineResolver(),
    )

    assert result["ready"] is True
    assert result["status"] == "ready"
    assert result["missing_requirements"] == []


def test_readiness_checker_psi_missing_distribution():
    registry = build_default_registry()
    request = _request(metric_code="psi", granularity="1w", baseline_type="previous_natural_week_distribution")

    result = check_metric_readiness(
        request,
        registry.get_spec("feature", "psi"),
        data_provider=FakeDataProvider(),
        baseline_resolver=BaselineResolver(),
    )

    assert result["ready"] is False
    assert "distribution_bins" in result["missing_requirements"]


def test_readiness_checker_new_category_missing_history():
    registry = build_default_registry()
    request = _request(metric_code="new_cate_ratio", baseline_type="historical_category_set")

    result = check_metric_readiness(
        request,
        registry.get_spec("feature", "new_cate_ratio"),
        data_provider=FakeDataProvider(),
        baseline_resolver=BaselineResolver(),
    )

    assert result["ready"] is False
    assert "historical_categories" in result["missing_requirements"]


def test_readiness_checker_z_score_missing_baseline_config():
    registry = build_default_registry()
    request = _request(
        object_type="model_score",
        object_code="risk_score_model",
        metric_code="z_score_drift",
        source_column="risk_score_model",
        baseline_type="baseline_score_mean_std",
    )

    result = check_metric_readiness(
        request,
        registry.get_spec("model_score", "z_score_drift"),
        data_provider=FakeDataProvider(score_summary_stats={"mean": 0.5}),
        baseline_resolver=BaselineResolver(),
    )

    assert result["ready"] is False
    assert "baseline_config" in result["missing_requirements"]


@pytest.mark.parametrize(("object_type", "metric_code"), [
    ("model_score", "auc"),
    ("model_score", "ks"),
    ("model_score", "top10_lift"),
    ("feature", "lift_deviation"),
])
def test_readiness_checker_label_metrics_require_label(object_type, metric_code):
    registry = build_default_registry()
    request = _request(
        object_type=object_type,
        object_code="risk_score_model" if object_type == "model_score" else "risk_band",
        metric_code=metric_code,
        source_column="risk_score_model" if object_type == "model_score" else "risk_band",
    )

    result = check_metric_readiness(
        request,
        registry.get_spec(object_type, metric_code),
        data_provider=FakeDataProvider(),
        baseline_resolver=BaselineResolver(),
    )

    assert result["ready"] is False
    assert result["requires_label"] is True
    assert "label_column" in result["missing_requirements"]


def test_framework_source_does_not_write_persistence_or_alerts():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    service_dir = os.path.join(root, "app/services/metric_calculators")
    combined = ""
    for name in os.listdir(service_dir):
        if name.endswith(".py"):
            with open(os.path.join(service_dir, name)) as fh:
                combined += fh.read()

    assert "AlertEvent" not in combined
    assert "MetricResult(" not in combined
    assert ".add(" not in combined
    assert ".commit(" not in combined
