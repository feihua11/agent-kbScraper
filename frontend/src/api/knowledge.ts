const API_BASE = '/api/kb'

function authHeaders(): HeadersInit {
  const token = typeof localStorage !== 'undefined' ? localStorage.getItem('token') : null
  const headers: HeadersInit = {}
  if (token) {
    (headers as Record<string, string>)['Authorization'] = `Bearer ${token}`
  }
  return headers
}

export interface IngestJob {
  job_id: string
  raw_id: string
  file_name: string
  source_type: string
  status: 'pending' | 'running' | 'succeeded' | 'failed'
  error_message?: string | null
  created_at: string
  updated_at: string
  units_count?: number
}

export interface UploadResponse {
  job_id: string
  raw_id: string
  status: string
}

export interface IngestJobListResponse {
  items: IngestJob[]
}

/**
 * 上传知识库文件
 */
export async function uploadKnowledgeFile(
  file: File,
  sourceType = 'user_upload',
  tags?: string[]
): Promise<UploadResponse> {
  const formData = new FormData()
  formData.append('file', file)
  formData.append('source_type', sourceType)
  if (tags && tags.length > 0) {
    formData.append('tags', JSON.stringify(tags))
  }

  const response = await fetch(`${API_BASE}/upload`, {
    method: 'POST',
    headers: authHeaders(),
    body: formData
  })

  if (!response.ok) {
    let msg = '上传失败'
    try {
      const error = await response.json()
      msg = error.detail || msg
    } catch {
      // ignore
    }
    throw new Error(msg)
  }

  return response.json()
}

/**
 * 获取当前用户的入库任务列表
 */
export async function listIngestJobs(limit: number = 50): Promise<IngestJobListResponse> {
  const params = new URLSearchParams({
    limit: String(limit)
  })

  const response = await fetch(`${API_BASE}/jobs?${params.toString()}`, {
    headers: authHeaders()
  })
  if (!response.ok) {
    let msg = '获取任务列表失败'
    try {
      const error = await response.json()
      msg = error.detail || msg
    } catch {
      // ignore
    }
    throw new Error(msg)
  }
  return response.json()
}

/**
 * 获取单个入库任务详情
 */
export async function getIngestJob(jobId: string): Promise<IngestJob> {
  const response = await fetch(`${API_BASE}/jobs/${jobId}`, {
    headers: authHeaders()
  })
  if (!response.ok) {
    let msg = '获取任务详情失败'
    try {
      const error = await response.json()
      msg = error.detail || msg
    } catch {
      // ignore
    }
    throw new Error(msg)
  }
  return response.json()
}

/**
 * 查看某个 raw_id 对应的知识单元列表（简略信息）
 */
export interface RawUnitItem {
  unit_id: string
  title?: string
  question: string
  answer: string
  source_url: string
  updated_at: string
}

export interface RawUnitListResponse {
  items: RawUnitItem[]
}

export async function listRawUnits(rawId: string): Promise<RawUnitListResponse> {
  const response = await fetch(`${API_BASE}/raw/${rawId}/units`, {
    headers: authHeaders()
  })
  if (!response.ok) {
    let msg = '获取文档知识单元失败'
    try {
      const error = await response.json()
      msg = error.detail || msg
    } catch {
      // ignore
    }
    throw new Error(msg)
  }
  return response.json()
}