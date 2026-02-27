import apiClient from './auth'

export interface RagasOverview {
  overview: {
    sample_count?: number
    avg_context_recall?: number
    avg_context_precision?: number
    avg_faithfulness?: number
    avg_answer_relevance?: number
  }
  time_series: Array<{
    day: string
    sample_count: number
    avg_context_recall: number | null
    avg_context_precision: number | null
    avg_faithfulness: number | null
    avg_answer_relevance: number | null
  }>
  by_kb: Array<{
    kb_id: string | null
    sample_count: number
    avg_context_recall: number | null
    avg_context_precision: number | null
    avg_faithfulness: number | null
    avg_answer_relevance: number | null
  }>
  by_model: Array<{
    model_version: string | null
    sample_count: number
    avg_context_recall: number | null
    avg_context_precision: number | null
    avg_faithfulness: number | null
    avg_answer_relevance: number | null
  }>
}

export interface RagasSample {
  eval_id: string
  request_id?: string
  session_id?: string
  msg_id?: string
  user_id?: string
  kb_id?: string
  model_version?: string
  question: string
  answer: string
  contexts_json?: string
  context_recall?: number
  context_precision?: number
  faithfulness?: number
  answer_relevance?: number
  created_at: string
}

export interface RagasSamplesResponse {
  items: RagasSample[]
}

export async function getRagasOverview(params: {
  from_ts?: string
  to_ts?: string
  kb_id?: string
  model_version?: string
}): Promise<RagasOverview> {
  const response = await apiClient.get<RagasOverview>('/monitoring/ragas/overview', {
    params
  })
  return response.data
}

export async function getRagasSamples(params: {
  kb_id?: string
  model_version?: string
  metric?: string
  order?: 'asc' | 'desc'
  limit?: number
}): Promise<RagasSamplesResponse> {
  const response = await apiClient.get<RagasSamplesResponse>('/monitoring/ragas/samples', {
    params
  })
  return response.data
}

