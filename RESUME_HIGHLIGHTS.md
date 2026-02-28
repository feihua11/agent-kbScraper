# 简历项目亮点提炼

> 智能问诊/知识库助手项目 — 可直接复制到简历或项目说明中使用。

---

## 项目一句话定位

**智能问诊/知识库助手**：从多源文档采集 → 分块与知识抽取 → 向量/稀疏/图谱多存储 → 基于 LangGraph 的 RAG 问答（混合检索、重排、Graph-RAG、事实校验），含会话记忆、HITL、RAGAS 评估与可观测性。

---

## 技术栈（可写在「技术栈」或项目描述里）

- **后端**：FastAPI、Pydantic、Uvicorn
- **前端**：Vue 3、Pinia、Element Plus、Vite、TypeScript
- **数据与检索**：SQLite、Milvus（向量）、OpenSearch/ES（BM25）、Neo4j（知识图谱）
- **LLM/Embedding**：OpenAI 兼容 API（如 DashScope）
- **Agent 编排**：LangGraph、LangChain-core

---

## 建议写进简历的 4～6 个要点

以下每条都可单独成 bullet，按岗位侧重选 4～6 条即可。

### 1. RAG 与分块流水线

设计并实现端到端 RAG 流水线：多数据源 RawItem → 可配置分块（固定长度 + 重叠 / 递归语义切分）→ LLM 抽取知识单元 → 同步至 SQLite、Milvus、BM25、Neo4j；统一 YAML 配置与工厂化 Chunker 选择。

### 2. 混合检索与重排

实现 BM25 + 向量 Hybrid 召回（weighted_sum/RRF 融合、去重、topk 可配），并接入 HTTP Reranker（如 qwen3-rerank）做 softmax 归一化与 alpha 融合；检索与重排 trace 落库便于排查与评估。

### 3. Graph-RAG 与图谱增强

基于 Neo4j 构建轻量知识图谱，实现 Graph-RAG：实体链接、多跳路径检索、GraphHint 注入与路径解释（ExplanationBuilder）；Agent 路由按意图选择 graph_rag 或 hybrid_rag。

### 4. LangGraph Agent 编排与医疗场景

使用 LangGraph 编排多节点流水线：输入安全门控 → 临床澄清/反问 → 路由 → 查询改写（LLM/规则/混合、实体与 term 注入）→ Graph 提示 → 混合召回 → 重排 → 事实校验 → HITL 升级 → 生成回答 → 审计；支持同步/流式 API 与 JWT 认证。

### 5. 可观测性与 RAG 质量评估

设计 RequestTrace 与延迟分桶、指标聚合（空召回率、错误率、p95 等），配置化阈值告警；集成 RAGAS（Context Recall/Precision/Faithfulness 等）落库，支持离线 Eval 多版本对比。

### 6. 会话记忆与运行态控制

实现多轮会话、近期消息窗口与摘要式记忆、HITL 记忆写回；支持调度标记（cron/Windows 任务计划）、运行锁、最大运行时间与统一配置。

---

## 表述示例（可直接压缩成 1～2 行项目描述）

- **偏算法/RAG**：  
  “基于 LangGraph 的医疗问答 Agent，集成 Graph-RAG（Neo4j）、Hybrid 检索（Milvus + OpenSearch/BM25）、Reranker 与 RAGAS 评估；支持递归语义分块与统一 YAML 配置，具备 RequestTrace 可观测性与阈值告警。”

- **偏工程/全栈**：  
  “设计并实现知识库问答系统：FastAPI 后端 + Vue3 前端，SQLite/Milvus/OpenSearch/Neo4j 多存储，从文档采集、分块、抽取到 RAG 检索与 Agent 编排全链路打通；集成 JWT 认证、流式 SSE、会话记忆、HITL 与 RAGAS 监控。”

---

## 使用建议

- 投 **算法/NLP/RAG** 岗：突出 1、2、3、5（分块策略、混合检索、Graph-RAG、RAGAS）。
- 投 **后端/全栈** 岗：突出 4、5、6（LangGraph 编排、可观测性、会话与调度）。
- 每条 bullet 尽量带**技术关键词**（如 Milvus、Neo4j、LangGraph、RAGAS、Hybrid Recall）和**结果/能力**（如「可配置」「多版本对比」「trace 落库」），便于 ATS 与面试官抓重点。
