/* ============================================================
   API Response Envelope
   ============================================================ */
export interface ApiEnvelope<T> {
  code: number
  message: string
  data: T
}

/* ============================================================
   Alerts
   ============================================================ */
export interface AlertCenterSummary {
  p0_count: number
  p1_count: number
  total_objects: number
  by_object_type: Record<string, number>
  summary_basis?: 'alert_event' | 'monitor_target' | string
  monitor_target_count?: number
  monitor_target_by_object_type?: Record<string, number>
  p0_target_count?: number
  p1_target_count?: number
  normal_target_count?: number
}

export interface AlertCenterItem {
  event_id: number
  object_type: string
  object_code: string
  object_name: string
  metric_code: string
  level: string
  current_value: number | null
  baseline_value: number | null
  delta_value: number | null
  delta_ratio: number | null
  threshold_text: string | null
  reason_text: string | null
  dimensions: AlertDimensions
  aggregation_level: string
  has_children: boolean
  children_count: number
  independent_child_note: string | null
  stat_date: string
  granularity: string
  source_info?: AlertSourceInfo
  alert_identity_key?: string | null
  occurrence_hour?: string | null
  triggered_at?: string | null
}

export interface AlertSourceInfo {
  source: 'clickhouse' | 'seed' | string
  source_label: string
  source_mode: string
  event_batch_id: string | null
  dedup_key?: string | null
  source_table?: string | null
  metric_result_persisted?: boolean
  history_snapshot?: boolean
  generated_by?: string | null
  is_legacy_seed: boolean
}

export interface AlertDimensions {
  country: string
  scene: string
  os: string
  customer_group: string
  app_id: string
  channel: string
}

export interface AlertCenterResponse {
  summary: AlertCenterSummary
  total: number
  page: number
  page_size: number
  items: AlertCenterItem[]
}

export interface AlertDetailEvent {
  event_id: number
  object_type: string
  object_code: string
  metric_code: string
  stat_date: string
  granularity: string
  level: string
  status: string
  current_value: number | null
  baseline_value: number | null
  delta_value: number | null
  delta_ratio: number | null
  threshold_text: string | null
  reason_text: string | null
  dimensions: AlertDimensions
  aggregation_level: string
  suppressed_by_event_id: number | null
  independent_child_note: string | null
  rule_code: string | null
  rule_name: string | null
  event_batch_id: string | null
  source_info?: AlertSourceInfo
  alert_identity_key?: string | null
  occurrence_hour?: string | null
}

export interface KpiCard {
  label: string
  metric_name?: string
  metric_code: string
  value: number | null
  formatted_value?: string
  display_value: string
  has_value?: boolean
  is_display_only?: boolean
  is_alert_metric?: boolean
  unavailable_reason?: string | null
  baseline_desc?: string
  granularity?: string | null
  baseline?: number | null
  baseline_display?: string
  delta?: number | null
  delta_display?: string
  threshold_text?: string
  status?: string
  unit?: string
  window_info?: WindowInfo | null
}

export interface DistributionPayload {
  xAxis: string[]
  current: number[]
  baseline: number[]
  unit?: string
}

export interface DetailMetric {
  metric_code: string
  metric_label?: string
  stat_date: string
  granularity?: string
  aggregation_level: string
  scene?: string
  os?: string
  customer_group?: string
  app_id: string
  channel: string
  current_value: number | null
  baseline_value: number | null
  delta_value?: number | null
  delta_ratio?: number | null
  sample_count?: number | null
  level: string
  matched_rule: string | null
  dimension_display?: string
}

export interface ActiveMetricAlert {
  metric_code: string
  granularity: string | null
  level: string
  event_id: number
}

export interface AlertDetailResponse {
  event: AlertDetailEvent
  matched_rule: MatchedRule | null
  rule?: MatchedRule | null
  reason_struct: Record<string, unknown> | null
  sibling_metrics?: DetailMetric[]
  kpi_cards?: KpiCard[]
  active_metric_alerts?: ActiveMetricAlert[]
  distribution?: DistributionPayload | null
  chart_type?: 'distribution' | 'group_compare' | 'score_distribution' | string | null
  window_info?: WindowInfo | null
  source_info?: AlertSourceInfo
  history?: LatestAlert[]
}

export interface WindowInfo {
  window_type?: string | null
  current_window?: { start?: string; end?: string } | null
  baseline_window?: { start?: string; end?: string } | null
}

export interface MatchedRule {
  rule_code: string
  rule_name: string
  rule_level: string
  direction: string
  compare_type: string
  baseline_type: string
  p1_threshold: number | null
  p0_threshold: number | null
  threshold_unit: string
  aggregation_hierarchy: string
  remark: string | null
}

export interface ChildAlertItem {
  event_id: number
  level: string
  object_code: string
  metric_code: string
  aggregation_level: string
  app_id: string
  channel: string
  current_value: number | null
  reason_text: string | null
}

export interface AlertChildrenResponse {
  parent_event_id: number
  total: number
  children: ChildAlertItem[]
}

/* ============================================================
   Objects
   ============================================================ */
export interface MonitorObject {
  object_id: number
  object_type: string
  object_code: string
  object_name: string
  country: string
  description: string | null
  is_active: boolean
  bid?: string
  monitor_scope?: 'country' | 'global' | string
  clickhouse_column_exists?: boolean
  query_unavailable_reason?: string | null
}

export interface ObjectListResponse {
  total: number
  page: number
  page_size: number
  items: MonitorObject[]
}

export type KpiCardItem = KpiCard

/* ============================================================
   Frontend-only Display Types (not from API)
   ============================================================ */
export interface AlertGroupItem {
  object_type: string
  object_code: string
  metric_code: string
  group_level: 'P0' | 'P1' | 'other'
  events: AlertCenterItem[]
}

export interface LatestMetric {
  metric_code: string
  metric_label?: string
  stat_date: string
  aggregation_level: string
  app_id: string
  channel: string
  current_value: number | null
  baseline_value: number | null
  delta_value?: number | null
  delta_ratio?: number | null
  level: string
  matched_rule: string | null
  dimension_display?: string
}

export interface LatestAlert {
  event_id: number
  metric_code: string
  level: string
  stat_date: string
  current_value: number | null
  threshold_text?: string | null
  reason_text: string | null
  status?: string
  created_at?: string | null
  occurrence_hour?: string | null
  alert_identity_key?: string | null
  suppressed_by_event_id: number | null
  metric_display?: string
  dimension_display?: string
}

export interface ObjectDetailResponse {
  object: MonitorObject
  latest_status: string
  kpi_cards: KpiCardItem[]
  latest_metrics: LatestMetric[]
  latest_alerts: LatestAlert[]
  distribution?: DistributionPayload | null
  chart_type?: string | null
  requested_stat_date?: string
  effective_stat_date?: string
  query_unavailable_reason?: string | null
  query_available_dates_1d?: string[]
}

export interface TrendPoint {
  stat_date: string
  value: number | null
  baseline: number | null
  level: string
}

export interface TrendSeries {
  metric_code: string
  points: TrendPoint[]
}

export interface ObjectTrendResponse {
  granularity: string
  metric_code?: string
  metric_label?: string
  p1Threshold?: number | null
  p0Threshold?: number | null
  thresholdUnit?: string | null
  series: TrendSeries[]
}

export interface ObjectAlertItem {
  event_id: number
  metric_code: string
  level: string
  stat_date: string
  granularity: string
  current_value: number | null
  threshold_text: string | null
  reason_text: string | null
  suppressed_by_event_id: number | null
  metric_display?: string
  dimension_display?: string
}

export interface ObjectAlertsResponse {
  total: number
  page: number
  page_size: number
  items: ObjectAlertItem[]
}

/* ============================================================
   Rules
   ============================================================ */
export interface RuleListItem {
  rule_id: string
  rule_code: string
  rule_name: string
  rule_level: string
  rule_status: string
  alert_enabled: number
  object_type: string
  object_code: string
  metric_code: string
  country: string
  analysis_scope_dimensions?: string | null
  analysis_scope_expr: string
  locate_dimensions?: string | null
  direction: string
  compare_type: string
  baseline_type: string
  p1_threshold: number | null
  p0_threshold: number | null
  threshold_unit: string | null
  aggregation_hierarchy: string | null
  version?: number
  remark: string | null
  created_at?: string | null
  updated_at?: string | null
}

export interface RuleListResponse {
  total: number
  page: number
  page_size: number
  items: RuleListItem[]
}

export interface RuleDetailResponse extends RuleListItem {}

export interface RuleUpsertPayload {
  rule_code: string
  rule_name: string
  rule_level: string
  rule_status: string
  alert_enabled: number
  object_type: string
  object_code: string
  metric_code: string
  country?: string
  analysis_scope_dimensions?: string | null
  analysis_scope_expr?: string
  locate_dimensions?: string | null
  aggregation_hierarchy?: string | null
  direction: string
  compare_type: string
  baseline_type: string
  p1_threshold?: number | null
  p0_threshold?: number | null
  threshold_unit?: string | null
  remark?: string | null
}

export interface RuleValidationResponse {
  normalized: RuleUpsertPayload
  errors: string[]
  warnings: string[]
  valid: boolean
}

export interface EffectiveCandidate {
  rule_code: string
  rule_level: string
  sort_key: string[]
}

export interface EffectiveRuleResponse {
  matched: MatchedRule | null
  candidates: EffectiveCandidate[]
  trace: string
}

/* ============================================================
   Dimensions
   ============================================================ */
export interface MetricAvailabilityWindow {
  available_stat_dates: string[]
  latest_stat_date: string | null
}

export interface DimensionOptions {
  country: string[]
  scene: string[]
  os: string[]
  customer_group: string[]
  app_id: string[]
  channel: string[]
  granularity: string[]
  object_type: string[]
  metric_code_by_type: Record<string, string[]>
  stat_date?: string[]
  feature_count?: number
  source?: string
  latest_stat_date?: string | null
  available_stat_dates?: string[]
  query_available_dates_1d?: string[]
  query_latest_date_1d?: string | null
  coverage_basis?: string | null
  real_object_catalog_ready?: boolean
  real_object_catalog_message?: string | null
  table_date_range?: { min_ds: string | null; max_ds: string | null }
  metric_availability?: {
    feature?: {
      missing_rate?: MetricAvailabilityWindow
    }
  }
}

/* ============================================================
   Evaluate
   ============================================================ */
export interface EvaluateRunResponse {
  event_batch_id: string
  generated_count: number
  visible_count: number
  suppressed_count: number
  eval_counts: Record<string, number>
  warning?: string
  runtime_source?: string
}
