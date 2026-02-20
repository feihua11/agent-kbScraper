<template>
  <div class="graph-trail">
    <div class="trail-header">
      <h3 class="trail-title">知识图谱路径</h3>
    </div>
    <div class="trail-content">
      <div v-if="!graphData || graphData.length === 0" class="empty-state">
        <p>暂无图谱数据</p>
      </div>
      <div v-else class="trail-list">
        <div
          v-for="(node, index) in graphData"
          :key="index"
          class="trail-node"
        >
          <div class="node-content">{{ node.label || node.name || '节点' }}</div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'

const graphData = ref([])

defineProps({
  graphData: {
    type: Array,
    default: () => []
  }
})
</script>

<style scoped>
.graph-trail {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: #fafafa;
}

.trail-header {
  padding: 16px;
  border-bottom: 1px solid #e0e0e0;
  background: white;
}

.trail-title {
  font-size: 16px;
  font-weight: 600;
  color: #333;
  margin: 0;
}

.trail-content {
  flex: 1;
  overflow-y: auto;
  padding: 16px;
}

.empty-state {
  text-align: center;
  padding: 48px 16px;
  color: #999;
}

.trail-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.trail-node {
  background: white;
  border-radius: 8px;
  padding: 12px;
  border: 1px solid #e0e0e0;
}

.node-content {
  font-size: 14px;
  color: #333;
}
</style>











