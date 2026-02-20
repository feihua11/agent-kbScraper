<template>
  <div class="session-sidebar">
    <div class="sidebar-header">
      <el-button type="primary" @click="handleCreateSession" :icon="Plus">
        新建会话
      </el-button>
      <el-input
        v-model="searchText"
        placeholder="搜索会话"
        :prefix-icon="Search"
        size="small"
        style="margin-top: 10px"
      />
    </div>
    
    <div class="session-list">
      <div
        v-for="session in filteredSessions"
        :key="session.session_id"
        :class="['session-item', { active: session.session_id === activeSessionId }]"
        @click="handleSelectSession(session.session_id)"
        @contextmenu.prevent="handleContextMenu($event, session)"
      >
        <div class="session-title">{{ session.title }}</div>
        <div class="session-meta">
          <span class="message-count">{{ session.message_count }} 条消息</span>
          <span class="updated-time">{{ formatTime(session.updated_at) }}</span>
        </div>
      </div>
      
      <el-empty v-if="filteredSessions.length === 0" description="暂无会话" />
    </div>

    <!-- 右键菜单 -->
    <el-dropdown
      ref="contextMenuRef"
      trigger="contextmenu"
      :teleported="false"
    >
      <span style="display: none"></span>
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item @click="handleRename">
            <el-icon><Edit /></el-icon>
            重命名
          </el-dropdown-item>
          <el-dropdown-item @click="handleClear" divided>
            <el-icon><Delete /></el-icon>
            清空
          </el-dropdown-item>
          <el-dropdown-item @click="handleDelete" divided style="color: #f56c6c">
            <el-icon><Delete /></el-icon>
            删除
          </el-dropdown-item>
        </el-dropdown-menu>
      </template>
    </el-dropdown>

    <!-- 重命名对话框 -->
    <el-dialog
      v-model="showRenameDialog"
      title="重命名会话"
      width="400px"
    >
      <el-input
        v-model="renameTitle"
        placeholder="请输入新标题"
        @keyup.enter="confirmRename"
      />
      <template #footer>
        <el-button @click="showRenameDialog = false">取消</el-button>
        <el-button type="primary" @click="confirmRename">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Search, Edit, Delete } from '@element-plus/icons-vue'
import { useChatStore } from '../stores/chat'
import type { Session } from '../api/sessions'

const chatStore = useChatStore()

const searchText = ref('')
const contextMenuRef = ref()
const showRenameDialog = ref(false)
const renameTitle = ref('')
const selectedSessionId = ref(null)

const activeSessionId = computed(() => chatStore.activeSessionId)
const sessions = computed(() => chatStore.sessions)

const filteredSessions = computed(() => {
  if (!searchText.value) {
    return sessions.value
  }
  const keyword = searchText.value.toLowerCase()
  return sessions.value.filter(s => 
    s.title.toLowerCase().includes(keyword)
  )
})

function formatTime(timeStr) {
  const date = new Date(timeStr)
  const now = new Date()
  const diff = now.getTime() - date.getTime()
  const days = Math.floor(diff / (1000 * 60 * 60 * 24))
  
  if (days === 0) {
    return date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
  } else if (days === 1) {
    return '昨天'
  } else if (days < 7) {
    return `${days}天前`
  } else {
    return date.toLocaleDateString('zh-CN', { month: 'short', day: 'numeric' })
  }
}

async function handleCreateSession() {
  try {
    await chatStore.createNewSession()
    ElMessage.success('会话已创建')
  } catch (error) {
    ElMessage.error('创建会话失败')
  }
}

async function handleSelectSession(sessionId: string) {
  try {
    await chatStore.loadMessages(sessionId)
  } catch (error) {
    ElMessage.error('加载会话失败')
  }
}

function handleContextMenu(event: MouseEvent, session: Session) {
  selectedSessionId.value = session.session_id
  renameTitle.value = session.title
  // 显示右键菜单（Element Plus会自动处理）
}

async function handleRename() {
  if (!selectedSessionId.value) return
  showRenameDialog.value = true
}

async function confirmRename() {
  if (!selectedSessionId.value || !renameTitle.value.trim()) return
  
  try {
    await chatStore.renameSession(selectedSessionId.value, renameTitle.value.trim())
    ElMessage.success('重命名成功')
    showRenameDialog.value = false
  } catch (error) {
    ElMessage.error('重命名失败')
  }
}

async function handleClear() {
  if (!selectedSessionId.value) return
  
  try {
    await ElMessageBox.confirm('确定要清空该会话的所有消息吗？', '提示', {
      type: 'warning'
    })
    await chatStore.clearSessionMessages(selectedSessionId.value)
    ElMessage.success('已清空')
  } catch (error) {
    if (error !== 'cancel') {
      ElMessage.error('清空失败')
    }
  }
}

async function handleDelete() {
  if (!selectedSessionId.value) return
  
  try {
    await ElMessageBox.confirm('确定要删除该会话吗？此操作不可恢复。', '警告', {
      type: 'warning',
      confirmButtonText: '删除',
      confirmButtonClass: 'el-button--danger'
    })
    await chatStore.removeSession(selectedSessionId.value)
    ElMessage.success('已删除')
  } catch (error) {
    if (error !== 'cancel') {
      ElMessage.error('删除失败')
    }
  }
}
</script>

<style scoped>
.session-sidebar {
  width: 280px;
  height: 100vh;
  background: #f5f5f5;
  border-right: 1px solid #e0e0e0;
  display: flex;
  flex-direction: column;
}

.sidebar-header {
  padding: 16px;
  border-bottom: 1px solid #e0e0e0;
}

.session-list {
  flex: 1;
  overflow-y: auto;
  padding: 8px;
}

.session-item {
  padding: 12px;
  margin-bottom: 8px;
  background: white;
  border-radius: 6px;
  cursor: pointer;
  transition: all 0.2s;
}

.session-item:hover {
  background: #f0f0f0;
}

.session-item.active {
  background: #e3f2fd;
  border: 1px solid #2196f3;
}

.session-title {
  font-size: 14px;
  font-weight: 500;
  color: #333;
  margin-bottom: 6px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.session-meta {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  color: #999;
}

.message-count {
  color: #666;
}

.updated-time {
  color: #999;
}
</style>

