import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { askStream } from '../api/client'
import {
  createSession,
  listSessions,
  updateSession,
  deleteSession,
  clearSession,
  listMessages
} from '../api/sessions'
import { useAuthStore } from './auth'

export const useChatStore = defineStore('chat', () => {
  const authStore = useAuthStore()

  // 状态
  const sessions = ref([])
  const activeSessionId = ref(null)
  const messages = ref([])
  const loading = ref(false)
  const activeAnswerMeta = ref(null)
  // 全局问诊槽位（Patient Card 使用）
  const slots = ref<Record<string, any>>({})

  // 计算属性
  const activeSession = computed(() => {
    if (!activeSessionId.value) return null
    return sessions.value.find(s => s.session_id === activeSessionId.value) || null
  })

  // Actions
  async function loadSessions() {
    try {
      console.log('开始加载会话列表...')
      const response = await listSessions(50)
      sessions.value = response.items
      console.log('会话列表加载成功，数量:', response.items.length)
    } catch (error) {
      console.error('加载会话列表失败:', error)
      let errorDetail = '未知错误'
      if (error && error.response && error.response.data) {
        errorDetail = error.response.data.detail || error.response.data
      } else if (error && error.message) {
        errorDetail = error.message
      }
      console.error('错误详情:', errorDetail)
      // 不抛出错误，避免阻塞页面渲染
      sessions.value = []
    }
  }

  async function createNewSession(title) {
    try {
      const session = await createSession(title)
      sessions.value.unshift(session)  // 添加到开头
      activeSessionId.value = session.session_id
      messages.value = []
      return session
    } catch (error) {
      console.error('创建会话失败:', error)
      throw error
    }
  }

  async function renameSession(sessionId, title) {
    try {
      const session = await updateSession(sessionId, title)
      const index = sessions.value.findIndex(s => s.session_id === sessionId)
      if (index !== -1) {
        sessions.value[index] = session
      }
      return session
    } catch (error) {
      console.error('重命名会话失败:', error)
      throw error
    }
  }

  async function removeSession(sessionId) {
    try {
      await deleteSession(sessionId)
      sessions.value = sessions.value.filter(s => s.session_id !== sessionId)
      if (activeSessionId.value === sessionId) {
        activeSessionId.value = null
        messages.value = []
      }
    } catch (error) {
      console.error('删除会话失败:', error)
      throw error
    }
  }

  async function clearSessionMessages(sessionId) {
    try {
      await clearSession(sessionId)
      if (activeSessionId.value === sessionId) {
        messages.value = []
      }
      // 重新加载会话列表以更新message_count
      await loadSessions()
    } catch (error) {
      console.error('清空会话失败:', error)
      throw error
    }
  }

  async function loadMessages(sessionId) {
    try {
      console.log('加载消息，sessionId:', sessionId)
      const response = await listMessages(sessionId, 100)
      console.log('加载到的消息数量:', response.items.length)
      // 只有在没有正在加载的流式消息时才替换消息列表
      if (!loading.value) {
        messages.value = response.items
      } else {
        console.warn('正在流式加载中，跳过消息列表替换')
      }
      activeSessionId.value = sessionId
    } catch (error) {
      console.error('加载消息失败:', error)
      throw error
    }
  }

  async function sendMessage(query, extraSlots?: Record<string, any>) {
    // ========== 会话标题自动命名 ==========
    // 规则：
    // - 如果是新会话（还没有 activeSessionId），创建会话时直接用首条消息摘要作为标题
    // - 如果是已存在且标题为默认“新会话”且当前没有历史消息，则在首条消息发送时重命名
    const makeTitleFromQuery = (text: string) => {
      const trimmed = (text || '').trim()
      if (!trimmed) return '新会话'
      return trimmed.length > 30 ? trimmed.slice(0, 30) : trimmed
    }

    if (!activeSessionId.value) {
      // 没有活动会话：以首条消息内容作为标题创建新会话
      const title = makeTitleFromQuery(query)
      await createNewSession(title)
    } else if (messages.value.length === 0) {
      // 已存在会话但尚无消息：如果标题还是默认“新会话”，则用首条消息重命名
      const current = activeSession.value
      const title = makeTitleFromQuery(query)
      if (current && (!current.title || current.title === '新会话')) {
        try {
          await renameSession(current.session_id, title)
          // 本地 sessions 列表同步更新标题，避免等待后端刷新
          const idx = sessions.value.findIndex(s => s.session_id === current.session_id)
          if (idx !== -1) {
            sessions.value[idx] = {
              ...sessions.value[idx],
              title
            }
          }
        } catch (e) {
          console.error('自动重命名会话失败:', e)
        }
      }
    }

    const sessionId = activeSessionId.value
    loading.value = true
    activeAnswerMeta.value = null

    // 合并 slots（前端 PatientCard / ClarifyForm 填写的结构化信息）
    if (extraSlots && Object.keys(extraSlots).length > 0) {
      slots.value = {
        ...slots.value,
        ...extraSlots
      }
    }

    // 添加用户消息
    const userMessage = {
      msg_id: `temp_${Date.now()}`,
      role: 'user',
      content: query,
      created_at: new Date().toISOString()
    }
    messages.value.push(userMessage)

    // 创建助手消息占位
    const assistantMessageId = `temp_assistant_${Date.now()}`
    const assistantMessage = {
      msg_id: assistantMessageId,
      role: 'assistant',
      content: '',
      created_at: new Date().toISOString(),
      meta: {}
    }
    messages.value.push(assistantMessage)

    let eventSource = null

    try {
      eventSource = askStream(query, {
        sessionId,
        mode: 'auto',
        debug: true,
        slots: slots.value,
        onMeta: (data) => {
          try {
            const meta = JSON.parse(data)
            if (meta.message_id) {
              assistantMessage.msg_id = meta.message_id
            }
          } catch (err) {
            console.error('解析 meta 失败:', err)
          }
        },
        onDelta: (text) => {
          console.log('收到 delta 文本:', text)
          assistantMessage.content += text
          console.log('当前 assistantMessage.content:', assistantMessage.content)
        },
        onCitations: (citations) => {
          if (!assistantMessage.meta) {
            assistantMessage.meta = {}
          }
          assistantMessage.meta.citations = citations
          activeAnswerMeta.value = {
            ...activeAnswerMeta.value,
            citations
          }
        },
        onGraph: (graph) => {
          if (!assistantMessage.meta) {
            assistantMessage.meta = {}
          }
          assistantMessage.meta.graph = graph
          activeAnswerMeta.value = {
            ...activeAnswerMeta.value,
            graph
          }
        },
        onDebug: (debug) => {
          if (!assistantMessage.meta) {
            assistantMessage.meta = {}
          }
          assistantMessage.meta.debug = debug
          activeAnswerMeta.value = {
            ...activeAnswerMeta.value,
            debug
          }
        },
        onDone: (data) => {
          console.log('流式响应完成，最终内容:', assistantMessage.content)
          console.log('完成数据:', data)
          loading.value = false
          if (data.request_id) {
            if (!assistantMessage.meta) {
              assistantMessage.meta = {}
            }
            assistantMessage.meta.request_id = data.request_id
            activeAnswerMeta.value = {
              ...activeAnswerMeta.value,
              request_id: data.request_id
            }
          }
          // 重新加载会话列表以更新message_count（但不重新加载消息，避免覆盖）
          loadSessions()
        },
        onError: (error) => {
          console.error('Stream error:', error)
          loading.value = false
          assistantMessage.content = '抱歉，请求失败，请稍后重试。'
        }
      })
    } catch (error) {
      console.error('Failed to start stream:', error)
      loading.value = false
      assistantMessage.content = '抱歉，请求失败，请稍后重试。'
    }

    return eventSource
  }

  function setSlots(newSlots: Record<string, any>) {
    slots.value = { ...newSlots }
  }

  function setActiveAnswerMeta(meta) {
    activeAnswerMeta.value = meta
  }

  return {
    // State
    sessions,
    activeSessionId,
    messages,
    loading,
    activeAnswerMeta,
    slots,
    // Computed
    activeSession,
    // Actions
    loadSessions,
    createNewSession,
    renameSession,
    removeSession,
    clearSessionMessages,
    loadMessages,
    sendMessage,
    setSlots,
    setActiveAnswerMeta
  }
})

