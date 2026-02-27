# KB Scraper / agent 智能提取助手

**KB Scraper / agent 智能提取助手** 是一个面向医疗问诊与知识库场景的端到端解决方案，包含：

- **知识抓取与结构化提取（KB Scraper）**：从多种数据源（本地文件、钉钉文档等）抓取内容，进行智能分块、信息抽取、质量评估，并写入数据库 / 向量库 / BM25。
- **智能问答 Agent（LangGraph 工作流）**：基于 Graph-RAG + Hybrid 检索 + 重排 + 事实校验，给出可解释、可追溯的问答结果。
- **离线评测框架（Eval）**：支持检索级 / 端到端问答评测，指标统计与多版本对比，方便持续迭代。

适用于：智能问诊助手、文档问答助手、智能客服知识后台、研发文档智能检索等场景。

---

## 功能特性

- **知识抓取与抽取**
  - **可插拔连接器**：支持 Demo 本地文件、钉钉文档（OAuth2）等数据源，易于扩展其它 API / 文档系统。
  - **智能分块 Pipeline**：基于 `chunk_size` / `chunk_overlap` 将长文档拆成适合检索的知识单元。
  - **LLM 信息抽取**：通过 LLM 抽取结构化字段 / 要点（支持 Dummy / 真实 LLM）。
  - **质量评估与回滚**：支持 LLM 质检（可选）、质量阈值控制、失败统计与回滚能力。

- **存储与检索**
  - **SQLite + JSONL**：原始数据、知识单元存入 SQLite，并可导出为 `knowledge_units.jsonl`。
  - **向量库（Milvus）**：配置后可将知识单元写入 Milvus，用于语义检索。
  - **BM25 稀疏索引（OpenSearch/Elasticsearch）**：支持 BM25 稀疏检索，与向量检索进行 Hybrid 融合。

- **智能问答 Agent**
  - **LangGraph 工作流**：通过 `agent` 模块构建可视化、可调试的多节点工作流（意图识别、改写、召回、重排、验证、回答等）。
  - **Graph-RAG**：可选的 Neo4j 轻量知识图谱增强检索，支持实体范围裁剪与路径解释。
  - **审计与可解释性**：支持引用文档列表、检索 trace、验证结果、指标埋点等。

- **评测与观测**
  - **Eval 框架**：支持 `retrieval` / `e2e` 模式，输出 JSON + Markdown 报告。
  - **多版本对比**：一键对比两次评测结果，生成差异报告。
  - **观测 & 告警（Observability）**：trace 记录、统计指标与阈值告警（可输出到文件 / 控制台）。

---

## 项目结构

整体目录结构（核心部分）如下：

```text
.
├── agent/                         # LangGraph 智能问答 Agent
│   ├── graph.py                   # Agent 工作流（LangGraph 图）
│   ├── state.py                   # Agent 状态定义
│   └── nodes/                     # 工作流节点（意图、召回、重排、回答、验证等）
│       ├── answer.py
│       ├── audit.py
│       ├── graph_hint.py
│       ├── hybrid_recall.py
│       ├── rerank.py
│       ├── rewrite.py
│       ├── router.py
│       └── verifier.py
│
├── kb_scraper/                    # 知识抓取与提取（核心服务）
│   ├── cli.py                     # 命令行入口（fetch/run/agent-ask/eval-run/eval-compare）
│   ├── config.py                  # 配置加载
│   ├── models.py                  # 数据模型（RawItem / KnowledgeUnit 等）
│   ├── connectors/                # 连接器（数据源）
│   │   ├── base.py
│   │   ├── demo.py                # Demo：本地文件目录
│   │   ├── dingtalk_auth.py
│   │   ├── dingtalk_docs.py       # 钉钉文档（推荐的新接口）
│   │   └── dingtalk.py            # 钉钉旧版 token 接口
│   ├── pipeline/                  # Pipeline 各阶段
│   │   ├── chunker.py             # 文本分块
│   │   ├── extractor.py           # 信息抽取
│   │   ├── generalize.py
│   │   ├── graph_rag.py           # Graph-RAG 检索
│   │   ├── hybrid_recall.py       # Hybrid 检索融合
│   │   ├── pipeline.py            # 主 Pipeline 逻辑
│   │   ├── quality.py             # 质量评估
│   │   ├── rerank.py              # 重排模块
│   │   ├── rewrite.py             # Query 改写
│   │   └── unit_builder.py        # 构建知识单元
│   ├── llm/                       # LLM 客户端与 Embedding
│   │   ├── client.py              # LLM Client 抽象 + Dummy 实现
│   │   ├── demo.py
│   │   ├── embeddings.py          # 向量模型封装
│   │   ├── openai_compat.py       # OpenAI 兼容 API 封装
│   │   └── schema.py
│   ├── store/                     # 存储与索引
│   │   ├── database.py            # SQLite 存储
│   │   ├── sqlite.py              # 增量处理状态表
│   │   ├── bm25_store.py          # BM25 (ES/OpenSearch) 存储
│   │   ├── milvus_store.py        # Milvus 向量库
│   │   ├── jsonl_exporter.py      # JSONL 导出
│   │   ├── migrate.py / rollback.py / cleanup.py 等
│   │   └── notifier.py
│   ├── graph/                     # 轻量知识图谱（Neo4j）
│   │   ├── schema.py
│   │   └── neo4j_writer.py
│   ├── runtime/                   # 运行时控制
│   │   ├── lock.py                # 运行锁（防并发）
│   │   └── run_manager.py         # 运行管理（日志、报告等）
│   ├── reporting/                 # 质检报告等
│   └── utils/                     # 工具函数
│
├── eval/                          # 离线评测框架
│   ├── runner.py                  # EvalRunner：执行评测
│   ├── judge.py                   # 评测逻辑（retrieval/e2e）
│   ├── metrics.py                 # 各类指标（Recall@K 等）
│   ├── compare.py                 # 报告对比
│   ├── report.py                  # 报告生成
│   ├── utils.py
│   └── datasets/
│       └── dev.jsonl              # 示例评测数据集
│
├── obs/                           # 观测与告警（Observability）
│   ├── tracer.py
│   ├── metrics.py
│   ├── alerting.py
│   └── models.py
│
├── prompts/                       # 通用 Prompt 模板
│   ├── rewrite_system.txt
│   └── rewrite_user.txt
│
├── samples/
│   └── sample_docs/               # Demo 模式示例文档存放目录
│       ├── example1.md
│       ├── example2.txt
│       └── example3.md
│
├── tests/                         # 自动化测试
│   ├── test_agent_workflow.py
│   ├── test_graph_rag.py
│   ├── test_hybrid.py
│   ├── test_rerank.py
│   ├── test_rewrite.py
│   └── ...
│
├── config.yaml                    # 主配置文件（连接器 / LLM / Milvus / BM25 / Graph-RAG / Agent 等）
├── requirements.txt               # Python 依赖
├── pyproject.toml                 # 包配置
├── knowledge_units.jsonl          # 导出的知识单元（运行后生成）
├── kb_scraper.db                  # SQLite 数据库（运行后生成）
└── README.md                      # 简版说明
```

---

## 环境要求

- **操作系统**：Windows / macOS / Linux
- **Python**：建议 `Python 3.9+`
- **可选外部服务**（用于完整能力）：
  - Milvus 向量数据库（默认连接 `http://127.0.0.1:19530`）
  - OpenSearch / Elasticsearch（默认 `http://127.0.0.1:9200`）
  - Neo4j 图数据库（默认 `bolt://localhost:7687`）
  - 一个支持 OpenAI 兼容接口的 LLM 与 Embedding 服务（或直接用 OpenAI 官方）

> 如果只是本地 Demo（只用 SQLite + JSONL + Dummy LLM），可以暂时不启动 Milvus / OpenSearch / Neo4j，并在 `config.yaml` 中关闭相关模块。

---

## 安装与依赖

### 创建虚拟环境（推荐）

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate
```

### 安装依赖

```bash
pip install -r requirements.txt
```

（可选）以开发模式安装为包，方便命令行调用 `kb-scraper`：

```bash
pip install -e .
```

---

## 配置说明（`config.yaml` 概览）

`config.yaml` 是项目的统一配置入口，关键字段如下（只列常用部分，详细见文件注释）：

- **连接器配置 `connector`**
  - **`type`**：`demo` / `dingtalk` / `dingtalk_docs`
  - **`base_path`**：Demo 模式下的文档根目录，例如 `samples/sample_docs`
  - **`dingtalk_docs`**：钉钉 OAuth2 配置（`corp_id` / `client_id` / `client_secret` / `mode` / `workspace_id` 等）

- **Pipeline 配置 `pipeline`**
  - **`chunk_size`**：分块大小（字符数）
  - **`chunk_overlap`**：邻接块之间的重叠长度

- **存储配置 `store`**
  - **`db_path`**：SQLite 数据库路径（如 `kb_scraper.db`）
  - **`jsonl_path`**：知识单元 JSONL 导出路径（如 `knowledge_units.jsonl`）

- **LLM 与 Embedding 配置**
  - `llm.provider`：`dummy` / `openai_compat`，Demo 默认 `dummy`
  - `llm.openai_compat`：`base_url` / `api_key` / `model` 等
  - `embedding`：OpenAI 兼容 Embedding 配置（`model` / `base_url` / `api_key`）

- **向量库 `milvus`** / **BM25 `bm25`** / **Graph-RAG `graph_rag`** / **Hybrid `hybrid`** / **Reranker `reranker`** / **Neo4j `neo4j`** / **Observability `observability`** 等：
  - 可以按需要开启 / 关闭（如 `graph_rag.enabled`、`neo4j.enabled`、`hybrid.enabled`、`reranker.enabled` 等），或修改连接地址、索引名称、参数配置

---

## 启动方案总览

项目主要通过 `kb_scraper/cli.py` 暴露命令行入口，可通过两种方式调用：

```bash
# 方式一：使用 Python 模块形式（不要求安装为包）
python -m kb_scraper.cli <command> [options]

# 方式二：安装为包后，使用可执行命令（如果执行了 `pip install -e .`）
kb-scraper <command> [options]
```

核心命令包括：

- **`fetch`**：从数据源抓取原始文档（RawItem）
- **`run`**：对 RawItem 进行分块 + 抽取 + 存储，生成知识单元（KnowledgeUnit）
- **`agent-ask`**：运行智能问答 Agent（LangGraph 工作流）
- **`eval-run`**：执行离线评测（retrieval / e2e）
- **`eval-compare`**：对比两次评测结果

---

## A. 构建知识库（抓取 + 抽取）

### 1) 准备示例文档（Demo 模式）

在 `config.yaml` 中，默认：

```yaml
connector:
  type: demo
  base_path: samples/sample_docs
```

你可以直接使用仓库自带的 `samples/sample_docs`，也可以替换为你自己的 markdown / txt 文档。

### 2) 抓取数据（`fetch`）

```bash
python -m kb_scraper.cli fetch --limit 10
# 或
kb-scraper fetch --limit 10
```

**作用**：从数据源抓取文档，写入 `kb_scraper.db`（RawItem）。

### 3) 运行 Pipeline（`run`）

```bash
# 全量处理
python -m kb_scraper.cli run --limit 10

# 增量处理（只处理内容有变化的 RawItem）
python -m kb_scraper.cli run --limit 10 --incremental
```

**作用**：

- 从 `kb_scraper.db` 读取 RawItem
- 分块（chunk）
- 抽取（extract）
- 存储 KnowledgeUnit 到 SQLite
- 导出 `knowledge_units.jsonl`

---

## B. 启动智能问答 Agent（`agent-ask`）

### 1) 配置建议

- 想先跑通流程：保持默认 `llm.provider: dummy`（不依赖外部 LLM）
- 需要真实问答：配置 `llm.provider: openai_compat` 与 `embedding` 的 `api_key/base_url/model`
- 没有外部服务也能跑：将 `graph_rag.enabled=false`、`neo4j.enabled=false`、`reranker.enabled=false`（按需）

### 2) 运行一次问答

```bash
python -m kb_scraper.cli agent-ask --q "请介绍一下公司内部研发流程"
```

带审计字段与调试输出：

```bash
python -m kb_scraper.cli agent-ask ^
  --q "如何申请年假？" ^
  --user-id "alice" ^
  --dept "研发部" ^
  --debug
```

终端会输出最终回答与引用列表；加 `--debug` 会额外输出意图、改写、候选数、验证信息等摘要。

---

## C. 离线评测（`eval-run` / `eval-compare`）

### 1) 运行评测（`eval-run`）

```bash
# 检索级评测（retrieval）
python -m kb_scraper.cli eval-run ^
  --dataset eval/datasets/dev.jsonl ^
  --mode retrieval ^
  --k "1,3,5,10,20" ^
  --out eval/reports/dev_retrieval

# 端到端问答评测（e2e）
python -m kb_scraper.cli eval-run ^
  --dataset eval/datasets/dev.jsonl ^
  --mode e2e ^
  --out eval/reports/dev_e2e
```

### 2) 对比两次评测（`eval-compare`）

```bash
python -m kb_scraper.cli eval-compare ^
  --baseline eval/reports/dev_retrieval_v1/report.json ^
  --current  eval/reports/dev_retrieval_v2/report.json ^
  --out eval/reports/compare_v1_vs_v2.md
```

---

## 开发与扩展说明

- **添加新的数据源连接器**：在 `kb_scraper/connectors/` 中新增连接器实现，并在 `config.yaml` 中配置 `connector.type`
- **接入新的 LLM / Embedding**：扩展 `kb_scraper/llm/`，在 `config.yaml` 中配置 provider 与参数
- **调整 Agent 工作流**：在 `agent/graph.py` 与 `agent/nodes/` 中修改或新增节点

---

## 许可证

MIT（如需调整，请在仓库中补充 `LICENSE` 并在此处更新）























