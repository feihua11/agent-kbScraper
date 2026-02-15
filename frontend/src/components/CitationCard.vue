<template>
  <div class="citation-card" :data-citation-id="citation.id || index">
    <div class="citation-header">
      <span class="citation-index">[{{ index }}]</span>
      <span class="citation-title">{{ citation.title || citation.raw_title || '未命名文档' }}</span>
    </div>
    <div class="citation-content">
      <p>{{ citation.evidence || citation.content || '无内容' }}</p>
    </div>
    <div class="citation-footer">
      <button class="view-source-btn" @click="openSource">查看来源</button>
      <span class="citation-meta" v-if="citation.score">
        相似度: {{ (citation.score * 100).toFixed(1) }}%
      </span>
    </div>
  </div>
</template>

<script setup>
import { openSource as openSourceAPI } from '../api/client'

const props = defineProps({
  citation: {
    type: Object,
    required: true
  },
  index: {
    type: Number,
    required: true
  }
})

function openSource() {
  if (props.citation.raw_id) {
    openSourceAPI(props.citation.raw_id).catch(err => {
      console.error('Failed to open source:', err)
      // 如果无法打开，尝试复制路径到剪贴板
      if (props.citation.path) {
        navigator.clipboard.writeText(props.citation.path)
        alert('路径已复制到剪贴板: ' + props.citation.path)
      }
    })
  } else if (props.citation.path) {
    navigator.clipboard.writeText(props.citation.path)
    alert('路径已复制到剪贴板: ' + props.citation.path)
  }
}
</script>

<style scoped>
.citation-card {
  background: white;
  border: 1px solid #e0e0e0;
  border-radius: 8px;
  padding: 12px;
  transition: all 0.2s;
}

.citation-card:hover {
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.1);
}

.citation-card.highlight {
  border-color: #1890ff;
  box-shadow: 0 0 0 2px rgba(24, 144, 255, 0.2);
  background: #f0f7ff;
}

.citation-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.citation-index {
  font-weight: 600;
  color: #1890ff;
  font-size: 14px;
}

.citation-title {
  font-size: 14px;
  font-weight: 500;
  color: #333;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.citation-content {
  margin-bottom: 12px;
}

.citation-content p {
  font-size: 13px;
  color: #666;
  line-height: 1.5;
  margin: 0;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.citation-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.view-source-btn {
  padding: 4px 12px;
  background: #f0f0f0;
  border: none;
  border-radius: 4px;
  font-size: 12px;
  cursor: pointer;
  transition: background 0.2s;
}

.view-source-btn:hover {
  background: #e0e0e0;
}

.citation-meta {
  font-size: 12px;
  color: #999;
}
</style>
