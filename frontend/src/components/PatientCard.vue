<template>
  <div class="patient-card" v-if="visible">
    <div class="card-header">
      <div class="title">问诊信息</div>
      <button class="link-button" @click="toggleCollapse">
        {{ collapsed ? '展开' : '收起' }}
      </button>
      <button class="link-button danger" @click="clearSlots">清空</button>
    </div>
    <div v-if="!collapsed" class="card-body">
      <div class="field-row">
        <label>年龄段</label>
        <select v-model="localSlots.age_group">
          <option value="">请选择</option>
          <option value="<1">&lt;1 岁</option>
          <option value="1-6">1-6 岁</option>
          <option value="7-17">7-17 岁</option>
          <option value="18-64">18-64 岁</option>
          <option value="65+">65 岁以上</option>
        </select>
      </div>
      <div class="field-row">
        <label>性别</label>
        <select v-model="localSlots.sex">
          <option value="">请选择</option>
          <option value="男">男</option>
          <option value="女">女</option>
          <option value="其他/不便透露">其他/不便透露</option>
        </select>
      </div>
      <div class="field-row">
        <label>主要不适</label>
        <input v-model="localSlots.chief_complaint" type="text" placeholder="例如：发烧、咳嗽、腹痛" />
      </div>
      <div class="field-row">
        <label>持续时间</label>
        <select v-model="localSlots.onset">
          <option value="">请选择</option>
          <option value="<24小时">&lt;24 小时</option>
          <option value="1-3天">1-3 天</option>
          <option value=">3天">&gt;3 天</option>
          <option value=">2周">&gt;2 周</option>
        </select>
      </div>
      <div class="field-row">
        <label>严重程度</label>
        <select v-model="localSlots.severity">
          <option value="">请选择</option>
          <option value="轻">轻</option>
          <option value="中">中</option>
          <option value="重">重</option>
        </select>
      </div>
      <div class="field-row">
        <label>当前用药</label>
        <input v-model="localSlots.meds_current" type="text" placeholder="可选：正在使用的药物" />
      </div>
      <div class="field-row">
        <label>过敏史</label>
        <input v-model="localSlots.allergies" type="text" placeholder="可选：药物/食物过敏" />
      </div>
      <div class="actions">
        <button class="primary" @click="applySlots">应用到本次问诊</button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useChatStore } from '../stores/chat'

const chatStore = useChatStore()

const collapsed = ref(false)
const visible = computed(() => true)

const localSlots = reactive<Record<string, any>>({
  age_group: '',
  sex: '',
  chief_complaint: '',
  onset: '',
  severity: '',
  meds_current: '',
  allergies: ''
})

// 初始化时与全局 slots 对齐
watch(
  () => chatStore.slots,
  (val) => {
    if (!val) return
    Object.assign(localSlots, val)
  },
  { immediate: true, deep: true }
)

function toggleCollapse() {
  collapsed.value = !collapsed.value
}

function clearSlots() {
  Object.keys(localSlots).forEach((k) => {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    ;(localSlots as any)[k] = ''
  })
  chatStore.setSlots({})
}

function applySlots() {
  chatStore.setSlots({
    ...(chatStore.slots || {}),
    ...localSlots
  })
}
</script>

<style scoped>
.patient-card {
  padding: 12px 16px;
  border-bottom: 1px solid #e0e0e0;
  background: #fafafa;
}

.card-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.title {
  font-size: 14px;
  font-weight: 600;
  color: #333;
  flex: 1;
}

.link-button {
  border: none;
  background: none;
  color: #1890ff;
  cursor: pointer;
  font-size: 12px;
}

.link-button.danger {
  color: #ff4d4f;
}

.card-body {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.field-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.field-row label {
  width: 72px;
  font-size: 12px;
  color: #666;
}

.field-row input,
.field-row select {
  flex: 1;
  padding: 4px 8px;
  border-radius: 4px;
  border: 1px solid #d9d9d9;
  font-size: 12px;
}

.actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 4px;
}

.primary {
  padding: 4px 12px;
  background: #1890ff;
  color: #fff;
  border-radius: 4px;
  border: none;
  cursor: pointer;
  font-size: 12px;
}
</style>

