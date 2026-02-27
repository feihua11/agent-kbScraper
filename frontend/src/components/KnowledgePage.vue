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
            :class="{ active: activeTab === 'all' }"
            @click="handleTabChange('all')"
          >
            全部任务
          </button>
          <button
            class="tab-button"
            :class="{ active: activeTab === 'failed' }"
            @click="handleTabChange('failed')"
          >
            失败任务
          </button>
        </div>

        <div class="stats-bar">
          <span class="stat-item">当前共有 {{ totalFiles }} 个上传任务</span>
          <span v-if="latestUploadTime" class="stat-item">最近上传时间: {{ latestUploadTime }}</span>
        </div>

        <UploadCard @uploaded="handleFileUploaded" />

        <FileTable
          :jobs="jobsToShow"
          :loading="loading"
          @refresh="handleRefresh"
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

const knowledgeStore = useKnowledgeStore()

const {
  jobs,
  loading,
  total,
  activeTab,
  totalFiles,
  latestUploadTime,
  filteredJobs,
  fetchJobs,
  setActiveTab
} = knowledgeStore

const jobsToShow = filteredJobs

function handleTabChange(tab: 'all' | 'failed') {
  setActiveTab(tab)
}

async function handleRefresh() {
  await fetchJobs()
}

function handleFileUploaded() {
  fetchJobs()
}

function handleView(job) {
  const msg = `文件: ${job.file_name}\n状态: ${job.status}\n已生成单元数: ${job.units_count ?? '-'}`
  alert(msg)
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











