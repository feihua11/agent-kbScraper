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
    const allowedTypes = ['.md', '.txt'] // 当前后端实现仅支持 txt/md
  const validFiles = files.filter(file => {
    const ext = '.' + file.name.split('.').pop()?.toLowerCase()
    return allowedTypes.includes(ext)
  })

  if (validFiles.length === 0) {
    alert('不支持的文件类型。当前仅支持: md, txt')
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

    const response = await knowledgeAPI.uploadKnowledgeFile(file)

    uploadingFile.progressPercent = 100
    uploadingFile.statusText = '上传成功，正在刷新任务列表...'

    // 等待任务列表刷新，避免界面显示「0 个任务」
    await knowledgeStore.fetchJobs()
    uploadingFile.statusText = `上传成功，任务已创建（${response.job_id}）`
    emit('uploaded')
  } catch (error) {
    uploadingFile.statusText = '上传失败: ' + (error as Error).message
    uploadingFile.progressPercent = undefined
    console.error('上传文件失败:', error)
  }
}

// 旧的针对 /files 接口的轮询逻辑暂时移除，后续可根据 /api/kb/jobs 需要再扩展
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

