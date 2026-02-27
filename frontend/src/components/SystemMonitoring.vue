<template>
  <div class="monitoring-page">
    <Header />
    <div class="monitoring-container">
      <div class="monitoring-sidebar-left">
        <SidebarMenu />
      </div>
      <div class="monitoring-main">
        <div class="page-header">
          <h1 class="page-title">系统监控 · RAG 质量</h1>
          <p class="page-subtitle">
            实时观察 Context Recall / Precision / Faithfulness 等关键指标，帮助持续优化问诊助手。
          </p>
        </div>

        <div class="filters-bar">
          <div class="filter-group">
            <label>时间范围</label>
            <select v-model="range">
              <option value="1d">最近 24 小时</option>
              <option value="7d">最近 7 天</option>
              <option value="30d">最近 30 天</option>
            </select>
          </div>
          <div class="filter-group">
            <label>知识库</label>
            <input
              v-model="kbId"
              placeholder="可选：按 kb_id 过滤"
            />
          </div>
          <div class="filter-group">
            <label>模型版本</label>
            <input
              v-model="modelVersion"
              placeholder="可选：按模型版本过滤"
            />
          </div>
          <button class="refresh-button" @click="reload" :disabled="loading">
            {{ loading ? '加载中...' : '刷新' }}
          </button>
        </div>

        <div class="cards-row">
          <div class="metric-card" :class="metricColor(overview.avg_context_recall)">
            <div class="metric-label">Context Recall</div>
            <div class="metric-value">
              {{ formatPercent(overview.avg_context_recall) }}
            </div>
          </div>
          <div class="metric-card" :class="metricColor(overview.avg_context_precision)">
            <div class="metric-label">Context Precision</div>
            <div class="metric-value">
              {{ formatPercent(overview.avg_context_precision) }}
            </div>
          </div>
          <div class="metric-card" :class="metricColor(overview.avg_faithfulness)">
            <div class="metric-label">Faithfulness</div>
            <div class="metric-value">
              {{ formatPercent(overview.avg_faithfulness) }}
            </div>
          </div>
          <div class="metric-card sample-card">
            <div class="metric-label">样本数</div>
            <div class="metric-value">
              {{ overview.sample_count ?? 0 }}
            </div>
          </div>
        </div>

        <div class="sections-row">
          <div class="section">
            <h2 class="section-title">指标趋势（按天）</h2>
            <div v-if="!hasTimeSeries" class="empty-state">
              暂无评估数据，先在问诊页面多跑几轮对话吧。
            </div>
            <table v-else class="trend-table">
              <thead>
                <tr>
                  <th>日期</th>
                  <th>样本数</th>
                  <th>Recall</th>
                  <th>Precision</th>
                  <th>Faithfulness</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in timeSeries" :key="row.day">
                  <td>{{ row.day }}</td>
                  <td>{{ row.sample_count }}</td>
                  <td>{{ formatPercent(row.avg_context_recall) }}</td>
                  <td>{{ formatPercent(row.avg_context_precision) }}</td>
                  <td>{{ formatPercent(row.avg_faithfulness) }}</td>
                </tr>
              </tbody>
            </table>
          </div>

          <div class="section">
            <h2 class="section-title">质量最差样本（按 Faithfulness 升序）</h2>
            <div v-if="samples.length === 0" class="empty-state">
              暂无样本。
            </div>
            <div v-else class="samples-list">
              <div
                v-for="item in samples"
                :key="item.eval_id"
                class="sample-card-row"
              >
                <div class="sample-meta">
                  <div class="sample-metric">
                    Faithfulness:
                    <span :class="metricColor(item.faithfulness)">
                      {{ formatPercent(item.faithfulness) }}
                    </span>
                  </div>
                  <div class="sample-tags">
                    <span v-if="item.kb_id" class="tag">KB: {{ item.kb_id }}</span>
                    <span v-if="item.model_version" class="tag">Model: {{ item.model_version }}</span>
                    <span class="tag secondary">时间: {{ item.created_at }}</span>
                  </div>
                </div>
                <div class="sample-content">
                  <div class="qa-block">
                    <div class="qa-label">Q</div>
                    <div class="qa-text">{{ item.question }}</div>
                  </div>
                  <div class="qa-block">
                    <div class="qa-label answer-label">A</div>
                    <div class="qa-text answer-text">
                      {{ shorten(item.answer) }}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import Header from './Header.vue'
import SidebarMenu from './SidebarMenu.vue'
import { getRagasOverview, getRagasSamples, type RagasOverview, type RagasSample } from '../api/monitoring'

type OverviewState = RagasOverview['overview']

const loading = ref(false)
const range = ref<'1d' | '7d' | '30d'>('7d')
const kbId = ref<string | undefined>(undefined)
const modelVersion = ref<string | undefined>(undefined)

const overview = reactive<OverviewState>({
  sample_count: 0,
  avg_context_recall: undefined,
  avg_context_precision: undefined,
  avg_faithfulness: undefined,
  avg_answer_relevance: undefined
})

const timeSeries = ref<RagasOverview['time_series']>([])
const samples = ref<RagasSample[]>([])

const hasTimeSeries = computed(() => timeSeries.value && timeSeries.value.length > 0)

function computeRangeDates() {
  const now = new Date()
  const end = now.toISOString()
  const startDate = new Date(now)
  if (range.value === '1d') {
    startDate.setDate(startDate.getDate() - 1)
  } else if (range.value === '7d') {
    startDate.setDate(startDate.getDate() - 7)
  } else {
    startDate.setDate(startDate.getDate() - 30)
  }
  const start = startDate.toISOString()
  return { from_ts: start, to_ts: end }
}

async function reload() {
  loading.value = true
  try {
    const { from_ts, to_ts } = computeRangeDates()
    const overviewResp = await getRagasOverview({
      from_ts,
      to_ts,
      kb_id: kbId.value,
      model_version: modelVersion.value
    })
    Object.assign(overview, overviewResp.overview || {})
    timeSeries.value = overviewResp.time_series || []

    const samplesResp = await getRagasSamples({
      kb_id: kbId.value,
      model_version: modelVersion.value,
      metric: 'faithfulness',
      order: 'asc',
      limit: 20
    })
    samples.value = samplesResp.items || []
  } catch (err) {
    console.error('加载 RAGAS 监控数据失败', err)
  } finally {
    loading.value = false
  }
}

function formatPercent(value?: number | null): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return '--'
  }
  return `${(value * 100).toFixed(1)}%`
}

function metricColor(value?: number | null): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return 'metric-neutral'
  }
  if (value >= 0.92) {
    return 'metric-good'
  }
  if (value >= 0.8) {
    return 'metric-warning'
  }
  return 'metric-bad'
}

function shorten(text: string, maxLen = 220): string {
  if (!text) return ''
  return text.length > maxLen ? `${text.slice(0, maxLen)}...` : text
}

onMounted(() => {
  reload()
})
</script>

<style scoped>
.monitoring-page {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background: #f5f5f5;
}

.monitoring-container {
  display: flex;
  flex: 1;
  overflow: hidden;
}

.monitoring-sidebar-left {
  width: 240px;
  background: white;
  border-right: 1px solid #e0e0e0;
  overflow-y: auto;
}

.monitoring-main {
  flex: 1;
  padding: 24px;
  overflow-y: auto;
  background: #f5f5f5;
}

.page-header {
  margin-bottom: 24px;
}

.page-title {
  font-size: 24px;
  font-weight: 600;
  color: #333;
  margin: 0 0 4px;
}

.page-subtitle {
  margin: 0;
  font-size: 13px;
  color: #888;
}

.filters-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  align-items: flex-end;
  margin-bottom: 16px;
  padding: 12px 16px;
  background: white;
  border-radius: 6px;
}

.filter-group {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.filter-group label {
  font-size: 12px;
  color: #666;
}

.filter-group select,
.filter-group input {
  min-width: 160px;
  padding: 6px 10px;
  border-radius: 4px;
  border: 1px solid #d9d9d9;
  font-size: 13px;
}

.refresh-button {
  padding: 8px 16px;
  border-radius: 4px;
  border: none;
  background: #1890ff;
  color: white;
  font-size: 13px;
  cursor: pointer;
}

.refresh-button:disabled {
  opacity: 0.6;
  cursor: default;
}

.cards-row {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  margin-bottom: 24px;
}

.metric-card {
  flex: 1;
  min-width: 180px;
  background: white;
  border-radius: 6px;
  padding: 16px 18px;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.04);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.metric-card.sample-card {
  max-width: 200px;
}

.metric-label {
  font-size: 13px;
  color: #666;
}

.metric-value {
  font-size: 22px;
  font-weight: 600;
}

.metric-neutral .metric-value {
  color: #666;
}

.metric-good .metric-value {
  color: #52c41a;
}

.metric-warning .metric-value {
  color: #faad14;
}

.metric-bad .metric-value {
  color: #ff4d4f;
}

.sections-row {
  display: grid;
  grid-template-columns: 1.3fr 1fr;
  gap: 16px;
}

.section {
  background: white;
  border-radius: 6px;
  padding: 16px 18px;
}

.section-title {
  font-size: 16px;
  font-weight: 600;
  margin: 0 0 12px;
}

.empty-state {
  padding: 24px 8px;
  text-align: center;
  font-size: 13px;
  color: #999;
}

.trend-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

.trend-table th,
.trend-table td {
  padding: 8px 6px;
  border-bottom: 1px solid #f0f0f0;
  text-align: left;
}

.trend-table th {
  background: #fafafa;
  font-weight: 500;
  color: #666;
}

.samples-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
  max-height: 420px;
  overflow-y: auto;
}

.sample-card-row {
  border-radius: 6px;
  border: 1px solid #f0f0f0;
  padding: 10px 12px;
  background: #fafafa;
}

.sample-meta {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.sample-metric {
  font-size: 13px;
  color: #666;
}

.sample-metric .metric-good {
  color: #52c41a;
}

.sample-metric .metric-warning {
  color: #faad14;
}

.sample-metric .metric-bad {
  color: #ff4d4f;
}

.sample-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  justify-content: flex-end;
}

.tag {
  padding: 2px 6px;
  border-radius: 4px;
  background: #e6f7ff;
  color: #1890ff;
  font-size: 11px;
}

.tag.secondary {
  background: #f5f5f5;
  color: #999;
}

.sample-content {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.qa-block {
  display: flex;
  gap: 6px;
}

.qa-label {
  font-size: 12px;
  font-weight: 600;
  color: #666;
  margin-top: 2px;
}

.answer-label {
  color: #1890ff;
}

.qa-text {
  font-size: 13px;
  color: #555;
}

.answer-text {
  white-space: pre-wrap;
}
</style>

