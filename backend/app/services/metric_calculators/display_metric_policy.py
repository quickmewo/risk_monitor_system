"""Display-only metric policy."""
from __future__ import annotations


DISPLAY_ONLY_METRICS = {
    ("feature", "vif"),
    ("model_score", "ks"),
    ("model_score", "mean"),
    ("model_score", "std"),
    ("model_score", "skew"),
}


def is_display_only_metric(object_type: str, metric_code: str) -> bool:
    return (object_type, metric_code) in DISPLAY_ONLY_METRICS
