import type { ApiEnvelope } from './types'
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
  // Explicitly pass country='' to prevent interceptor from injecting country
  // so that the rules page always gets all rules (global + country-specific)
  const envelope = await client.get<unknown, ApiEnvelope<import('./types').RuleListResponse>>('/rules', { params: { country: '', ...params } })
  if (envelope.code !== 0) throw new Error(envelope.message || '获取规则列表失败')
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
}

export async function getEffectiveRule(params: EffectiveRuleParams) {
  const envelope = await client.get<unknown, ApiEnvelope<import('./types').EffectiveRuleResponse>>('/rules/effective', { params })
  if (envelope.code !== 0) throw new Error(envelope.message || '查询生效规则失败')
  return envelope.data
}
