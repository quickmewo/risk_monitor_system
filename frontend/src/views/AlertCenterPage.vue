<template>
  <div class="page alerts-page">
    <div class="kpi-row">
      <div v-for="card in summaryCards" :key="card.key" class="kpi-card">
        <div class="kpi-label">{{ card.label }}</div>
        <div class="kpi-value" :class="card.tone">{{ card.value }}</div>
        <div class="kpi-foot" :class="card.footTone">{{ card.foot }}</div>
      </div>
    </div>

    <div class="date-bar">
      <span class="date-bar-label">查询日期</span>
      <span class="date-display-label">当前选择：{{ displayedStatDate }}</span>
      <label class="cal-trigger">
        <span>📅</span>
        <input v-model="statDate" :min="dateInputMin" :max="dateInputMax" type="date" class="date-input" @change="handleStatDateChange" />
        <span class="mode-badge single">{{ granularityLabel }}</span>
      </label>
      <div class="granularity-switch" aria-label="预警粒度">
        <button :class="{ active: granularity === 'all' }" @click="setGranularity('all')">全部</button>
        <button :class="{ active: granularity === '1h' }" @click="setGranularity('1h')">实时</button>
        <button :class="{ active: granularity === '1d' }" @click="setGranularity('1d')">日度</button>
        <button :class="{ active: granularity === '1w' }" @click="setGranularity('1w')">周度</button>
      </div>
      <span class="ts">更新于 {{ statDate }} 06:00</span>
    </div>

    <div class="main-layout" :style="mainLayoutStyle">
      <div class="left-panel">
        <div class="panel-hd">
          <span class="panel-title">待关注预警</span>
          <span class="q-toolbar-mini">{{ items.length }} 条</span>
        </div>
        <div class="list-toolbar">
          <div class="search-row">
            <span>🔎</span>
            <input v-model="keyword" type="text" placeholder="搜索预警事件..." @input="onKeywordChange" />
          </div>
          <div class="type-tabs">
            <button class="type-tab" :class="{ active: objectTypeFilter === '' }" @click="setObjectType('')">
              <span class="type-tab-label">全部</span><span class="type-tab-count">{{ total }}</span>
            </button>
            <button class="type-tab" :class="{ active: objectTypeFilter === 'feature' }" @click="setObjectType('feature')">
              <span class="type-tab-label">特征</span><span class="type-tab-count">{{ typeCount('feature') }}</span>
            </button>
            <button class="type-tab" :class="{ active: objectTypeFilter === 'model_score' }" @click="setObjectType('model_score')">
              <span class="type-tab-label">模型分</span><span class="type-tab-count">{{ typeCount('model_score') }}</span>
            </button>
            <button class="type-tab" :class="{ active: objectTypeFilter === 'rule' }" @click="setObjectType('rule')">
              <span class="type-tab-label">规则</span><span class="type-tab-count">{{ typeCount('rule') }}</span>
            </button>
          </div>
        </div>

        <div class="target-list">
          <div v-if="loading" class="q-list-empty">加载中...</div>
          <div v-else-if="items.length === 0" class="q-list-empty">
            {{ emptyListText }}
          </div>
          <template v-else>
            <template v-for="section in leftPanelGroups" :key="section.level">
              <div v-if="section.groups.length" class="tg-label" :data-lv="groupTone(section.level)">
                <span class="tg-label-dot" :class="levelDotClass(section.level)"></span>
                {{ levelSectionText(section.level) }}
              </div>
              <div
                v-for="grp in section.groups"
                :key="`${grp.object_type}::${grp.object_code}::${grp.metric_code}`"
                class="tg-group"
                :data-type="grp.object_type"
                :data-severity="groupTone(grp.group_level)"
              >
                <div class="tg-group-hd">
                  <div class="dot" :class="levelDotClass(grp.group_level)"></div>
                  <div>
                    <div class="tg-group-name">
                      <span>{{ grp.object_code }}</span>
                      <span v-if="latestGroupTriggerTime(grp)" class="tg-trigger-time">{{ latestGroupTriggerTime(grp) }}</span>
                    </div>
                    <div class="tg-group-type">
                      {{ objectTypeLabel(grp.object_type) }} · {{ leftMetricLabel(grp.metric_code) }}
                    </div>
                  </div>
                </div>
                <div
                  v-for="ev in grp.events"
                  :key="ev.event_id"
                  class="tg-sub"
                  :class="{ active: selectedEventId === ev.event_id }"
                  @click="selectAlert(ev)"
                >
                  <div class="dim-tags">
                    <span
                      v-for="tag in buildLeftListDimensionTags(ev)"
                      :key="`${tag.type}-${tag.label}`"
                      class="dtag"
                      :class="[tag.type, { hl: selectedEventId === ev.event_id }]"
                    >{{ tag.label }}</span>
                  </div>
                </div>
              </div>
            </template>
          </template>
        </div>
      </div>

      <div
        class="panel-resizer"
        role="separator"
        aria-orientation="vertical"
        aria-label="调整预警列表宽度"
        title="拖动调整预警列表宽度，双击恢复默认"
        @pointerdown="startResize"
        @dblclick="resetLeftPanelWidth"
      ></div>

      <div class="right-panel">
        <div v-if="loadError" class="alert-banner">
          <span>⚠</span>
          数据加载失败：{{ loadError }}
        </div>

        <template v-else-if="!selectedEventId">
          <div class="detail-title-row">
            <span class="detail-name">预警详情</span>
            <span class="badge b-gray">请选择左侧预警</span>
          </div>
          <div class="q-empty">点击左侧预警列表查看详情</div>
        </template>

        <template v-else-if="detailLoading">
          <div class="q-empty">加载中...</div>
        </template>

        <template v-else-if="detail">
          <div class="detail-title-row">
            <span class="detail-name">{{ detail.event.object_code }}</span>
            <span class="badge" :class="levelBadgeClass(detail.event.level)">{{ levelBadgeText(detail.event.level) }}</span>
            <span class="badge b-gray">{{ objectTypeLabel(detail.event.object_type) }} · {{ metricLabel(detail.event.metric_code) }}</span>
            <span class="badge b-gray">{{ granularityItemLabel(detail.event.granularity) }}</span>
            <button class="link-btn" @click="goToQuery(detail.event.object_type, detail.event.object_code)">
              深入查询分析
            </button>
          </div>

          <div class="context-bar">
            <span class="context-label">当前异常维度</span>
            <span
              v-for="tag in buildDimensionTags(detail.event)"
              :key="`${tag.type}-${tag.label}`"
              class="context-pill"
              :class="{ emph: tag.type === 'locate' }"
            >{{ tag.label }}</span>
            <span class="context-helper">{{ baselineCaption(detail.event) }}</span>
          </div>

          <div class="context-bar">
            <span class="context-label">计算频率</span>
            <span class="context-pill emph">{{ granularityItemLabel(detail.event.granularity) }}</span>
            <template v-if="detail.event.object_type !== 'model_score' || detail.window_info">
              <span class="context-label">当前窗口</span>
              <span class="context-pill">{{ currentWindowText }}</span>
              <span class="context-label">基准窗口</span>
              <span class="context-pill">{{ baselineWindowText }}</span>
            </template>
          </div>

          <div v-if="detail.event.object_type === 'rule'" class="rule-cards">
            <div v-for="card in alertKpiCards" :key="card.label" class="rule-card" :class="{ unavailable: card.unavailable }">
              <div class="rule-card-label">{{ card.label }}</div>
                <div class="rule-card-val" :class="statusTone(card.status)">{{ card.value }}</div>
                <div v-if="card.sub" class="rule-card-sub">{{ card.sub }}</div>
                <div v-if="card.badge" class="rule-card-sub">{{ card.badge }}</div>
            </div>
          </div>
          <div
            v-else
            class="summary-row"
            :class="{
              'feature-kpi-row': detail.event.object_type === 'feature',
              'model-kpi-row': detail.event.object_type === 'model_score'
            }"
          >
            <div v-for="card in alertKpiCards" :key="card.label" class="sum-card" :class="{ unavailable: card.unavailable }">
              <div class="sum-label">{{ card.label }}</div>
              <div class="sum-val" :class="statusTone(card.status)">{{ card.value }}</div>
              <div v-if="card.sub" class="sum-sub">{{ card.sub }}</div>
              <div v-if="card.badge" class="sum-sub">{{ card.badge }}</div>
            </div>
          </div>

          <div v-if="reasonDisplay && !['model_score', 'feature'].includes(detail.event.object_type)" class="alert-banner">
            <span>⚠</span>
            {{ reasonDisplay }}
          </div>

          <div v-if="(detail.event.threshold_text || detail.matched_rule) && !['model_score', 'feature'].includes(detail.event.object_type)" class="context-bar">
            <span class="context-label">阈值说明</span>
            <span class="context-pill emph">{{ thresholdDisplay || '—' }}</span>
            <template v-if="detail.matched_rule">
              <span class="context-label">命中规则</span>
              <span class="context-pill">{{ detail.matched_rule.rule_name }}</span>
              <span class="context-pill">{{ directionLabel(detail.matched_rule.direction) }}</span>
            </template>
          </div>

          <div v-if="detail.history?.length" class="history-panel">
            <div class="history-title">触发历史</div>
            <div class="history-list">
              <div v-for="item in detail.history" :key="item.event_id" class="history-row">
                <span class="badge" :class="levelBadgeClass(item.level)">{{ levelBadgeText(item.level) }}</span>
                <span class="history-time">{{ item.occurrence_hour || item.created_at || item.stat_date }}</span>
                <span class="history-value">{{ formatValue(item.current_value, item.metric_code) }}</span>
              </div>
            </div>
          </div>

          <div v-if="hasDistributionData" class="chart-panel">
              <span class="chart-title">{{ alertChartTitle }}</span>
             <div class="chart-legend">
                <span><span class="ld" style="background:rgba(59,111,240,.8)"></span>{{ currentLegendLabel }}</span>
                <span><span class="ld" style="background:rgba(160,172,200,.5)"></span>{{ baselineLegendLabel }}</span>
              </div>
            <div ref="alertChartRef" style="width:100%;height:220px"></div>
          </div>
          <div v-else class="chart-panel">
            <div class="chart-ph">
              <span class="chart-title">{{ alertChartTitle }}</span>
            </div>
            <div class="chart-empty">
              {{ noDistributionText }}
            </div>
          </div>

        </template>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { getAlertCenter, getAlertDetail } from '../api/alerts'
import { getDimensionOptions } from '../api/dimensions'
import type { AlertCenterItem, AlertCenterSummary, AlertDetailEvent, AlertDetailResponse, AlertDimensions, AlertGroupItem, KpiCard, DimensionOptions } from '../api/types'
import { currentCountry, loadAvailableCountries } from '../stores/country'

const router = useRouter()
const statDate = ref('')
const mode = ref<'latest' | 'date'>('date')
const granularity = ref('all')
const dimensions = ref<DimensionOptions | null>(null)
const loading = ref(false)
const detailLoading = ref(false)
const keyword = ref('')
const objectTypeFilter = ref('')
const sourceFilter = ref<'clickhouse'>('clickhouse')
const items = ref<AlertCenterItem[]>([])
const summary = ref<AlertCenterSummary>({ p0_count: 0, p1_count: 0, total_objects: 0, by_object_type: {} })
const total = ref(0)
const selectedEventId = ref<number | null>(null)
const detail = ref<AlertDetailResponse | null>(null)
const loadError = ref<string | null>(null)
const alertChartRef = ref<HTMLDivElement | null>(null)
let alertChart: echarts.ECharts | null = null

let keywordTimer: ReturnType<typeof setTimeout> | null = null
const LEFT_WIDTH_STORAGE_KEY = 'alerts.leftPanelWidth'
const DEFAULT_LEFT_PANEL_WIDTH = 480
const MIN_LEFT_PANEL_WIDTH = 360
const MAX_LEFT_PANEL_WIDTH = 680
const leftPanelWidth = ref(DEFAULT_LEFT_PANEL_WIDTH)
let resizeStartX = 0
let resizeStartWidth = DEFAULT_LEFT_PANEL_WIDTH

const allowedQueryDates = computed(() => dimensions.value?.query_available_dates_1d || [])
const dateInputMin = computed(() => allowedQueryDates.value[0] || dimensions.value?.table_date_range?.min_ds || undefined)
const dateInputMax = computed(() => allowedQueryDates.value[allowedQueryDates.value.length - 1] || dimensions.value?.table_date_range?.max_ds || undefined)
const displayedStatDate = computed(() => statDate.value || todayDate())

const alertGroups = computed(() => [
  { level: 'P0', items: items.value.filter((item) => item.level === 'P0') },
  { level: 'P1', items: items.value.filter((item) => item.level === 'P1') },
  { level: 'other', items: items.value.filter((item) => item.level !== 'P0' && item.level !== 'P1') },
])

function severityRank(level: string) {
  if (level === 'P0') return 0
  if (level === 'P1') return 1
  return 2
}

function groupLevelRank(level: string) {
  if (level === 'P0') return 0
  if (level === 'P1') return 1
  return 2
}

function dimSortKey(item: AlertCenterItem) {
  const d = item.dimensions
  return [d.app_id, d.channel, d.customer_group].join('|')
}

function latestGroupTriggerTime(group: AlertGroupItem) {
  const values = group.events
    .map((item) => item.occurrence_hour || item.source_info?.event_batch_id || item.stat_date)
    .filter(Boolean) as string[]
  if (!values.length) return ''
  const sorted = values.sort()
  return formatTriggerTime(sorted[sorted.length - 1])
}

function formatTriggerTime(value: string | undefined) {
  if (!value) return ''
  const normalized = value.replace('T', ' ').replace(/\+.*$/, '').replace(/Z$/, '')
  if (/^\d{4}-\d{2}-\d{2} \d{2}/.test(normalized)) return normalized.slice(5, 16)
  if (/^\d{4}-\d{2}-\d{2}$/.test(normalized)) return normalized.slice(5)
  return value
}

const leftPanelGroups = computed(() => {
  // Group: object_type + object_code + metric_code
  const map = new Map<string, AlertGroupItem>()
  for (const ev of items.value) {
    const key = `${ev.object_type}::${ev.object_code}::${ev.metric_code}`
    if (!map.has(key)) {
      map.set(key, {
        object_type: ev.object_type,
        object_code: ev.object_code,
        metric_code: ev.metric_code,
        group_level: ev.level as 'P0' | 'P1' | 'other',
        events: [],
      })
    }
    const group = map.get(key)!
    // update group_level to highest level in group
    if (groupLevelRank(ev.level) < groupLevelRank(group.group_level)) {
      group.group_level = ev.level as 'P0' | 'P1' | 'other'
    }
    group.events.push(ev)
  }

  // Sort events within each group
  for (const group of map.values()) {
    group.events.sort((a, b) => dimSortKey(a).localeCompare(dimSortKey(b)))
  }

  const groups = Array.from(map.values())

  // Sort groups: P0 first, then P1, then other; within each section: object_code A-Z, metric_code A-Z
  groups.sort((a, b) => {
    const sectionDiff = groupLevelRank(a.group_level) - groupLevelRank(b.group_level)
    if (sectionDiff !== 0) return sectionDiff
    const objectDiff = a.object_code.localeCompare(b.object_code)
    if (objectDiff !== 0) return objectDiff
    return a.metric_code.localeCompare(b.metric_code)
  })

  return [
    { level: 'P0', groups: groups.filter((g) => g.group_level === 'P0') },
    { level: 'P1', groups: groups.filter((g) => g.group_level === 'P1') },
    { level: 'other', groups: groups.filter((g) => g.group_level === 'other') },
  ]
})
const thresholdDisplay = computed(() => detail.value ? formatThresholdText(detail.value.event.threshold_text, detail.value.matched_rule, detail.value.event.metric_code) : '')
const reasonDisplay = computed(() => detail.value ? formatReasonText(detail.value) : '')
const alertKpiCards = computed(() => detail.value ? buildAlertKpiCards(detail.value) : [])
const mainLayoutStyle = computed(() => ({
  '--alerts-left-width': `${leftPanelWidth.value}px`,
}))
const alertChartTitle = computed(() => {
  const chartType = detail.value?.chart_type
  if (chartType === 'group_compare') return '各分组命中率对比'
  if (chartType === 'score_distribution') return '模型分分布对比 — 当前日期 vs 基线'
  const wi = detail.value?.window_info
  if (wi?.current_window && wi?.baseline_window) return '当前窗口 vs 基准窗口分布'
  return '分布对比 — 当前日期 vs 基线'
})
const granularityLabel = computed(() => granularityFilterLabel(granularity.value))
const summaryCards = computed(() => {
  const targetByType = summary.value.monitor_target_by_object_type || {}
  const monitorTargetCount = summary.value.monitor_target_count ?? summary.value.total_objects
  const p0TargetCount = summary.value.p0_target_count ?? summary.value.p0_count
  const p1TargetCount = summary.value.p1_target_count ?? summary.value.p1_count
  const normalTargetCount = summary.value.normal_target_count ?? Math.max(monitorTargetCount - p0TargetCount - p1TargetCount, 0)
  return [
    {
      key: 'target',
      label: '监控目标',
      value: monitorTargetCount,
      foot: `特征 ${targetByType.feature || 0} · 模型 ${targetByType.model_score || 0} · 规则 ${targetByType.rule || 0}`,
      tone: '',
      footTone: '',
    },
    { key: 'p0', label: '🔴 异常（P0）', value: p0TargetCount, foot: '当前异常', tone: 'red', footTone: '' },
    { key: 'p1', label: '🟡 警告（P1）', value: p1TargetCount, foot: '需关注观察', tone: 'yellow', footTone: '' },
    { key: 'normal', label: '🟢 正常', value: normalTargetCount, foot: '当前正常', tone: 'green', footTone: '' },
  ]
})
const emptyListText = computed(() => {
  if (sourceFilter.value === 'clickhouse') return '当前国家暂无 ClickHouse-generated 预警事件。'
  if (sourceFilter.value === 'seed') return '当前国家暂无 Seed 演示预警事件。'
  return '暂无预警。'
})
const currentLegendLabel = computed(() => {
  const wi = detail.value?.window_info
  if (wi?.current_window && wi?.baseline_window) return '当前窗口'
  return '当前'
})
const baselineLegendLabel = computed(() => {
  const wi = detail.value?.window_info
  if (wi?.current_window && wi?.baseline_window) return '基准窗口'
  return '基线'
})
const currentWindowText = computed(() => formatWindowText(detail.value?.window_info?.current_window))
const baselineWindowText = computed(() => formatWindowText(detail.value?.window_info?.baseline_window))
const hasDistributionData = computed(() => {
  const d = detail.value?.distribution
  return Boolean(d?.xAxis?.length && d.current?.length && d.baseline?.length)
})
const noDistributionText = computed(() => {
  const mc = detail.value?.event.metric_code
  if (mc === 'missing_rate') return '当前未返回该对象的真实缺失率分布数据。'
  if (mc === 'vif') return '该指标为多重共线性诊断指标，暂无真实分布对比图。'
  return '当前焦点指标暂无真实分布对比数据。'
})

function typeCount(type: string) {
  return summary.value.by_object_type[type] || items.value.filter((item) => item.object_type === type).length
}

function groupTone(level: string) {
  if (level === 'P0') return 'red'
  if (level === 'P1') return 'yellow'
  return 'green'
}

function statusTone(status: string) {
  if (status === 'P0') return 'red'
  if (status === 'P1') return 'yellow'
  return ''
}

function levelDotClass(level: string) {
  if (level === 'P0') return 'd-red'
  if (level === 'P1') return 'd-yellow'
  return 'd-green'
}

function levelBadgeClass(level: string) {
  if (level === 'P0') return 'b-red'
  if (level === 'P1') return 'b-yellow'
  return 'b-gray'
}

function levelBadgeText(level: string) {
  if (level === 'P0') return 'P0 异常'
  if (level === 'P1') return 'P1 警告'
  return level
}

function levelSectionText(level: string) {
  if (level === 'P0') return 'P0 异常'
  if (level === 'P1') return 'P1 警告'
  return '其他'
}

function objectTypeLabel(type: string) {
  if (type === 'feature') return '特征'
  if (type === 'model_score') return '模型分'
  if (type === 'rule') return '规则'
  return type
}

function granularityFilterLabel(value: string) {
  const map: Record<string, string> = {
    all: '全部频率',
    '1h': '实时',
    '1d': '日度',
    '1w': '周度',
    '7d': '7日滚动',
    '14d': '14日滚动',
  }
  return map[value] || value
}

function granularityItemLabel(value: string | null | undefined) {
  return granularityFilterLabel(value || '')
}

function formatValue(value: number | null | undefined, metricCode?: string): string {
  if (value === null || value === undefined) return '—'
  const n = Number(value)
  if (!Number.isFinite(n)) return '—'
  if (metricCode === 'missing_rate' || metricCode === 'new_cate_ratio') {
    const pct = Math.abs(n) <= 1 ? n * 100 : n
    return `${pct.toFixed(2)}%`
  }
  return n.toFixed(4)
}

function formatFixed(value: number | null | undefined, digits = 3) {
  if (value === null || value === undefined) return '—'
  return Number(value).toFixed(digits)
}

function formatInteger(value: number | null | undefined) {
  if (value === null || value === undefined) return '—'
  return Math.round(Number(value)).toLocaleString('en-US')
}

function formatPercent(value: number | null | undefined) {
  if (value === null || value === undefined) return '—'
  const n = Math.abs(value) <= 1 ? value * 100 : value
  return `${formatValue(n)}%`
}

function normalizeDimValue(value: string) {
  return value.replace(/^app_/i, '')
}

type DimensionTag = {
  label: string
  type: 'scope' | 'locate'
}

type DisplayKpiCard = {
  label: string
  value: string
  status: string
  sub: string
  badge: string
  unavailable: boolean
}

function dimensionSource(row: AlertCenterItem | AlertDetailEvent): AlertDimensions {
  return row.dimensions
}

function pushTag(tags: DimensionTag[], value: string | null | undefined, type: DimensionTag['type'], allLabel: string, formatter?: (value: string) => string) {
  if (!value) return
  const label = value === 'ALL' ? allLabel : formatter ? formatter(value) : value
  if (label) tags.push({ label, type })
}

function buildDimensionTags(row: AlertCenterItem | AlertDetailEvent): DimensionTag[] {
  const dimensions = dimensionSource(row)
  const tags: DimensionTag[] = []
  pushTag(tags, dimensions.scene, 'scope', '全部场景')
  pushTag(tags, dimensions.os, 'scope', '全部系统')
  pushTag(tags, dimensions.customer_group, 'scope', '全部客群', customerGroupLabel)
  pushTag(tags, dimensions.app_id, 'locate', '全部 App', (value) => `App ${normalizeDimValue(value)}`)
  pushTag(tags, dimensions.channel, 'locate', '全部渠道')
  return tags
}

function buildLeftListDimensionTags(row: AlertCenterItem): DimensionTag[] {
  const d = row.dimensions
  const tags: DimensionTag[] = []
  // Fixed order: scene → os → customer_group → app_id → channel
  pushTag(tags, d.scene, 'scope', '全部场景')
  pushTag(tags, d.os, 'scope', '全部系统')
  pushTag(tags, d.customer_group, 'scope', '全部客群', customerGroupLabel)
  pushTag(tags, d.app_id, 'locate', '全部 App', (value) => `App ${normalizeDimValue(value)}`)
  pushTag(tags, d.channel, 'locate', '全部渠道')
  return tags
}

function customerGroupLabel(value: string) {
  const map: Record<string, string> = {
    old: '老客',
    new: '新客',
    repeat: '复借客群',
  }
  return map[value] || value
}

function isTestObject(item: Pick<AlertCenterItem, 'object_code'>) {
  return item.object_code === 'test_obj'
    || item.object_code.startsWith('obj_')
    || item.object_code.startsWith('dedup_obj_')
    || item.object_code.startsWith('stable_obj_')
}

function aggregationRank(item: AlertCenterItem) {
  if (item.aggregation_level === 'ALL') return 0
  if (item.aggregation_level === 'app_id') return 1
  if (item.aggregation_level === 'app_id+channel') return 2
  return 3
}

function sortAlertItems(rows: AlertCenterItem[]) {
  return [...rows].sort((a, b) => {
    const testDiff = Number(isTestObject(a)) - Number(isTestObject(b))
    if (testDiff !== 0) return testDiff
    const severityDiff = severityRank(a.level) - severityRank(b.level)
    if (severityDiff !== 0) return severityDiff
    const statDateDiff = b.stat_date.localeCompare(a.stat_date)
    if (statDateDiff !== 0) return statDateDiff
    const objectDiff = a.object_code.localeCompare(b.object_code)
    if (objectDiff !== 0) return objectDiff
    const scopeDiff = scopeKey(a).localeCompare(scopeKey(b))
    if (scopeDiff !== 0) return scopeDiff
    const aggregationDiff = aggregationRank(a) - aggregationRank(b)
    if (aggregationDiff !== 0) return aggregationDiff
    return b.event_id - a.event_id
  })
}

function normalizeAlertItems(rows: AlertCenterItem[]) {
  return sortAlertItems(rows.filter((item) => !isTestObject(item)))
}

function scopeKey(item: AlertCenterItem) {
  const dimensions = item.dimensions
  return [dimensions.scene, dimensions.os, dimensions.customer_group].join('|')
}

function directionLabel(direction: string | null | undefined) {
  const map: Record<string, string> = {
    higher_abnormal: '越高越异常',
    lower_abnormal: '越低越异常',
    baseline_increase_abnormal: '相对基准上升异常',
    baseline_decrease_abnormal: '相对基准下降异常',
    baseline_both_shift_abnormal: '双向偏移异常',
    display_only: '仅展示',
    pending: '待确认',
  }
  return direction ? (map[direction] || direction) : '—'
}

function formatThresholdText(raw: string | null | undefined, rule: AlertDetailResponse['matched_rule'], metricCode?: string) {
  const mc = metricCode ?? ""
  if (rule) {
    const p1 = formatValue(rule.p1_threshold, mc)
    const p0 = formatValue(rule.p0_threshold, mc)
    if (p1 !== '—' || p0 !== '—') return `P1 阈值 ${p1}，P0 阈值 ${p0}`
  }
  if (!raw) return ''
  return raw
    .replace(/>=/g, '≥')
    .replace(/<=/g, '≤')
    .replace(/value/g, '')
    .replace(/P1≥/g, 'P1 阈值 ')
    .replace(/P0≥/g, 'P0 阈值 ')
    .replace(/P1≤/g, 'P1 阈值 ')
    .replace(/P0≤/g, 'P0 阈值 ')
    .replace(/,\s*/g, '，')
}

function cleanReason(reason: string | null | undefined) {
  if (!reason) return ''
  return reason
    .replace(/higher_abnormal/g, '越高越异常')
    .replace(/lower_abnormal/g, '越低越异常')
    .replace(/baseline_increase_abnormal/g, '相对基准上升异常')
    .replace(/baseline_decrease_abnormal/g, '相对基准下降异常')
    .replace(/baseline_both_shift_abnormal/g, '双向偏移异常')
    .replace(/\s*rule\s*\[[^\]]+\]/gi, '')
    .replace(/^P0 alert:\s*/i, 'P0 异常：')
    .replace(/^P1 alert:\s*/i, 'P1 警告：')
    .replace(/current value/gi, '当前值')
    .replace(/triggered/gi, '触发')
}

function formatReasonText(alertDetail: AlertDetailResponse) {
  const ev = alertDetail.event
  if (ev.reason_text && !hasEngineeringToken(ev.reason_text)) return ev.reason_text
  // Build a generic reason text from event data + matched_rule + window_info.
  const threshold = thresholdDisplay.value
  const value = ev.current_value !== null && ev.current_value !== undefined ? formatValue(ev.current_value, ev.metric_code) : null
  if (threshold && value) {
    const baselineDesc = baselineCaptionFromRule(alertDetail)
    return `${levelBadgeText(ev.level)}：${metricLabel(ev.metric_code)} 当前值 ${value} 已触发预警，${threshold}。${baselineDesc}`
  }
  return cleanReason(ev.reason_text)
}

function baselineCaptionFromRule(alertDetail: AlertDetailResponse): string {
  const rule = alertDetail.matched_rule
  const wi = alertDetail.window_info
  if (wi?.current_window && wi?.baseline_window) {
    return `基于当前窗口与基准窗口对比计算。`
  }
  if (rule?.baseline_type === 'last_two_natural_weeks') return '基于最近两个完整自然周对比计算。'
  if (rule?.baseline_type === 'last_1d') return '基于最近一天计算。'
  return ''
}

function hasEngineeringToken(reason: string) {
  return /[A-Z]{2,}_[A-Z0-9_]+/.test(reason)
    || /higher_abnormal|lower_abnormal|baseline_[a-z_]+|ALL>app_id|rule\s*\[/i.test(reason)
}

function metricLabel(metricCode: string | null | undefined) {
  const map: Record<string, string> = {
    psi: 'PSI',
    psi_std_4w: 'PSI波动率',
    missing_rate: '缺失率',
    missing_rate_std_4w: '缺失率波动率',
    new_cate_ratio: '新类别监控',
    lift_deviation: '风险对比',
    vif: 'VIF',
    auc_baseline_drop: 'AUC较基准',
    auc: 'AUC',
    z_score_drift: 'Z-Score Drift',
    top10_lift: 'Lift',
    ks: 'KS',
    mean: '均值 μ',
    std: '标准差 σ',
    skew: 'Skew',
    hit_rate: '命中率',
    hit_count: '命中笔数',
  }
  return metricCode ? (map[metricCode] || metricCode.toUpperCase()) : '指标'
}

function leftMetricLabel(metricCode: string | null | undefined) {
  return metricLabel(metricCode)
}

function metricDisplayLabel(item: AlertCenterItem | AlertDetailEvent) {
  if (isWeeklyPsi(item)) return '自然周 PSI'
  return metricLabel(item.metric_code)
}

function formatWindowText(windowInfo: { start?: string; end?: string } | null | undefined) {
  if (!windowInfo?.start && !windowInfo?.end) return '暂无窗口信息'
  if (windowInfo.start && windowInfo.end && windowInfo.start !== windowInfo.end) return `${windowInfo.start} ~ ${windowInfo.end}`
  return windowInfo.start || windowInfo.end || '暂无窗口信息'
}

function cardStatus(status: string | undefined) {
  return status || 'normal'
}

function buildAlertKpiCards(alertDetail: AlertDetailResponse): DisplayKpiCard[] {
  const cards = alertDetail.kpi_cards || []
  if (cards.length > 0) {
    const isModelScore = alertDetail.event.object_type === 'model_score'
    return cards.map((card: KpiCard) => {
      // model_score cards: sub only shows granularity (no threshold/delta noise)
      // feature cards: preserve existing sub logic
      const granLabel = card.granularity ? granularityItemLabel(card.granularity) : ''
      const isFocusMetric = card.metric_code === alertDetail.event.metric_code
      const cardHasRawValue = card.value !== null && card.value !== undefined
      const cardDisplay = card.formatted_value || card.display_value
      const cardHasDisplayValue = Boolean(cardDisplay && cardDisplay !== '—' && cardDisplay !== '暂无数据')
      const shouldBackfillFromEvent = isFocusMetric && !cardHasRawValue && alertDetail.event.current_value !== null && alertDetail.event.current_value !== undefined
      const hasValue = card.has_value === true || (card.has_value !== false && (cardHasRawValue || cardHasDisplayValue)) || shouldBackfillFromEvent
      let sub = ''
      if (isModelScore) {
        sub = granLabel
      } else {
        const threshold = shouldBackfillFromEvent ? thresholdDisplay.value : card.threshold_text
        sub = hasValue ? (card.delta_display || threshold || card.baseline_desc || '') : (card.unavailable_reason || card.baseline_desc || '暂无数据')
        if (granLabel) sub = sub ? `${granLabel} · ${sub}` : granLabel
      }
      return {
        label: card.metric_name || card.label,
        value: shouldBackfillFromEvent ? formatValue(alertDetail.event.current_value, card.metric_code) : (card.formatted_value || card.display_value || formatValue(card.value, card.metric_code)),
        status: shouldBackfillFromEvent ? alertDetail.event.level : cardStatus(card.status),
        sub,
        badge: card.is_display_only ? '展示类' : '',
        unavailable: shouldBackfillFromEvent ? false : (!hasValue || card.status === 'unavailable'),
      }
    })
  }
  return buildFallbackKpiCards(alertDetail)
}

function buildFallbackKpiCards(alertDetail: AlertDetailResponse) {
  const ev = alertDetail.event
  const threshold = thresholdDisplay.value
  const value = formatValue(ev.current_value, ev.metric_code)
  const baseline = ev.baseline_value !== null && ev.baseline_value !== undefined ? `基线：${formatValue(ev.baseline_value, ev.metric_code)}` : ''
  const sub = threshold || baseline
  return [{
    label: metricLabel(ev.metric_code),
    value,
    status: ev.level,
    sub,
    badge: '',
    unavailable: false,
  }]
}

function renderAlertChart() {
  if (!alertChartRef.value || !detail.value) return
  if (alertChart) alertChart.dispose()
  const d = detail.value.distribution
  if (!d?.xAxis?.length || !d.current?.length || !d.baseline?.length) return
  alertChart = echarts.init(alertChartRef.value)
  alertChart.setOption({
    tooltip: { trigger: 'axis' },
    legend: { top: 0, right: 0, textStyle: { color: '#5a6280', fontSize: 12 } },
    grid: { left: 42, right: 20, top: 30, bottom: 28 },
    xAxis: { type: 'category', data: d.xAxis, axisLabel: { color: '#9ca3af', fontSize: 11 }, splitLine: { show: false } },
    yAxis: { type: 'value', axisLabel: { color: '#9ca3af', fontSize: 11 }, splitLine: { lineStyle: { color: '#e2e6f0' } } },
    series: [
      { name: '基线', type: 'bar', data: d.baseline, itemStyle: { color: 'rgba(180,190,210,.55)' }, barGap: '-20%' },
      { name: '当前', type: 'bar', data: d.current, itemStyle: { color: 'rgba(59,111,240,.75)' } },
    ],
  })
}

function isWeeklyPsi(event: AlertDetailEvent | AlertCenterItem) {
  return event.object_type === 'feature' && event.metric_code === 'psi' && ('granularity' in event ? event.granularity === '1w' : granularity.value === '1w')
}

function baselineCaption(event: AlertDetailEvent) {
  const rule = detail.value?.matched_rule
  if (rule?.baseline_type === 'last_two_natural_weeks') return '最近两个完整自然周对比'
  if (rule?.baseline_type === 'last_1d') return '基于最近一天计算'
  if (rule?.baseline_type === 'historical_baseline') return '历史基线对比'
  return '配置基线：近30天'
}

function todayDate() {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
}

function nearestAllowedDate(date: string): string {
  const dates = allowedQueryDates.value
  if (!dates.length) return date
  if (dates.includes(date)) return date
  const earlier = [...dates].filter((value) => value <= date)
  if (earlier.length) return earlier[earlier.length - 1]
  return dates[0]
}

function syncStatDateFromDimensions() {
  const today = todayDate()
  const availableDates = allowedQueryDates.value.length ? allowedQueryDates.value : (dimensions.value?.available_stat_dates || [])
  if (availableDates.includes(today)) {
    statDate.value = today
    return
  }
  if (dateInputMax.value) {
    statDate.value = dateInputMax.value
    return
  }
  statDate.value = today
}

async function loadDimensions() {
  dimensions.value = await getDimensionOptions(currentCountry.value)
  syncStatDateFromDimensions()
}

async function handleStatDateChange() {
  const next = nearestAllowedDate(statDate.value)
  if (next !== statDate.value) statDate.value = next
  await loadCenter()
}

function handleResize() {
  if (alertChart) alertChart.resize()
}

function clampLeftPanelWidth(value: number) {
  return Math.min(MAX_LEFT_PANEL_WIDTH, Math.max(MIN_LEFT_PANEL_WIDTH, Math.round(value)))
}

function setLeftPanelWidth(value: number, persist = true) {
  leftPanelWidth.value = clampLeftPanelWidth(value)
  if (persist) window.localStorage.setItem(LEFT_WIDTH_STORAGE_KEY, String(leftPanelWidth.value))
  nextTick(handleResize)
}

function startResize(event: PointerEvent) {
  resizeStartX = event.clientX
  resizeStartWidth = leftPanelWidth.value
  document.body.classList.add('is-resizing-panel')
  window.addEventListener('pointermove', handlePanelResize)
  window.addEventListener('pointerup', stopPanelResize)
}

function handlePanelResize(event: PointerEvent) {
  setLeftPanelWidth(resizeStartWidth + event.clientX - resizeStartX, false)
}

function stopPanelResize() {
  window.removeEventListener('pointermove', handlePanelResize)
  window.removeEventListener('pointerup', stopPanelResize)
  document.body.classList.remove('is-resizing-panel')
  window.localStorage.setItem(LEFT_WIDTH_STORAGE_KEY, String(leftPanelWidth.value))
}

function resetLeftPanelWidth() {
  setLeftPanelWidth(DEFAULT_LEFT_PANEL_WIDTH)
}

async function loadCenter() {
  loadError.value = null
  loading.value = true
  try {
    const res = await getAlertCenter({
      mode: mode.value,
      stat_date: mode.value === 'date' ? statDate.value : undefined,
      granularity: granularity.value,
      object_type: objectTypeFilter.value || undefined,
      country: currentCountry.value,
      keyword: keyword.value || undefined,
      source: sourceFilter.value,
      page: 1,
      page_size: 100,
    })
    summary.value = res.summary
    total.value = res.total
    items.value = normalizeAlertItems(res.items)
    if (items.value.length && !selectedEventId.value) {
      await selectAlert(items.value[0])
    } else if (!items.value.length) {
      selectedEventId.value = null
      detail.value = null
    }
  } catch (e: unknown) {
    loadError.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}

async function selectAlert(item: AlertCenterItem) {
  selectedEventId.value = item.event_id
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = await getAlertDetail(item.event_id)
    detailLoading.value = false
    await nextTick()
    renderAlertChart()
  } catch (e: unknown) {
    loadError.value = e instanceof Error ? e.message : String(e)
    detailLoading.value = false
  } finally {
    detailLoading.value = false
  }
}

function onKeywordChange() {
  if (keywordTimer) clearTimeout(keywordTimer)
  keywordTimer = setTimeout(() => {
    selectedEventId.value = null
    loadCenter()
  }, 300)
}

function setObjectType(t: string) {
  objectTypeFilter.value = t
  selectedEventId.value = null
  loadCenter()
}

function setGranularity(value: string) {
  if (granularity.value === value) return
  granularity.value = value
  selectedEventId.value = null
  loadCenter()
}

function goToQuery(objectType: string, objectCode: string) {
  router.push({ path: '/query', query: { object_type: objectType, object_code: objectCode } })
}

watch(currentCountry, async () => {
  selectedEventId.value = null
  detail.value = null
  await loadDimensions()
  await loadCenter()
})

onMounted(async () => {
  const savedWidth = Number(window.localStorage.getItem(LEFT_WIDTH_STORAGE_KEY))
  if (Number.isFinite(savedWidth)) setLeftPanelWidth(savedWidth, false)
  window.addEventListener('resize', handleResize)
  await loadAvailableCountries()
  await loadDimensions()
  await loadCenter()
})

onUnmounted(() => {
  window.removeEventListener('resize', handleResize)
  window.removeEventListener('pointermove', handlePanelResize)
  window.removeEventListener('pointerup', stopPanelResize)
  document.body.classList.remove('is-resizing-panel')
  if (alertChart) {
    alertChart.dispose()
    alertChart = null
  }
})
</script>

<style scoped>
.date-display-label {
  font-size: 12px;
  color: #5a6280;
}

.date-input {
  background: transparent;
  border: 0;
  color: inherit;
  font: inherit;
  outline: none;
}

.type-tab {
  background: transparent;
}

.tg-trigger-time {
  margin-left: 8px;
  font-size: 12px;
  font-weight: 400;
  color: #8a92a6;
  white-space: nowrap;
}

.history-panel {
  margin: 12px 0;
  padding: 12px;
  border: 1px solid rgba(160, 172, 200, 0.28);
  border-radius: 10px;
  background: rgba(247, 249, 252, 0.72);
}

.history-title {
  font-size: 13px;
  font-weight: 600;
  color: #2c3558;
  margin-bottom: 8px;
}

.history-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.history-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: #4a536f;
}

.history-time {
  color: #6b7280;
}

.history-value {
  font-weight: 600;
  color: #1f2937;
}
</style>
