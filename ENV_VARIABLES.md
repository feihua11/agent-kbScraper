# 环境变量配置说明

本文档列出启动项目所需的环境变量。建议创建 `.env` 文件（不要提交到 Git）来管理这些配置。

## 快速开始

1. 复制环境变量模板：
```bash
# Windows PowerShell
Copy-Item ENV_VARIABLES.md .env
# 或手动创建 .env 文件
```

2. 编辑 `.env` 文件，填入实际值

3. 在代码中读取环境变量（需要修改 `kb_scraper/config.py` 支持从环境变量读取）

## 必需的环境变量

### LLM 配置（必填）

用于问答生成和信息抽取。

```bash
# OpenAI 兼容 API Key
LLM_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx

# LLM API 地址
LLM_BASE_URL=https://api.openai.com
# 或使用阿里云 DashScope：
# LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1

# LLM 模型名称
LLM_MODEL=gpt-4o-mini
# 或使用阿里云模型：
# LLM_MODEL=qwen-plus
```

### Embedding 配置（必填）

用于文本向量化。

```bash
# Embedding API Key
EMBEDDING_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx

# Embedding API 地址
EMBEDDING_BASE_URL=https://api.openai.com
# 或使用阿里云 DashScope：
# EMBEDDING_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1

# Embedding 模型名称
EMBEDDING_MODEL=text-embedding-3-large
# 或使用阿里云模型：
# EMBEDDING_MODEL=text-embedding-v2
```

## 可选的环境变量

### 钉钉文档连接器（如使用钉钉数据源）

```bash
DINGTALK_CORP_ID=your_corp_id
DINGTALK_CLIENT_ID=your_client_id
DINGTALK_CLIENT_SECRET=your_client_secret
DINGTALK_UNION_ID=your_union_id
DINGTALK_WORKSPACE_ID=your_workspace_id
```

### Milvus 向量数据库（如使用向量检索）

```bash
# 如果使用 Docker Compose，默认连接 http://localhost:19530
MILVUS_URI=http://localhost:19530
MILVUS_TOKEN=
MILVUS_DB=default
```

### OpenSearch/Elasticsearch（如使用 BM25 检索）

```bash
# 如果使用 Docker Compose，默认连接 http://localhost:19200（端口已改为 19200 避免冲突）
OPENSEARCH_URL=http://localhost:19200
OPENSEARCH_USERNAME=
OPENSEARCH_PASSWORD=
```

### Neo4j 图数据库（如使用知识图谱）

```bash
# 如果使用 Docker Compose，默认连接 bolt://localhost:7687
NEO4J_URI=bolt://localhost:7687
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=your_neo4j_password
NEO4J_DATABASE=neo4j
```

### Reranker 服务（如使用外部重排服务）

```bash
RERANKER_BASE_URL=http://rerank.service
RERANKER_API_KEY=
RERANKER_MODEL=bge-reranker-large
```

### 其他配置

```bash
# 日志级别
LOG_LEVEL=INFO

# 数据存储路径（相对项目根目录）
DB_PATH=kb_scraper.db
JSONL_PATH=knowledge_units.jsonl
```

## 在代码中使用环境变量

当前项目从 `config.yaml` 读取配置。如需支持环境变量，可以修改 `kb_scraper/config.py`：

```python
import os
from typing import Dict, Any

def load_config(config_path: str = "config.yaml") -> Dict[str, Any]:
    config = yaml.safe_load(...)  # 从 YAML 加载
    
    # 环境变量覆盖配置
    if os.getenv("LLM_API_KEY"):
        config["llm"]["openai_compat"]["api_key"] = os.getenv("LLM_API_KEY")
    
    if os.getenv("LLM_BASE_URL"):
        config["llm"]["openai_compat"]["base_url"] = os.getenv("LLM_BASE_URL")
    
    if os.getenv("LLM_MODEL"):
        config["llm"]["openai_compat"]["model"] = os.getenv("LLM_MODEL")
    
    if os.getenv("EMBEDDING_API_KEY"):
        config["embedding"]["api_key"] = os.getenv("EMBEDDING_API_KEY")
    
    if os.getenv("EMBEDDING_BASE_URL"):
        config["embedding"]["base_url"] = os.getenv("EMBEDDING_BASE_URL")
    
    if os.getenv("EMBEDDING_MODEL"):
        config["embedding"]["model"] = os.getenv("EMBEDDING_MODEL")
    
    # Neo4j 配置
    if os.getenv("NEO4J_PASSWORD"):
        config["neo4j"]["password"] = os.getenv("NEO4J_PASSWORD")
    
    # ... 其他环境变量
    
    return config
```

## 使用 python-dotenv 自动加载

安装依赖：
```bash
pip install python-dotenv
```

在代码中加载 `.env` 文件：
```python
from dotenv import load_dotenv
load_dotenv()  # 自动加载 .env 文件中的环境变量
```

## 安全建议

1. **不要将 `.env` 文件提交到 Git**
   - 确保 `.env` 在 `.gitignore` 中
   - 使用 `.env.example` 作为模板（不包含敏感信息）

2. **使用强密码**
   - API Key 和密码应足够复杂
   - 定期轮换密钥

3. **生产环境使用密钥管理服务**
   - AWS Secrets Manager
   - Azure Key Vault
   - HashiCorp Vault
   - 或使用 CI/CD 平台的环境变量功能

