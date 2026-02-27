import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import type { IngestJob } from '../api/knowledge'
import * as knowledgeAPI from '../api/knowledge'

export const useKnowledgeStore = defineStore('knowledge', () => {
  // 状态
  const jobs = ref<IngestJob[]>([])
  const loading = ref(false)
  const total = ref(0)
  const activeTab = ref<'all' | 'failed'>('all')

  // 计算属性
  const totalFiles = computed(() => jobs.value.length)
  const latestUploadTime = computed(() => {
    if (jobs.value.length === 0) return null
    const times = jobs.value.map(j => new Date(j.created_at).getTime())
    return new Date(Math.max(...times)).toLocaleString('zh-CN')
  })

  const filteredJobs = computed(() => {
    if (activeTab.value === 'failed') {
      return jobs.value.filter(j => j.status === 'failed')
    }
    return jobs.value
  })

  // 获取任务列表
  async function fetchJobs() {
    loading.value = true
    try {
      const response = await knowledgeAPI.listIngestJobs(50)
      jobs.value = response.items
      total.value = response.items.length
    } catch (error) {
      console.error('获取入库任务列表失败:', error)
      throw error
    } finally {
      loading.value = false
    }
  }

  // 上传文件（返回 job 信息）
  async function uploadFile(file: File) {
    try {
      const resp = await knowledgeAPI.uploadKnowledgeFile(file)
      // 上传后刷新列表
      await fetchJobs()
      return resp
    } catch (error) {
      console.error('上传知识库文件失败:', error)
      throw error
    }
  }

  // 刷新单个任务
  async function refreshJob(jobId: string) {
    try {
      const detail = await knowledgeAPI.getIngestJob(jobId)
      const index = jobs.value.findIndex(j => j.job_id === jobId)
      if (index !== -1) {
        jobs.value[index] = detail
      } else {
        jobs.value.unshift(detail)
      }
    } catch (error) {
      console.error('刷新任务状态失败:', error)
    }
  }

  // 设置活动标签
  function setActiveTab(tab: 'all' | 'failed') {
    activeTab.value = tab
  }

  // 初始化
  async function init() {
    await fetchJobs()
  }

  return {
    // 状态
    jobs,
    loading,
    total,
    activeTab,
    // 计算属性
    totalFiles,
    latestUploadTime,
    filteredJobs,
    // 方法
    fetchJobs,
    uploadFile,
    refreshJob,
    setActiveTab,
    init
  }
})
