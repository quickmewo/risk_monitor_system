import type {
  ApiEnvelope,
  EffectiveRuleResponse,
  RuleDetailResponse,
  RuleListResponse,
  RuleUpsertPayload,
  RuleValidationResponse,
} from './types'
import client from './client'

export interface RuleListParams {
  rule_level?: string
  country?: string
  object_type?: string
  metric_code?: string
  rule_status?: string
  keyword?: string
  page?: number
  page_size?: number
}

export async function getRules(params?: RuleListParams) {
  const envelope = await client.get<unknown, ApiEnvelope<RuleListResponse>>('/rules', { params: { country: '', ...params } })
  if (envelope.code !== 0) throw new Error(envelope.message || '获取规则列表失败')
  return envelope.data
}

export async function getRule(ruleId: string) {
  const envelope = await client.get<unknown, ApiEnvelope<RuleDetailResponse>>(`/rules/${ruleId}`)
  if (envelope.code !== 0) throw new Error(envelope.message || '获取规则详情失败')
  return envelope.data
}

export async function validateRule(payload: RuleUpsertPayload, currentCountry?: string) {
  const envelope = await client.post<unknown, ApiEnvelope<RuleValidationResponse>>('/rules/validate', payload, {
    params: { current_country: currentCountry || undefined, country: '' },
  })
  if (envelope.code !== 0) throw new Error(envelope.message || '规则校验失败')
  return envelope.data
}

export async function createRule(payload: RuleUpsertPayload, currentCountry?: string) {
  const envelope = await client.post<unknown, ApiEnvelope<{ rule: RuleDetailResponse; warnings: string[] }>>('/rules', payload, {
    params: { current_country: currentCountry || undefined, country: '' },
  })
  if (envelope.code !== 0) throw new Error(envelope.message || '创建规则失败')
  return envelope.data
}

export async function updateRule(ruleId: string, payload: RuleUpsertPayload, currentCountry?: string) {
  const envelope = await client.put<unknown, ApiEnvelope<{ rule: RuleDetailResponse; warnings: string[] }>>(`/rules/${ruleId}`, payload, {
    params: { current_country: currentCountry || undefined, country: '' },
  })
  if (envelope.code !== 0) throw new Error(envelope.message || '更新规则失败')
  return envelope.data
}

export async function updateRuleStatus(ruleId: string, ruleStatus: string, alertEnabled: number) {
  const envelope = await client.patch<unknown, ApiEnvelope<RuleDetailResponse>>(`/rules/${ruleId}/status`, {
    rule_status: ruleStatus,
    alert_enabled: alertEnabled,
  }, {
    params: { country: '' },
  })
  if (envelope.code !== 0) throw new Error(envelope.message || '更新规则状态失败')
  return envelope.data
}

export async function cloneRule(ruleId: string, payload: Partial<RuleUpsertPayload>, currentCountry?: string) {
  const envelope = await client.post<unknown, ApiEnvelope<{ rule: RuleDetailResponse; warnings: string[] }>>(`/rules/${ruleId}/clone`, payload, {
    params: { current_country: currentCountry || undefined, country: '' },
  })
  if (envelope.code !== 0) throw new Error(envelope.message || '克隆规则失败')
  return envelope.data
}

export interface EffectiveRuleParams {
  object_type: string
  object_code: string
  metric_code: string
  country?: string
  scene?: string
  os?: string
  customer_group?: string
  aggregation_level?: string
}

export async function getEffectiveRule(params: EffectiveRuleParams) {
  const envelope = await client.get<unknown, ApiEnvelope<EffectiveRuleResponse>>('/rules/effective', { params })
  if (envelope.code !== 0) throw new Error(envelope.message || '查询生效规则失败')
  return envelope.data
}
