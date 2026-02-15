<template>
  <div class="status-tag" :class="statusClass">
    <span class="status-text">{{ statusText }}</span>
    <div v-if="showProgress && progressPercent !== undefined" class="progress-bar">
      <div class="progress-fill" :style="{ width: `${progressPercent}%` }"></div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { FileStatus, ProgressStage, FileItem } from '../types/knowledge'

const props = defineProps<{
  file?: FileItem
  status?: FileStatus
  progressStage?: ProgressStage
  progressPercent?: number
}>()

const fileStatus = computed(() => props.file?.status || props.status || 'processing')
const fileProgressStage = computed(() => props.file?.progress_stage || props.progressStage)
const fileProgressPercent = computed(() => props.file?.progress_percent || props.progressPercent)

const statusClass = computed(() => {
  return {
    'status-processed': fileStatus.value === 'processed',
    'status-processing': fileStatus.value === 'processing',
    'status-failed': fileStatus.value === 'failed'
  }
})

const statusText = computed(() => {
  if (fileStatus.value === 'processed') return '已处理'
  if (fileStatus.value === 'processing') {
    if (fileProgressStage.value) {
      const stageMap: Record<ProgressStage, string> = {
        uploading: '上传中',
        extracting: '提取中',
        generalizing: '泛化中',
        embedding: '向量化中',
        indexing: '索引中',
        done: '已完成'
      }
      return stageMap[fileProgressStage.value] || '处理中'
    }
    return '处理中'
  }
  if (fileStatus.value === 'failed') return '失败'
  return '未知'
})

const showProgress = computed(() => {
  return fileStatus.value === 'processing' && fileProgressPercent.value !== undefined
})
</script>

<style scoped>
.status-tag {
  display: inline-flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
}

.status-text {
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 12px;
  font-weight: 500;
}

.status-processed .status-text {
  background-color: #e6f7e6;
  color: #52c41a;
}

.status-processing .status-text {
  background-color: #e6f4ff;
  color: #1890ff;
}

.status-failed .status-text {
  background-color: #fff1f0;
  color: #ff4d4f;
}

.progress-bar {
  width: 100px;
  height: 4px;
  background-color: #f0f0f0;
  border-radius: 2px;
  overflow: hidden;
}

.progress-fill {
  height: 100%;
  background-color: #1890ff;
  transition: width 0.3s ease;
}
</style>

