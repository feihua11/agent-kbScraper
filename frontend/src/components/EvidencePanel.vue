<template>
  <div class="evidence-panel">
    <div class="panel-header">
      <h3 class="panel-title">证据面板</h3>
    </div>
    <div class="panel-content">
      <div v-if="displayCitations.length === 0" class="empty-state">
        <p>暂无证据</p>
      </div>
      <div v-else class="citations-list">
        <CitationCard
          v-for="(citation, index) in displayCitations"
          :key="citation.id || index"
          :citation="citation"
          :index="index + 1"
        />
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useChatStore } from '../stores/chat'
import CitationCard from './CitationCard.vue'

const chatStore = useChatStore()

// 从 store 中获取 citations，优先使用最后一条助手消息的 citations
const displayCitations = computed(() => {
  // 优先使用最后一条助手消息的 citations
  const lastAssistantMessage = [...chatStore.messages]
    .reverse()
    .find(msg => msg.role === 'assistant' && msg.citations && msg.citations.length > 0)
  
  if (lastAssistantMessage && lastAssistantMessage.citations) {
    // 确保每个 citation 都有 id，如果没有则使用索引
    return lastAssistantMessage.citations.map((cit, idx) => ({
      ...cit,
      id: cit.id || (idx + 1).toString()
    }))
  }
  
  // 如果没有，使用 store 中的 citations
  const storeCitations = chatStore.citations || []
  return storeCitations.map((cit, idx) => ({
    ...cit,
    id: cit.id || (idx + 1).toString()
  }))
})
</script>

<style scoped>
.evidence-panel {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: #fafafa;
}

.panel-header {
  padding: 16px;
  border-bottom: 1px solid #e0e0e0;
  background: white;
}

.panel-title {
  font-size: 16px;
  font-weight: 600;
  color: #333;
  margin: 0;
}

.panel-content {
  flex: 1;
  overflow-y: auto;
  padding: 16px;
}

.empty-state {
  text-align: center;
  padding: 48px 16px;
  color: #999;
}

.citations-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
</style>
