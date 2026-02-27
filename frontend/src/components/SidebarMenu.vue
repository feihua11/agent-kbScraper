<template>
  <div class="sidebar-menu">
    <div class="menu-item" :class="{ active: currentRoute === '/chat' }" @click="navigate('/chat')">
      <span class="menu-icon">💬</span>
      <span class="menu-text">聊天助手</span>
    </div>
    <div class="menu-item" :class="{ active: currentRoute === '/knowledge' }" @click="navigate('/knowledge')">
      <span class="menu-icon">📁</span>
      <span class="menu-text">知识管理</span>
    </div>
    <div class="menu-item" :class="{ active: currentRoute === '/trace' }" @click="navigate('/trace')">
      <span class="menu-icon">📊</span>
      <span class="menu-text">理论回溯</span>
    </div>
    <div class="menu-item" :class="{ active: currentRoute === '/monitoring' }" @click="navigate('/monitoring')">
      <span class="menu-icon">📈</span>
      <span class="menu-text">系统监控</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'

const route = useRoute()
const router = useRouter()

const currentRoute = computed(() => route.path)

function navigate(path: string) {
  router.push(path)
}
</script>

<style scoped>
.sidebar-menu {
  padding: 16px 0;
}

.menu-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 24px;
  cursor: pointer;
  transition: all 0.2s;
  color: #666;
}

.menu-item:hover {
  background: #f5f5f5;
  color: #1890ff;
}

.menu-item.active {
  background: #e6f7ff;
  color: #1890ff;
  border-right: 3px solid #1890ff;
  font-weight: 500;
}

.menu-icon {
  font-size: 18px;
  width: 24px;
  text-align: center;
}

.menu-text {
  font-size: 14px;
}
</style>
