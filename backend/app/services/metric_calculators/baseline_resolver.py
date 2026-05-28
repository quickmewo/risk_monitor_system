"""Baseline window and config resolver skeleton."""
from __future__ import annotations

from datetime import datetime, timedelta

from app.services.metric_calculators.base import (
    BaselineSpec,
    CalculationStatus,
    MetricCalculationRequest,
)


class BaselineResolver:
    """Resolve baseline windows/config metadata without calculating metrics."""

    def resolve(self, request: MetricCalculationRequest) -> BaselineSpec:
        baseline_type = (request.baseline_type or "none").strip()
        if baseline_type in {"none", "not_applicable", ""}:
            return BaselineSpec(baseline_type="none", baseline_code="none")
        if baseline_type in {"current_day", "last_1d"}:
            return BaselineSpec(
                baseline_type=baseline_type,
                current_window_start=request.stat_date,
                current_window_end=request.stat_date,
                baseline_code=baseline_type,
            )
        if baseline_type in {"previous_natural_week_distribution", "last_two_natural_weeks"}:
            return self._previous_natural_week_distribution(request, baseline_type)
        if baseline_type in {"last_4_week_metric_std", "last_4_natural_weeks_std"}:
            return self._last_4_week_metric_std(request, baseline_type)
        if baseline_type == "historical_category_set":
            return self._historical_category_set(request)
        if baseline_type == "model_online_auc":
            return BaselineSpec(
                baseline_type=baseline_type,
                baseline_code="model_online_auc",
                requires_config=True,
            )
        if baseline_type == "baseline_score_mean_std":
            return BaselineSpec(
                baseline_type=baseline_type,
                baseline_code="baseline_score_mean_std",
                requires_config=True,
            )
        return BaselineSpec(
            baseline_type=baseline_type,
            baseline_code=baseline_type,
            status=CalculationStatus.UNSUPPORTED,
        )

    def _previous_natural_week_distribution(
        self,
        request: MetricCalculationRequest,
        baseline_type: str,
    ) -> BaselineSpec:
        stat_date = datetime.strptime(request.stat_date, "%Y-%m-%d").date()
        if request.granularity == "1d":
            current_end = stat_date
            current_start = current_end - timedelta(days=6)
            baseline_end = current_start - timedelta(days=1)
            baseline_start = baseline_end - timedelta(days=6)
            return BaselineSpec(
                baseline_type=baseline_type,
                current_window_start=current_start.isoformat(),
                current_window_end=current_end.isoformat(),
                baseline_window_start=baseline_start.isoformat(),
                baseline_window_end=baseline_end.isoformat(),
                baseline_code="previous_rolling_7d",
                requires_distribution=True,
            )

        current_start = stat_date - timedelta(days=stat_date.weekday())
        current_end = current_start + timedelta(days=6)
        baseline_start = current_start - timedelta(days=7)
        baseline_end = current_start - timedelta(days=1)
        return BaselineSpec(
            baseline_type=baseline_type,
            current_window_start=current_start.isoformat(),
            current_window_end=current_end.isoformat(),
            baseline_window_start=baseline_start.isoformat(),
            baseline_window_end=baseline_end.isoformat(),
            baseline_code="previous_natural_week",
            requires_distribution=True,
        )

    def _last_4_week_metric_std(self, request: MetricCalculationRequest, baseline_type: str) -> BaselineSpec:
        stat_date = datetime.strptime(request.stat_date, "%Y-%m-%d").date()
        current_start = stat_date - timedelta(days=stat_date.weekday())
        windows = []
        for index in range(4, 0, -1):
            start = current_start - timedelta(days=7 * index)
            end = start + timedelta(days=6)
            windows.append({"window_start": start.isoformat(), "window_end": end.isoformat()})
        return BaselineSpec(
            baseline_type=baseline_type,
            baseline_code="last_4_natural_weeks",
            series_windows=tuple(windows),
            requires_series=True,
        )

    def _historical_category_set(self, request: MetricCalculationRequest) -> BaselineSpec:
        stat_date = datetime.strptime(request.stat_date, "%Y-%m-%d").date()
        current_start = stat_date - timedelta(days=stat_date.weekday())
        historical_start = current_start - timedelta(days=28)
        historical_end = current_start - timedelta(days=1)
        return BaselineSpec(
            baseline_type="historical_category_set",
            baseline_code="last_4_natural_weeks_category_set",
            historical_window_start=historical_start.isoformat(),
            historical_window_end=historical_end.isoformat(),
            requires_historical_categories=True,
        )
