<template>
  <div class="header">
    <div class="header-content">
      <h1 class="header-title">智能问诊助手</h1>
      <div class="header-actions">
        <span class="header-subtitle">Medical Triage & Guidance Assistant</span>

        <!-- 顶部导航：在任意页面都可以在聊天 / 知识管理之间切换 -->
        <div class="header-nav" v-if="authStore.user">
          <span
            class="nav-link"
            :class="{ active: currentPath.startsWith('/chat') }"
            @click="goTo('/chat')"
          >
            聊天助手
          </span>
          <span
            class="nav-link"
            :class="{ active: currentPath.startsWith('/knowledge') }"
            @click="goTo('/knowledge')"
          >
            知识管理
          </span>
        </div>

        <!-- 用户信息区域 -->
        <div v-if="authStore.user" class="user-info">
          <el-dropdown trigger="click" @command="handleCommand">
            <div class="user-dropdown-trigger">
              <el-avatar :size="32" class="user-avatar">
                {{ getUserInitials(authStore.user.username) }}
              </el-avatar>
              <div class="user-details">
                <span class="user-name">{{ authStore.user.username }}</span>
                <span v-if="authStore.user.dept" class="user-dept">{{ authStore.user.dept }}</span>
              </div>
              <el-icon class="dropdown-icon"><ArrowDown /></el-icon>
            </div>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item disabled>
                  <div class="user-menu-header">
                    <div class="user-menu-name">{{ authStore.user.username }}</div>
                    <div v-if="authStore.user.dept" class="user-menu-dept">{{ authStore.user.dept }}</div>
                    <div class="user-menu-role">
                      <el-tag :type="authStore.user.role === 'admin' ? 'danger' : 'info'" size="small">
                        {{ authStore.user.role === 'admin' ? '管理员' : '普通用户' }}
                      </el-tag>
                    </div>
                  </div>
                </el-dropdown-item>
                <el-dropdown-item divided command="logout">
                  <el-icon><SwitchButton /></el-icon>
                  <span>退出登录</span>
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
        
        <!-- 未登录时显示登录按钮 -->
        <el-button v-else type="primary" plain @click="goToLogin">
          登录
        </el-button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowDown, SwitchButton } from '@element-plus/icons-vue'

const router = useRouter()
const authStore = useAuthStore()
const route = useRoute()

const currentPath = computed(() => route.path)

// 获取用户名字首字母作为头像
function getUserInitials(username) {
  if (!username) return 'U'
  // 如果是中文，取第一个字符
  if (/[\u4e00-\u9fa5]/.test(username)) {
    return username.charAt(0)
  }
  // 如果是英文，取首字母大写
  return username.charAt(0).toUpperCase()
}

// 处理下拉菜单命令
async function handleCommand(command) {
  if (command === 'logout') {
    try {
      await ElMessageBox.confirm('确定要退出登录吗？', '提示', {
        type: 'warning',
        confirmButtonText: '退出',
        cancelButtonText: '取消'
      })
      
      // 清除聊天状态
      const { useChatStore } = await import('../stores/chat')
      const chatStore = useChatStore()
      chatStore.sessions = []
      chatStore.messages = []
      chatStore.activeSessionId = null
      chatStore.activeAnswerMeta = null
      
      // 退出登录
      await authStore.logoutUser()
      ElMessage.success('已退出登录')
      
      // 跳转到登录页
      router.push('/login')
    } catch (error) {
      if (error !== 'cancel') {
        console.error('退出登录失败:', error)
        ElMessage.error('退出登录失败')
      }
    }
  }
}

// 跳转到登录页
function goToLogin() {
  router.push('/login')
}

function goTo(path) {
  if (route.path !== path) {
    router.push(path)
  }
}
</script>

<style scoped>
.header {
  height: 64px;
  background: linear-gradient(135deg, #1890ff 0%, #096dd9 100%);
  color: white;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.1);
  display: flex;
  align-items: center;
  padding: 0 24px;
}

.header-content {
  width: 100%;
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.header-title {
  font-size: 20px;
  font-weight: 600;
  margin: 0;
  color: white;
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 16px;
}

.header-nav {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-left: 16px;
  padding-left: 16px;
  border-left: 1px solid rgba(255, 255, 255, 0.3);
}

.nav-link {
  font-size: 14px;
  color: rgba(255, 255, 255, 0.85);
  cursor: pointer;
  padding: 4px 10px;
  border-radius: 16px;
  transition: background-color 0.2s, color 0.2s;
}

.nav-link:hover {
  background-color: rgba(255, 255, 255, 0.18);
}

.nav-link.active {
  background-color: #ffffff;
  color: #1890ff;
  font-weight: 500;
}

.header-subtitle {
  font-size: 14px;
  opacity: 0.9;
  font-weight: 400;
}

.user-info {
  margin-left: 24px;
  padding-left: 24px;
  border-left: 1px solid rgba(255, 255, 255, 0.2);
}

.user-dropdown-trigger {
  display: flex;
  align-items: center;
  gap: 12px;
  cursor: pointer;
  padding: 4px 12px;
  border-radius: 20px;
  transition: background-color 0.2s;
}

.user-dropdown-trigger:hover {
  background-color: rgba(255, 255, 255, 0.1);
}

.user-avatar {
  background: rgba(255, 255, 255, 0.2);
  color: white;
  font-weight: 600;
  flex-shrink: 0;
}

.user-details {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
}

.user-name {
  font-size: 14px;
  font-weight: 500;
  color: white;
  line-height: 1.2;
}

.user-dept {
  font-size: 12px;
  color: rgba(255, 255, 255, 0.8);
  line-height: 1.2;
}

.dropdown-icon {
  color: rgba(255, 255, 255, 0.8);
  font-size: 14px;
  transition: transform 0.2s;
}

.user-menu-header {
  padding: 4px 0;
  min-width: 160px;
}

.user-menu-name {
  font-size: 14px;
  font-weight: 600;
  color: #333;
  margin-bottom: 4px;
}

.user-menu-dept {
  font-size: 12px;
  color: #666;
  margin-bottom: 8px;
}

.user-menu-role {
  margin-top: 4px;
}

/* Element Plus 下拉菜单样式调整 */
:deep(.el-dropdown-menu__item) {
  display: flex;
  align-items: center;
  gap: 8px;
}

:deep(.el-dropdown-menu__item.is-disabled) {
  opacity: 1;
  cursor: default;
  color: inherit;
}
</style>











