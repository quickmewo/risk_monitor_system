"""Metric calculation framework.

The package is intentionally independent from RuleEvaluator and persistence.
Calculators produce MetricResultDTO objects only.
"""

from app.services.metric_calculators.registry import (
    MetricCalculationRegistry,
    build_default_registry,
)

__all__ = ["MetricCalculationRegistry", "build_default_registry"]
