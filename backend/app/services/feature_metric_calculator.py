"""Pure feature metric calculators.

This module intentionally has no database dependency. It converts prepared
feature distribution bins into metric values that can later be written to
metric_result by a separate orchestration layer.
"""
from __future__ import annotations

import math
from typing import Any, Iterable


class DistributionError(ValueError):
    """Raised when distribution bins cannot be used for metric calculation."""


def calculate_psi_from_distribution(
    baseline_bins: list[dict[str, Any]],
    current_bins: list[dict[str, Any]],
    epsilon: float = 1e-6,
) -> dict[str, Any]:
    """Calculate PSI from baseline and current distribution bins.

    Bins are aligned by ``bin_index`` when present on all bins, otherwise by
    ``bin_label``. Each side may provide either ``pct`` directly or ``count``;
    count-only inputs are normalized within that side.
    """
    if not baseline_bins:
        raise DistributionError("baseline_bins cannot be empty")
    if not current_bins:
        raise DistributionError("current_bins cannot be empty")
    if epsilon <= 0:
        raise DistributionError("epsilon must be greater than 0")

    align_key = _choose_align_key(baseline_bins, current_bins)
    baseline = _normalize_bins(baseline_bins, align_key, side="baseline")
    current = _normalize_bins(current_bins, align_key, side="current")

    keys = sorted(
        set(baseline) | set(current),
        key=lambda key: _sort_key(key, baseline.get(key) or current.get(key)),
    )

    result_bins: list[dict[str, Any]] = []
    psi_total = 0.0

    for key in keys:
        base_row = baseline.get(key)
        curr_row = current.get(key)
        baseline_pct = base_row["pct"] if base_row else 0.0
        current_pct = curr_row["pct"] if curr_row else 0.0
        baseline_smooth = baseline_pct if baseline_pct > 0 else epsilon
        current_smooth = current_pct if current_pct > 0 else epsilon
        psi_component = (current_smooth - baseline_smooth) * math.log(current_smooth / baseline_smooth)
        psi_total += psi_component

        row = base_row or curr_row
        result_bins.append({
            "bin_index": row.get("bin_index"),
            "bin_label": row.get("bin_label"),
            "baseline_pct": baseline_pct,
            "current_pct": current_pct,
            "baseline_count": base_row.get("count") if base_row else 0,
            "current_count": curr_row.get("count") if curr_row else 0,
            "psi_component": psi_component,
        })

    return {
        "psi_total": psi_total,
        "bins": result_bins,
    }


def _choose_align_key(baseline_bins: list[dict[str, Any]], current_bins: list[dict[str, Any]]) -> str:
    all_bins = [*baseline_bins, *current_bins]
    if all("bin_index" in row and row.get("bin_index") is not None for row in all_bins):
        return "bin_index"
    if all("bin_label" in row and row.get("bin_label") not in (None, "") for row in all_bins):
        return "bin_label"
    raise DistributionError("bins must provide either bin_index on every row or bin_label on every row")


def _normalize_bins(
    bins: list[dict[str, Any]],
    align_key: str,
    side: str,
) -> dict[Any, dict[str, Any]]:
    _validate_unique_bins(bins, align_key, side)
    use_pct = any("pct" in row and row.get("pct") is not None for row in bins)
    use_count = any("count" in row and row.get("count") is not None for row in bins)

    if use_pct and use_count:
        raise DistributionError(f"{side} bins must use either pct or count, not both")
    if not use_pct and not use_count:
        raise DistributionError(f"{side} bins must include pct or count")

    if use_pct:
        return _normalize_pct_bins(bins, align_key, side)
    return _normalize_count_bins(bins, align_key, side)


def _normalize_pct_bins(
    bins: list[dict[str, Any]],
    align_key: str,
    side: str,
) -> dict[Any, dict[str, Any]]:
    pct_sum = 0.0
    normalized: dict[Any, dict[str, Any]] = {}
    for row in bins:
        pct = _as_float(row.get("pct"), f"{side} pct")
        if pct < 0:
            raise DistributionError(f"{side} pct cannot be negative")
        if pct > 1:
            raise DistributionError(f"{side} pct values must be proportions between 0 and 1")
        pct_sum += pct
        normalized[row[align_key]] = _result_row(row, pct=pct, count=row.get("count"))

    if abs(pct_sum - 1.0) > 0.02:
        raise DistributionError(f"{side} pct values must sum to approximately 1; got {pct_sum}")
    return normalized


def _normalize_count_bins(
    bins: list[dict[str, Any]],
    align_key: str,
    side: str,
) -> dict[Any, dict[str, Any]]:
    counts = [_as_float(row.get("count"), f"{side} count") for row in bins]
    if any(count < 0 for count in counts):
        raise DistributionError(f"{side} count cannot be negative")
    total = sum(counts)
    if total <= 0:
        raise DistributionError(f"{side} count total must be greater than 0")

    normalized: dict[Any, dict[str, Any]] = {}
    for row, count in zip(bins, counts):
        normalized[row[align_key]] = _result_row(row, pct=count / total, count=count)
    return normalized


def _validate_unique_bins(bins: Iterable[dict[str, Any]], align_key: str, side: str) -> None:
    seen = set()
    for row in bins:
        key = row.get(align_key)
        if key in (None, ""):
            raise DistributionError(f"{side} bin missing {align_key}")
        if key in seen:
            raise DistributionError(f"{side} contains duplicate {align_key}: {key}")
        seen.add(key)


def _result_row(row: dict[str, Any], pct: float, count: Any) -> dict[str, Any]:
    return {
        "bin_index": row.get("bin_index"),
        "bin_label": row.get("bin_label"),
        "pct": pct,
        "count": _clean_count(count),
    }


def _clean_count(value: Any) -> int | float | None:
    if value is None:
        return None
    number = _as_float(value, "count")
    return int(number) if number.is_integer() else number


def _as_float(value: Any, field_name: str) -> float:
    if value is None:
        raise DistributionError(f"{field_name} is required")
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise DistributionError(f"{field_name} must be numeric") from exc


def _sort_key(key: Any, row: dict[str, Any] | None) -> tuple[int, Any]:
    if row and row.get("bin_index") is not None:
        return (0, row["bin_index"])
    return (1, str(key))
