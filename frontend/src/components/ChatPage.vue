<template>
  <div class="chat-page">
    <Header />
    <div v-if="error" class="error-message">
      <p>页面加载出错: {{ error }}</p>
      <button @click="retry">重试</button>
    </div>
    <div v-else class="chat-container">
      <div class="chat-sidebar-left">
        <SessionSidebar v-if="mounted" />
        <div v-else class="loading-placeholder">加载中...</div>
      </div>
      <div class="chat-main">
        <PatientCard />
        <MessageList />
        <Composer />
      </div>
      <div class="chat-sidebar-right">
        <EvidencePanel />
      </div>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref, onErrorCaptured } from 'vue'
import Header from './Header.vue'
import SessionSidebar from './SessionSidebar.vue'
import MessageList from './MessageList.vue'
import Composer from './Composer.vue'
import EvidencePanel from './EvidencePanel.vue'
import PatientCard from './PatientCard.vue'
import { useChatStore } from '../stores/chat'

const mounted = ref(false)
const error = ref(null)
const chatStore = useChatStore()

// 捕获组件错误
onErrorCaptured((err, instance, info) => {
  console.error('组件错误:', err, info)
  error.value = err.message || '未知错误'
  return false
})

async function loadData() {
  try {
    console.log('ChatPage: 开始加载数据')
    error.value = null
    // 加载会话列表
    await chatStore.loadSessions()
    console.log('ChatPage: 会话列表加载成功')
    mounted.value = true
  } catch (err) {
    console.error('ChatPage: 加载会话列表失败:', err)
    let errorDetail = '未知错误'
    if (err && err.response && err.response.data) {
      errorDetail = err.response.data.detail || JSON.stringify(err.response.data)
    } else if (err && err.message) {
      errorDetail = err.message
    }
    error.value = errorDetail
    // 即使失败也显示界面
    mounted.value = true
  }
}

function retry() {
  mounted.value = false
  loadData()
}

onMounted(() => {
  console.log('ChatPage mounted')
  loadData()
})
</script>

<style scoped>
.chat-page {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background: #f5f5f5;
}

.chat-container {
  display: flex;
  flex: 1;
  overflow: hidden;
}

.chat-sidebar-left {
  width: 280px;
  background: #f5f5f5;
  border-right: 1px solid #e0e0e0;
  overflow-y: auto;
}

.chat-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  background: white;
  min-width: 0; /* 确保 flex 子元素可以正确收缩 */
  overflow: hidden; /* 防止内容溢出 */
}

.chat-sidebar-right {
  width: 400px;
  background: #fafafa;
  border-left: 1px solid #e0e0e0;
  overflow-y: auto;
}

.loading-placeholder {
  padding: 20px;
  text-align: center;
  color: #999;
}

.error-message {
  padding: 40px;
  text-align: center;
  color: #f56c6c;
}

.error-message button {
  margin-top: 16px;
  padding: 8px 16px;
  background: #1890ff;
  color: white;
  border: none;
  border-radius: 4px;
  cursor: pointer;
}
</style>
