<template>
  <div class="page">
    <div class="kpi-row">
      <div class="kpi-card">
        <div class="kpi-label">监控目标</div>
        <div class="kpi-value">{{ summary.total_objects }}</div>
        <div class="kpi-foot">
          特征 {{ summary.by_object_type.feature || 0 }} · 模型 {{ summary.by_object_type.model_score || 0 }} · 规则 {{ summary.by_object_type.rule || 0 }}
        </div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">异常（P0）</div>
        <div class="kpi-value red">{{ summary.p0_count }}</div>
        <div class="kpi-foot">当前待处理</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">警告（P1）</div>
        <div class="kpi-value yellow">{{ summary.p1_count }}</div>
        <div class="kpi-foot">需关注观察</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">正常</div>
        <div class="kpi-value green">{{ normalCount }}</div>
        <div class="kpi-foot">总预警 {{ total }} 条</div>
      </div>
    </div>

    <div class="date-bar">
      <span class="date-bar-label">查询日期</span>
      <label class="cal-trigger">
        <span>📅</span>
        <input v-model="statDate" type="date" class="date-input" @change="loadCenter" />
        <span class="mode-badge single">{{ granularity }}</span>
      </label>
      <div class="date-info">对比基准：<b>配置基线（近30天）</b></div>
      <span class="ts">更新于 {{ statDate }} 06:00</span>
      <button class="link-btn" :disabled="evalLoading" @click="triggerEvaluate">
        {{ evalLoading ? '评估中...' : '重新评估' }}
      </button>
    </div>

    <div class="main-layout">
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
              全部 <span style="color:#9ca3af">{{ total }}</span>
            </button>
            <button class="type-tab" :class="{ active: objectTypeFilter === 'feature' }" @click="setObjectType('feature')">
              特征 <span style="color:#9ca3af">{{ typeCount('feature') }}</span>
            </button>
            <button class="type-tab" :class="{ active: objectTypeFilter === 'model_score' }" @click="setObjectType('model_score')">
              模型分 <span style="color:#9ca3af">{{ typeCount('model_score') }}</span>
            </button>
            <button class="type-tab" :class="{ active: objectTypeFilter === 'rule' }" @click="setObjectType('rule')">
              规则 <span style="color:#9ca3af">{{ typeCount('rule') }}</span>
            </button>
          </div>
        </div>

        <div class="target-list">
          <div v-if="loading" class="q-list-empty">加载中...</div>
          <div v-else-if="items.length === 0" class="q-list-empty">
            暂无预警。若刚初始化数据库，请点击右侧“重新评估”生成 alert_event。
          </div>
          <template v-else>
            <template v-for="group in alertGroups" :key="group.level">
              <div v-if="group.items.length" class="tg-label" :data-lv="groupTone(group.level)">
                {{ levelSectionText(group.level) }}
              </div>
              <div
                v-for="item in group.items"
                :key="item.event_id"
                class="tg-group"
                :data-type="item.object_type"
                :data-severity="groupTone(item.level)"
              >
                <div class="tg-group-hd">
                  <div class="dot" :class="levelDotClass(item.level)"></div>
                  <div>
                    <div class="tg-group-name">{{ item.object_name || item.object_code }}</div>
                    <div class="tg-group-type">{{ objectTypeLabel(item.object_type) }} · {{ item.metric_code }}</div>
                  </div>
                </div>
                <div
                  class="tg-sub"
                  :class="{ active: selectedEventId === item.event_id }"
                  @click="selectAlert(item)"
                >
                  <div class="dim-tags">
                    <span
                      v-for="tag in dimensionTags(item)"
                      :key="tag"
                      class="dtag"
                      :class="{ hl: selectedEventId === item.event_id, agg: item.aggregation_level !== 'ALL' }"
                    >{{ tag }}</span>
                    <span v-if="hasCollapsedDimensions(item)" class="dtag agg">存在异常维度</span>
                  </div>
                  <div class="sub-metric" :class="groupTone(item.level)">{{ formatValue(item.current_value) }}</div>
                </div>
              </div>
            </template>
          </template>
        </div>
      </div>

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
            <span class="badge b-gray">{{ objectTypeLabel(detail.event.object_type) }} · {{ detail.event.metric_code }}</span>
            <span class="badge b-gray">{{ detail.event.aggregation_level }}</span>
            <button class="link-btn" @click="goToQuery(detail.event.object_type, detail.event.object_code)">
              深入查询分析
            </button>
          </div>

          <div class="context-bar">
            <span class="context-label">当前异常维度</span>
            <span v-for="tag in eventDimensionTags(detail.event.dimensions)" :key="tag" class="context-pill emph">{{ tag }}</span>
            <span class="context-helper">配置基线：近30天</span>
          </div>

          <div v-if="detail.event.object_type === 'rule'" class="rule-cards">
            <div v-for="card in alertKpiCards" :key="card.label" class="rule-card">
              <div class="rule-card-label">{{ card.label }}</div>
                <div class="rule-card-val" :class="statusTone(card.status)">{{ card.value }}</div>
                <div v-if="card.sub" class="rule-card-sub">{{ card.sub }}</div>
            </div>
          </div>
          <div v-else class="summary-row" :class="{ 'feature-kpi-row': detail.event.object_type === 'feature', 'model-kpi-row': detail.event.object_type === 'model_score' }">
            <div v-for="card in alertKpiCards" :key="card.label" class="sum-card">
              <div class="sum-label">{{ card.label }}</div>
              <div class="sum-val" :class="statusTone(card.status)">{{ card.value }}</div>
              <div v-if="card.sub" class="sum-sub">{{ card.sub }}</div>
            </div>
          </div>

          <div v-if="reasonDisplay" class="alert-banner">
            <span>⚠</span>
            {{ reasonDisplay }}
          </div>

          <div v-if="detail.event.threshold_text || detail.matched_rule" class="context-bar">
            <span class="context-label">阈值说明</span>
            <span class="context-pill emph">{{ thresholdDisplay || '—' }}</span>
            <template v-if="detail.matched_rule">
              <span class="context-label">命中规则</span>
              <span class="context-pill">{{ detail.matched_rule.rule_name }}</span>
              <span class="context-pill">{{ directionLabel(detail.matched_rule.direction) }}</span>
              <span class="context-pill">{{ detail.matched_rule.aggregation_hierarchy }}</span>
            </template>
          </div>

          <div v-if="detail.event.independent_child_note" class="alert-banner" style="background:rgba(217,119,6,.05);border-color:rgba(217,119,6,.25);color:#d97706">
            <span>⚠</span>
            {{ detail.event.independent_child_note }}
          </div>

          <div class="chart-panel">
            <div class="chart-ph">
              <span class="chart-title">{{ alertChartTitle }}</span>
              <div class="chart-legend">
                <span><span class="ld" style="background:rgba(59,111,240,.8)"></span>当前</span>
                <span><span class="ld" style="background:rgba(160,172,200,.5)"></span>基线</span>
              </div>
            </div>
            <div ref="alertChartRef" style="width:100%;height:220px"></div>
          </div>

          <div class="expander" v-if="children.length > 0 || hasChildrenLoaded">
            <div class="exp-hd" @click="toggleChildren">
              子级预警 ({{ children.length }})
              <span class="exp-chevron" :style="{ transform: childrenOpen ? 'rotate(180deg)' : '' }">⌄</span>
            </div>
            <div class="exp-body" :class="{ open: childrenOpen }">
              <div v-if="!children.length" class="q-list-empty">暂无子级预警</div>
              <div v-else class="mini-table">
                <div class="mini-row hd"><span>指标</span><span>等级</span><span>当前值</span><span>原因</span></div>
                <div v-for="child in children" :key="child.event_id" class="mini-row">
                  <span>{{ child.object_code }} · {{ child.metric_code }}</span>
                  <span :class="statusTone(child.level)">{{ child.level }}</span>
                  <span>{{ formatValue(child.current_value) }}</span>
                  <span>{{ cleanReason(child.reason_text) || child.aggregation_level }}</span>
                </div>
              </div>
            </div>
          </div>

          <div class="expander" v-if="detail.history?.length">
            <div class="exp-hd">
              历史预警记录 ({{ detail.history.length }})
            </div>
            <div class="exp-body open">
              <div class="mini-table">
                <div class="mini-row hd"><span>日期</span><span>等级</span><span>指标</span><span>原因</span></div>
                <div v-for="item in detail.history" :key="item.event_id" class="mini-row">
                  <span>{{ item.stat_date }}</span>
                  <span :class="statusTone(item.level)">{{ item.level }}</span>
                  <span>{{ item.metric_display || `${item.metric_code} ${formatValue(item.current_value)}` }}</span>
                  <span>{{ cleanReason(item.reason_text) || '—' }}</span>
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
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { getAlertCenter, getAlertChildren, getAlertDetail } from '../api/alerts'
import type { AlertCenterItem, AlertCenterSummary, AlertDetailResponse, AlertDimensions, ChildAlertItem, DistributionPayload, KpiCard } from '../api/types'

const SEED_DATE = '2025-05-07'
const CURRENT_COUNTRY = 'NG'

const router = useRouter()
const statDate = ref(SEED_DATE)
const granularity = ref('1d')
const loading = ref(false)
const detailLoading = ref(false)
const keyword = ref('')
const objectTypeFilter = ref('')
const items = ref<AlertCenterItem[]>([])
const summary = ref<AlertCenterSummary>({ p0_count: 0, p1_count: 0, total_objects: 0, by_object_type: {} })
const total = ref(0)
const selectedEventId = ref<number | null>(null)
const detail = ref<AlertDetailResponse | null>(null)
const children = ref<ChildAlertItem[]>([])
const childrenOpen = ref(false)
const hasChildrenLoaded = ref(false)
const loadError = ref<string | null>(null)
const evalLoading = ref(false)
const alertChartRef = ref<HTMLDivElement | null>(null)
let alertChart: echarts.ECharts | null = null

let keywordTimer: ReturnType<typeof setTimeout> | null = null

const normalCount = computed(() => Math.max(0, summary.value.total_objects - summary.value.p0_count - summary.value.p1_count))
const alertGroups = computed(() => [
  { level: 'P0', items: items.value.filter((item) => item.level === 'P0') },
  { level: 'P1', items: items.value.filter((item) => item.level === 'P1') },
  { level: 'other', items: items.value.filter((item) => item.level !== 'P0' && item.level !== 'P1') },
])
const thresholdDisplay = computed(() => detail.value ? formatThresholdText(detail.value.event.threshold_text, detail.value.matched_rule) : '')
const reasonDisplay = computed(() => detail.value ? formatReasonText(detail.value) : '')
const alertKpiCards = computed(() => detail.value ? buildAlertKpiCards(detail.value) : [])
const alertChartTitle = computed(() => {
  const chartType = detail.value?.chart_type
  if (chartType === 'group_compare') return '各分组命中率对比'
  if (chartType === 'score_distribution') return '模型分分布对比 — 当前日期 vs 基线'
  return '分布对比 — 当前日期 vs 基线'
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
  if (level === 'P0') return '异常'
  if (level === 'P1') return '警告'
  return '其他'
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

function eventDimensionTags(dimensions: AlertDimensions) {
  const labels: string[] = []
  labels.push(dimensions.app_id === 'ALL' ? 'ALL App' : `App ${normalizeDimValue(dimensions.app_id)}`)
  labels.push(dimensions.channel === 'ALL' ? 'ALL 渠道' : dimensions.channel)
  labels.push(dimensions.customer_group === 'ALL' ? 'ALL 客群' : dimensions.customer_group)
  if (dimensions.scene && dimensions.scene !== 'ALL') labels.push(dimensions.scene)
  if (dimensions.os && dimensions.os !== 'ALL') labels.push(dimensions.os)
  return labels
}

function dimensionTags(item: AlertCenterItem) {
  return eventDimensionTags(item.dimensions)
}

function hasCollapsedDimensions(item: AlertCenterItem) {
  const dims = item.dimensions
  return item.has_children && dims.app_id === 'ALL' && dims.channel === 'ALL' && dims.customer_group === 'ALL'
}

function normalizeDimValue(value: string) {
  return value.replace(/^app_/i, '')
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

function formatThresholdText(raw: string | null | undefined, rule: AlertDetailResponse['matched_rule']) {
  if (rule) {
    const p1 = formatValue(rule.p1_threshold)
    const p0 = formatValue(rule.p0_threshold)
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
  const threshold = thresholdDisplay.value
  const ruleName = alertDetail.matched_rule?.rule_name
  if (threshold && ev.current_value !== null && ev.current_value !== undefined) {
    return `${levelBadgeText(ev.level)}：${ev.metric_code.toUpperCase()} 当前值 ${formatValue(ev.current_value)} 已触发预警，${threshold}。${ruleName ? `命中${ruleName}。` : ''}`
  }
  return cleanReason(ev.reason_text)
}

function cardStatus(status: string | undefined) {
  return status || 'normal'
}

function metricValue(alertDetail: AlertDetailResponse, code: string) {
  const ev = alertDetail.event
  if (ev.metric_code === code) return ev.current_value
  const card = alertDetail.kpi_cards?.find((item) => item.metric_code === code || item.label.toLowerCase() === code.toLowerCase())
  return card?.value
}

function buildAlertKpiCards(alertDetail: AlertDetailResponse) {
  if (alertDetail.kpi_cards?.length) {
    return alertDetail.kpi_cards.map((card: KpiCard) => ({
      label: card.label,
      value: card.display_value || formatValue(card.value),
      status: cardStatus(card.status),
      sub: card.delta_display || card.threshold_text || '',
    }))
  }
  const ev = alertDetail.event
  const threshold = thresholdDisplay.value
  if (ev.object_type === 'rule') {
    return [
      {
        label: '命中率',
        value: ev.metric_code.includes('rate') ? formatPercent(ev.current_value) : formatValue(ev.current_value),
        status: ev.level,
        sub: threshold || '',
      },
      {
        label: '命中笔数',
        value: ev.metric_code.includes('count') ? formatValue(ev.current_value) : '—',
        status: ev.level,
        sub: ev.baseline_value !== null && ev.baseline_value !== undefined ? `基线：${formatValue(ev.baseline_value)}` : '',
      },
    ]
  }
  if (ev.object_type === 'model_score') {
    const codes = ['auc', 'ks', 'lift', 'psi', 'mean', 'std', 'skew']
    const labels: Record<string, string> = { mean: '均值 μ', std: '标准差 σ', skew: 'Skew', auc: 'AUC', ks: 'KS', lift: 'Lift', psi: 'PSI' }
    return codes.map((code) => {
      const value = metricValue(alertDetail, code)
      return { label: labels[code], value: formatValue(value), status: ev.metric_code === code ? ev.level : 'normal', sub: ev.metric_code === code ? threshold : '' }
    })
  }
  const rows = [
    { code: 'missing_rate', label: '缺失率', formatter: formatPercent },
    { code: 'psi', label: 'PSI', formatter: formatValue },
    { code: 'vif', label: 'VIF', formatter: formatValue },
  ]
  return rows.map((row) => {
    const value = metricValue(alertDetail, row.code)
    return {
      label: row.label,
      value: row.formatter(value),
      status: ev.metric_code === row.code ? ev.level : 'normal',
      sub: ev.metric_code === row.code ? threshold : '',
    }
  })
}

function renderAlertChart() {
  if (!alertChartRef.value || !detail.value) return
  if (alertChart) alertChart.dispose()
  alertChart = echarts.init(alertChartRef.value)
  const payload = chartPayload(detail.value.distribution, detail.value.chart_type)
  alertChart.setOption({
    tooltip: { trigger: 'axis' },
    legend: { top: 0, right: 0, textStyle: { color: '#5a6280', fontSize: 12 } },
    grid: { left: 42, right: 20, top: 30, bottom: 28 },
    xAxis: { type: 'category', data: payload.xAxis, axisLabel: { color: '#9ca3af', fontSize: 11 }, splitLine: { show: false } },
    yAxis: { type: 'value', axisLabel: { color: '#9ca3af', fontSize: 11 }, splitLine: { lineStyle: { color: '#e2e6f0' } } },
    series: [
      { name: '基线', type: 'bar', data: payload.baseline, itemStyle: { color: 'rgba(180,190,210,.55)' }, barGap: '-20%' },
      { name: '当前', type: 'bar', data: payload.current, itemStyle: { color: 'rgba(59,111,240,.75)' } },
    ],
  })
}

function chartPayload(payload: DistributionPayload | null | undefined, chartType?: string | null): DistributionPayload {
  if (payload?.xAxis?.length && payload.current?.length && payload.baseline?.length) return payload
  if (chartType === 'group_compare') {
    return { xAxis: ['G1', 'G2', 'G3', 'G4'], baseline: [6.5, 8.0, 4.2, 9.5], current: [24.0, 38.0, 15.1, 41.0], unit: '%' }
  }
  if (chartType === 'score_distribution') {
    return { xAxis: ['300-350', '350-400', '400-450', '450-500', '500-550', '550-600', '600-650', '650-700', '700-750'], baseline: [1.0, 2.5, 5.8, 9.6, 16.0, 22.5, 20.0, 14.0, 8.6], current: [1.5, 3.2, 7.1, 12.3, 18.0, 24.0, 18.5, 10.2, 5.2], unit: '%' }
  }
  return { xAxis: ['460', '490', '515', '535', '550', '562', '572', '582', '591', '600', '609', '618', '628', '640', '654', '668', '685', '705', '730', '760'], current: [0.5, 0.8, 1.0, 1.9, 3.3, 4.9, 6.2, 7.4, 7.9, 8.2, 8.4, 8.1, 7.6, 7.0, 6.2, 5.4, 4.5, 3.6, 2.8, 2.1], baseline: [0.6, 0.9, 1.5, 2.8, 4.5, 5.8, 7.2, 7.8, 8.1, 8.4, 8.0, 7.2, 6.5, 5.6, 4.8, 3.9, 3.1, 2.3, 1.6, 1.0], unit: '%' }
}

function handleResize() {
  if (alertChart) alertChart.resize()
}

async function loadCenter() {
  loadError.value = null
  loading.value = true
  try {
    const res = await getAlertCenter({
      stat_date: statDate.value,
      granularity: granularity.value,
      object_type: objectTypeFilter.value || undefined,
      country: CURRENT_COUNTRY,
      keyword: keyword.value || undefined,
      page: 1,
      page_size: 100,
    })
    summary.value = res.summary
    total.value = res.total
    items.value = res.items
    if (items.value.length && !selectedEventId.value) {
      await selectAlert(items.value[0])
    } else if (!items.value.length) {
      selectedEventId.value = null
      detail.value = null
      children.value = []
      hasChildrenLoaded.value = false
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
  childrenOpen.value = false
  hasChildrenLoaded.value = false
  children.value = []
  detail.value = null
  try {
    detail.value = await getAlertDetail(item.event_id)
    const childRes = await getAlertChildren(item.event_id)
    children.value = childRes.children
    hasChildrenLoaded.value = true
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

async function triggerEvaluate() {
  evalLoading.value = true
  try {
    const { triggerEvaluateRun } = await import('../api/dimensions')
    await triggerEvaluateRun(statDate.value, granularity.value)
    selectedEventId.value = null
    await loadCenter()
  } catch (e: unknown) {
    loadError.value = e instanceof Error ? e.message : String(e)
  } finally {
    evalLoading.value = false
  }
}

function toggleChildren() {
  childrenOpen.value = !childrenOpen.value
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

function goToQuery(objectType: string, objectCode: string) {
  router.push({ path: '/query', query: { object_type: objectType, object_code: objectCode } })
}

onMounted(() => {
  window.addEventListener('resize', handleResize)
  loadCenter()
})

onUnmounted(() => {
  window.removeEventListener('resize', handleResize)
  if (alertChart) {
    alertChart.dispose()
    alertChart = null
  }
})
</script>

<style scoped>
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
</style>
