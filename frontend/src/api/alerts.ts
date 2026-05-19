import type { ApiEnvelope } from './types'
import client from './client'

export interface AlertCenterParams {
  stat_date?: string
  mode?: 'date' | 'latest'
  granularity?: string
  object_type?: string
  country?: string
  level?: string
  keyword?: string
  source?: 'all' | 'clickhouse' | 'seed' // seed/all are non-product compatibility paths
  page?: number
  page_size?: number
}

export async function getAlertCenter(params: AlertCenterParams) {
  const envelope = await client.get<unknown, ApiEnvelope<import('./types').AlertCenterResponse>>('/alerts/center', { params })
  if (envelope.code !== 0) throw new Error(envelope.message || '获取预警中心数据失败')
  return envelope.data
}

export async function getAlertDetail(eventId: number) {
  const envelope = await client.get<unknown, ApiEnvelope<import('./types').AlertDetailResponse>>(`/alerts/${eventId}`)
  if (envelope.code !== 0) throw new Error(envelope.message || '获取预警详情失败')
  return envelope.data
}

export async function getAlertChildren(eventId: number) {
  const envelope = await client.get<unknown, ApiEnvelope<import('./types').AlertChildrenResponse>>(`/alerts/${eventId}/children`)
  if (envelope.code !== 0) throw new Error(envelope.message || '获取子级预警失败')
  return envelope.data
}
