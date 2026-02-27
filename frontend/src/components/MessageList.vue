<template>
  <div class="message-list">
    <!-- 空状态提示 -->
    <div v-if="chatStore.messages.length === 0 && !chatStore.loading" class="empty-state">
      <div class="empty-icon">💬</div>
      <div class="empty-text">选择一个会话开始对话</div>
      <div class="empty-hint">或创建一个新会话</div>
    </div>
    
    <!-- 消息列表 -->
    <div
      v-for="message in chatStore.messages"
      :key="message.msg_id || message.id"
      :class="['message-item', message.role]"
    >
      <div class="message-avatar">
        <div v-if="message.role === 'user'" class="avatar user-avatar">👤</div>
        <div v-else class="avatar assistant-avatar">🤖</div>
      </div>
      <div class="message-content">
        <div v-if="message.role === 'user'" class="user-bubble">
          {{ message.content }}
        </div>
        <div v-else class="assistant-bubble">
          <div class="assistant-header">
            <span
              v-if="getRiskLevel(message)"
              :class="['risk-badge', getRiskLevel(message)]"
            >
              风险：{{ getRiskLevel(message) === 'low' ? '低' : getRiskLevel(message) === 'medium' ? '中' : '高' }}
            </span>
          </div>
          <div class="markdown-content" v-html="renderMarkdown(message.content)"></div>
          <ClarifyForm
            v-if="isClarified(message)"
            :clarify-slots="getClarifySlots(message)"
            :question="getClarifyQuestion(message)"
          />
          <template v-for="hid in getHitlIds(message)" :key="hid">
            <HitlCard v-if="hid" :hitl-id="hid" />
          </template>
          <div v-if="(message.meta?.citations && message.meta.citations.length > 0) || (message.citations && message.citations.length > 0)" class="citations">
            <div class="citations-title">引用：</div>
            <div class="citations-list">
              <span
                v-for="(cit, idx) in (message.meta?.citations || message.citations || [])"
                :key="idx"
                class="citation-link"
                @click="scrollToCitation(cit.id || idx + 1)"
              >
                [{{ cit.id || idx + 1 }}]
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
    <div v-if="chatStore.loading" class="message-item assistant">
      <div class="message-avatar">
        <div class="avatar assistant-avatar">🤖</div>
      </div>
      <div class="message-content">
        <div class="assistant-bubble">
          <div class="loading-indicator">
            <span></span>
            <span></span>
            <span></span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useChatStore } from '../stores/chat'
import { marked } from 'marked'
import ClarifyForm from './ClarifyForm.vue'
import HitlCard from './HitlCard.vue'

const chatStore = useChatStore()

// 配置 marked 选项
marked.setOptions({
  breaks: true,
  gfm: true
})

function renderMarkdown(text) {
  if (!text) return ''
  return marked.parse(text)
}

function getDebug(message) {
  return (message.meta && message.meta.debug) || null
}

function isClarified(message) {
  const debug = getDebug(message)
  if (!debug) return false
  const style = debug.answer_style || ''
  const status = debug.status || ''
  const slots = debug.clarify_slots || []
  return (style === 'clarify' || status === 'clarified') && slots.length > 0
}

function getClarifySlots(message) {
  const debug = getDebug(message)
  return (debug && debug.clarify_slots) || []
}

function getClarifyQuestion(message) {
  const debug = getDebug(message)
  return (debug && debug.clarification_question) || ''
}

function getHitlIds(message) {
  const debug = getDebug(message)
  if (!debug) return []
  if (debug.hitl_ids && Array.isArray(debug.hitl_ids)) return debug.hitl_ids
  if (debug.hitl_id) return [debug.hitl_id]
  return []
}

function getRiskLevel(message) {
  const debug = getDebug(message)
  const verifier = (debug && debug.metrics && debug.metrics.verifier) || null
  return (verifier && verifier.risk_level) || null
}

function scrollToCitation(citationId) {
  // 滚动到右侧对应的证据卡片
  // 尝试多种匹配方式
  let element = document.querySelector(`[data-citation-id="${citationId}"]`)
  
  // 如果找不到，尝试将 citationId 转换为字符串再匹配
  if (!element) {
    element = document.querySelector(`[data-citation-id="${String(citationId)}"]`)
  }
  
  // 如果还是找不到，尝试按索引匹配（如果 citationId 是数字）
  if (!element && !isNaN(citationId)) {
    const index = parseInt(citationId)
    const allCitations = document.querySelectorAll('[data-citation-id]')
    if (allCitations[index - 1]) {
      element = allCitations[index - 1]
    }
  }
  
  if (element) {
    element.scrollIntoView({ behavior: 'smooth', block: 'center' })
    element.classList.add('highlight')
    setTimeout(() => {
      element.classList.remove('highlight')
    }, 2000)
  } else {
    console.warn('找不到对应的证据卡片:', citationId)
  }
}
</script>

<style scoped>
.message-list {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 16px;
  overflow-y: auto;
  flex: 1;
  min-height: 0; /* 确保 flex 子元素可以正确收缩 */
}

.message-item {
  display: flex;
  gap: 12px;
}

.message-item.user {
  flex-direction: row;
}

.message-item.assistant {
  flex-direction: row;
}

.message-avatar {
  flex-shrink: 0;
}

.avatar {
  width: 40px;
  height: 40px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 20px;
}

.user-avatar {
  background: #e6f7ff;
}

.assistant-avatar {
  background: #f0f0f0;
}

.message-content {
  flex: 1;
  min-width: 0;
}

.user-bubble {
  display: inline-block;
  padding: 12px 16px;
  background: #f0f0f0;
  border-radius: 12px;
  max-width: 80%;
  word-wrap: break-word;
}

.assistant-bubble {
  padding: 16px;
  background: white;
  border-radius: 8px;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.1);
  max-width: 90%;
}

.assistant-header {
  display: flex;
  justify-content: flex-end;
  margin-bottom: 4px;
}

.risk-badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 10px;
  font-size: 11px;
  color: #fff;
}

.risk-badge.low {
  background: #52c41a;
}

.risk-badge.medium {
  background: #faad14;
}

.risk-badge.high {
  background: #ff4d4f;
}

.markdown-content {
  line-height: 1.6;
  color: #333;
}

.markdown-content :deep(p) {
  margin: 8px 0;
}

.markdown-content :deep(ul), .markdown-content :deep(ol) {
  margin: 8px 0;
  padding-left: 24px;
}

.markdown-content :deep(strong) {
  font-weight: 600;
}

.citations {
  margin-top: 16px;
  padding-top: 16px;
  border-top: 1px solid #e0e0e0;
}

.citations-title {
  font-size: 14px;
  color: #666;
  margin-bottom: 8px;
}

.citations-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.citation-link {
  color: #1890ff;
  cursor: pointer;
  text-decoration: underline;
  transition: color 0.2s;
}

.citation-link:hover {
  color: #096dd9;
}

.loading-indicator {
  display: flex;
  gap: 4px;
  padding: 8px 0;
}

.loading-indicator span {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #1890ff;
  animation: bounce 1.4s infinite ease-in-out both;
}

.loading-indicator span:nth-child(1) {
  animation-delay: -0.32s;
}

.loading-indicator span:nth-child(2) {
  animation-delay: -0.16s;
}

@keyframes bounce {
  0%, 80%, 100% {
    transform: scale(0);
  }
  40% {
    transform: scale(1);
  }
}

.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  padding: 40px;
  color: #999;
}

.empty-icon {
  font-size: 64px;
  margin-bottom: 16px;
  opacity: 0.5;
}

.empty-text {
  font-size: 16px;
  color: #666;
  margin-bottom: 8px;
}

.empty-hint {
  font-size: 14px;
  color: #999;
}
</style>
