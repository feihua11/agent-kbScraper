// 文件状态类型
export type FileStatus = 'processed' | 'processing' | 'failed'

// 处理阶段类型
export type ProgressStage = 'uploading' | 'extracting' | 'generalizing' | 'embedding' | 'indexing' | 'done'

// 文件项接口
export interface FileItem {
  file_id: string
  file_name: string
  file_type: string
  size: number
  upload_time: string
  status: FileStatus
  progress_stage?: ProgressStage
  progress_percent?: number
  error_message?: string
}

// 文件列表响应
export interface FileListResponse {
  total: number
  items: FileItem[]
}

// 上传响应
export interface UploadResponse {
  file_id: string
  file_name: string
  status: string
}

// 文件详情响应
export interface FileDetailResponse extends FileItem {
  knowledge_unit_count?: number
}











