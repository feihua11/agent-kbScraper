<template>
  <div class="hitl-card">
    <div class="hitl-header">
      <span class="hitl-title">已创建人工协助请求</span>
      <span class="hitl-id">编号：{{ hitlId }}</span>
      <button class="link-button" type="button" @click="toggleDetails">
        {{ showDetails ? '收起' : '查看详情' }}
      </button>
    </div>
    <div v-if="showDetails" class="hitl-body">
      <p class="hitl-tip">
        建议补充：既往疾病（如高血压/糖尿病等）、近期检查结果、正在使用的药物（名称即可）、以及本次症状的发展过程。
      </p>
      <textarea
        v-model="comment"
        rows="2"
        placeholder="在此补充关键信息，提交后会同步到人工协助记录"
      ></textarea>
      <div class="actions">
        <button class="primary" type="button" @click="submitComment" :disabled="submitting">
          {{ submitting ? '提交中...' : '提交补充信息' }}
        </button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { addHitlComment } from '../api/hitl'

const props = defineProps<{
  hitlId: string
}>()

const showDetails = ref(false)
const comment = ref('')
const submitting = ref(false)

function toggleDetails() {
  showDetails.value = !showDetails.value
}

async function submitComment() {
  if (!comment.value.trim() || submitting.value) return
  submitting.value = true
  try {
    await addHitlComment(props.hitlId, comment.value.trim())
    comment.value = ''
  } catch (e) {
    console.error('提交 HITL 补充信息失败:', e)
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.hitl-card {
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 6px;
  border: 1px solid #ffe58f;
  background: #fffbe6;
}

.hitl-header {
  display: flex;
  align-items: center;
  gap: 8px;
}

.hitl-title {
  font-size: 13px;
  font-weight: 600;
  color: #d48806;
}

.hitl-id {
  font-size: 12px;
  color: #8c8c8c;
  flex: 1;
}

.link-button {
  border: none;
  background: none;
  color: #1890ff;
  cursor: pointer;
  font-size: 12px;
}

.hitl-body {
  margin-top: 8px;
}

.hitl-tip {
  font-size: 12px;
  color: #8c8c8c;
  margin-bottom: 6px;
}

textarea {
  width: 100%;
  padding: 6px 8px;
  border-radius: 4px;
  border: 1px solid #d9d9d9;
  font-size: 12px;
  resize: vertical;
}

.actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 6px;
}

.primary {
  padding: 4px 12px;
  background: #1890ff;
  color: #fff;
  border-radius: 4px;
  border: none;
  font-size: 12px;
  cursor: pointer;
}
</style>

