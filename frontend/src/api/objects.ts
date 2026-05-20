import type { ApiEnvelope } from './types'
import client from './client'

export interface ObjectListParams {
  object_type?: string
  country?: string
  source?: 'clickhouse' | 'seed' // seed is legacy/debug-only
  keyword?: string
  page?: number
  page_size?: number
}

export async function getObjects(params: ObjectListParams) {
  const envelope = await client.get<unknown, ApiEnvelope<import('./types').ObjectListResponse>>('/objects', { params })
  if (envelope.code !== 0) throw new Error(envelope.message || '获取监控对象失败')
  return envelope.data
}

export interface ObjectDetailParams {
  stat_date?: string
  granularity?: string
  country?: string
  source?: 'clickhouse' | 'seed' // seed is legacy/debug-only
  aggregation_level?: string
  scene?: string
  os?: string
  customer_group?: string
  app_id?: string
  channel?: string
}

export async function getObjectDetail(objectType: string, objectCode: string, params?: ObjectDetailParams) {
  const envelope = await client.get<unknown, ApiEnvelope<import('./types').ObjectDetailResponse>>(
    `/objects/${objectType}/${objectCode}`,
    { params }
  )
  if (envelope.code !== 0) throw new Error(envelope.message || '获取对象详情失败')
  return envelope.data
}

export interface ObjectTrendParams {
  start_date: string
  end_date: string
  metric_code?: string
  granularity?: string
  aggregation_level?: string
  country?: string
  source?: 'clickhouse' | 'seed' // seed is legacy/debug-only
  scene?: string
  os?: string
  customer_group?: string
  app_id?: string
  channel?: string
}

export async function getObjectTrend(objectType: string, objectCode: string, params: ObjectTrendParams) {
  const envelope = await client.get<unknown, ApiEnvelope<import('./types').ObjectTrendResponse>>(
    `/objects/${objectType}/${objectCode}/trend`,
    { params }
  )
  if (envelope.code !== 0) throw new Error(envelope.message || '获取趋势数据失败')
  return envelope.data
}

export interface ObjectAlertsParams {
  start_date?: string
  end_date?: string
  granularity?: string
  level?: string
  country?: string
  source?: 'clickhouse' | 'seed' // seed is legacy/debug-only
  page?: number
  page_size?: number
}

export async function getObjectAlerts(objectType: string, objectCode: string, params?: ObjectAlertsParams) {
  const envelope = await client.get<unknown, ApiEnvelope<import('./types').ObjectAlertsResponse>>(
    `/objects/${objectType}/${objectCode}/alerts`,
    { params }
  )
  if (envelope.code !== 0) throw new Error(envelope.message || '获取对象预警历史失败')
  return envelope.data
}
