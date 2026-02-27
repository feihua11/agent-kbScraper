# 企业内部智能查询助手技术方案（成熟版）

> **注：本项目已演进为「智能问诊助手」，本文档保留原技术方案供参考。**

> 技术栈：Hybrid Search + Reranker + Query Rewrite + Neo4j + LangGraph + 评测与监控  
> 目标：构建一个**可解释、可治理、可持续演进**的智能查询系统

---

## 一、总体目标

- 面向企业内部用户，支持自然语言查询：指标口径、系统使用、工单排障、流程制度等
- 保证：**召回稳定、答案有证据、路径可解释、效果可量化**
- 具备：**持续更新能力 + 权限与审计能力**

---

## 二、总体架构分层

```
数据源层
  └─ 钉钉文档 / 工单 / SQL / 元数据
        ↓
知识供给层（已完成）
  └─ 自动提取 → 结构化 → 泛化 → 增量更新
        ↓
索引层
  ├─ BM25（OpenSearch / Elasticsearch）
  └─ 向量库（Milvus）
        ↓
知识图谱层
  └─ Neo4j（实体 / 关系 / 别名）
        ↓
检索与推理层
  └─ Query Rewrite → Hybrid Recall → Rerank → Graph-RAG
        ↓
编排与治理层
  └─ LangGraph（Router / Verifier / Fallback / Audit）
        ↓
评测与监控层
  └─ 离线评测 + 在线指标 + 告警
```

---

## 三、Phase 1：知识与索引基础设施

### Step 1：统一知识对象（KnowledgeUnit）

**做什么**
- 定义稳定的数据模型：
  - unit_id / raw_id / source_type
  - answer / evidence / source_url
  - tags / entities / updated_at
  - acl（预留）

**产出**
- 可追溯、可治理的知识表

**验收**
- 任意回答可回溯到原始文档与证据

---

### Step 2：BM25 稀疏索引（关键词召回）

**做什么**
- 使用 OpenSearch / Elasticsearch
- 以「Question 变体」为索引粒度
- 核心字段：
  - q_text / tags / entities / unit_id / raw_id / updated_at

**验收**
- 术语 / 编号 / 系统名可稳定命中

---

### Step 3：Milvus 向量索引（语义召回）

**做什么**
- embedding_text = question 变体
- payload：answer / evidence / source_url / unit_id / raw_id

**验收**
- 口语化问题可命中对应知识

---

## 四、Phase 2：Query Rewrite + Hybrid Recall

### Step 4：Query Rewrite（查询改写）

**做什么**
- 生成 2~5 条改写：
  - 术语增强版
  - 意图显式化
  - 实体显式化
- 控制条数、防跑偏

**验收**
- 含糊问题改写后能命中

---

### Step 5：Hybrid Recall（多路召回融合）

**做什么**
- BM25 TopK + 向量 TopK 并行
- 去重、加权融合
- 支持 tags / entities / 时间过滤

**验收**
- Hybrid 覆盖率 > 单路召回

---

## 五、Phase 3：Reranker 重排

### Step 6：Reranker

**做什么**
- 对 Top50~100 候选重排到 Top5~10
- 输入包含 question + candidate answer/evidence

**验收**
- Top1/Top3 相关性显著提升

---

## 六、Phase 4：知识图谱（Neo4j）

### Step 7：轻量知识图谱建模

**实体**
- Metric / System / Table / Field / Doc / Ticket

**关系**
- Metric-DEFINED_IN->Doc
- Metric-DERIVED_FROM->Table
- Table-HAS_FIELD->Field
- Ticket-ABOUT->System/Metric

**验收**
- 可回答指标依赖、定义来源、系统关系

---

### Step 8：Graph-RAG

**做什么**
- 实体识别 → 图谱候选范围收缩
- 召回阶段加 filter
- 回答附带图谱路径解释

**验收**
- 指标类问题更稳定、可解释

---

## 七、Phase 5：LangGraph 编排

### Step 9：LangGraph 工作流

**核心节点**
1. Router（意图分类）
2. Rewrite
3. GraphHint（可选）
4. HybridRecall
5. Rerank
6. Verifier（证据覆盖检查）
7. AnswerComposer
8. AuditLog

**验收**
- 命中则引用式回答
- 未命中则反问而非胡编

---

## 八、Phase 6：评测与监控

### Step 10：离线评测

**指标**
- Recall@K
- Top1 命中率
- Groundedness
- Latency / Cost

**验收**
- 每次策略调整可量化对比

---

### Step 11：在线监控与告警

**做什么**
- 记录：route / rewrite / recall 来源 / rerank 结果 / 引用证据
- 告警：低质率、空召回率、延迟异常

**验收**
- 能快速定位“为什么答错/没答”

---

## 九、实施顺序建议

1. Hybrid（BM25 + Milvus）
2. Reranker
3. Query Rewrite
4. Neo4j 轻图谱 + GraphHint
5. LangGraph Router / Verifier / Fallback
6. 评测与监控

---

## 十、总结

这套方案的核心价值在于：

- **知识供给自动化**
- **检索召回工程化**
- **推理路径可解释**
- **效果评估可量化**

它不是一个“聊天机器人”，而是一套**企业级知识智能基础设施**。
