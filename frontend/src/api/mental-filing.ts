/**
 * 心理关怀送档恢复 API：与后端 /api/mental-filing 对齐。
 * 所有写操作均以 Query 参数提交（后端用 Query 接收），统一走 request。
 */
import { request } from './client'

export type FilingVersion = {
  version: string
  role: string
  signer: string
  shift: string
  signed_at: string
  signature: string
  mood: string
  intervention: string
  assessment_tool: string
  note: string
  handover_no?: string
}

export type FilingAttempt = {
  shift: string
  operator: string
  handover_no?: string
  result: string
  simulated_loss?: boolean
  reason?: string
  at: string
}

export type Receipt = {
  filing_no: string
  interview_key: string
  care_id: number
  elder_id: number
  elder_name: string
  accepted_version: string
  active_version: string
  signed_by: string
  signed_at: string
  signature: string
  received_at: string
  result: string
}

export type FilingRow = {
  id: number
  interview_key: string
  care_id: number
  elder_id: number
  elder_name: string
  assessment_tool: string
  mood: string
  intervention: string
  status: string
  filing_no: string
  receipt: Receipt | null
  active_version: string
  accepted_version: string
  versions: FilingVersion[]
  attempts: FilingAttempt[]
  abnormal_interview: boolean
  abnormal_counted: boolean
  created_shift: string
  current_shift: string
  handover_no: string
}

export type CareViewRow = {
  care_id: number
  登记编号: string
  对象: string
  评估工具: string
  主要情绪: string
  干预方式: string
  生效版本: string
  care_status: string
  interview_key: string
  filing_id: number | null
  filing_no: string
  filing_status: string | null
  filed: boolean
  active_version?: string
  accepted_version?: string
}

export type ReviewRow = {
  id: number
  filing_id: number
  filing_no: string
  interview_key: string
  elder_id: number
  elder_name: string
  status: string
  conclusion: string
  accepted_version: string
  deferred_version: string
  handover_no: string
  reviewer?: string
}

export type AbnormalMetrics = {
  abnormal_interview_count: number
  abnormal_filed_count: number
  total_filing_attempts: number
  note: string
}

type Payload = Record<string, string | number | boolean | undefined | null>

function buildQuery(payload: Payload): string {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(payload)) {
    if (value !== undefined && value !== null && value !== '') {
      params.set(key, String(value))
    }
  }
  return params.toString()
}

async function post(path: string, payload: Payload = {}): Promise<Record<string, unknown>> {
  const response = await request(`${path}?${buildQuery(payload)}`, { method: 'POST' })
  return (await response.json()) as Record<string, unknown>
}

async function getJson<T>(path: string): Promise<T> {
  const response = await request(path)
  if (!response.ok) throw new Error('送档数据读取失败')
  return (await response.json()) as T
}

export const mentalFilingApi = {
  submit(payload: Payload) {
    return post('/api/mental-filing/submit', payload)
  },
  recover(filingId: number, payload: Payload) {
    return post(`/api/mental-filing/${filingId}/recover`, payload)
  },
  continueByHandover(payload: Payload) {
    return post('/api/mental-filing/continue-handover', payload)
  },
  correction(filingId: number, payload: Payload) {
    return post(`/api/mental-filing/${filingId}/correction`, payload)
  },
  review(filingId: number, payload: Payload) {
    return post(`/api/mental-filing/${filingId}/review`, payload)
  },
  listFilings(query: Payload = {}) {
    return getJson<{ ok: boolean; total: number; items: FilingRow[] }>(
      `/api/mental-filing?${buildQuery(query)}`,
    )
  },
  careViews() {
    return getJson<{ ok: boolean; drafts: CareViewRow[]; confirmed: CareViewRow[] }>(
      '/api/mental-filing/care/views',
    )
  },
  reviewList(elderId?: number) {
    const q = elderId ? `?elder_id=${elderId}` : ''
    return getJson<{ ok: boolean; total: number; items: ReviewRow[] }>(
      `/api/mental-filing/reviews/list${q}`,
    )
  },
  receipt(filingId: number) {
    return getJson<{ ok: boolean; filed: boolean; receipt?: Receipt; message?: string }>(
      `/api/mental-filing/${filingId}/receipt`,
    )
  },
  detail(filingId: number) {
    return getJson<{
      ok: boolean
      filing: FilingRow
      review: ReviewRow | null
      unique_receipt: string
      attempt_count: number
      version_count: number
    }>(`/api/mental-filing/${filingId}/detail`)
  },
  abnormalMetrics() {
    return getJson<AbnormalMetrics>('/api/mental-filing/metrics/abnormal')
  },
}
