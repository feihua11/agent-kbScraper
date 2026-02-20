<template>
  <div class="chat-page-test">
    <h1>Chat Page Test</h1>
    <p>如果你看到这个，说明路由和基本渲染正常</p>
    <p>Token: {{ token ? '已设置' : '未设置' }}</p>
    <p>User: {{ user ? user.username : '未登录' }}</p>
    <button @click="testAPI">测试API</button>
    <div v-if="apiResult">{{ apiResult }}</div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { useAuthStore } from '../stores/auth'
import apiClient from '../api/auth'

const authStore = useAuthStore()
const token = ref(authStore.token)
const user = ref(authStore.user)
const apiResult = ref('')

async function testAPI() {
  try {
    const response = await apiClient.get('/sessions', { params: { limit: 10 } })
    apiResult.value = 'API成功: ' + JSON.stringify(response.data)
  } catch (error: any) {
    apiResult.value = 'API失败: ' + (error.response?.data?.detail || error.message)
  }
}
</script>

<style scoped>
.chat-page-test {
  padding: 40px;
}
</style>


