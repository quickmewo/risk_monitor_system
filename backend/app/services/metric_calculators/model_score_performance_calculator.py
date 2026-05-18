"""Model score performance calculator skeletons and pure helpers."""
from __future__ import annotations

from app.services.metric_calculators.base import (
    CalculationStatus,
    MetricCalculationSpec,
    MetricCalculator,
    build_metric_result_dto,
)
from app.services.metric_calculators.data_provider import DataUnavailableError


AUC_BASELINE_DROP_SPEC = MetricCalculationSpec(
    object_type="model_score",
    metric_code="auc_baseline_drop",
    metric_name="AUC较基准",
    calculator_type="model_score_performance",
    baseline_type="model_online_auc",
    required_fields=("source_column", "label_column"),
    requires_label=True,
    requires_baseline_config=True,
    supported_granularities=("1w",),
    is_alert_metric=True,
    is_display_only=False,
    should_generate_alert=True,
)

AUC_SPEC = MetricCalculationSpec(
    object_type="model_score",
    metric_code="auc",
    metric_name="AUC",
    calculator_type="model_score_performance",
    baseline_type="none",
    required_fields=("source_column", "label_column"),
    requires_label=True,
    supported_granularities=("1d", "1w"),
    is_alert_metric=True,
    is_display_only=False,
    should_generate_alert=True,
    notes="Registered now; real score/label AUC calculation is added after production label mapping is confirmed.",
)

TOP10_LIFT_SPEC = MetricCalculationSpec(
    object_type="model_score",
    metric_code="top10_lift",
    metric_name="Lift",
    calculator_type="model_score_performance",
    baseline_type="none",
    required_fields=("source_column", "label_column"),
    requires_label=True,
    supported_granularities=("1d", "1w"),
    is_alert_metric=True,
    is_display_only=False,
    should_generate_alert=True,
    notes="Registered now; business must confirm whether threshold compares lift or lift deviation.",
)

KS_SPEC = MetricCalculationSpec(
    object_type="model_score",
    metric_code="ks",
    metric_name="KS",
    calculator_type="model_score_performance",
    baseline_type="none",
    required_fields=("source_column", "label_column"),
    requires_label=True,
    supported_granularities=("1w",),
    is_alert_metric=False,
    is_display_only=True,
    should_generate_alert=False,
)


def calculate_auc_baseline_drop(current_auc: float, baseline_auc: float) -> dict:
    return {
        "current_auc": current_auc,
        "baseline_auc": baseline_auc,
        "auc_drop": baseline_auc - current_auc,
    }


def _valid_pairs(pairs: list[dict], positive_label: int = 1) -> tuple[list[tuple[float, int]], str | None]:
    clean_pairs = []
    for row in pairs:
        score = row.get("score")
        label = row.get("label")
        if score is None or label is None:
            continue
        label = int(label)
        if label not in {0, 1}:
            continue
        clean_pairs.append((float(score), label))
    if len(clean_pairs) < 2:
        return clean_pairs, "insufficient score-label pairs"
    labels = {label for _, label in clean_pairs}
    if positive_label not in labels or len(labels) < 2:
        return clean_pairs, "only one label class present"
    return clean_pairs, None


def calculate_auc_from_pairs(pairs: list[dict], positive_label: int = 1) -> dict:
    clean_pairs, reason = _valid_pairs(pairs, positive_label)
    if reason:
        return {
            "status": CalculationStatus.UNAVAILABLE,
            "unavailable_reason": reason,
            "auc": None,
            "sample_count": len(clean_pairs),
        }

    positives = [score for score, label in clean_pairs if label == positive_label]
    negatives = [score for score, label in clean_pairs if label != positive_label]
    wins = 0.0
    for positive_score in positives:
        for negative_score in negatives:
            if positive_score > negative_score:
                wins += 1.0
            elif positive_score == negative_score:
                wins += 0.5
    auc = wins / (len(positives) * len(negatives))
    return {
        "status": CalculationStatus.OK,
        "auc": auc,
        "sample_count": len(clean_pairs),
        "positive_count": len(positives),
        "negative_count": len(negatives),
    }


def calculate_top10_lift_from_pairs(pairs: list[dict], positive_label: int = 1) -> dict:
    clean_pairs = []
    for row in pairs:
        score = row.get("score")
        label = row.get("label")
        if score is None or label is None:
            continue
        label = int(label)
        if label not in {0, 1}:
            continue
        clean_pairs.append((float(score), label))
    if len(clean_pairs) < 2:
        return {
            "status": CalculationStatus.UNAVAILABLE,
            "unavailable_reason": "insufficient score-label pairs",
            "top10_lift": None,
            "sample_count": len(clean_pairs),
        }

    positive_count = sum(1 for _, label in clean_pairs if label == positive_label)
    overall_bad_rate = positive_count / len(clean_pairs)
    if overall_bad_rate == 0:
        return {
            "status": CalculationStatus.UNAVAILABLE,
            "unavailable_reason": "overall_bad_rate is 0",
            "top10_lift": None,
            "sample_count": len(clean_pairs),
            "overall_bad_rate": overall_bad_rate,
        }

    sorted_pairs = sorted(clean_pairs, key=lambda item: item[0], reverse=True)
    top_n = max(1, int(len(sorted_pairs) * 0.10))
    top_pairs = sorted_pairs[:top_n]
    top10_bad_rate = sum(1 for _, label in top_pairs if label == positive_label) / len(top_pairs)
    return {
        "status": CalculationStatus.OK,
        "top10_lift": top10_bad_rate / overall_bad_rate,
        "sample_count": len(clean_pairs),
        "top_n": top_n,
        "positive_count": positive_count,
        "top10_bad_rate": top10_bad_rate,
        "overall_bad_rate": overall_bad_rate,
    }


class AucBaselineDropCalculator(MetricCalculator):
    spec = AUC_BASELINE_DROP_SPEC

    async def calculate(self, request, data_provider, baseline_resolver):
        baseline_spec = baseline_resolver.resolve(request)
        try:
            config = await data_provider.get_baseline_config(request, baseline_spec)
        except DataUnavailableError as exc:
            reason = "missing baseline_auc" if "baseline config" in str(exc) else str(exc)
            return build_metric_result_dto(
                request,
                current_value=None,
                sample_count=None,
                baseline_code=baseline_spec.baseline_code,
                extra_json={
                    "calculation_status": CalculationStatus.UNAVAILABLE.value,
                    "unavailable_reason": reason,
                    "is_alert_metric": True,
                    "is_display_only": False,
                    "should_generate_alert": True,
                },
            )

        if config.get("baseline_auc") is None:
            return build_metric_result_dto(
                request,
                current_value=None,
                sample_count=config.get("sample_count"),
                baseline_code=baseline_spec.baseline_code,
                extra_json={
                    "calculation_status": CalculationStatus.UNAVAILABLE.value,
                    "unavailable_reason": "missing baseline_auc",
                    "is_alert_metric": True,
                    "is_display_only": False,
                    "should_generate_alert": True,
                },
            )

        if config.get("current_auc") is not None:
            current_auc = float(config["current_auc"])
            sample_count = config.get("sample_count")
        else:
            pairs = await data_provider.get_score_label_pairs(request)
            auc_result = calculate_auc_from_pairs(pairs, int(request.extra_params.get("positive_label", 1)))
            if auc_result["status"] != CalculationStatus.OK:
                return build_metric_result_dto(
                    request,
                    current_value=None,
                    sample_count=auc_result.get("sample_count"),
                    baseline_code=baseline_spec.baseline_code,
                    extra_json={
                        "calculation_status": auc_result["status"].value,
                        "unavailable_reason": auc_result.get("unavailable_reason"),
                        "is_alert_metric": True,
                        "is_display_only": False,
                        "should_generate_alert": True,
                    },
                )
            current_auc = float(auc_result["auc"])
            sample_count = auc_result["sample_count"]
        baseline_auc = float(config["baseline_auc"])
        result = calculate_auc_baseline_drop(current_auc, baseline_auc)
        return build_metric_result_dto(
            request,
            current_value=result["auc_drop"],
            baseline_value=baseline_auc,
            sample_count=sample_count,
            baseline_code=baseline_spec.baseline_code,
            extra_json={
                "calculation_status": CalculationStatus.OK.value,
                **result,
                "is_alert_metric": True,
                "is_display_only": False,
                "should_generate_alert": True,
            },
        )


class AucCalculator(MetricCalculator):
    spec = AUC_SPEC

    async def calculate(self, request, data_provider, baseline_resolver):
        baseline_spec = baseline_resolver.resolve(request)
        try:
            pairs = await data_provider.get_score_label_pairs(request)
        except DataUnavailableError as exc:
            return build_metric_result_dto(
                request,
                current_value=None,
                sample_count=None,
                baseline_code=baseline_spec.baseline_code,
                extra_json={
                    "calculation_status": CalculationStatus.UNAVAILABLE.value,
                    "unavailable_reason": str(exc),
                    "is_alert_metric": True,
                    "is_display_only": False,
                    "should_generate_alert": True,
                },
            )

        result = calculate_auc_from_pairs(pairs, int(request.extra_params.get("positive_label", 1)))
        return build_metric_result_dto(
            request,
            current_value=result["auc"],
            sample_count=result["sample_count"],
            baseline_code=baseline_spec.baseline_code,
            extra_json={
                "calculation_status": result["status"].value,
                "unavailable_reason": result.get("unavailable_reason"),
                "positive_label": int(request.extra_params.get("positive_label", 1)),
                "positive_label_meaning": request.extra_params.get("positive_label_meaning", "bad_sample"),
                "score_direction": request.extra_params.get("score_direction", "higher_risk"),
                "positive_count": result.get("positive_count"),
                "negative_count": result.get("negative_count"),
                "is_alert_metric": True,
                "is_display_only": False,
                "should_generate_alert": True,
            },
        )


class Top10LiftCalculator(MetricCalculator):
    spec = TOP10_LIFT_SPEC

    async def calculate(self, request, data_provider, baseline_resolver):
        baseline_spec = baseline_resolver.resolve(request)
        try:
            pairs = await data_provider.get_score_label_pairs(request)
        except DataUnavailableError as exc:
            return build_metric_result_dto(
                request,
                current_value=None,
                sample_count=None,
                baseline_code=baseline_spec.baseline_code,
                extra_json={
                    "calculation_status": CalculationStatus.UNAVAILABLE.value,
                    "unavailable_reason": str(exc),
                    "is_alert_metric": True,
                    "is_display_only": False,
                    "should_generate_alert": True,
                },
            )

        result = calculate_top10_lift_from_pairs(pairs, int(request.extra_params.get("positive_label", 1)))
        return build_metric_result_dto(
            request,
            current_value=result["top10_lift"],
            sample_count=result["sample_count"],
            baseline_code=baseline_spec.baseline_code,
            extra_json={
                "calculation_status": result["status"].value,
                "unavailable_reason": result.get("unavailable_reason"),
                "positive_label": int(request.extra_params.get("positive_label", 1)),
                "positive_label_meaning": request.extra_params.get("positive_label_meaning", "bad_sample"),
                "score_direction": request.extra_params.get("score_direction", "higher_risk"),
                "top_n": result.get("top_n"),
                "top10_bad_rate": result.get("top10_bad_rate"),
                "overall_bad_rate": result.get("overall_bad_rate"),
                "positive_count": result.get("positive_count"),
                "is_alert_metric": True,
                "is_display_only": False,
                "should_generate_alert": True,
            },
        )


class UnsupportedPerformanceCalculator(MetricCalculator):
    def __init__(self, spec: MetricCalculationSpec):
        self.spec = spec

    async def calculate(self, request, data_provider, baseline_resolver):
        if self.spec.metric_code == "lift_deviation":
            reason = "missing category_lift_baseline / feature bins"
        else:
            reason = "calculator placeholder / not implemented"
        return build_metric_result_dto(
            request,
            current_value=None,
            sample_count=None,
            extra_json={
                "calculation_status": CalculationStatus.UNSUPPORTED.value,
                "unavailable_reason": reason,
                "is_alert_metric": self.spec.is_alert_metric,
                "is_display_only": self.spec.is_display_only,
                "should_generate_alert": self.spec.should_generate_alert,
            },
        )
