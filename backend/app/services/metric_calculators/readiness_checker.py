"""Readiness checks for metric calculation inputs."""
from __future__ import annotations

from typing import Any

from app.services.metric_calculators.base import (
    CalculationStatus,
    MetricCalculationRequest,
    MetricCalculationSpec,
)


def check_metric_readiness(
    request: MetricCalculationRequest,
    spec: MetricCalculationSpec,
    data_provider=None,
    baseline_resolver=None,
) -> dict[str, Any]:
    missing_requirements: list[str] = []

    for field in spec.required_fields:
        if field == "source_column" and not request.source_column:
            missing_requirements.append("source_column")
        elif field == "label_column" and not request.extra_params.get("label_column"):
            missing_requirements.append("label_column")
        elif field == "rule_column" and not (
            request.extra_params.get("rule_column")
            or request.object_type == "rule"
            or request.metric_code == "approval_rate"
        ):
            missing_requirements.append("rule_column")
        elif field == "reject_column" and not request.extra_params.get("reject_column"):
            missing_requirements.append("reject_column")

    if spec.requires_label and "label_column" not in missing_requirements and not request.extra_params.get("label_column"):
        missing_requirements.append("label_column")
    if spec.requires_distribution and not _provider_has(data_provider, "distributions"):
        missing_requirements.append("distribution_bins")
    if spec.requires_metric_series and not _provider_has(data_provider, "metric_series"):
        missing_requirements.append("metric_series")
    if spec.requires_historical_categories and not _provider_has(data_provider, "category_data"):
        missing_requirements.append("historical_categories")
    if spec.requires_baseline_config and not _provider_has(data_provider, "baseline_config"):
        missing_requirements.append("baseline_config")

    baseline_status = CalculationStatus.OK
    baseline_spec = None
    if baseline_resolver is not None:
        baseline_spec = baseline_resolver.resolve(request)
        baseline_status = baseline_spec.status
        if baseline_status == CalculationStatus.UNSUPPORTED:
            missing_requirements.append(f"baseline_type:{baseline_spec.baseline_type}")

    ready = not missing_requirements and baseline_status != CalculationStatus.UNSUPPORTED
    return {
        "metric_code": spec.metric_code,
        "object_type": spec.object_type,
        "ready": ready,
        "status": "ready" if ready else "pending",
        "missing_requirements": sorted(set(missing_requirements)),
        "required_fields": list(spec.required_fields),
        "requires_label": spec.requires_label,
        "requires_distribution": spec.requires_distribution,
        "requires_metric_series": spec.requires_metric_series,
        "requires_historical_categories": spec.requires_historical_categories,
        "requires_baseline_config": spec.requires_baseline_config,
        "baseline_type": baseline_spec.baseline_type if baseline_spec else spec.baseline_type,
        "baseline_status": baseline_status.value,
    }


def _provider_has(data_provider, attr: str) -> bool:
    if data_provider is None:
        return False
    value = getattr(data_provider, attr, None)
    return bool(value)
