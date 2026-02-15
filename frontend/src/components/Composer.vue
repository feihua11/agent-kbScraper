<template>
  <div class="composer">
    <div class="input-wrapper">
      <input
        v-model="inputText"
        type="text"
        class="input-field"
        placeholder="请输入问题..."
        :disabled="chatStore.loading"
        @keydown="handleKeyDown"
        @input="handleInput"
      />
      <button
        class="send-button"
        :disabled="!canSend || chatStore.loading"
        @click="handleSend"
      >
        {{ chatStore.loading ? '发送中...' : '发送' }}
      </button>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onUnmounted } from 'vue'
import { useChatStore } from '../stores/chat'
import { askStream } from '../api/client'

const chatStore = useChatStore()
const inputText = ref('')
let eventSource = null

const canSend = computed(() => {
  return inputText.value.trim().length > 0 && !chatStore.loading
})

function handleKeyDown(e) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    if (canSend.value) {
      handleSend()
    }
  }
}

function handleInput() {
  // 可以在这里添加输入处理逻辑
}

async function handleSend() {
  if (!canSend.value) return

  const query = inputText.value.trim()
  if (!query) return

  // 添加用户消息
  chatStore.addMessage({
    role: 'user',
    content: query
  })

  // 清空输入
  inputText.value = ''
  chatStore.loading = true

  // 创建助手消息占位
  const assistantMessageId = Date.now()
  chatStore.addMessage({
    id: assistantMessageId,
    role: 'assistant',
    content: '',
    citations: []
  })

  // 启动流式请求
  try {
    eventSource = askStream(query, {
      sessionId: chatStore.sessionId,
      mode: 'auto',
      debug: true,
      onMeta: (data) => {
        try {
          const meta = JSON.parse(data)
          chatStore.activeRequestId = meta.request_id
          chatStore.setRoute(meta.route)
          chatStore.setIntent(meta.intent)
        } catch (err) {
          console.error('解析 meta 失败:', err)
        }
      },
      onDelta: (text) => {
        chatStore.updateLastMessage({
          content: (chatStore.messages[chatStore.messages.length - 1].content || '') + text
        })
      },
      onCitations: (citations) => {
        chatStore.setCitations(citations)
        chatStore.updateLastMessage({ citations })
      },
      onGraph: (graph) => {
        chatStore.setGraph(graph)
      },
      onDebug: (debug) => {
        chatStore.setDebug(debug)
      },
      onDone: (data) => {
        chatStore.loading = false
        if (data.status === 'clarified') {
          chatStore.setClarifying(data.clarifying_question, data.clarify_options || [])
        } else {
          chatStore.clearClarifying()
        }
      },
      onError: (error) => {
        console.error('Stream error:', error)
        chatStore.loading = false
        chatStore.updateLastMessage({
          content: '抱歉，请求失败，请稍后重试。'
        })
      }
    })
  } catch (error) {
    console.error('Failed to start stream:', error)
    chatStore.loading = false
    chatStore.updateLastMessage({
      content: '抱歉，请求失败，请稍后重试。'
    })
  }
}

// 清理
onUnmounted(() => {
  if (eventSource) {
    eventSource.close()
  }
})
</script>

<style scoped>
.composer {
  padding: 16px;
  background: white;
  border-top: 1px solid #e0e0e0;
}

.input-wrapper {
  display: flex;
  gap: 12px;
  align-items: center;
}

.input-field {
  flex: 1;
  padding: 12px 16px;
  border: 1px solid #d9d9d9;
  border-radius: 6px;
  font-size: 14px;
  outline: none;
  transition: border-color 0.2s;
}

.input-field:focus {
  border-color: #1890ff;
}

.input-field:disabled {
  background: #f5f5f5;
  cursor: not-allowed;
}

.send-button {
  padding: 12px 24px;
  background: #1890ff;
  color: white;
  border: none;
  border-radius: 6px;
  font-size: 14px;
  cursor: pointer;
  transition: background 0.2s;
}

.send-button:hover:not(:disabled) {
  background: #096dd9;
}

.send-button:disabled {
  background: #d9d9d9;
  cursor: not-allowed;
}
</style>
