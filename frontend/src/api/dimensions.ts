import type { ApiEnvelope } from './types'
import client from './client'

export async function getDimensionOptions(country?: string) {
  const envelope = await client.get<unknown, ApiEnvelope<import('./types').DimensionOptions>>(
    '/dimensions/options',
    { params: { source: 'clickhouse', country } },
  )
  if (envelope.code !== 0) throw new Error(envelope.message || '获取维度选项失败')
  return envelope.data
}

/** @deprecated LEGACY debug/demo endpoint. Product runtime should not call /evaluate/run. */
export async function triggerEvaluateRun(statDate: string, granularity = '1d') {
  const envelope = await client.post<unknown, ApiEnvelope<import('./types').EvaluateRunResponse>>(
    '/evaluate/run',
    null,
    { params: { stat_date: statDate, granularity } }
  )
  if (envelope.code !== 0) throw new Error(envelope.message || '执行评估失败')
  return envelope.data
}
