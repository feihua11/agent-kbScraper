<template>
  <div class="file-table-container">
    <div class="table-header">
      <div class="table-actions">
        <button
          v-if="selectedFiles.length > 0"
          class="action-button delete-button"
          @click="handleBatchDelete"
        >
          删除选中 ({{ selectedFiles.length }})
        </button>
      </div>
    </div>

    <div class="table-wrapper">
      <table class="file-table">
        <thead>
          <tr>
            <th class="checkbox-col">
              <input
                type="checkbox"
                :checked="allSelected"
                @change="toggleSelectAll"
              />
            </th>
            <th class="name-col">文件名</th>
            <th class="type-col">文件类型</th>
            <th class="size-col">文件大小</th>
            <th class="time-col">上传时间</th>
            <th class="status-col">状态</th>
            <th class="action-col">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="file in files"
            :key="file.file_id"
            class="table-row"
            :class="{ selected: selectedFiles.includes(file.file_id) }"
          >
            <td class="checkbox-col">
              <input
                type="checkbox"
                :checked="selectedFiles.includes(file.file_id)"
                @change="toggleSelect(file.file_id)"
              />
            </td>
            <td class="name-col">
              <div class="file-name-cell">
                <span class="file-icon">{{ getFileIcon(file.file_type) }}</span>
                <span class="file-name">{{ file.file_name }}</span>
              </div>
            </td>
            <td class="type-col">{{ file.file_type }}</td>
            <td class="size-col">{{ formatFileSize(file.size) }}</td>
            <td class="time-col">{{ formatTime(file.upload_time) }}</td>
            <td class="status-col">
              <FileStatusTag :file="file" />
            </td>
            <td class="action-col">
              <div class="action-buttons">
                <button class="action-btn view-btn" @click="handleView(file)">查看</button>
                <button class="action-btn delete-btn" @click="handleDelete(file)">删除</button>
                <button
                  v-if="file.status === 'failed'"
                  class="action-btn retry-btn"
                  @click="handleRetry(file)"
                >
                  重试
                </button>
                <button class="action-btn more-btn">⋯</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="files.length === 0 && !loading" class="empty-state">
      <p>暂无文件</p>
    </div>

    <div v-if="loading" class="loading-state">
      <p>加载中...</p>
    </div>

    <div v-if="total > 0" class="pagination">
      <div class="pagination-info">
        显示 {{ (currentPage - 1) * pageSize + 1 }}-{{ Math.min(currentPage * pageSize, total) }} 条 / 共 {{ total }} 条
      </div>
      <div class="pagination-controls">
        <button
          class="page-btn"
          :disabled="currentPage === 1"
          @click="handlePageChange(currentPage - 1)"
        >
          ‹
        </button>
        <button
          v-for="page in visiblePages"
          :key="page"
          class="page-btn"
          :class="{ active: page === currentPage }"
          @click="handlePageChange(page)"
        >
          {{ page }}
        </button>
        <button
          class="page-btn"
          :disabled="currentPage >= totalPages"
          @click="handlePageChange(currentPage + 1)"
        >
          ›
        </button>
        <select v-model="localPageSize" @change="handlePageSizeChange" class="page-size-select">
          <option :value="10">10 / 页</option>
          <option :value="20">20 / 页</option>
          <option :value="50">50 / 页</option>
        </select>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import type { FileItem } from '../types/knowledge'
import { useKnowledgeStore } from '../stores/knowledge'
import FileStatusTag from './FileStatusTag.vue'

const props = defineProps<{
  files: FileItem[]
  loading: boolean
  currentPage: number
  pageSize: number
  total: number
}>()

const emit = defineEmits<{
  (e: 'page-change', page: number): void
  (e: 'page-size-change', size: number): void
  (e: 'delete', file: FileItem): void
  (e: 'retry', file: FileItem): void
  (e: 'view', file: FileItem): void
}>()

const knowledgeStore = useKnowledgeStore()
const selectedFiles = ref<string[]>([])
const localPageSize = ref(props.pageSize)

const allSelected = computed(() => {
  return props.files.length > 0 && selectedFiles.value.length === props.files.length
})

const totalPages = computed(() => Math.ceil(props.total / props.pageSize))

const visiblePages = computed(() => {
  const pages: number[] = []
  const maxVisible = 5
  let start = Math.max(1, props.currentPage - 2)
  let end = Math.min(totalPages.value, start + maxVisible - 1)
  if (end - start < maxVisible - 1) {
    start = Math.max(1, end - maxVisible + 1)
  }
  for (let i = start; i <= end; i++) {
    pages.push(i)
  }
  return pages
})

watch(() => props.pageSize, (newSize) => {
  localPageSize.value = newSize
})

function toggleSelectAll() {
  if (allSelected.value) {
    selectedFiles.value = []
  } else {
    selectedFiles.value = props.files.map(f => f.file_id)
  }
}

function toggleSelect(fileId: string) {
  const index = selectedFiles.value.indexOf(fileId)
  if (index >= 0) {
    selectedFiles.value.splice(index, 1)
  } else {
    selectedFiles.value.push(fileId)
  }
}

async function handleBatchDelete() {
  if (!confirm(`确定要删除选中的 ${selectedFiles.value.length} 个文件吗？`)) {
    return
  }
  
  for (const fileId of selectedFiles.value) {
    try {
      await knowledgeStore.deleteFile(fileId)
    } catch (error) {
      console.error('删除文件失败:', error)
    }
  }
  selectedFiles.value = []
}

function handleDelete(file: FileItem) {
  if (!confirm(`确定要删除文件 "${file.file_name}" 吗？`)) {
    return
  }
  emit('delete', file)
}

function handleRetry(file: FileItem) {
  emit('retry', file)
}

function handleView(file: FileItem) {
  emit('view', file)
}

function handlePageChange(page: number) {
  emit('page-change', page)
}

function handlePageSizeChange() {
  emit('page-size-change', localPageSize.value)
}

function getFileIcon(fileType: string): string {
  const iconMap: Record<string, string> = {
    '.docx': 'W',
    '.pdf': 'P',
    '.csv': 'G',
    '.json': 'U',
    '.md': 'M',
    '.txt': 'T',
    '.xlsx': 'X',
    '.xls': 'X',
  }
  return iconMap[fileType.toLowerCase()] || '📄'
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return bytes + ' B'
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB'
  if (bytes < 1024 * 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(1) + ' MB'
  return (bytes / (1024 * 1024 * 1024)).toFixed(1) + ' GB'
}

function formatTime(timeStr: string): string {
  const date = new Date(timeStr)
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  const hours = String(date.getHours()).padStart(2, '0')
  const minutes = String(date.getMinutes()).padStart(2, '0')
  return `${year}-${month}-${day} ${hours}:${minutes}`
}
</script>

<style scoped>
.file-table-container {
  background: white;
  border-radius: 8px;
  overflow: hidden;
}

.table-header {
  padding: 16px;
  border-bottom: 1px solid #e0e0e0;
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.table-actions {
  display: flex;
  gap: 8px;
}

.action-button {
  padding: 6px 16px;
  border: none;
  border-radius: 4px;
  font-size: 14px;
  cursor: pointer;
  transition: all 0.2s;
}

.delete-button {
  background: #ff4d4f;
  color: white;
}

.delete-button:hover {
  background: #ff7875;
}

.table-wrapper {
  overflow-x: auto;
}

.file-table {
  width: 100%;
  border-collapse: collapse;
}

.file-table thead {
  background: #fafafa;
}

.file-table th {
  padding: 12px 16px;
  text-align: left;
  font-size: 14px;
  font-weight: 600;
  color: #333;
  border-bottom: 1px solid #e0e0e0;
}

.file-table td {
  padding: 12px 16px;
  font-size: 14px;
  color: #666;
  border-bottom: 1px solid #f0f0f0;
}

.file-table tbody tr:hover {
  background: #f5f5f5;
}

.file-table tbody tr.selected {
  background: #e6f7ff;
}

.checkbox-col {
  width: 50px;
  text-align: center;
}

.name-col {
  min-width: 200px;
}

.type-col {
  width: 100px;
}

.size-col {
  width: 120px;
}

.time-col {
  width: 180px;
}

.status-col {
  width: 120px;
}

.action-col {
  width: 200px;
}

.file-name-cell {
  display: flex;
  align-items: center;
  gap: 8px;
}

.file-icon {
  width: 24px;
  height: 24px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #e6f7ff;
  color: #1890ff;
  border-radius: 4px;
  font-size: 12px;
  font-weight: 600;
}

.file-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.action-buttons {
  display: flex;
  gap: 8px;
  align-items: center;
}

.action-btn {
  padding: 4px 12px;
  border: 1px solid #d9d9d9;
  border-radius: 4px;
  background: white;
  color: #666;
  font-size: 12px;
  cursor: pointer;
  transition: all 0.2s;
}

.action-btn:hover {
  border-color: #1890ff;
  color: #1890ff;
}

.delete-btn:hover {
  border-color: #ff4d4f;
  color: #ff4d4f;
}

.retry-btn {
  border-color: #1890ff;
  color: #1890ff;
}

.more-btn {
  padding: 4px 8px;
  font-size: 16px;
  line-height: 1;
}

.empty-state,
.loading-state {
  padding: 40px;
  text-align: center;
  color: #999;
}

.pagination {
  padding: 16px;
  border-top: 1px solid #e0e0e0;
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.pagination-info {
  font-size: 14px;
  color: #666;
}

.pagination-controls {
  display: flex;
  gap: 8px;
  align-items: center;
}

.page-btn {
  min-width: 32px;
  height: 32px;
  padding: 0 8px;
  border: 1px solid #d9d9d9;
  border-radius: 4px;
  background: white;
  color: #666;
  font-size: 14px;
  cursor: pointer;
  transition: all 0.2s;
}

.page-btn:hover:not(:disabled) {
  border-color: #1890ff;
  color: #1890ff;
}

.page-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.page-btn.active {
  background: #1890ff;
  border-color: #1890ff;
  color: white;
}

.page-size-select {
  padding: 4px 8px;
  border: 1px solid #d9d9d9;
  border-radius: 4px;
  font-size: 14px;
  cursor: pointer;
}
</style>
