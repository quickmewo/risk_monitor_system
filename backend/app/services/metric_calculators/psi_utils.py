"""Pure helpers for PSI binning and distribution comparison."""
from __future__ import annotations

import math
from bisect import bisect_right
from typing import Any


def generate_equal_width_bins(values: list[float], bin_count: int = 10) -> list[float]:
    if bin_count <= 0:
        raise ValueError("bin_count must be greater than 0")
    clean_values = [float(value) for value in values if value is not None]
    if not clean_values:
        raise ValueError("values cannot be empty")
    min_value = min(clean_values)
    max_value = max(clean_values)
    if min_value == max_value:
        raise ValueError("cannot generate equal-width bins when min == max")
    width = (max_value - min_value) / bin_count
    return [min_value + width * index for index in range(bin_count)] + [max_value]


def bucketize_by_edges(values: list[float], bin_edges: list[float]) -> dict[str, Any]:
    if len(bin_edges) < 2:
        raise ValueError("bin_edges must contain at least 2 values")
    clean_edges = [float(value) for value in bin_edges]
    if any(clean_edges[index] >= clean_edges[index + 1] for index in range(len(clean_edges) - 1)):
        raise ValueError("bin_edges must be strictly increasing")
    bin_count = len(clean_edges) - 1
    counts = [0 for _ in range(bin_count)]
    clean_values = [float(value) for value in values if value is not None]
    for value in clean_values:
        if value <= clean_edges[0]:
            index = 0
        elif value >= clean_edges[-1]:
            index = bin_count - 1
        else:
            index = max(0, min(bisect_right(clean_edges, value) - 1, bin_count - 1))
        counts[index] += 1
    sample_count = len(clean_values)
    pcts = [count / sample_count if sample_count else 0.0 for count in counts]
    return {
        "bin_edges": clean_edges,
        "bin_counts": counts,
        "bin_pcts": pcts,
        "sample_count": sample_count,
        "bins": [
            {
                "bin_index": index,
                "bin_key": str(index),
                "bin_label": f"[{clean_edges[index]}, {clean_edges[index + 1]}{']' if index == bin_count - 1 else ')'}",
                "bin_left": clean_edges[index],
                "bin_right": clean_edges[index + 1],
                "bin_count": counts[index],
                "bin_pct": pcts[index],
            }
            for index in range(bin_count)
        ],
    }


def calculate_psi_from_distributions(
    baseline_pcts: list[float],
    current_pcts: list[float],
    epsilon: float = 1e-6,
) -> dict[str, Any]:
    if len(baseline_pcts) != len(current_pcts):
        raise ValueError("baseline_pcts and current_pcts must have the same length")
    if not baseline_pcts:
        raise ValueError("distribution pcts cannot be empty")
    if epsilon <= 0:
        raise ValueError("epsilon must be greater than 0")
    psi_total = 0.0
    psi_by_bin = []
    for index, (baseline_pct, current_pct) in enumerate(zip(baseline_pcts, current_pcts)):
        baseline_smooth = baseline_pct if baseline_pct > 0 else epsilon
        current_smooth = current_pct if current_pct > 0 else epsilon
        contribution = (current_smooth - baseline_smooth) * math.log(current_smooth / baseline_smooth)
        psi_total += contribution
        psi_by_bin.append(
            {
                "bin_index": index,
                "baseline_pct": baseline_pct,
                "current_pct": current_pct,
                "contribution": contribution,
            }
        )
    return {"psi_total": psi_total, "psi_by_bin": psi_by_bin, "epsilon": epsilon}
