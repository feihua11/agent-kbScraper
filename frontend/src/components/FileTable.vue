<template>
  <div class="file-table-container">
    <div class="table-header">
      <div class="table-actions">
        <button class="action-button refresh-button" @click="emit('refresh')">
          刷新
        </button>
      </div>
    </div>

    <div class="table-wrapper">
      <table class="file-table">
        <thead>
          <tr>
            <th class="checkbox-col"></th>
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
            v-for="job in jobs"
            :key="job.job_id"
            class="table-row"
          >
            <td class="checkbox-col">
              <!-- 预留批量操作，当前不选中 -->
            </td>
            <td class="name-col">
              <div class="file-name-cell">
                <span class="file-icon">📄</span>
                <span class="file-name">{{ job.file_name }}</span>
              </div>
            </td>
            <td class="type-col">{{ job.source_type }}</td>
            <td class="size-col">-</td>
            <td class="time-col">{{ formatTime(job.created_at) }}</td>
            <td class="status-col">
              <span
                class="status-tag"
                :class="job.status"
              >
                {{ renderStatus(job.status) }}
              </span>
            </td>
            <td class="action-col">
              <div class="action-buttons">
                <button class="action-btn view-btn" @click="handleView(job)">详情</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="jobs.length === 0 && !loading" class="empty-state">
      <p>暂无任务</p>
    </div>

    <div v-if="loading" class="loading-state">
      <p>加载中...</p>
    </div>

    <!-- 任务量通常不会太多，暂不分页，后续如有需要再扩展 -->
  </div>
</template>

<script setup lang="ts">
import type { IngestJob } from '../api/knowledge'

const props = defineProps<{
  jobs: IngestJob[]
  loading: boolean
}>()

const emit = defineEmits<{
  (e: 'refresh'): void
  (e: 'view', job: IngestJob): void
}>()

function formatTime(timeStr: string): string {
  const date = new Date(timeStr)
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  const hours = String(date.getHours()).padStart(2, '0')
  const minutes = String(date.getMinutes()).padStart(2, '0')
  return `${year}-${month}-${day} ${hours}:${minutes}`
}

function renderStatus(status: IngestJob['status']): string {
  switch (status) {
    case 'pending':
      return '待处理'
    case 'running':
      return '处理中'
    case 'succeeded':
      return '已完成'
    case 'failed':
      return '失败'
    default:
      return status
  }
}

function handleView(job: IngestJob) {
  emit('view', job)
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
