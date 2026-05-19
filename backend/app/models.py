from datetime import datetime
from sqlalchemy import (
    Integer, String, Float, Text, DateTime, Index
)
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base


class MonitorObject(Base):
    __tablename__ = "monitor_object"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    object_type: Mapped[str] = mapped_column(String, nullable=False)  # feature/model_score/rule
    object_code: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    object_name: Mapped[str] = mapped_column(String, nullable=False)
    country: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    description: Mapped[str | None] = mapped_column(String, nullable=True)
    is_active: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class AlertRuleConfig(Base):
    __tablename__ = "alert_rule_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_id: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    rule_code: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    rule_name: Mapped[str] = mapped_column(String, nullable=False)
    rule_level: Mapped[str] = mapped_column(String, nullable=False)   # global/country/object
    rule_status: Mapped[str] = mapped_column(String, nullable=False)  # draft/active/disabled
    alert_enabled: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    object_type: Mapped[str] = mapped_column(String, nullable=False)
    object_code: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    metric_code: Mapped[str] = mapped_column(String, nullable=False)
    country: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    analysis_scope_dimensions: Mapped[str | None] = mapped_column(String, nullable=True)  # comma-separated
    analysis_scope_expr: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    locate_dimensions: Mapped[str | None] = mapped_column(String, nullable=True)
    aggregation_hierarchy: Mapped[str | None] = mapped_column(String, nullable=True)
    direction: Mapped[str] = mapped_column(
        String, nullable=False
    )  # higher_abnormal/lower_abnormal/baseline_increase_abnormal/baseline_decrease_abnormal/baseline_both_shift_abnormal/display_only/pending
    compare_type: Mapped[str] = mapped_column(String, nullable=False)  # fixed_threshold/historical_baseline
    baseline_type: Mapped[str] = mapped_column(String, default="not_applicable", nullable=False)
    p1_threshold: Mapped[float | None] = mapped_column(Float, nullable=True)
    p0_threshold: Mapped[float | None] = mapped_column(Float, nullable=True)
    threshold_unit: Mapped[str | None] = mapped_column(String, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    remark: Mapped[str | None] = mapped_column(String, nullable=True)


# LEGACY: persisted metric_result rows are kept only for old seed/demo tests
# and compatibility endpoints. CH-only runtime must use ClickHouse realtime
# calculators instead of reading MetricResult by default.
class MetricResult(Base):
    __tablename__ = "metric_result"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    object_type: Mapped[str] = mapped_column(String, nullable=False)
    object_code: Mapped[str] = mapped_column(String, nullable=False)
    metric_code: Mapped[str] = mapped_column(String, nullable=False)
    stat_date: Mapped[str] = mapped_column(String, nullable=False)  # YYYY-MM-DD
    granularity: Mapped[str] = mapped_column(String, nullable=False)  # 1d/7d/14d
    country: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    scene: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    os: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    customer_group: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    app_id: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    channel: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    aggregation_level: Mapped[str] = mapped_column(String, default="ALL", nullable=False)  # ALL/app_id/app_id+channel
    current_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    baseline_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    delta_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    delta_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    baseline_code: Mapped[str | None] = mapped_column(String, nullable=True)
    sample_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    extra_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    update_time: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class FeatureDistributionSnapshot(Base):
    __tablename__ = "feature_distribution_snapshot"
    __table_args__ = (
        Index(
            "idx_feature_dist_lookup",
            "object_code",
            "country",
            "scene",
            "os",
            "customer_group",
            "app_id",
            "channel",
            "aggregation_level",
            "granularity",
            "bin_method",
            "window_type",
            "window_role",
            "stat_date",
        ),
        Index(
            "idx_feature_dist_window",
            "object_code",
            "window_type",
            "window_start",
            "window_end",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    object_type: Mapped[str] = mapped_column(String, default="feature", nullable=False)
    object_code: Mapped[str] = mapped_column(String, nullable=False)
    feature_name: Mapped[str | None] = mapped_column(String, nullable=True)
    country: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    scene: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    os: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    customer_group: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    app_id: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    channel: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    aggregation_level: Mapped[str] = mapped_column(String, nullable=False)
    granularity: Mapped[str] = mapped_column(String, default="1w", nullable=False)
    window_type: Mapped[str] = mapped_column(String, nullable=False)
    window_start: Mapped[str] = mapped_column(String, nullable=False)
    window_end: Mapped[str] = mapped_column(String, nullable=False)
    window_role: Mapped[str] = mapped_column(String, nullable=False)
    bin_method: Mapped[str] = mapped_column(String, default="equal_width_10", nullable=False)
    bin_index: Mapped[int] = mapped_column(Integer, nullable=False)
    bin_label: Mapped[str] = mapped_column(String, nullable=False)
    bin_left: Mapped[float | None] = mapped_column(Float, nullable=True)
    bin_right: Mapped[float | None] = mapped_column(Float, nullable=True)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False)
    bin_count: Mapped[int] = mapped_column(Integer, nullable=False)
    bin_pct: Mapped[float] = mapped_column(Float, nullable=False)
    stat_date: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    update_time: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class AlertEvent(Base):
    __tablename__ = "alert_event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    object_type: Mapped[str] = mapped_column(String, nullable=False)
    object_code: Mapped[str] = mapped_column(String, nullable=False)
    metric_code: Mapped[str] = mapped_column(String, nullable=False)
    stat_date: Mapped[str] = mapped_column(String, nullable=False)
    granularity: Mapped[str] = mapped_column(String, nullable=False)
    country: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    scene: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    os: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    customer_group: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    app_id: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    channel: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    aggregation_level: Mapped[str] = mapped_column(String, default="ALL", nullable=False)
    current_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    baseline_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    delta_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    delta_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    level: Mapped[str] = mapped_column(String, nullable=False)  # P0/P1
    rule_id: Mapped[str | None] = mapped_column(String, nullable=True)
    rule_code: Mapped[str | None] = mapped_column(String, nullable=True)
    rule_name: Mapped[str | None] = mapped_column(String, nullable=True)
    threshold_text: Mapped[str | None] = mapped_column(String, nullable=True)
    reason_text: Mapped[str | None] = mapped_column(String, nullable=True)
    reason_struct_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    suppressed_by_event_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    independent_child_note: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, default="open", nullable=False)
    dedup_key: Mapped[str | None] = mapped_column(String, unique=True, nullable=True)
    event_batch_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
