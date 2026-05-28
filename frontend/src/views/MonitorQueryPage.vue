<template>
  <div class="page query-page">
    <div class="query-filter-bar">
      <div class="filter-group">
        <span class="filter-label">目标类型</span>
        <select v-model="objectTypeFilter" class="sel hl" @change="reloadObjects">
          <option value="">全部</option>
          <option value="feature">特征</option>
          <option value="model_score">模型分</option>
          <option value="rule">规则</option>
        </select>
      </div>
      <div class="filter-group">
        <span class="filter-label">关键词</span>
        <div class="search-row" style="width:230px">
          <span>🔎</span>
          <input v-model="keyword" type="text" placeholder="搜索 credit_score / reject_age" @input="onKeywordChange" />
        </div>
      </div>
      <div class="filter-group">
        <span class="filter-label">场景</span>
        <select v-model="sceneFilter" class="sel" @change="refreshSelectedDetail">
          <option value="ALL">ALL</option>
          <option v-for="scene in dimensions?.scene || []" :key="scene" :value="scene">{{ scene }}</option>
        </select>
      </div>
      <div class="filter-group">
        <span class="filter-label">系统</span>
        <select v-model="osFilter" class="sel" @change="refreshSelectedDetail">
          <option value="ALL">ALL</option>
          <option v-for="os in dimensions?.os || []" :key="os" :value="os">{{ os }}</option>
        </select>
      </div>
      <div class="filter-group">
        <span class="filter-label">App</span>
        <select v-model="appFilter" class="sel" @change="refreshSelectedDetail">
          <option value="ALL">ALL</option>
          <option v-for="app in dimensions?.app_id || []" :key="app" :value="app">{{ app }}</option>
        </select>
      </div>
      <div class="filter-group">
        <span class="filter-label">渠道</span>
        <select v-model="channelFilter" class="sel" @change="refreshSelectedDetail">
          <option value="ALL">ALL</option>
          <option v-for="channel in dimensions?.channel || []" :key="channel" :value="channel">{{ channel }}</option>
        </select>
      </div>
      <div class="filter-group">
        <span class="filter-label">客群</span>
        <select v-model="customerGroupFilter" class="sel" @change="refreshSelectedDetail">
          <option value="ALL">ALL</option>
          <option v-for="group in dimensions?.customer_group || []" :key="group" :value="group">{{ group }}</option>
        </select>
      </div>
      <div class="filter-group q-date-group">
        <span class="filter-label">日期</span>
        <span class="date-display-label">当前选择：{{ displayedStatDate }}</span>
        <label class="cal-trigger" style="min-width:230px">
          <span>📅</span>
          <input v-model="statDate" :min="dateInputMin" :max="dateInputMax" type="date" class="date-input" @change="handleStatDateChange" />
          <span class="mode-badge single">单日</span>
        </label>
      </div>
      <div class="filter-group">
        <span class="filter-label">对比基准</span>
        <select v-model="baselineMode" class="sel" @change="refreshSelectedDetail">
          <option value="30d">配置基线：近30天</option>
          <option value="snapshot">上线快照</option>
          <option value="custom">自定义</option>
        </select>
      </div>
    </div>

    <div class="query-layout">
      <div class="left-panel">
        <div class="panel-hd">
          <span class="panel-title">监控对象</span>
          <span class="q-toolbar-mini">{{ filteredObjects.length }} 个</span>
        </div>
        <div class="list-toolbar">
          <div class="type-tabs">
            <button class="type-tab" :class="{ active: quickStatus === 'all' }" @click="setQuickStatus('all')">全部</button>
            <button class="type-tab" :class="{ active: quickStatus === 'P0' }" @click="setQuickStatus('P0')">异常</button>
            <button class="type-tab" :class="{ active: quickStatus === 'P1' }" @click="setQuickStatus('P1')">警告</button>
            <button class="type-tab" :class="{ active: quickStatus === 'normal' }" @click="setQuickStatus('normal')">正常</button>
          </div>
        </div>
        <div class="query-results">
          <div v-if="loading" class="q-list-empty">加载中...</div>
          <div v-else-if="filteredObjects.length === 0" class="q-list-empty">{{ emptyObjectMessage }}</div>
          <div
            v-for="obj in filteredObjects"
            v-else
            :key="`${obj.object_type}-${obj.object_code}`"
            class="q-result"
            :class="{ active: selectedObject?.object_code === obj.object_code && selectedObject?.object_type === obj.object_type }"
            @click="selectObject(obj)"
          >
            <div class="q-result-main">
              <div class="q-result-name">
                {{ obj.object_name || obj.object_code }}
                <span v-if="obj.monitor_scope === 'global'" class="badge b-gray" style="margin-left:6px">全局</span>
              </div>
              <div class="q-result-meta">{{ objectTypeLabel(obj.object_type) }} · {{ obj.object_code }}</div>
            </div>
          </div>
        </div>
      </div>

      <div class="right-panel" style="gap:12px">
        <div v-if="!selectedObject" class="q-panel">
          <div class="detail-title-row">
            <span class="detail-name">监控对象详情</span>
            <span class="badge b-gray">请选择对象</span>
          </div>
          <div class="q-empty">从左侧选择一个监控对象</div>
        </div>

        <template v-else-if="detailLoading">
          <div class="q-empty">加载中...</div>
        </template>

        <template v-else-if="detail">
          <div class="q-panel">
            <div class="detail-title-row">
              <div>
                <div class="detail-name">{{ detail.object.object_name || detail.object.object_code }}</div>
                <div v-if="detail.object.clickhouse_column_exists === false" class="detail-subnote">在当前国家 ClickHouse 表中不存在此列，无法计算。</div>
              </div>
              <span class="badge" :class="statusBadgeClass(detail.object.clickhouse_column_exists === false ? 'unavailable' : detail.latest_status)">{{ statusLabel(detail.object.clickhouse_column_exists === false ? 'unavailable' : detail.latest_status) }}</span>
              <span class="badge b-gray">{{ objectTypeLabel(detail.object.object_type) }}</span>
            </div>

            <div v-if="dateNotice" class="q-empty">{{ dateNotice }}</div>
            <div class="context-bar">
              <span class="context-label">当前查询维度</span>
              <span class="context-pill">{{ sceneFilter === 'ALL' ? 'ALL 场景' : sceneFilter }}</span>
              <span class="context-pill">{{ osFilter === 'ALL' ? 'ALL 系统' : osFilter }}</span>
              <span class="context-pill">{{ appFilter === 'ALL' ? 'ALL App' : `App ${appFilter}` }}</span>
              <span class="context-pill">{{ channelFilter === 'ALL' ? 'ALL 渠道' : channelFilter }}</span>
              <span class="context-pill">{{ customerGroupFilter === 'ALL' ? 'ALL 客群' : customerGroupFilter }}</span>
              <div class="filter-group">
                <span class="filter-label">订单状态</span>
                <select v-model="orderStatus" class="sel hl" @change="refreshSelectedDetail">
                  <option value="apply">申请</option>
                  <option value="loan">放款</option>
                </select>
              </div>
              <span class="context-helper">{{ statDate }} · {{ baselineText }}</span>
            </div>

            <div v-if="detail.object.object_type === 'rule'" class="rule-cards">
              <div v-for="card in queryKpiCards" :key="card.label" class="rule-card">
                <div class="rule-card-label">{{ card.label }}</div>
                <div class="rule-card-val" :class="statusClass(card.status)">{{ card.value }}</div>
                <div v-if="card.sub" class="rule-card-sub">{{ card.sub }}</div>
              </div>
            </div>

            <div v-else class="summary-row" :class="{ 'feature-kpi-row': detail.object.object_type === 'feature', 'model-kpi-row': detail.object.object_type === 'model_score' }">
              <div v-for="card in queryKpiCards" :key="card.label" class="sum-card">
                <div class="sum-label">{{ card.label }}</div>
                <div class="sum-val" :class="statusClass(card.status)">{{ card.value }}</div>
                <div v-if="card.sub" class="sum-sub">{{ card.sub }}</div>
              </div>
            </div>

            <div class="chart-panel">
              <div class="chart-ph">
                <span class="chart-title">{{ distChartTitle }}</span>
                <div class="chart-legend">
                  <span><span class="ld" style="background:rgba(59,111,240,.8)"></span>当前</span>
                  <span><span class="ld" style="background:rgba(160,172,200,.5)"></span>基线</span>
                </div>
              </div>
              <div v-if="detail.distribution?.xAxis?.length" ref="distChartRef" style="width:100%;height:220px"></div>
              <div v-else class="q-empty">暂无真实分布数据</div>
            </div>

            <div class="expander">
              <div class="exp-hd" @click="trendOpen = !trendOpen">
                指标趋势
                <span class="exp-chevron" :style="{ transform: trendOpen ? 'rotate(180deg)' : '' }">⌄</span>
              </div>
              <div class="exp-body" :class="{ open: trendOpen }">
                <div class="trend-toolbar">
                  <span class="filter-label">指标</span>
                  <select v-model="trendMetric" class="sel hl" @change="loadTrend">
                    <option v-for="option in trendMetricOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
                  </select>
                  <span class="filter-label">横坐标间隔</span>
                  <select v-model="trendGranularity" class="sel" @change="loadTrend">
                    <option value="1d">1天 · 近30天</option>
                    <option value="7d">7天 · 近5期</option>
                    <option value="14d">14天 · 近5期</option>
                  </select>
                </div>
                <div v-if="hasTrendData" ref="trendChartRef" style="width:100%;height:180px"></div>
                <div v-else class="q-empty">暂无趋势数据</div>
              </div>
            </div>
            <div class="expander">
              <div class="exp-hd" @click="historyOpen = !historyOpen">
                历史预警记录
                <span class="exp-chevron" :style="{ transform: historyOpen ? 'rotate(180deg)' : '' }">⌄</span>
              </div>
              <div class="exp-body" :class="{ open: historyOpen }">
                <div v-if="!alertHistory.length" class="q-list-empty">暂无历史预警</div>
                <div v-else class="mini-table">
                  <div class="mini-row hd"><span>日期</span><span>等级</span><span>指标</span><span>原因</span></div>
                  <div v-for="a in alertHistory" :key="a.event_id" class="mini-row">
                    <span>{{ a.stat_date }}</span>
                    <span :class="statusClass(a.level)">{{ a.level }}</span>
                    <span>{{ a.metric_display || `${a.metric_code} ${formatValue(a.current_value)}` }}</span>
                    <span>{{ a.dimension_display || visibleHistoryDimension }}</span>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import * as echarts from 'echarts'
import { getDimensionOptions } from '../api/dimensions'
import { getObjectAlerts, getObjectDetail, getObjects, getObjectTrend } from '../api/objects'
import type { DimensionOptions, MonitorObject, ObjectAlertItem, ObjectDetailResponse, ObjectTrendResponse, DistributionPayload, KpiCard } from '../api/types'
import { currentCountry, loadAvailableCountries } from '../stores/country'

const route = useRoute()
const loading = ref(false)
const detailLoading = ref(false)
const objectTypeFilter = ref('')
const keyword = ref('')
const sceneFilter = ref('ALL')
const osFilter = ref('ALL')
const appFilter = ref('ALL')
const channelFilter = ref('ALL')
const customerGroupFilter = ref('ALL')
const orderStatus = ref('apply')
const statDate = ref('')
const baselineMode = ref('30d')
const quickStatus = ref('all')
const objects = ref<MonitorObject[]>([])
const selectedObject = ref<MonitorObject | null>(null)
const detail = ref<ObjectDetailResponse | null>(null)
const dimensions = ref<DimensionOptions | null>(null)
const trendGranularity = ref('1d')
const trendData = ref<ObjectTrendResponse | null>(null)
const alertHistory = ref<ObjectAlertItem[]>([])
const objectStatus = ref<Record<string, string>>({})
const dateNotice = ref('')
const metricsOpen = ref(false)
const historyOpen = ref(true)
const trendOpen = ref(true)
const trendMetric = ref('psi')
const trendChartRef = ref<HTMLDivElement | null>(null)
const distChartRef = ref<HTMLDivElement | null>(null)

let chart: echarts.ECharts | null = null
let distChart: echarts.ECharts | null = null
let keywordTimer: ReturnType<typeof setTimeout> | null = null
let objectLoadSeq = 0

const OBJECT_PAGE_SIZE = 100

const baselineText = computed(() => {
  if (baselineMode.value === 'snapshot') return '上线快照'
  if (baselineMode.value === 'custom') return '配置基线：自定义'
  return '配置基线：近30天'
})
const displayedStatDate = computed(() => statDate.value || todayDate())
const emptyObjectMessage = computed(() => {
  if (dimensions.value?.real_object_catalog_ready === false) {
    return dimensions.value.real_object_catalog_message || '当前国家尚未配置 monitored feature'
  }
  return '无匹配对象'
})

const filteredObjects = computed(() => {
  if (quickStatus.value === 'all') return objects.value
  return objects.value.filter((obj) => statusFor(obj) === quickStatus.value)
})

const hasTrendData = computed(() => Boolean(trendData.value?.series.some((s) => s.points.length)))
const latestReason = computed(() => detail.value?.latest_alerts[0]?.reason_text || '')
const queryKpiCards = computed(() => detail.value ? buildQueryKpiCards(detail.value) : [])
const distChartTitle = computed(() => {
  if (!detail.value) return '分布对比 — 当前日期 vs 基线'
  if (detail.value.chart_type === 'group_compare') return '各分组命中率对比'
  if (detail.value.chart_type === 'score_distribution') return '模型分分布对比 — 当前日期 vs 基线'
  return '分布对比 — 当前日期 vs 基线'
})
interface SelectOption {
  value: string
  label: string
}

const trendMetricOptions = computed<SelectOption[]>(() => {
  const objectType = detail.value?.object.object_type
  const objectCode = detail.value?.object.object_code
  if (objectType === 'model_score') return [
    { value: 'mean', label: '均值 μ' },
    { value: 'std', label: '标准差 σ' },
    { value: 'skew', label: 'Skew' },
  ]
  if (objectType === 'rule') {
    if (objectCode === 'approve') return [{ value: 'approval_rate', label: '通过率' }]
    return [{ value: 'hit_rate', label: '命中率' }]
  }
  return [
    { value: 'missing_rate', label: '缺失率' },
  ]
})
const visibleHistoryDimension = computed(() => {
  const tags = [
    sceneFilter.value === 'ALL' ? 'ALL 场景' : sceneFilter.value,
    osFilter.value === 'ALL' ? 'ALL 系统' : osFilter.value,
    appFilter.value === 'ALL' ? 'ALL App' : `App ${normalizeDimValue(appFilter.value)}`,
    channelFilter.value === 'ALL' ? 'ALL 渠道' : channelFilter.value,
    customerGroupFilter.value === 'ALL' ? 'ALL 客群' : customerGroupFilter.value,
  ]
  return tags.join(' / ')
})

function selectedAggregationLevel() {
  if (appFilter.value !== 'ALL' && channelFilter.value !== 'ALL') return 'app_id+channel'
  if (appFilter.value !== 'ALL') return 'app_id'
  return 'ALL'
}

function objectKey(obj: MonitorObject) {
  return `${obj.object_type}/${obj.object_code}`
}

function statusFor(obj: MonitorObject) {
  return objectStatus.value[objectKey(obj)] || 'unknown'
}

function statusClass(status: string | undefined) {
  if (status === 'P0') return 'red'
  if (status === 'P1') return 'yellow'
  if (status === 'normal') return 'green'
  return ''
}

function statusBadgeClass(status: string) {
  if (status === 'P0') return 'b-red'
  if (status === 'P1') return 'b-yellow'
  if (status === 'normal') return 'b-green'
  return 'b-gray'
}

function statusDotClass(status: string) {
  if (status === 'P0') return 'd-red'
  if (status === 'P1') return 'd-yellow'
  if (status === 'normal') return 'd-green'
  return 'd-green'
}

function statusLabel(status: string) {
  if (status === 'P0') return 'P0 异常'
  if (status === 'P1') return 'P1 警告'
  if (status === 'normal') return '正常'
  if (status === 'no_rule') return '无规则'
  if (status === 'pending') return '待评估'
  if (status === 'display_only') return '仅展示'
  if (status === 'unavailable') return '不可计算'
  return '未加载'
}

function objectTypeLabel(type: string) {
  if (type === 'feature') return '特征'
  if (type === 'model_score') return '模型分'
  if (type === 'rule') return '规则'
  return type
}

function formatValue(value: number | null | undefined) {
  if (value === null || value === undefined) return '—'
  return Number.isInteger(value) ? String(value) : Number(value).toFixed(4).replace(/0+$/, '').replace(/\.$/, '')
}

function formatPercent(value: number | null | undefined) {
  if (value === null || value === undefined) return '—'
  const n = Math.abs(value) <= 1 ? value * 100 : value
  return `${formatValue(n)}%`
}

function normalizeDimValue(value: string) {
  return value.replace(/^app_/i, '')
}

function formatThresholdText(raw: string | null | undefined) {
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

function formatDate(dateStr: string) {
  const [y, m, d] = dateStr.split('-').map(Number)
  return new Date(y, m - 1, d)
}

function subtractDays(dateStr: string, days: number): string {
  const d = formatDate(dateStr)
  d.setDate(d.getDate() - days)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function getTrendWindow(endDate: string, granularity: string): string {
  if (granularity === '7d') return subtractDays(endDate, 35)
  if (granularity === '14d') return subtractDays(endDate, 56)
  return subtractDays(endDate, 30)
}

function todayDate() {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
}

function defaultTrendMetric(type: string, objectCode?: string) {
  if (type === 'model_score') return 'mean'
  if (type === 'rule') return objectCode === 'approve' ? 'approval_rate' : 'hit_rate'
  return 'missing_rate'
}

function renderChart() {
  if (!trendChartRef.value || !trendData.value || !hasTrendData.value) {
    if (chart) {
      chart.dispose()
      chart = null
    }
    return
  }
  if (chart) chart.dispose()
  chart = echarts.init(trendChartRef.value)
  const colors = ['#3b6ff0', '#e05c6e', '#d97706', '#059669']
  const label = trendData.value.metric_label || trendMetricOptions.value.find((item) => item.value === trendMetric.value)?.label || trendMetric.value
  const thresholdLines = thresholdSeriesFromApi(trendData.value)
  chart.setOption({
    tooltip: { trigger: 'axis' },
    legend: { top: 0, right: 0, textStyle: { fontSize: 12, color: '#5a6280' } },
    grid: { top: 32, right: 20, bottom: 30, left: 50 },
    xAxis: { type: 'time', axisLabel: { fontSize: 11, color: '#9ca3af' }, splitLine: { show: false } },
    yAxis: { type: 'value', axisLabel: { fontSize: 11, color: '#9ca3af' }, splitLine: { lineStyle: { color: '#e2e6f0' } } },
    series: [
      ...trendData.value.series.map((s, i) => ({
      name: trendData.value?.metric_label || s.metric_code,
      type: 'line',
      data: s.points.map((p) => [p.stat_date, p.value]),
      smooth: true,
      lineStyle: { color: colors[i % colors.length] },
      itemStyle: { color: colors[i % colors.length] },
      showSymbol: false,
    })),
      ...thresholdLines.map((line) => ({
        name: line.name,
        type: 'line',
        data: trendData.value?.series[0]?.points.map((p) => [p.stat_date, line.value]) || [],
        showSymbol: false,
        lineStyle: { color: line.color, type: 'dashed', width: 1 },
      })),
    ],
    title: { text: '', subtext: label, show: false },
  })
}

function renderDistChart() {
  if (!distChartRef.value || !detail.value) return
  const payload = chartPayload(detail.value.distribution)
  if (!payload) {
    if (distChart) {
      distChart.dispose()
      distChart = null
    }
    return
  }
  if (distChart) distChart.dispose()
  distChart = echarts.init(distChartRef.value)
  distChart.setOption({
    tooltip: { trigger: 'axis' },
    legend: { top: 0, right: 0, textStyle: { color: '#5a6280', fontSize: 12 } },
    grid: { top: 30, right: 20, left: 42, bottom: 30 },
    xAxis: { type: 'category', data: payload.xAxis, axisLabel: { color: '#9ca3af', fontSize: 11 } },
    yAxis: { type: 'value', axisLabel: { color: '#9ca3af', fontSize: 11 }, splitLine: { lineStyle: { color: '#e2e6f0' } } },
    series: [
      { name: '基线', type: 'bar', data: payload.baseline, itemStyle: { color: 'rgba(180,190,210,.55)' } },
      { name: '当前', type: 'bar', data: payload.current, itemStyle: { color: 'rgba(59,111,240,.75)' } },
    ],
  })
}

function chartPayload(payload: DistributionPayload | null | undefined): DistributionPayload | null {
  if (payload?.xAxis?.length && payload.current?.length && payload.baseline?.length) return payload
  return null
}

function handleResize() {
  if (chart) chart.resize()
  if (distChart) distChart.resize()
}

const allowedQueryDates = computed(() => dimensions.value?.query_available_dates_1d || [])
const dateInputMin = computed(() => allowedQueryDates.value[0] || dimensions.value?.table_date_range?.min_ds || undefined)
const dateInputMax = computed(() => allowedQueryDates.value[allowedQueryDates.value.length - 1] || dimensions.value?.table_date_range?.max_ds || undefined)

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
  try {
    dimensions.value = await getDimensionOptions(currentCountry.value)
    dateNotice.value = dimensions.value?.coverage_basis === 'feature_missing_rate'
      ? '当前日期仅开放有真实日级查询数据的日期。'
      : ''
    if (dimensions.value?.real_object_catalog_ready === false && dimensions.value.real_object_catalog_message) {
      dateNotice.value = dimensions.value.real_object_catalog_message
    }
    syncStatDateFromDimensions()
  } catch (e) {
    console.error('loadDimensions failed', e)
  }
}

async function loadObjects() {
  const seq = ++objectLoadSeq
  loading.value = true
  try {
    const baseParams = {
      object_type: objectTypeFilter.value || undefined,
      keyword: keyword.value || undefined,
      country: currentCountry.value,
      source: 'clickhouse' as const,
      page_size: OBJECT_PAGE_SIZE,
    }
    const firstPage = await getObjects({ ...baseParams, page: 1 })
    const pageCount = Math.ceil(firstPage.total / firstPage.page_size)
    const allItems = [...firstPage.items]
    for (let page = 2; page <= pageCount; page += 1) {
      const nextPage = await getObjects({ ...baseParams, page })
      allItems.push(...nextPage.items)
    }
    if (seq !== objectLoadSeq) return
    objects.value = allItems
    const targetType = String(route.query.object_type || '')
    const targetCode = String(route.query.object_code || '')
    const initial = chooseInitialObject(targetType, targetCode)
    if (initial) await selectObject(initial)
  } catch (e) {
    if (seq === objectLoadSeq) console.error('loadObjects failed', e)
  } finally {
    if (seq === objectLoadSeq) loading.value = false
  }
}

async function loadTrend() {
  if (!selectedObject.value) return
  const obj = selectedObject.value
  const startDate = getTrendWindow(statDate.value, trendGranularity.value)
  try {
    trendData.value = await getObjectTrend(obj.object_type, obj.object_code, {
      start_date: startDate,
      end_date: statDate.value,
      granularity: trendGranularity.value,
      metric_code: trendMetric.value,
      country: currentCountry.value,
      source: 'clickhouse',
      aggregation_level: selectedAggregationLevel(),
      scene: sceneFilter.value,
      os: osFilter.value,
      app_id: appFilter.value,
      channel: channelFilter.value,
      customer_group: customerGroupFilter.value,
    })
    await nextTick()
    renderChart()
  } catch (e) {
    trendData.value = { granularity: trendGranularity.value, series: [] }
    console.error('loadTrend failed', e)
  }
}

async function loadAlerts() {
  if (!selectedObject.value) return
  const obj = selectedObject.value
  try {
    const res = await getObjectAlerts(obj.object_type, obj.object_code, {
      end_date: statDate.value,
      granularity: '1d',
      country: currentCountry.value,
      source: 'clickhouse',
      page_size: 20,
    })
    alertHistory.value = res.items
  } catch (e) {
    alertHistory.value = []
    console.error('loadAlerts failed', e)
  }
}

async function selectObject(obj: MonitorObject) {
  selectedObject.value = obj
  detailLoading.value = true
  metricsOpen.value = false
  try {
    detail.value = await getObjectDetail(obj.object_type, obj.object_code, {
      stat_date: statDate.value,
      granularity: '1d',
      country: currentCountry.value,
      source: 'clickhouse',
      aggregation_level: selectedAggregationLevel(),
      scene: sceneFilter.value,
      os: osFilter.value,
      customer_group: customerGroupFilter.value,
      app_id: appFilter.value,
      channel: channelFilter.value,
    })
    detail.value.object = {
      ...detail.value.object,
      clickhouse_column_exists: obj.clickhouse_column_exists,
      query_unavailable_reason: obj.query_unavailable_reason,
    }
    if (detail.value.effective_stat_date && detail.value.effective_stat_date !== statDate.value) {
      statDate.value = detail.value.effective_stat_date
    }
    dateNotice.value = detail.value.query_unavailable_reason || dateNotice.value
    trendMetric.value = defaultTrendMetric(detail.value.object.object_type, detail.value.object.object_code)
    objectStatus.value = { ...objectStatus.value, [objectKey(obj)]: detail.value.latest_status }
    await Promise.all([loadTrend(), loadAlerts()])
    detailLoading.value = false
    await nextTick()
    renderChart()
    renderDistChart()
  } catch (e) {
    detail.value = null
    console.error('loadObjectDetail failed', e)
    detailLoading.value = false
  } finally {
    detailLoading.value = false
  }
}

async function handleStatDateChange() {
  const next = nearestAllowedDate(statDate.value)
  if (next !== statDate.value) {
    dateNotice.value = `所选日期 ${statDate.value} 暂无真实日级查询数据，已回退到最近可用日期 ${next}。`
    statDate.value = next
  } else if (dimensions.value?.coverage_basis === 'feature_missing_rate') {
    dateNotice.value = '当前日期仅开放有真实日级查询数据的日期。'
  }
  await refreshSelectedDetail()
}

async function refreshSelectedDetail() {
  if (selectedObject.value) await selectObject(selectedObject.value)
}

function setGranularity(g: string) {
  trendGranularity.value = g
  loadTrend()
}

function setQuickStatus(status: string) {
  quickStatus.value = status
}

function reloadObjects() {
  selectedObject.value = null
  detail.value = null
  objectStatus.value = {}
  loadObjects()
}

function chooseInitialObject(targetType: string, targetCode: string) {
  return objects.value.find((obj) => obj.object_type === targetType && obj.object_code === targetCode)
    || objects.value[0]
    || null
}

function firstMetricValue(codes: string[]) {
  if (!detail.value) return null
  const kpi = detail.value.kpi_cards.find((card) => codes.includes(card.metric_code))
  if (kpi) return kpi.value
  const metric = detail.value.latest_metrics.find((item) => codes.includes(item.metric_code))
  return metric?.current_value ?? null
}

function firstMetricStatus(codes: string[]) {
  if (!detail.value) return 'normal'
  const kpi = detail.value.kpi_cards.find((card) => codes.includes(card.metric_code))
  if (kpi) return kpi.status
  const metric = detail.value.latest_metrics.find((item) => codes.includes(item.metric_code))
  return metric?.level || 'normal'
}

function formatWindowInfo(windowInfo: KpiCard['window_info']) {
  const current = windowInfo?.current_window
  const baseline = windowInfo?.baseline_window
  if (!current?.start || !current?.end || !baseline?.start || !baseline?.end) return ''
  return `当前 ${current.start}~${current.end}；基线 ${baseline.start}~${baseline.end}`
}

function buildQueryKpiCards(objectDetail: ObjectDetailResponse) {
  if (objectDetail.kpi_cards?.length) {
    return objectDetail.kpi_cards.map((card: KpiCard) => ({
      label: card.label,
      value: card.display_value || formatValue(card.value),
      status: card.status || 'normal',
      sub: formatWindowInfo(card.window_info) || card.delta_display || card.threshold_text || '',
    }))
  }
  const type = objectDetail.object.object_type
  if (type === 'rule') {
    return [
      { label: '命中率', value: formatPercent(firstMetricValue(['hit_rate', 'hitRate'])), status: firstMetricStatus(['hit_rate', 'hitRate']), sub: '配置基线：近30天' },
      { label: '命中笔数', value: formatValue(firstMetricValue(['hit_count', 'hitCount'])), status: firstMetricStatus(['hit_count', 'hitCount']), sub: '当前查询口径' },
    ]
  }
  if (type === 'model_score') {
    const rows = [
      ['auc_baseline_drop', 'AUC较基准'], ['auc', 'AUC'], ['z_score_drift', 'Z-Score Drift'], ['top10_lift', 'Lift'], ['psi', 'PSI'], ['ks', 'KS'], ['mean', '均值 μ'], ['std', '标准差 σ'], ['skew', 'Skew'],
    ]
    return rows.map(([code, label]) => ({ label, value: formatValue(firstMetricValue([code])), status: firstMetricStatus([code]), sub: '' }))
  }
  const rows = [
    { codes: ['psi'], label: 'PSI', formatter: formatValue },
    { codes: ['psi_std_4w'], label: 'PSI波动率', formatter: formatValue },
    { codes: ['missing_rate', 'missingRate'], label: '缺失率', formatter: formatPercent },
    { codes: ['missing_rate_std_4w'], label: '缺失率波动率', formatter: formatValue },
    { codes: ['new_cate_ratio'], label: '新类别监控', formatter: formatPercent },
    { codes: ['lift_deviation'], label: '风险对比', formatter: formatValue },
    { codes: ['vif'], label: 'VIF', formatter: formatValue },
  ]
  return rows.map((row) => ({ label: row.label, value: row.formatter(firstMetricValue(row.codes)), status: firstMetricStatus(row.codes), sub: '' }))
}

function thresholdSeriesFromApi(data: ObjectTrendResponse) {
  const rows = []
  if (data.p1Threshold !== null && data.p1Threshold !== undefined) {
    rows.push({ name: 'P1阈值', value: data.p1Threshold, color: 'rgba(217,119,6,.65)' })
  }
  if (data.p0Threshold !== null && data.p0Threshold !== undefined) {
    rows.push({ name: 'P0阈值', value: data.p0Threshold, color: 'rgba(224,92,110,.65)' })
  }
  return rows
}

function onKeywordChange() {
  if (keywordTimer) clearTimeout(keywordTimer)
  keywordTimer = setTimeout(reloadObjects, 300)
}

watch(currentCountry, async () => {
  selectedObject.value = null
  detail.value = null
  await loadDimensions()
  await loadObjects()
})

onMounted(async () => {
  window.addEventListener('resize', handleResize)
  await loadAvailableCountries()
  await loadDimensions()
  await loadObjects()
})

onUnmounted(() => {
  window.removeEventListener('resize', handleResize)
  if (chart) {
    chart.dispose()
    chart = null
  }
  if (distChart) {
    distChart.dispose()
    distChart = null
  }
})
</script>

<style scoped>
.detail-subnote {
  margin-top: 3px;
  font-size: 12px;
  color: #d97706;
}

.date-display-label {
  font-size: 12px;
  color: #5a6280;
  margin-bottom: 4px;
}

.date-input {
  background: transparent;
  border: 0;
  color: inherit;
  font: inherit;
  outline: none;
}

.type-tab,
.seg-tab {
  font-family: inherit;
}
</style>
