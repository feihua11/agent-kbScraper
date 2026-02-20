import apiClient from './auth'

const API_BASE = '/sessions'  // apiClient 的 baseURL 已经是 '/api'，这里不需要再加

export interface Session {
  session_id: string
  title: string
  summary?: string
  message_count: number
  created_at: string
  updated_at: string
}

export interface CreateSessionRequest {
  title?: string
}

export interface UpdateSessionRequest {
  title: string
}

export interface Message {
  msg_id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  created_at: string
  meta?: {
    route?: string
    intent?: string
    citations?: any[]
    request_id?: string
    graph?: any
    debug?: any
  }
}

export interface SessionListResponse {
  items: Session[]
}

export interface MessageListResponse {
  items: Message[]
}

export async function createSession(title?: string): Promise<Session> {
  const response = await apiClient.post<Session>(API_BASE, {
    title
  })
  return response.data
}

export async function listSessions(limit: number = 50): Promise<SessionListResponse> {
  const response = await apiClient.get<SessionListResponse>(API_BASE, {
    params: { limit }
  })
  return response.data
}

export async function getSession(sessionId: string): Promise<Session> {
  const response = await apiClient.get<Session>(`${API_BASE}/${sessionId}`)
  return response.data
}

export async function updateSession(sessionId: string, title: string): Promise<Session> {
  const response = await apiClient.patch<Session>(`${API_BASE}/${sessionId}`, {
    title
  })
  return response.data
}

export async function deleteSession(sessionId: string): Promise<void> {
  await apiClient.delete(`${API_BASE}/${sessionId}`)
}

export async function clearSession(sessionId: string): Promise<void> {
  await apiClient.post(`${API_BASE}/${sessionId}/clear`)
}

export async function listMessages(
  sessionId: string,
  limit: number = 50,
  before?: string
): Promise<MessageListResponse> {
  const response = await apiClient.get<MessageListResponse>(`${API_BASE}/${sessionId}/messages`, {
    params: { limit, before }
  })
  return response.data
}

