"""Feature PSI calculator and pure PSI function."""
from __future__ import annotations

import math
from typing import Any

from app.services.metric_calculators.base import (
    CalculationStatus,
    MetricCalculationSpec,
    MetricCalculator,
    build_metric_result_dto,
)
from app.services.metric_calculators.data_provider import DataUnavailableError
from app.services.metric_calculators.psi_utils import (
    bucketize_by_edges,
    calculate_psi_from_distributions,
    generate_equal_width_bins,
)


PSI_SPEC = MetricCalculationSpec(
    object_type="feature",
    metric_code="psi",
    metric_name="PSI",
    calculator_type="feature_psi",
    baseline_type="previous_natural_week_distribution",
    required_fields=("source_column",),
    requires_distribution=True,
    supported_granularities=("1d", "1w"),
    is_alert_metric=True,
    is_display_only=False,
    should_generate_alert=True,
)


def calculate_psi_from_bins(
    current_bins: list[dict[str, Any]],
    baseline_bins: list[dict[str, Any]],
    epsilon: float = 1e-6,
) -> dict[str, Any]:
    if not current_bins:
        raise ValueError("current_bins cannot be empty")
    if not baseline_bins:
        raise ValueError("baseline_bins cannot be empty")
    if epsilon <= 0:
        raise ValueError("epsilon must be greater than 0")

    current = _normalize_bins(current_bins)
    baseline = _normalize_bins(baseline_bins)
    keys = sorted(set(current) | set(baseline), key=str)
    components = []
    psi_total = 0.0
    for key in keys:
        current_pct = current.get(key, {}).get("pct", 0.0)
        baseline_pct = baseline.get(key, {}).get("pct", 0.0)
        current_smooth = current_pct if current_pct > 0 else epsilon
        baseline_smooth = baseline_pct if baseline_pct > 0 else epsilon
        component = (current_smooth - baseline_smooth) * math.log(current_smooth / baseline_smooth)
        psi_total += component
        row = current.get(key) or baseline.get(key) or {}
        components.append(
            {
                "bin_key": key,
                "bin_label": row.get("bin_label", str(key)),
                "current_pct": current_pct,
                "baseline_pct": baseline_pct,
                "psi_component": component,
            }
        )
    return {"psi_total": psi_total, "psi_components": components, "epsilon": epsilon}


class FeaturePsiCalculator(MetricCalculator):
    spec = PSI_SPEC

    async def calculate(self, request, data_provider, baseline_resolver):
        baseline_spec = baseline_resolver.resolve(request)
        try:
            distributions = await data_provider.get_distribution_bins(request, baseline_spec)
            current_bins = distributions["current"]
            baseline_bins = distributions["baseline"]
        except (DataUnavailableError, KeyError) as exc:
            return build_metric_result_dto(
                request,
                current_value=None,
                sample_count=None,
                baseline_code=baseline_spec.baseline_code,
                extra_json={
                    "calculation_status": CalculationStatus.PENDING.value,
                    "unavailable_reason": str(exc),
                    "baseline_spec": baseline_spec.__dict__,
                    "current_window": {
                        "start": baseline_spec.current_window_start,
                        "end": baseline_spec.current_window_end,
                    },
                    "baseline_window": {
                        "start": baseline_spec.baseline_window_start,
                        "end": baseline_spec.baseline_window_end,
                    },
                    "baseline_type": baseline_spec.baseline_code,
                    "window_type": "rolling_7d" if baseline_spec.baseline_code == "previous_rolling_7d" else "natural_week",
                    "is_alert_metric": True,
                    "is_display_only": False,
                    "should_generate_alert": True,
                },
            )

        result = calculate_psi_from_bins(current_bins, baseline_bins)
        extra = distributions.get("extra", {})
        return build_metric_result_dto(
            request,
            current_value=result["psi_total"],
            sample_count=_sample_count(current_bins),
            baseline_code=baseline_spec.baseline_code,
            extra_json={
                "baseline_type": baseline_spec.baseline_code,
                "bin_method": "equal_width_10",
                "granularity": request.granularity,
                "calculation_status": CalculationStatus.OK.value,
                "calculation_mode": "metric_calculator_framework",
                "current_distribution_bins": current_bins,
                "baseline_distribution_bins": baseline_bins,
                "psi_components": result["psi_components"],
                "epsilon": result["epsilon"],
                **extra,
                "current_window": {
                    "start": baseline_spec.current_window_start,
                    "end": baseline_spec.current_window_end,
                },
                "baseline_window": {
                    "start": baseline_spec.baseline_window_start,
                    "end": baseline_spec.baseline_window_end,
                },
                "is_alert_metric": True,
                "is_display_only": False,
                "should_generate_alert": True,
            },
        )


def _normalize_bins(bins: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result = {}
    for row in bins:
        key = str(row.get("bin_key") or row.get("bin_label") or row.get("bin_index"))
        if key in {"", "None"}:
            raise ValueError("bin must include bin_key, bin_label, or bin_index")
        pct = row.get("pct")
        if pct is None:
            pct = row.get("bin_pct")
        if pct is None:
            raise ValueError("bin pct is required")
        pct = float(pct)
        if pct < 0 or pct > 1:
            raise ValueError("bin pct must be between 0 and 1")
        result[key] = {**row, "pct": pct}
    return result


def _sample_count(bins: list[dict[str, Any]]) -> int | None:
    counts = [row.get("count", row.get("bin_count")) for row in bins]
    if all(value is not None for value in counts):
        return int(sum(int(value) for value in counts))
    return None
