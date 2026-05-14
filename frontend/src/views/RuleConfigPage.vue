<template>
  <div class="page rules-page">
    <div class="rule-filter-bar">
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
        <span class="filter-label">对象类型</span>
        <select v-model="objectTypeFilter" class="sel" @change="loadRules">
          <option value="">全部</option>
          <option value="feature">特征</option>
          <option value="model_score">模型分</option>
          <option value="rule">规则</option>
        </select>
      </div>
      <div class="filter-group">
        <span class="filter-label">状态</span>
        <select v-model="ruleStatusFilter" class="sel" @change="loadRules">
          <option value="">全部</option>
          <option value="active">active</option>
          <option value="draft">draft</option>
        </select>
      </div>
      <div class="filter-group">
        <span class="filter-label">关键词</span>
        <div class="search-row" style="width:230px">
          <span>🔎</span>
          <input v-model="keyword" type="text" placeholder="规则代码/名称" @input="onKeywordChange" />
        </div>
      </div>
      <span class="context-helper">当前 {{ rules.length }} 条</span>
    </div>

    <div class="dim-filter-bar">
      <span class="context-label">生效规则反查</span>
      <div class="filter-group">
        <span class="filter-label">对象类型</span>
        <select v-model="lookupObjectType" class="sel hl">
          <option value="feature">feature</option>
          <option value="model_score">model_score</option>
          <option value="rule">rule</option>
        </select>
      </div>
      <input v-model="lookupObjectCode" type="text" placeholder="object_code" class="sel" style="min-width:150px" />
      <input v-model="lookupMetricCode" type="text" placeholder="metric_code" class="sel" style="min-width:140px" />
      <button class="link-btn" @click="lookupEffective">查询</button>
      <span v-if="effectiveResult?.matched" class="context-pill emph">命中 {{ effectiveResult.matched.rule_name }}</span>
      <span v-else-if="effectiveResult" class="context-pill">未命中</span>
    </div>

    <div class="mini-table">
      <div class="mini-row rule-row hd">
        <span>规则代码</span>
        <span>规则名称</span>
        <span>等级</span>
        <span>状态</span>
        <span>对象类型</span>
        <span>对象</span>
        <span>指标</span>
        <span>方向</span>
        <span>P1</span>
        <span>P0</span>
        <span>聚合层级</span>
      </div>
      <div v-if="loading" class="q-list-empty">加载中...</div>
      <div v-else-if="rules.length === 0" class="q-list-empty">无匹配规则</div>
      <div
        v-for="rule in rules"
        v-else
        :key="rule.rule_id"
        class="mini-row rule-row"
        :class="{ 'rule-active': rule.rule_status === 'active' && rule.alert_enabled === 1, active: selectedRule?.rule_id === rule.rule_id }"
        @click="selectRule(rule)"
      >
        <span>{{ rule.rule_code }}</span>
        <span>{{ rule.rule_name }}</span>
        <span class="q-status" :class="levelBadgeClass(rule.rule_level)">{{ rule.rule_level }}</span>
        <span :class="rule.rule_status === 'active' ? 'green' : ''">{{ rule.rule_status }}</span>
        <span>{{ rule.object_type }}</span>
        <span>{{ rule.object_code }}</span>
        <span>{{ rule.metric_code }}</span>
        <span>{{ rule.direction }}</span>
        <span>{{ formatThreshold(rule.p1_threshold) }}</span>
        <span>{{ formatThreshold(rule.p0_threshold) }}</span>
        <span>{{ rule.aggregation_hierarchy }}</span>
      </div>
    </div>

    <div v-if="selectedRule" class="expander">
      <div class="exp-hd" @click="detailOpen = !detailOpen">
        规则详情：{{ selectedRule.rule_name }}
        <span class="exp-chevron" :style="{ transform: detailOpen ? 'rotate(180deg)' : '' }">⌄</span>
      </div>
      <div class="exp-body" :class="{ open: detailOpen }">
        <div class="info-grid">
          <div class="info-card">
            <div class="info-label">规则代码</div>
            <div class="info-val">{{ selectedRule.rule_code }}</div>
          </div>
          <div class="info-card">
            <div class="info-label">对象 / 指标</div>
            <div class="info-val">{{ selectedRule.object_type }} / {{ selectedRule.metric_code }}</div>
          </div>
          <div class="info-card">
            <div class="info-label">国家</div>
            <div class="info-val">{{ selectedRule.country }}</div>
          </div>
          <div class="info-card">
            <div class="info-label">比较方向</div>
            <div class="info-val">{{ selectedRule.direction }} · {{ selectedRule.compare_type }}</div>
          </div>
          <div class="info-card">
            <div class="info-label">P1 阈值</div>
            <div class="info-val yellow">{{ formatThreshold(selectedRule.p1_threshold) }} {{ selectedRule.threshold_unit }}</div>
          </div>
          <div class="info-card">
            <div class="info-label">P0 阈值</div>
            <div class="info-val red">{{ formatThreshold(selectedRule.p0_threshold) }} {{ selectedRule.threshold_unit }}</div>
          </div>
        </div>
        <div class="context-bar" style="margin-top:12px">
          <span class="context-label">生效范围</span>
          <span class="context-pill emph">{{ selectedRule.rule_level }}</span>
          <span class="context-pill">{{ selectedRule.aggregation_hierarchy }}</span>
          <span class="context-pill">{{ selectedRule.baseline_type }}</span>
          <span class="context-pill">{{ selectedRule.alert_enabled ? '已启用' : '未启用' }}</span>
        </div>
        <div v-if="selectedRule.remark" class="context-bar" style="margin-top:12px">
          <span class="context-label">备注</span>
          <span class="context-pill">{{ selectedRule.remark }}</span>
        </div>
      </div>
    </div>

    <div v-if="effectiveResult" class="expander">
      <div class="exp-hd" @click="traceOpen = !traceOpen">
        生效规则 trace
        <span class="exp-chevron" :style="{ transform: traceOpen ? 'rotate(180deg)' : '' }">⌄</span>
      </div>
      <div class="exp-body" :class="{ open: traceOpen }">
        <div v-if="effectiveResult.matched" class="context-bar">
          <span class="context-label">最终命中</span>
          <span class="context-pill emph">{{ effectiveResult.matched.rule_name }}</span>
          <span class="context-pill">{{ effectiveResult.matched.rule_level }}</span>
          <span class="context-pill">{{ effectiveResult.matched.direction }}</span>
          <span class="context-pill">P1 {{ formatThreshold(effectiveResult.matched.p1_threshold) }}</span>
          <span class="context-pill">P0 {{ formatThreshold(effectiveResult.matched.p0_threshold) }}</span>
        </div>
        <div class="alert-banner" style="margin-top:12px;background:rgba(59,111,240,.05);border-color:rgba(91,142,240,.25);color:#3b6ff0">
          {{ effectiveResult.trace }}
        </div>
        <div v-if="effectiveResult.candidates.length" class="mini-table" style="margin-top:12px">
          <div class="mini-row hd"><span>候选规则</span><span>等级</span><span>优先级</span><span>说明</span></div>
          <div v-for="candidate in effectiveResult.candidates" :key="candidate.rule_code" class="mini-row">
            <span>{{ candidate.rule_code }}</span>
            <span>{{ candidate.rule_level }}</span>
            <span>{{ candidate.sort_key.join(' / ') }}</span>
            <span>按规则注册表优先级排序</span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { getEffectiveRule, getRules } from '../api/rules'
import type { EffectiveRuleResponse, RuleListItem } from '../api/types'

const loading = ref(false)
const rules = ref<RuleListItem[]>([])
const selectedRule = ref<RuleListItem | null>(null)
const ruleLevelFilter = ref('')
const objectTypeFilter = ref('')
const ruleStatusFilter = ref('')
const keyword = ref('')
const lookupObjectType = ref('feature')
const lookupObjectCode = ref('credit_score')
const lookupMetricCode = ref('psi')
const effectiveResult = ref<EffectiveRuleResponse | null>(null)
const detailOpen = ref(true)
const traceOpen = ref(true)

let keywordTimer: ReturnType<typeof setTimeout> | null = null

function levelBadgeClass(level: string) {
  if (level === 'country') return 'yellow'
  if (level === 'object') return 'red'
  return ''
}

function formatThreshold(value: number | null | undefined) {
  if (value === null || value === undefined) return '—'
  return Number.isInteger(value) ? String(value) : Number(value).toFixed(4).replace(/0+$/, '').replace(/\.$/, '')
}

async function loadRules() {
  loading.value = true
  try {
    const res = await getRules({
      rule_level: ruleLevelFilter.value || undefined,
      object_type: objectTypeFilter.value || undefined,
      rule_status: ruleStatusFilter.value || undefined,
      keyword: keyword.value || undefined,
      page_size: 100,
    })
    rules.value = res.items
    if (!selectedRule.value && rules.value.length) {
      selectedRule.value = rules.value[0]
    }
  } catch (e) {
    console.error('loadRules failed', e)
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
    })
    traceOpen.value = true
  } catch (e) {
    console.error('lookupEffective failed', e)
  }
}

function selectRule(rule: RuleListItem) {
  selectedRule.value = rule
  detailOpen.value = true
}

function onKeywordChange() {
  if (keywordTimer) clearTimeout(keywordTimer)
  keywordTimer = setTimeout(loadRules, 300)
}

onMounted(() => {
  loadRules()
})
</script>

<style scoped>
.rule-row {
  grid-template-columns: 1.05fr 1.4fr .7fr .7fr .85fr 1.1fr .85fr .8fr .7fr .7fr 1fr;
  align-items: center;
}

.rule-row.active {
  background: rgba(59,111,240,.06);
}
</style>
