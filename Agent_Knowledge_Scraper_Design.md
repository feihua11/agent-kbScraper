
# 从工单、文档到结构化知识库
## 一套可复用的 Agent 知识采集助手实现方案

（本文档为可落地实现指南，基于“自动提取 → 智能泛化 → 增量更新 → 向量化同步”的全链路 Pipeline 设计）

---

## 1. 项目目标

构建一个 **可复用、可扩展、可自动化** 的 Agent 知识采集助手，用于将分散在：
- 工单系统
- 文档系统
- SQL / 代码仓库  

中的隐性知识，持续转化为 **结构化、可向量化、可维护** 的 Agent 知识库。

核心目标：
- 降低知识整理的人力成本  
- 提升 RAG 召回质量  
- 实现长期、稳定、自动化运行  

---

## 2. 总体设计原则

### 2.1 产品形态建议
优先选择：

**Python 工具包 + CLI（命令行）**

优势：
- 成本低、落地快
- 易于复用和二次开发
- 可逐步服务化

---

## 3. 总体架构拆解

完整链路拆为 6 个核心模块：

```
数据源 → 标准化 → 智能切分 → 知识提取 → 问法泛化
        → 增量状态管理 → 向量化同步 → Agent 使用
```

---

## 4. 核心模块设计

### 4.1 多源接入（Source Connectors）

统一输出 RawItem：

```
RawItem {
  source: str
  id: str
  title: str
  url: str
  updated_at: datetime
  content: str
  metadata: dict
}
```

支持：
- 钉钉文档
- 工单系统
- SQL / Git 仓库

---

### 4.2 内容清洗与智能切分（Chunker）

目标：避免“固定长度切分”

策略：
- 文档：按标题 / 表格 / 段落
- 工单：问题 / 排查 / 结论 / 方案

输出：

```
Chunk {
  raw_id
  chunk_id
  text
  section_path
}
```

---

### 4.3 结构化知识提取（Extractor）

强制使用 JSON Schema：

```
KnowledgeUnit {
  qa: { question, answer }
  tags: []
  entities: []
  evidence: 原文引用
  source_url
  confidence
}
```

设计要点：
- Schema 校验失败自动重试
- 保留 evidence 以便质检与追溯

---

### 4.4 知识泛化（Generalizer）

目标：提升召回率

策略：
- 口语化
- 同义词
- 反问
- 边界条件

输出：

```
questions: [
  "……是什么意思？",
  "为什么会……？",
  "……算不算？"
]
```

---

### 4.5 增量与状态管理（Incremental State）

关键表字段：

```
raw_id
source
content_hash
updated_at
last_processed_at
status
```

支持：
- 全量重建
- 增量更新
- 幂等执行

---

### 4.6 向量化同步（Vector Sync）

推荐字段：
- embedding_text（question）
- payload（answer + evidence + source）

支持：
- 平台向量库 API
- pgvector / Milvus / Qdrant

---

## 5. 调度方案

### 5.1 轻量方案
- Cron + CLI

### 5.2 工程化方案
- Airflow / Dagster / Prefect

---

## 6. MVP 开发计划

### Week 1
- 单数据源拉取
- 知识提取
- 本地落表

### Week 2
- 泛化
- 增量
- 向量入库

### Week 3
- 调度
- 告警
- 抽样质检

---

## 7. 推荐项目结构

```
kb_scraper/
  connectors/
  pipeline/
  store/
  llm/
  cli.py
  config.yaml
```

---

## 8. 易踩坑提醒

- 不做 Schema 约束 → 后期维护困难
- 无证据字段 → 无法质检
- 只做全量 → 数据一多就崩

---

## 9. 总结

这不是一个“单 Agent”，而是一套：

**可调度的 AI 数字员工知识生产线**。

