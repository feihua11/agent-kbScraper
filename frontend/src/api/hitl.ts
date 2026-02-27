import apiClient from './auth'

const API_BASE = '/hitl' // apiClient 的 baseURL 已经是 '/api'

export interface HitlRecord {
  hitl_id: string
  session_id: string
  user_id: string
  query: string
  reason_code: string
  status: string
  context_json?: string
  created_at: string
  updated_at: string
  comments?: Array<{
    id: number
    hitl_id: string
    user_id: string
    role: string
    content: string
    created_at: string
  }>
}

export async function getHitl(hitlId: string): Promise<HitlRecord> {
  const resp = await apiClient.get<HitlRecord>(`${API_BASE}/${hitlId}`)
  return resp.data
}

export async function addHitlComment(hitlId: string, content: string): Promise<void> {
  await apiClient.post(`${API_BASE}/${hitlId}/comment`, { content })
}

