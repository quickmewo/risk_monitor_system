<template>
  <div class="page rules-page">
    <div class="rule-toolbar">
      <div class="rule-toolbar-main">
        <div class="filter-group">
          <span class="filter-label">关键词</span>
          <div class="search-row rule-search">
            <span>🔎</span>
            <input v-model="keyword" type="text" placeholder="规则代码 / 名称" @input="onKeywordChange" />
          </div>
        </div>
        <div class="filter-group">
          <span class="filter-label">对象类型</span>
          <select v-model="objectTypeFilter" class="sel" @change="handleObjectTypeFilterChange">
            <option value="">全部</option>
            <option value="feature">特征</option>
            <option value="model_score">模型分</option>
            <option value="rule">规则</option>
          </select>
        </div>
        <div class="filter-group">
          <span class="filter-label">规则等级</span>
          <select v-model="ruleLevelFilter" class="sel" @change="loadRules">
            <option value="">全部</option>
            <option value="global">global</option>
            <option value="country">country</option>
            <option value="object">object</option>
          </select>
        </div>
        <div class="filter-group">
          <span class="filter-label">状态</span>
          <select v-model="ruleStatusFilter" class="sel" @change="loadRules">
            <option value="">全部</option>
            <option value="active">active</option>
            <option value="draft">draft</option>
            <option value="disabled">disabled</option>
          </select>
        </div>
      </div>
      <div class="rule-toolbar-side">
        <div class="toolbar-summary">
          <div class="toolbar-summary-label">当前国家</div>
          <div class="toolbar-summary-value">{{ currentCountry }}</div>
        </div>
        <div class="toolbar-summary">
          <div class="toolbar-summary-label">规则数量</div>
          <div class="toolbar-summary-value">{{ rules.length }}</div>
        </div>
        <button class="link-btn primary-btn" @click="startCreate">新建规则</button>
      </div>
    </div>

    <div class="rules-workspace">
      <aside class="rules-list-panel">
        <div class="panel-hd compact-panel-hd">
          <span>规则列表</span>
          <span class="q-toolbar-mini">{{ loading ? '加载中…' : `${rules.length} 条` }}</span>
        </div>
        <div class="rules-list-body">
          <div v-if="loading" class="q-list-empty">加载中...</div>
          <div v-else-if="rules.length === 0" class="q-list-empty">无匹配规则</div>
          <button
            v-for="rule in rules"
            v-else
            :key="rule.rule_id"
            type="button"
            class="rule-list-item"
            :class="{ active: selectedRule?.rule_id === rule.rule_id }"
            @click="selectRule(rule)"
          >
            <div class="rule-list-item-head">
              <div class="rule-list-title-wrap">
                <div class="rule-list-title">{{ rule.rule_name }}</div>
                <div class="rule-list-sub">{{ rule.rule_code }}</div>
              </div>
              <div class="rule-list-badges">
                <span class="q-status" :class="statusBadgeClass(rule.rule_status)">{{ rule.rule_status }}</span>
                <span class="q-status" :class="levelBadgeClass(rule.rule_level)">{{ rule.rule_level }}</span>
              </div>
            </div>
            <div class="rule-list-meta">
              <span class="context-pill">{{ rule.object_type }}</span>
              <span class="context-pill">{{ rule.object_code }}</span>
              <span class="context-pill emph">{{ rule.metric_code }}</span>
            </div>
            <div class="rule-list-desc">
              <span>{{ rule.direction }}</span>
              <span>·</span>
              <span>P1 {{ formatThreshold(rule.p1_threshold) }}</span>
              <span>·</span>
              <span>P0 {{ formatThreshold(rule.p0_threshold) }}</span>
            </div>
            <div class="rule-list-foot">
              <span>{{ rule.country }}</span>
              <span>{{ formatScopePreview(rule) }}</span>
            </div>
          </button>
        </div>
      </aside>

      <section class="rules-detail-panel">
        <div class="detail-header-card">
          <div>
            <div class="detail-header-kicker">规则配置</div>
            <div class="detail-header-title">
              {{ editorMode === 'create' ? '新建规则' : editorMode === 'edit' ? '编辑规则' : selectedRule?.rule_name || '请选择一条规则' }}
            </div>
            <div class="detail-header-sub">
              {{ editorMode === 'view' ? '先查看规则摘要，再决定是否编辑。' : '仅在编辑态展示表单，减少首屏拥挤感。' }}
            </div>
          </div>
          <div class="detail-header-actions">
            <template v-if="editorMode === 'view' && selectedRule">
              <button class="link-btn primary-btn" @click="startEdit">编辑</button>
              <button class="link-btn" @click="cloneSelected">克隆</button>
              <button class="link-btn" @click="toggleSelectedStatus">
                {{ selectedRule.rule_status === 'active' ? '停用' : '启用' }}
              </button>
            </template>
            <template v-else>
              <button class="link-btn primary-btn" @click="saveRule">保存</button>
              <button class="link-btn" @click="validateCurrentRule">校验</button>
              <button class="link-btn ghost-btn" @click="cancelEdit">取消</button>
            </template>
          </div>
        </div>

        <div v-if="feedbackMessage" class="alert-banner" :class="feedbackKind === 'error' ? 'error-banner' : 'success-banner'">
          {{ feedbackMessage }}
        </div>
        <div v-if="validationWarnings.length" class="alert-banner warning-banner">
          <div v-for="warning in validationWarnings" :key="warning">{{ warning }}</div>
        </div>
        <div v-if="validationErrors.length" class="alert-banner error-banner">
          <div v-for="error in validationErrors" :key="error">{{ error }}</div>
        </div>

        <template v-if="editorMode === 'view' && selectedRule">
          <div class="context-bar detail-context-bar">
            <span class="context-label">当前摘要</span>
            <span class="context-pill emph">{{ selectedRule.object_type }}</span>
            <span class="context-pill">{{ selectedRule.object_code }}</span>
            <span class="context-pill">{{ selectedRule.metric_code }}</span>
            <span class="context-pill">{{ selectedRule.country }}</span>
            <span class="context-pill">v{{ selectedRule.version || 1 }}</span>
            <span class="context-pill">{{ selectedRule.updated_at || '—' }}</span>
          </div>

          <div class="summary-card-grid">
            <div class="summary-card-block">
              <div class="summary-block-title">阈值信息</div>
              <div class="info-grid summary-info-grid">
                <div class="info-card">
                  <div class="info-label">P1 阈值</div>
                  <div class="info-val yellow">{{ formatThreshold(selectedRule.p1_threshold) }}</div>
                </div>
                <div class="info-card">
                  <div class="info-label">P0 阈值</div>
                  <div class="info-val red">{{ formatThreshold(selectedRule.p0_threshold) }}</div>
                </div>
                <div class="info-card">
                  <div class="info-label">阈值单位</div>
                  <div class="info-val">{{ selectedRule.threshold_unit || '—' }}</div>
                </div>
              </div>
            </div>

            <div class="summary-card-block">
              <div class="summary-block-title">触发逻辑</div>
              <div class="info-grid summary-info-grid">
                <div class="info-card">
                  <div class="info-label">direction</div>
                  <div class="info-val">{{ selectedRule.direction }}</div>
                </div>
                <div class="info-card">
                  <div class="info-label">compare_type</div>
                  <div class="info-val">{{ selectedRule.compare_type }}</div>
                </div>
                <div class="info-card">
                  <div class="info-label">baseline_type</div>
                  <div class="info-val">{{ selectedRule.baseline_type }}</div>
                </div>
              </div>
            </div>

            <div class="summary-card-block summary-card-block-wide">
              <div class="summary-block-title">生效范围</div>
              <div class="scope-chip-row">
                <span class="context-pill emph">{{ selectedRule.rule_level }}</span>
                <span class="context-pill">{{ selectedRule.aggregation_hierarchy || 'ALL' }}</span>
                <span class="context-pill">{{ selectedRule.analysis_scope_dimensions || 'scope: ALL' }}</span>
                <span class="context-pill">{{ selectedRule.analysis_scope_expr || 'expr: ALL' }}</span>
                <span class="context-pill">{{ selectedRule.locate_dimensions || 'locate: app_id,channel' }}</span>
              </div>
            </div>

            <div v-if="selectedRule.remark" class="summary-card-block summary-card-block-wide">
              <div class="summary-block-title">备注</div>
              <div class="remark-card">
                {{ selectedRule.remark }}
              </div>
            </div>
          </div>
        </template>

        <template v-else>
          <div class="expander section-expander">
            <div class="exp-hd">基础信息</div>
            <div class="exp-body open">
              <div class="editor-grid compact-editor-grid">
                <label class="form-item">
                  <span>规则代码</span>
                  <input v-model="form.rule_code" class="sel" type="text" />
                </label>
                <label class="form-item">
                  <span>规则名称</span>
                  <input v-model="form.rule_name" class="sel" type="text" />
                </label>
                <label class="form-item">
                  <span>规则等级</span>
                  <select v-model="form.rule_level" class="sel" @change="syncRuleLevelDefaults">
                    <option value="global">global</option>
                    <option value="country">country</option>
                    <option value="object">object</option>
                  </select>
                </label>
                <label class="form-item">
                  <span>状态</span>
                  <select v-model="form.rule_status" class="sel">
                    <option value="draft">draft</option>
                    <option value="active">active</option>
                    <option value="disabled">disabled</option>
                  </select>
                </label>
                <label class="form-item">
                  <span>alert_enabled</span>
                  <select v-model.number="form.alert_enabled" class="sel">
                    <option :value="1">1</option>
                    <option :value="0">0</option>
                  </select>
                </label>
              </div>
            </div>
          </div>

          <div class="expander section-expander">
            <div class="exp-hd">目标对象</div>
            <div class="exp-body open">
              <div class="editor-grid compact-editor-grid">
                <label class="form-item">
                  <span>对象类型</span>
                  <select v-model="form.object_type" class="sel" @change="handleFormObjectTypeChange">
                    <option value="feature">feature</option>
                    <option value="model_score">model_score</option>
                    <option value="rule">rule</option>
                  </select>
                </label>
                <label class="form-item">
                  <span>对象</span>
                  <select v-model="form.object_code" class="sel" :disabled="form.rule_level !== 'object'">
                    <option value="ALL">ALL</option>
                    <option v-for="item in formObjectOptions" :key="item.object_code" :value="item.object_code">
                      {{ item.object_code }}
                    </option>
                  </select>
                </label>
                <label class="form-item">
                  <span>指标</span>
                  <select v-model="form.metric_code" class="sel">
                    <option value="">请选择</option>
                    <option v-for="metric in formMetricOptions" :key="metric" :value="metric">{{ metric }}</option>
                  </select>
                </label>
                <label class="form-item">
                  <span>国家</span>
                  <input v-model="form.country" class="sel" type="text" disabled />
                </label>
              </div>
            </div>
          </div>

          <div class="expander section-expander">
            <div class="exp-hd">触发逻辑</div>
            <div class="exp-body open">
              <div class="editor-grid compact-editor-grid">
                <label class="form-item">
                  <span>方向</span>
                  <select v-model="form.direction" class="sel">
                    <option v-for="item in directionOptions" :key="item" :value="item">{{ item }}</option>
                  </select>
                </label>
                <label class="form-item">
                  <span>比较类型</span>
                  <select v-model="form.compare_type" class="sel">
                    <option value="fixed_threshold">fixed_threshold</option>
                    <option value="historical_baseline">historical_baseline</option>
                  </select>
                </label>
                <label class="form-item">
                  <span>baseline_type</span>
                  <select v-model="form.baseline_type" class="sel">
                    <option v-for="item in baselineTypeOptions" :key="item" :value="item">{{ item }}</option>
                  </select>
                </label>
                <label class="form-item">
                  <span>threshold_unit</span>
                  <input v-model="form.threshold_unit" class="sel" type="text" />
                </label>
                <label class="form-item">
                  <span>P1 阈值</span>
                  <input v-model="form.p1_threshold" class="sel" type="number" step="any" />
                </label>
                <label class="form-item">
                  <span>P0 阈值</span>
                  <input v-model="form.p0_threshold" class="sel" type="number" step="any" />
                </label>
              </div>
            </div>
          </div>

          <div class="expander section-expander">
            <div class="exp-hd" @click="advancedOpen = !advancedOpen">
              高级范围
              <span class="exp-chevron" :style="{ transform: advancedOpen ? 'rotate(180deg)' : '' }">⌄</span>
            </div>
            <div class="exp-body" :class="{ open: advancedOpen }">
              <div class="editor-grid compact-editor-grid">
                <label class="form-item form-item-wide">
                  <span>aggregation_hierarchy</span>
                  <select v-model="form.aggregation_hierarchy" class="sel">
                    <option value="ALL">ALL</option>
                    <option value="ALL>app_id">ALL&gt;app_id</option>
                    <option value="ALL>app_id>app_id+channel">ALL&gt;app_id&gt;app_id+channel</option>
                  </select>
                </label>
                <label class="form-item form-item-wide">
                  <span>analysis_scope_dimensions</span>
                  <input v-model="form.analysis_scope_dimensions" class="sel" type="text" placeholder="scene,os" />
                </label>
                <label class="form-item form-item-wide">
                  <span>analysis_scope_expr</span>
                  <input v-model="form.analysis_scope_expr" class="sel" type="text" placeholder="scene=apply;os=Android" />
                </label>
                <label class="form-item form-item-wide">
                  <span>locate_dimensions</span>
                  <input v-model="form.locate_dimensions" class="sel" type="text" placeholder="app_id,channel" />
                </label>
              </div>
            </div>
          </div>

          <div class="expander section-expander">
            <div class="exp-hd">备注</div>
            <div class="exp-body open">
              <label class="form-item form-item-wide">
                <span>remark</span>
                <textarea v-model="form.remark" class="sel rule-textarea" />
              </label>
            </div>
          </div>
        </template>

        <div class="expander utility-expander">
          <div class="exp-hd" @click="lookupOpen = !lookupOpen">
            生效规则反查
            <span class="exp-chevron" :style="{ transform: lookupOpen ? 'rotate(180deg)' : '' }">⌄</span>
          </div>
          <div class="exp-body" :class="{ open: lookupOpen }">
            <div class="lookup-toolbar">
              <div class="filter-group">
                <span class="filter-label">对象类型</span>
                <select v-model="lookupObjectType" class="sel hl">
                  <option value="feature">feature</option>
                  <option value="model_score">model_score</option>
                  <option value="rule">rule</option>
                </select>
              </div>
              <select v-model="lookupObjectCode" class="sel lookup-select">
                <option value="">object_code</option>
                <option v-for="item in lookupObjects" :key="item.object_code" :value="item.object_code">{{ item.object_code }}</option>
              </select>
              <select v-model="lookupMetricCode" class="sel lookup-select">
                <option value="">metric_code</option>
                <option v-for="metric in lookupMetricOptions" :key="metric" :value="metric">{{ metric }}</option>
              </select>
              <button class="link-btn" @click="lookupEffective">查询</button>
            </div>
            <div v-if="effectiveResult?.matched" class="context-bar lookup-result-bar">
              <span class="context-label">最终命中</span>
              <span class="context-pill emph">{{ effectiveResult.matched.rule_name }}</span>
              <span class="context-pill">{{ effectiveResult.matched.rule_level }}</span>
              <span class="context-pill">{{ effectiveResult.matched.direction }}</span>
            </div>
            <div v-else-if="effectiveResult" class="context-bar lookup-result-bar">
              <span class="context-label">查询结果</span>
              <span class="context-pill">未命中规则</span>
            </div>
          </div>
        </div>

        <div v-if="effectiveResult" class="expander utility-expander">
          <div class="exp-hd" @click="traceOpen = !traceOpen">
            生效规则 trace
            <span class="exp-chevron" :style="{ transform: traceOpen ? 'rotate(180deg)' : '' }">⌄</span>
          </div>
          <div class="exp-body" :class="{ open: traceOpen }">
            <div class="alert-banner trace-banner">
              {{ effectiveResult.trace }}
            </div>
            <div v-if="effectiveResult.candidates.length" class="candidate-stack">
              <div v-for="candidate in effectiveResult.candidates" :key="candidate.rule_code" class="candidate-card">
                <div class="candidate-card-head">
                  <strong>{{ candidate.rule_code }}</strong>
                  <span class="context-pill">{{ candidate.rule_level }}</span>
                </div>
                <div class="candidate-card-meta">优先级：{{ candidate.sort_key.join(' / ') }}</div>
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  cloneRule,
  createRule,
  getEffectiveRule,
  getRules,
  updateRule,
  updateRuleStatus,
  validateRule,
} from '../api/rules'
import { getObjects } from '../api/objects'
import { getDimensionOptions } from '../api/dimensions'
import { currentCountry } from '../stores/country'
import type { EffectiveRuleResponse, MonitorObject, RuleListItem, RuleUpsertPayload } from '../api/types'

type EditorMode = 'view' | 'create' | 'edit'

const directionOptions = [
  'higher_abnormal',
  'lower_abnormal',
  'baseline_increase_abnormal',
  'baseline_decrease_abnormal',
  'baseline_both_shift_abnormal',
  'display_only',
  'pending',
]

const baselineTypeOptions = [
  'none',
  'not_applicable',
  'current_day',
  'last_1d',
  'previous_natural_week_distribution',
  'last_two_natural_weeks',
  'last_4_week_metric_std',
  'last_4_natural_weeks_std',
  'historical_category_set',
  'model_online_auc',
  'baseline_score_mean_std',
  'category_lift_baseline',
]

const loading = ref(false)
const rules = ref<RuleListItem[]>([])
const selectedRule = ref<RuleListItem | null>(null)
const ruleLevelFilter = ref('')
const objectTypeFilter = ref('')
const ruleStatusFilter = ref('')
const keyword = ref('')
const lookupObjectType = ref('feature')
const lookupObjectCode = ref('')
const lookupMetricCode = ref('')
const effectiveResult = ref<EffectiveRuleResponse | null>(null)
const traceOpen = ref(true)
const lookupOpen = ref(false)
const advancedOpen = ref(false)
const editorMode = ref<EditorMode>('view')
const feedbackMessage = ref('')
const feedbackKind = ref<'success' | 'error'>('success')
const validationErrors = ref<string[]>([])
const validationWarnings = ref<string[]>([])
const objectsByType = ref<Record<string, MonitorObject[]>>({ feature: [], model_score: [], rule: [] })
const metricCodeByType = ref<Record<string, string[]>>({})

const form = ref({
  rule_code: '',
  rule_name: '',
  rule_level: 'country',
  rule_status: 'draft',
  alert_enabled: 1,
  object_type: 'feature',
  object_code: 'ALL',
  metric_code: '',
  country: currentCountry.value,
  analysis_scope_dimensions: '',
  analysis_scope_expr: 'ALL',
  locate_dimensions: 'app_id,channel',
  aggregation_hierarchy: 'ALL',
  direction: 'higher_abnormal',
  compare_type: 'fixed_threshold',
  baseline_type: 'not_applicable',
  p1_threshold: '',
  p0_threshold: '',
  threshold_unit: '',
  remark: '',
})

let keywordTimer: ReturnType<typeof setTimeout> | null = null

const lookupObjects = computed(() => objectsByType.value[lookupObjectType.value] || [])
const formObjectOptions = computed(() => objectsByType.value[form.value.object_type] || [])
const lookupMetricOptions = computed(() => metricCodeByType.value[lookupObjectType.value] || [])
const formMetricOptions = computed(() => metricCodeByType.value[form.value.object_type] || [])

function levelBadgeClass(level: string) {
  if (level === 'country') return 'yellow'
  if (level === 'object') return 'red'
  return 'b-blue'
}

function statusBadgeClass(status: string) {
  if (status === 'active') return 'green'
  if (status === 'disabled') return 'red'
  return 'yellow'
}

function formatThreshold(value: number | null | undefined) {
  if (value === null || value === undefined) return '—'
  return Number.isInteger(value) ? String(value) : Number(value).toFixed(4).replace(/0+$/, '').replace(/\.$/, '')
}

function formatScopePreview(rule: RuleListItem) {
  if (rule.analysis_scope_expr && rule.analysis_scope_expr !== 'ALL') return rule.analysis_scope_expr
  if (rule.aggregation_hierarchy) return rule.aggregation_hierarchy
  return '默认范围'
}

function setFeedback(message: string, kind: 'success' | 'error' = 'success') {
  feedbackMessage.value = message
  feedbackKind.value = kind
}

function clearFeedback() {
  feedbackMessage.value = ''
  validationErrors.value = []
  validationWarnings.value = []
}

function resetForm() {
  form.value = {
    rule_code: '',
    rule_name: '',
    rule_level: 'country',
    rule_status: 'draft',
    alert_enabled: 1,
    object_type: objectTypeFilter.value || 'feature',
    object_code: 'ALL',
    metric_code: metricCodeByType.value[objectTypeFilter.value || 'feature']?.[0] || '',
    country: currentCountry.value,
    analysis_scope_dimensions: '',
    analysis_scope_expr: 'ALL',
    locate_dimensions: 'app_id,channel',
    aggregation_hierarchy: 'ALL',
    direction: 'higher_abnormal',
    compare_type: 'fixed_threshold',
    baseline_type: 'not_applicable',
    p1_threshold: '',
    p0_threshold: '',
    threshold_unit: '',
    remark: '',
  }
  syncRuleLevelDefaults()
}

function fillForm(rule: RuleListItem) {
  form.value = {
    rule_code: rule.rule_code,
    rule_name: rule.rule_name,
    rule_level: rule.rule_level,
    rule_status: rule.rule_status,
    alert_enabled: rule.alert_enabled,
    object_type: rule.object_type,
    object_code: rule.object_code,
    metric_code: rule.metric_code,
    country: rule.country,
    analysis_scope_dimensions: rule.analysis_scope_dimensions || '',
    analysis_scope_expr: rule.analysis_scope_expr || 'ALL',
    locate_dimensions: rule.locate_dimensions || 'app_id,channel',
    aggregation_hierarchy: rule.aggregation_hierarchy || 'ALL',
    direction: rule.direction,
    compare_type: rule.compare_type,
    baseline_type: rule.baseline_type,
    p1_threshold: rule.p1_threshold === null || rule.p1_threshold === undefined ? '' : String(rule.p1_threshold),
    p0_threshold: rule.p0_threshold === null || rule.p0_threshold === undefined ? '' : String(rule.p0_threshold),
    threshold_unit: rule.threshold_unit || '',
    remark: rule.remark || '',
  }
}

function normalizeNumberInput(value: string) {
  const trimmed = String(value || '').trim()
  return trimmed ? Number(trimmed) : null
}

function buildPayload(): RuleUpsertPayload {
  return {
    rule_code: form.value.rule_code.trim(),
    rule_name: form.value.rule_name.trim(),
    rule_level: form.value.rule_level,
    rule_status: form.value.rule_status,
    alert_enabled: Number(form.value.alert_enabled) || 0,
    object_type: form.value.object_type,
    object_code: form.value.object_code || 'ALL',
    metric_code: form.value.metric_code.trim(),
    country: form.value.country.trim() || currentCountry.value,
    analysis_scope_dimensions: form.value.analysis_scope_dimensions.trim() || null,
    analysis_scope_expr: form.value.analysis_scope_expr.trim() || 'ALL',
    locate_dimensions: form.value.locate_dimensions.trim() || null,
    aggregation_hierarchy: form.value.aggregation_hierarchy || 'ALL',
    direction: form.value.direction,
    compare_type: form.value.compare_type,
    baseline_type: form.value.baseline_type,
    p1_threshold: normalizeNumberInput(form.value.p1_threshold),
    p0_threshold: normalizeNumberInput(form.value.p0_threshold),
    threshold_unit: form.value.threshold_unit.trim() || null,
    remark: form.value.remark.trim() || null,
  }
}

function syncRuleLevelDefaults() {
  if (form.value.rule_level === 'global') {
    form.value.country = 'ALL'
    form.value.object_code = 'ALL'
  } else if (form.value.rule_level === 'country') {
    form.value.country = currentCountry.value
    form.value.object_code = 'ALL'
  } else {
    form.value.country = currentCountry.value
    if (!form.value.object_code || form.value.object_code === 'ALL') {
      form.value.object_code = formObjectOptions.value[0]?.object_code || 'ALL'
    }
  }
}

function handleFormObjectTypeChange() {
  form.value.metric_code = formMetricOptions.value[0] || ''
  if (form.value.rule_level === 'object') {
    form.value.object_code = formObjectOptions.value[0]?.object_code || 'ALL'
  }
}

function handleObjectTypeFilterChange() {
  loadRules()
}

async function loadRuleMetadata() {
  const [dimensions, featureObjects, modelScoreObjects, ruleObjects] = await Promise.all([
    getDimensionOptions(currentCountry.value),
    getObjects({ object_type: 'feature', source: 'clickhouse', page_size: 500 }),
    getObjects({ object_type: 'model_score', source: 'seed', page_size: 500, country: currentCountry.value }),
    getObjects({ object_type: 'rule', source: 'seed', page_size: 500, country: currentCountry.value }),
  ])
  metricCodeByType.value = dimensions.metric_code_by_type || {}
  objectsByType.value = {
    feature: featureObjects.items || [],
    model_score: modelScoreObjects.items || [],
    rule: ruleObjects.items || [],
  }
  if (!lookupMetricCode.value) lookupMetricCode.value = (metricCodeByType.value[lookupObjectType.value] || [])[0] || ''
  if (!lookupObjectCode.value) lookupObjectCode.value = (objectsByType.value[lookupObjectType.value] || [])[0]?.object_code || ''
  if (!form.value.metric_code) form.value.metric_code = formMetricOptions.value[0] || ''
}

async function loadRules() {
  loading.value = true
  try {
    const res = await getRules({
      rule_level: ruleLevelFilter.value || undefined,
      object_type: objectTypeFilter.value || undefined,
      rule_status: ruleStatusFilter.value || undefined,
      keyword: keyword.value || undefined,
      page_size: 200,
    })
    rules.value = res.items
    if (selectedRule.value) {
      const refreshed = rules.value.find((item) => item.rule_id === selectedRule.value?.rule_id) || null
      selectedRule.value = refreshed
    }
    if (!selectedRule.value && rules.value.length) {
      selectedRule.value = rules.value[0]
      if (editorMode.value === 'view') fillForm(rules.value[0])
    }
  } catch (e) {
    console.error('loadRules failed', e)
    setFeedback('加载规则列表失败', 'error')
  } finally {
    loading.value = false
  }
}

async function lookupEffective() {
  if (!lookupObjectType.value || !lookupObjectCode.value || !lookupMetricCode.value) return
  try {
    effectiveResult.value = await getEffectiveRule({
      object_type: lookupObjectType.value,
      object_code: lookupObjectCode.value,
      metric_code: lookupMetricCode.value,
      country: currentCountry.value,
    })
    traceOpen.value = true
  } catch (e) {
    console.error('lookupEffective failed', e)
    setFeedback('查询生效规则失败', 'error')
  }
}

function selectRule(rule: RuleListItem) {
  selectedRule.value = rule
  editorMode.value = 'view'
  fillForm(rule)
  clearFeedback()
}

function startCreate() {
  editorMode.value = 'create'
  selectedRule.value = null
  advancedOpen.value = false
  clearFeedback()
  resetForm()
}

function startEdit() {
  if (!selectedRule.value) return
  editorMode.value = 'edit'
  advancedOpen.value = false
  clearFeedback()
  fillForm(selectedRule.value)
}

function cloneSelected() {
  if (!selectedRule.value) return
  editorMode.value = 'create'
  advancedOpen.value = false
  clearFeedback()
  fillForm(selectedRule.value)
  form.value.rule_code = `${selectedRule.value.rule_code}_clone`
  form.value.rule_name = `${selectedRule.value.rule_name} Clone`
  form.value.rule_status = 'draft'
}

function cancelEdit() {
  editorMode.value = 'view'
  advancedOpen.value = false
  clearFeedback()
  if (selectedRule.value) fillForm(selectedRule.value)
  else resetForm()
}

async function validateCurrentRule() {
  clearFeedback()
  try {
    const result = await validateRule(buildPayload(), currentCountry.value)
    validationErrors.value = result.errors
    validationWarnings.value = result.warnings
    setFeedback(result.valid ? '规则校验通过' : '规则校验未通过', result.valid ? 'success' : 'error')
  } catch (e) {
    console.error('validateCurrentRule failed', e)
    setFeedback('规则校验失败', 'error')
  }
}

async function saveRule() {
  clearFeedback()
  try {
    const payload = buildPayload()
    const validation = await validateRule(payload, currentCountry.value)
    validationErrors.value = validation.errors
    validationWarnings.value = validation.warnings
    if (!validation.valid) {
      setFeedback('规则校验未通过', 'error')
      return
    }

    let savedRule: RuleListItem
    if (editorMode.value === 'create') {
      if (selectedRule.value) {
        savedRule = (await cloneRule(selectedRule.value.rule_id, payload, currentCountry.value)).rule
      } else {
        savedRule = (await createRule(payload, currentCountry.value)).rule
      }
    } else if (editorMode.value === 'edit' && selectedRule.value) {
      savedRule = (await updateRule(selectedRule.value.rule_id, payload, currentCountry.value)).rule
    } else {
      return
    }

    editorMode.value = 'view'
    await loadRules()
    selectedRule.value = rules.value.find((item) => item.rule_id === savedRule.rule_id) || savedRule
    if (selectedRule.value) fillForm(selectedRule.value)
    setFeedback('规则保存成功')
  } catch (e) {
    console.error('saveRule failed', e)
    setFeedback(e instanceof Error ? e.message : '规则保存失败', 'error')
  }
}

async function toggleSelectedStatus() {
  if (!selectedRule.value) return
  try {
    const nextStatus = selectedRule.value.rule_status === 'active' ? 'disabled' : 'active'
    await updateRuleStatus(selectedRule.value.rule_id, nextStatus, nextStatus === 'active' ? 1 : 0)
    await loadRules()
    if (selectedRule.value) fillForm(selectedRule.value)
    setFeedback(`规则已切换为 ${nextStatus}`)
  } catch (e) {
    console.error('toggleSelectedStatus failed', e)
    setFeedback('规则状态切换失败', 'error')
  }
}

function onKeywordChange() {
  if (keywordTimer) clearTimeout(keywordTimer)
  keywordTimer = setTimeout(loadRules, 300)
}

watch(lookupObjectType, () => {
  lookupObjectCode.value = lookupObjects.value[0]?.object_code || ''
  lookupMetricCode.value = lookupMetricOptions.value[0] || ''
})

watch(currentCountry, async () => {
  await loadRuleMetadata()
  await loadRules()
  if (editorMode.value !== 'view') syncRuleLevelDefaults()
})

onMounted(async () => {
  await loadRuleMetadata()
  resetForm()
  await loadRules()
})
</script>

<style scoped>
.rules-page {
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  padding-bottom: 24px;
}

.rule-toolbar {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 18px;
  background: linear-gradient(180deg, rgba(59, 111, 240, 0.06), rgba(59, 111, 240, 0.02));
  border: 1px solid rgba(91, 142, 240, 0.18);
  border-radius: 10px;
}

.rule-toolbar-main {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 16px;
  align-items: center;
  min-width: 0;
}

.rule-toolbar-side {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  justify-content: flex-end;
}

.rule-search {
  width: 240px;
}

.toolbar-summary {
  min-width: 92px;
  padding: 8px 10px;
  background: rgba(255,255,255,.72);
  border: 1px solid #dbe3f4;
  border-radius: 8px;
}

.toolbar-summary-label {
  font-size: 11px;
  color: #7a8198;
}

.toolbar-summary-value {
  margin-top: 4px;
  font-size: 15px;
  font-weight: 700;
  color: #1a1d2e;
}

.primary-btn {
  background: #3b6ff0;
  color: #fff;
  border-color: #3b6ff0;
}

.primary-btn:hover {
  background: #2f5ed3;
}

.ghost-btn {
  background: #fff;
  color: #5a6280;
}

.rules-workspace {
  margin-top: 14px;
  display: grid;
  grid-template-columns: minmax(300px, 360px) minmax(0, 1fr);
  gap: 14px;
  align-items: start;
}

.rules-list-panel,
.rules-detail-panel {
  min-width: 0;
}

.rules-list-panel {
  background: #fff;
  border: 1px solid #e2e6f0;
  border-radius: 10px;
  overflow: hidden;
  position: sticky;
  top: 0;
}

.compact-panel-hd {
  padding: 12px 14px;
}

.rules-list-body {
  display: flex;
  flex-direction: column;
}

.rule-list-item {
  width: 100%;
  border: none;
  border-top: 1px solid rgba(226, 230, 240, 0.9);
  background: #fff;
  text-align: left;
  padding: 14px;
  cursor: pointer;
  transition: background 120ms, transform 120ms;
}

.rule-list-item:hover {
  background: #f8faff;
}

.rule-list-item.active {
  background: rgba(59,111,240,.06);
  box-shadow: inset 3px 0 0 #3b6ff0;
}

.rule-list-item-head {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  align-items: flex-start;
}

.rule-list-title-wrap {
  min-width: 0;
}

.rule-list-title {
  font-size: 14px;
  font-weight: 700;
  color: #1a1d2e;
  line-height: 1.35;
}

.rule-list-sub {
  margin-top: 3px;
  font-size: 12px;
  color: #7a8198;
}

.rule-list-badges {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  justify-content: flex-end;
}

.rule-list-meta {
  margin-top: 10px;
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.rule-list-desc {
  margin-top: 10px;
  color: #4e566f;
  font-size: 13px;
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.rule-list-foot {
  margin-top: 10px;
  display: flex;
  justify-content: space-between;
  gap: 10px;
  font-size: 12px;
  color: #8c94ab;
}

.rules-detail-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.detail-header-card {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  padding: 18px;
  background: #fff;
  border: 1px solid #e2e6f0;
  border-radius: 10px;
}

.detail-header-kicker {
  font-size: 12px;
  color: #7a8198;
  letter-spacing: .02em;
}

.detail-header-title {
  margin-top: 4px;
  font-size: 24px;
  line-height: 1.2;
  color: #1a1d2e;
  font-weight: 800;
}

.detail-header-sub {
  margin-top: 8px;
  font-size: 13px;
  color: #7a8198;
}

.detail-header-actions {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  flex-wrap: wrap;
  justify-content: flex-end;
}

.detail-context-bar {
  margin-top: 0;
}

.summary-card-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.summary-card-block {
  background: #fff;
  border: 1px solid #e2e6f0;
  border-radius: 10px;
  padding: 14px;
}

.summary-card-block-wide {
  grid-column: 1 / -1;
}

.summary-block-title {
  font-size: 13px;
  font-weight: 700;
  color: #30374d;
  margin-bottom: 12px;
}

.summary-info-grid {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}

.scope-chip-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.remark-card {
  padding: 14px 16px;
  border-radius: 8px;
  background: #f8faff;
  color: #4e566f;
  line-height: 1.6;
  border: 1px dashed #d4dced;
}

.section-expander,
.utility-expander {
  background: #fff;
  border: 1px solid #e2e6f0;
  border-radius: 10px;
}

.compact-editor-grid {
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px 16px;
}

.form-item {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.form-item span {
  font-size: 12px;
  color: #5a6280;
}

.form-item-wide {
  grid-column: 1 / -1;
}

.rule-textarea {
  min-height: 110px;
  resize: vertical;
}

.lookup-toolbar {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  align-items: center;
}

.lookup-select {
  min-width: 160px;
}

.lookup-result-bar {
  margin-top: 12px;
}

.trace-banner {
  margin-top: 0;
  background: rgba(59,111,240,.05);
  border-color: rgba(91,142,240,.25);
  color: #3b6ff0;
}

.candidate-stack {
  display: grid;
  gap: 10px;
  margin-top: 12px;
}

.candidate-card {
  border: 1px solid #e2e6f0;
  border-radius: 8px;
  padding: 12px 14px;
  background: #fbfcff;
}

.candidate-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.candidate-card-meta {
  margin-top: 8px;
  font-size: 12px;
  color: #7a8198;
}

.warning-banner {
  background: rgba(217,119,6,.08);
  border: 1px solid rgba(217,119,6,.22);
  color: #b45309;
}

.error-banner {
  background: rgba(224,92,110,.08);
  border: 1px solid rgba(224,92,110,.22);
  color: #c2410c;
}

.success-banner {
  background: rgba(5,150,105,.08);
  border: 1px solid rgba(5,150,105,.22);
  color: #059669;
}

@media (max-width: 1400px) {
  .rules-workspace {
    grid-template-columns: 1fr;
  }

  .rules-list-panel {
    position: static;
  }
}

@media (max-width: 920px) {
  .rule-toolbar,
  .detail-header-card {
    flex-direction: column;
  }

  .rule-toolbar-side,
  .detail-header-actions {
    justify-content: flex-start;
  }

  .summary-card-grid,
  .summary-info-grid,
  .compact-editor-grid {
    grid-template-columns: 1fr;
  }
}
</style>
