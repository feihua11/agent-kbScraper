import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import type { FileItem } from '../types/knowledge'
import * as knowledgeAPI from '../api/knowledge'

export const useKnowledgeStore = defineStore('knowledge', () => {
  // 状态
  const files = ref<FileItem[]>([])
  const loading = ref(false)
  const total = ref(0)
  const currentPage = ref(1)
  const pageSize = ref(10)
  const activeTab = ref<'uploaded' | 'failed'>('uploaded')

  // 计算属性
  const totalFiles = computed(() => total.value)
  const latestUploadTime = computed(() => {
    if (files.value.length === 0) return null
    const times = files.value.map(f => new Date(f.upload_time).getTime())
    return new Date(Math.max(...times)).toLocaleString('zh-CN')
  })

  // 获取文件列表
  async function fetchFiles() {
    loading.value = true
    try {
      const status = activeTab.value === 'failed' ? 'failed' : undefined
      const response = await knowledgeAPI.getFiles(currentPage.value, pageSize.value, status)
      files.value = response.items
      total.value = response.total
    } catch (error) {
      console.error('获取文件列表失败:', error)
      throw error
    } finally {
      loading.value = false
    }
  }

  // 上传文件
  async function uploadFile(file: File) {
    try {
      const response = await knowledgeAPI.uploadFile(file)
      // 上传后刷新列表
      await fetchFiles()
      return response
    } catch (error) {
      console.error('上传文件失败:', error)
      throw error
    }
  }

  // 删除文件
  async function deleteFile(fileId: string) {
    try {
      await knowledgeAPI.deleteFile(fileId)
      // 删除后刷新列表
      await fetchFiles()
    } catch (error) {
      console.error('删除文件失败:', error)
      throw error
    }
  }

  // 重试处理
  async function retryFile(fileId: string) {
    try {
      await knowledgeAPI.retryFile(fileId)
      // 重试后刷新列表
      await fetchFiles()
    } catch (error) {
      console.error('重试处理失败:', error)
      throw error
    }
  }

  // 刷新单个文件状态
  async function refreshFile(fileId: string) {
    try {
      const detail = await knowledgeAPI.getFileDetail(fileId)
      const index = files.value.findIndex(f => f.file_id === fileId)
      if (index !== -1) {
        files.value[index] = detail
      }
    } catch (error) {
      console.error('刷新文件状态失败:', error)
    }
  }

  // 设置活动标签
  function setActiveTab(tab: 'uploaded' | 'failed') {
    activeTab.value = tab
    currentPage.value = 1
    fetchFiles()
  }

  // 初始化
  async function init() {
    await fetchFiles()
  }

  return {
    // 状态
    files,
    loading,
    total,
    currentPage,
    pageSize,
    activeTab,
    // 计算属性
    totalFiles,
    latestUploadTime,
    // 方法
    fetchFiles,
    uploadFile,
    deleteFile,
    retryFile,
    refreshFile,
    setActiveTab,
    init
  }
})











