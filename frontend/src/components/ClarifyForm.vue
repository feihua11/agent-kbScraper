<template>
  <div class="clarify-form">
    <div class="clarify-title">需要补充一些信息以便更安全地给出建议：</div>
    <div v-if="question" class="clarify-question">
      {{ question }}
    </div>
    <div v-for="slot in clarifySlots" :key="slot.key" class="clarify-slot">
      <div class="slot-label">{{ slot.label }}</div>
      <div v-if="slot.type === 'single' && slot.options && slot.options.length" class="chips">
        <button
          v-for="opt in slot.options"
          :key="opt"
          type="button"
          :class="['chip', formValues[slot.key] === opt ? 'active' : '']"
          @click="selectOption(slot.key, opt)"
        >
          {{ opt }}
        </button>
      </div>
      <div v-else>
        <input
          v-model="formValues[slot.key]"
          type="text"
          :placeholder="`请输入${slot.label}`"
        />
      </div>
    </div>
    <div class="clarify-extra">
      <div class="slot-label">补充描述（可选）</div>
      <textarea
        v-model="extraText"
        rows="2"
        placeholder="例如：伴随哪些症状、是否影响睡眠/进食、之前是否看过医生等"
      ></textarea>
    </div>
    <div class="clarify-actions">
      <button class="primary" type="button" @click="onSubmit" :disabled="submitting">
        {{ submitting ? '发送中...' : '提交补充信息' }}
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useChatStore } from '../stores/chat'

interface ClarifySlot {
  key: string
  label: string
  type?: string
  options?: string[]
}

const props = defineProps<{
  clarifySlots: ClarifySlot[]
  question?: string
}>()

const chatStore = useChatStore()
const formValues = reactive<Record<string, any>>({})
const extraText = ref('')
const submitting = ref(false)

function selectOption(key: string, value: string) {
  formValues[key] = value
}

async function onSubmit() {
  if (submitting.value) return
  submitting.value = true
  try {
    const slots: Record<string, any> = {}
    for (const slot of props.clarifySlots || []) {
      if (formValues[slot.key]) {
        slots[slot.key] = formValues[slot.key]
      }
    }
    const query = extraText.value.trim() || '补充问诊信息'
    await chatStore.sendMessage(query, slots)
    extraText.value = ''
  } catch (e) {
    console.error('提交补充信息失败:', e)
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.clarify-form {
  margin-top: 12px;
  padding: 12px;
  border-radius: 6px;
  background: #f9fafb;
  border: 1px dashed #d9d9d9;
}

.clarify-title {
  font-size: 13px;
  color: #555;
  margin-bottom: 4px;
}

.clarify-question {
  font-size: 13px;
  color: #333;
  margin-bottom: 8px;
}

.clarify-slot {
  margin-bottom: 8px;
}

.slot-label {
  font-size: 12px;
  color: #666;
  margin-bottom: 4px;
}

.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.chip {
  border-radius: 16px;
  border: 1px solid #d9d9d9;
  background: #fff;
  padding: 2px 10px;
  font-size: 12px;
  cursor: pointer;
}

.chip.active {
  border-color: #1890ff;
  background: #e6f4ff;
  color: #1890ff;
}

input {
  width: 100%;
  padding: 4px 8px;
  border-radius: 4px;
  border: 1px solid #d9d9d9;
  font-size: 12px;
}

textarea {
  width: 100%;
  padding: 6px 8px;
  border-radius: 4px;
  border: 1px solid #d9d9d9;
  font-size: 12px;
  resize: vertical;
}

.clarify-actions {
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

