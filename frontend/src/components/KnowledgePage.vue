<template>
  <div class="knowledge-page">
    <Header />
    <div class="knowledge-container">
      <div class="knowledge-sidebar-left">
        <SidebarMenu />
      </div>
      <div class="knowledge-main">
        <div class="page-header">
          <h1 class="page-title">知识库管理</h1>
        </div>

        <div class="tabs">
          <button
            class="tab-button"
            :class="{ active: activeTab === 'uploaded' }"
            @click="handleTabChange('uploaded')"
          >
            已上传
          </button>
          <button
            class="tab-button"
            :class="{ active: activeTab === 'failed' }"
            @click="handleTabChange('failed')"
          >
            上传失败
          </button>
        </div>

        <div class="stats-bar">
          <span class="stat-item">当前共有 {{ totalFiles }} 个文档</span>
          <span v-if="latestUploadTime" class="stat-item">最近上传时间: {{ latestUploadTime }}</span>
        </div>

        <UploadCard @uploaded="handleFileUploaded" />

        <FileTable
          :files="files"
          :loading="loading"
          :current-page="currentPage"
          :page-size="pageSize"
          :total="total"
          @page-change="handlePageChange"
          @page-size-change="handlePageSizeChange"
          @delete="handleDelete"
          @retry="handleRetry"
          @view="handleView"
        />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, watch } from 'vue'
import Header from './Header.vue'
import SidebarMenu from './SidebarMenu.vue'
import UploadCard from './UploadCard.vue'
import FileTable from './FileTable.vue'
import { useKnowledgeStore } from '../stores/knowledge'
import type { FileItem } from '../types/knowledge'

const knowledgeStore = useKnowledgeStore()

const {
  files,
  loading,
  total,
  currentPage,
  pageSize,
  activeTab,
  totalFiles,
  latestUploadTime,
  fetchFiles,
  deleteFile,
  retryFile,
  setActiveTab
} = knowledgeStore

function handleTabChange(tab: 'uploaded' | 'failed') {
  setActiveTab(tab)
}

function handlePageChange(page: number) {
  knowledgeStore.currentPage = page
  fetchFiles()
}

function handlePageSizeChange(size: number) {
  knowledgeStore.pageSize = size
  knowledgeStore.currentPage = 1
  fetchFiles()
}

async function handleDelete(file: FileItem) {
  try {
    await deleteFile(file.file_id)
  } catch (error) {
    alert('删除失败: ' + (error as Error).message)
  }
}

async function handleRetry(file: FileItem) {
  try {
    await retryFile(file.file_id)
    alert('文件已加入处理队列')
  } catch (error) {
    alert('重试失败: ' + (error as Error).message)
  }
}

function handleView(file: FileItem) {
  alert(`文件: ${file.file_name}\n状态: ${file.status}\n大小: ${formatFileSize(file.size)}`)
}

function handleFileUploaded() {
  fetchFiles()
}

function formatFileSize(bytes: number): string {
  if (bytes === 0) return '0 B'
  const k = 1024
  const sizes = ['B', 'KB', 'MB', 'GB']
  const i = Math.floor(Math.log(bytes) / Math.log(k))
  return Math.round(bytes / Math.pow(k, i) * 100) / 100 + ' ' + sizes[i]
}

onMounted(() => {
  knowledgeStore.init()
})
</script>

<style scoped>
.knowledge-page {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background: #f5f5f5;
}

.knowledge-container {
  display: flex;
  flex: 1;
  overflow: hidden;
}

.knowledge-sidebar-left {
  width: 240px;
  background: white;
  border-right: 1px solid #e0e0e0;
  overflow-y: auto;
}

.knowledge-main {
  flex: 1;
  padding: 24px;
  overflow-y: auto;
  background: #f5f5f5;
}

.page-header {
  margin-bottom: 24px;
}

.page-title {
  font-size: 24px;
  font-weight: 600;
  color: #333;
  margin: 0;
}

.tabs {
  display: flex;
  gap: 8px;
  margin-bottom: 16px;
  border-bottom: 1px solid #e0e0e0;
}

.tab-button {
  padding: 12px 24px;
  background: none;
  border: none;
  border-bottom: 2px solid transparent;
  cursor: pointer;
  font-size: 14px;
  color: #666;
  transition: all 0.3s;
}

.tab-button:hover {
  color: #1890ff;
}

.tab-button.active {
  color: #1890ff;
  border-bottom-color: #1890ff;
}

.stats-bar {
  display: flex;
  gap: 24px;
  margin-bottom: 16px;
  padding: 12px;
  background: white;
  border-radius: 4px;
  font-size: 14px;
  color: #666;
}

.stat-item {
  display: inline-block;
}
</style>











