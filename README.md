# KB Scraper

知识库抓取和提取工具 - 一个可扩展的 Python 项目，用于从各种数据源抓取数据，分块处理，提取结构化信息，并存储到数据库。

## 功能特性

- 🔌 **可插拔连接器**：支持多种数据源（Demo、Web、API 等）
- 📦 **智能分块**：自动将长文本分块处理
- 🤖 **信息提取**：使用 LLM 提取结构化信息
- 💾 **多格式存储**：SQLite 数据库 + JSONL 文件导出
- 🚀 **命令行工具**：简单易用的 CLI 接口

## 项目结构

```
kb_scraper/
├── connectors/      # 数据源连接器
│   ├── base.py     # 连接器基类
│   └── demo.py     # Demo 连接器（本地文件）
├── pipeline/        # 处理流程
│   ├── chunker.py  # 文本分块器
│   ├── extractor.py # 信息提取器
│   └── pipeline.py  # Pipeline 主流程
├── store/           # 存储模块
│   ├── database.py  # SQLite 数据库存储
│   └── jsonl_exporter.py # JSONL 导出器
├── llm/             # LLM 客户端
│   ├── client.py    # LLM 客户端基类
│   └── demo.py      # Demo LLM 客户端（模拟）
├── models.py        # 数据模型
├── config.py        # 配置管理
└── cli.py           # 命令行接口

config.yaml          # 配置文件
```

## 安装

### 使用 pip

```bash
pip install -r requirements.txt
```

### 使用 pip 安装为包

```bash
pip install -e .
```

## 使用方法

### 1. 准备示例文档

在 `samples/sample_docs/` 目录下放置一些 `.md` 或 `.txt` 文件：

```bash
mkdir -p samples/sample_docs
echo "# 示例文档 1\n\n这是第一个示例文档的内容。" > samples/sample_docs/doc1.md
echo "示例文档 2\n\n这是第二个示例文档的内容。" > samples/sample_docs/doc2.txt
```

### 2. Fetch 命令 - 抓取数据

```bash
python -m kb_scraper.cli fetch --limit 10
```

或者如果已安装为包：

```bash
kb-scraper fetch --limit 10
```

### 3. Run 命令 - 处理数据

```bash
python -m kb_scraper.cli run --limit 10
```

或者：

```bash
kb-scraper run --limit 10
```

### 4. 增量处理

```bash
python -m kb_scraper.cli run --incremental
```

## 配置

编辑 `config.yaml` 文件来自定义配置：

```yaml
connector:
  base_path: samples/sample_docs

pipeline:
  chunk_size: 1000      # 分块大小
  chunk_overlap: 200    # 重叠大小

store:
  db_path: kb_scraper.db
  jsonl_path: knowledge_units.jsonl
```

## 数据模型

### RawItem（原始数据项）

- `id`: 唯一标识符
- `title`: 标题
- `url`: 来源 URL
- `updated_at`: 更新时间
- `content`: 内容
- `metadata`: 元数据（JSON）

### KnowledgeUnit（知识单元）

- `id`: 唯一标识符
- `raw_item_id`: 关联的 RawItem ID
- `chunk_index`: 块索引
- `content`: 块内容
- `extracted_data`: 提取的结构化数据（JSON）
- `metadata`: 元数据（JSON）

## 扩展开发

### 添加新的连接器

1. 继承 `Connector` 基类
2. 实现 `fetch()` 方法
3. 在 `connectors/__init__.py` 中注册

### 添加新的 LLM 客户端

1. 继承 `LLMClient` 基类
2. 实现 `extract()` 方法
3. 在 `llm/__init__.py` 中注册

### 添加向量存储

实现 `VectorStore` 接口（待实现）

## 开发

```bash
# 运行测试
python -m kb_scraper.cli fetch --limit 5
python -m kb_scraper.cli run --limit 5

# 查看日志
python -m kb_scraper.cli fetch --log-level DEBUG
```

## 许可证

MIT

