import type { FileItem, FileListResponse, UploadResponse, FileDetailResponse } from '../types/knowledge'

const API_BASE = '/api/kb'

/**
 * 上传文件
 */
export async function uploadFile(file: File): Promise<UploadResponse> {
  const formData = new FormData()
  formData.append('file', file)

  const response = await fetch(`${API_BASE}/upload`, {
    method: 'POST',
    body: formData
  })

  if (!response.ok) {
    const error = await response.json()
    throw new Error(error.detail || '上传失败')
  }

  return response.json()
}

/**
 * 获取文件列表
 */
export async function getFiles(
  page: number = 1,
  pageSize: number = 10,
  status?: string
): Promise<FileListResponse> {
  const params = new URLSearchParams({
    page: page.toString(),
    page_size: pageSize.toString()
  })
  
  if (status) {
    params.append('status', status)
  }

  const response = await fetch(`${API_BASE}/files?${params}`)

  if (!response.ok) {
    const error = await response.json()
    throw new Error(error.detail || '获取文件列表失败')
  }

  return response.json()
}

/**
 * 获取文件详情
 */
export async function getFileDetail(fileId: string): Promise<FileDetailResponse> {
  const response = await fetch(`${API_BASE}/files/${fileId}`)

  if (!response.ok) {
    const error = await response.json()
    throw new Error(error.detail || '获取文件详情失败')
  }

  return response.json()
}

/**
 * 删除文件
 */
export async function deleteFile(fileId: string): Promise<void> {
  const response = await fetch(`${API_BASE}/files/${fileId}`, {
    method: 'DELETE'
  })

  if (!response.ok) {
    const error = await response.json()
    throw new Error(error.detail || '删除文件失败')
  }
}

/**
 * 重试处理文件
 */
export async function retryFile(fileId: string): Promise<void> {
  const response = await fetch(`${API_BASE}/files/${fileId}/retry`, {
    method: 'POST'
  })

  if (!response.ok) {
    const error = await response.json()
    throw new Error(error.detail || '重试处理失败')
  }
}











