<template>
  <div class="upload-card">
    <div
      class="upload-area"
      :class="{ 'drag-over': isDragOver }"
      @drop="handleDrop"
      @dragover.prevent="handleDragOver"
      @dragleave="handleDragLeave"
      @click="triggerFileInput"
    >
      <input
        ref="fileInput"
        type="file"
        multiple
        style="display: none"
        @change="handleFileSelect"
        accept=".docx,.pdf,.csv,.json,.md,.txt"
      />
      <div class="upload-content">
        <div class="upload-icon">📁</div>
        <p class="upload-text">将文件拖拽到此处，或点击上传</p>
        <p class="upload-hint">支持格式: docx, pdf, csv, json, md, txt</p>
        <p class="upload-hint">最大文件大小: 1GB</p>
      </div>
    </div>

    <div class="upload-actions">
      <button class="action-button select-button" @click="triggerFileInput">
        选择文件
      </button>
    </div>

    <div v-if="uploadingFiles.length > 0" class="upload-progress-list">
      <div
        v-for="file in uploadingFiles"
        :key="file.id"
        class="upload-progress-item"
      >
        <div class="progress-header">
          <span class="file-name">{{ file.name }}</span>
          <span class="file-status">{{ file.statusText }}</span>
        </div>
        <div v-if="file.progressPercent !== undefined" class="progress-bar-container">
          <div class="progress-bar">
            <div
              class="progress-fill"
              :style="{ width: `${file.progressPercent}%` }"
            ></div>
          </div>
          <span class="progress-text">{{ file.progressPercent }}%</span>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useKnowledgeStore } from '../stores/knowledge'
import * as knowledgeAPI from '../api/knowledge'

const emit = defineEmits<{
  (e: 'uploaded'): void
}>()

const knowledgeStore = useKnowledgeStore()
const fileInput = ref<HTMLInputElement | null>(null)
const isDragOver = ref(false)

interface UploadingFile {
  id: string
  name: string
  file: File
  progressPercent?: number
  statusText: string
}

const uploadingFiles = ref<UploadingFile[]>([])

function triggerFileInput() {
  fileInput.value?.click()
}

function handleFileSelect(event: Event) {
  const target = event.target as HTMLInputElement
  if (target.files) {
    handleFiles(Array.from(target.files))
  }
}

function handleDragOver() {
  isDragOver.value = true
}

function handleDragLeave() {
  isDragOver.value = false
}

function handleDrop(event: DragEvent) {
  isDragOver.value = false
  if (event.dataTransfer?.files) {
    handleFiles(Array.from(event.dataTransfer.files))
  }
}

async function handleFiles(files: File[]) {
  // 过滤支持的文件类型
  const allowedTypes = ['.docx', '.pdf', '.csv', '.json', '.md', '.txt']
  const validFiles = files.filter(file => {
    const ext = '.' + file.name.split('.').pop()?.toLowerCase()
    return allowedTypes.includes(ext)
  })

  if (validFiles.length === 0) {
    alert('不支持的文件类型。支持的类型: docx, pdf, csv, json, md, txt')
    return
  }

  // 检查文件大小 (1GB)
  const maxSize = 1024 * 1024 * 1024
  const oversizedFiles = validFiles.filter(file => file.size > maxSize)
  if (oversizedFiles.length > 0) {
    alert(`以下文件超过 1GB 限制:\n${oversizedFiles.map(f => f.name).join('\n')}`)
    return
  }

  // 上传文件
  for (const file of validFiles) {
    await uploadSingleFile(file)
  }
}

async function uploadSingleFile(file: File) {
  const fileId = Date.now().toString() + Math.random().toString(36).substr(2, 9)
  const uploadingFile: UploadingFile = {
    id: fileId,
    name: file.name,
    file,
    progressPercent: 0,
    statusText: '上传中...'
  }
  uploadingFiles.value.push(uploadingFile)

  try {
    // 上传文件
    uploadingFile.progressPercent = 50
    uploadingFile.statusText = '上传中...'
    
    const response = await knowledgeAPI.uploadFile(file)
    
    uploadingFile.progressPercent = 100
    uploadingFile.statusText = '上传成功，处理中...'
    
    // 轮询文件状态
    pollFileStatus(response.file_id, uploadingFile)
    
    emit('uploaded')
  } catch (error) {
    uploadingFile.statusText = '上传失败: ' + (error as Error).message
    uploadingFile.progressPercent = undefined
    console.error('上传文件失败:', error)
  }
}

async function pollFileStatus(fileId: string, uploadingFile: UploadingFile) {
  const maxAttempts = 60 // 最多轮询 60 次（5分钟）
  let attempts = 0

  const interval = setInterval(async () => {
    attempts++
    try {
      const detail = await knowledgeAPI.getFileDetail(fileId)
      
      if (detail.status === 'processed') {
        uploadingFile.statusText = '处理完成'
        uploadingFile.progressPercent = 100
        clearInterval(interval)
        // 3秒后移除
        setTimeout(() => {
          const index = uploadingFiles.value.findIndex(f => f.id === uploadingFile.id)
          if (index !== -1) {
            uploadingFiles.value.splice(index, 1)
          }
        }, 3000)
      } else if (detail.status === 'failed') {
        uploadingFile.statusText = '处理失败: ' + (detail.error_message || '未知错误')
        uploadingFile.progressPercent = undefined
        clearInterval(interval)
      } else if (detail.status === 'processing') {
        uploadingFile.statusText = getStatusText(detail.progress_stage) || '处理中...'
        uploadingFile.progressPercent = detail.progress_percent || 50
      }
    } catch (error) {
      console.error('获取文件状态失败:', error)
    }

    if (attempts >= maxAttempts) {
      clearInterval(interval)
      uploadingFile.statusText = '处理超时'
    }
  }, 5000) // 每5秒轮询一次
}

function getStatusText(stage?: string): string {
  const stageMap: Record<string, string> = {
    uploading: '上传中',
    extracting: '提取中',
    generalizing: '泛化中',
    embedding: '向量化中',
    indexing: '索引中',
    done: '已完成'
  }
  return stageMap[stage || ''] || '处理中...'
}
</script>

<style scoped>
.upload-card {
  background: white;
  border-radius: 8px;
  padding: 24px;
  margin-bottom: 24px;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.1);
}

.upload-area {
  border: 2px dashed #d9d9d9;
  border-radius: 8px;
  padding: 48px;
  text-align: center;
  cursor: pointer;
  transition: all 0.3s;
  background: #fafafa;
}

.upload-area:hover {
  border-color: #1890ff;
  background: #f0f7ff;
}

.upload-area.drag-over {
  border-color: #1890ff;
  background: #e6f4ff;
}

.upload-content {
  pointer-events: none;
}

.upload-icon {
  font-size: 48px;
  margin-bottom: 16px;
}

.upload-text {
  font-size: 16px;
  color: #333;
  margin: 0 0 8px 0;
}

.upload-hint {
  font-size: 14px;
  color: #999;
  margin: 4px 0;
}

.upload-actions {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
  margin-top: 16px;
}

.action-button {
  padding: 8px 16px;
  border: 1px solid #d9d9d9;
  border-radius: 4px;
  background: white;
  cursor: pointer;
  font-size: 14px;
  transition: all 0.3s;
}

.action-button:hover {
  border-color: #1890ff;
  color: #1890ff;
}

.select-button {
  background: #1890ff;
  color: white;
  border-color: #1890ff;
}

.select-button:hover {
  background: #40a9ff;
  border-color: #40a9ff;
  color: white;
}

.upload-progress-list {
  margin-top: 24px;
  border-top: 1px solid #e0e0e0;
  padding-top: 16px;
}

.upload-progress-item {
  margin-bottom: 16px;
  padding: 12px;
  background: #fafafa;
  border-radius: 4px;
}

.progress-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
}

.file-name {
  font-size: 14px;
  color: #333;
  font-weight: 500;
}

.file-status {
  font-size: 12px;
  color: #666;
}

.progress-bar-container {
  display: flex;
  align-items: center;
  gap: 12px;
}

.progress-bar {
  flex: 1;
  height: 8px;
  background: #f0f0f0;
  border-radius: 4px;
  overflow: hidden;
}

.progress-fill {
  height: 100%;
  background: #1890ff;
  transition: width 0.3s ease;
}

.progress-text {
  font-size: 12px;
  color: #666;
  min-width: 40px;
  text-align: right;
}
</style>

