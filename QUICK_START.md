# 快速启动指南

## 前置要求

1. **Python 3.9+**
2. **Docker 和 Docker Compose**（用于启动外部服务）
3. **LLM API Key**（OpenAI 或阿里云 DashScope 等）

## 步骤 1：安装依赖

```bash
pip install -r requirements.txt
```

## 步骤 2：启动 Docker 服务

启动 Milvus、OpenSearch、Neo4j 等服务：

```bash
docker-compose up -d
```

等待所有服务启动完成（约 1-2 分钟）：

```bash
docker-compose ps
```

所有服务应显示为 `Up (healthy)` 状态。

## 步骤 3：配置环境变量

### 方法一：直接修改 config.yaml

编辑 `config.yaml`，填入你的 API Key：

```yaml
llm:
  provider: openai_compat
  openai_compat:
    base_url: https://api.openai.com  # 或 https://dashscope.aliyuncs.com/compatible-mode/v1
    api_key: "sk-your-api-key-here"   # 填入你的 API Key
    model: gpt-4o-mini                # 或 qwen-plus

embedding:
  provider: "openai_compatible"
  model: "text-embedding-3-large"
  base_url: "https://api.openai.com"
  api_key: "sk-your-api-key-here"     # 填入你的 API Key

neo4j:
  password: "your_neo4j_password"      # 与 docker-compose.yml 中的密码一致
```

### 方法二：使用环境变量（推荐）

1. 创建 `.env` 文件（参考 `ENV_VARIABLES.md`）
2. 安装 `python-dotenv`：`pip install python-dotenv`
3. 修改 `kb_scraper/config.py` 支持从环境变量读取（参考 `ENV_VARIABLES.md`）

## 步骤 4：构建知识库

### 4.1 抓取数据

```bash
python -m kb_scraper.cli fetch --limit 10
```

### 4.2 处理数据（分块 + 抽取）

```bash
python -m kb_scraper.cli run --limit 10
```

## 步骤 5：测试智能问答

```bash
python -m kb_scraper.cli agent-ask --q "你的问题" --debug
```

## 验证服务连接

### 检查 Milvus

```bash
curl http://localhost:9091/healthz
```

### 检查 OpenSearch

```bash
curl http://localhost:19200/_cluster/health
```

### 检查 Neo4j

访问 `http://localhost:7474`，使用用户名 `neo4j` 和你在 `docker-compose.yml` 中设置的密码登录。

## 常见问题

### 1. Docker 服务启动失败

- 检查端口是否被占用
- 查看日志：`docker-compose logs <服务名>`
- 确保有足够内存（至少 8GB）

### 2. API Key 错误

- 确认 API Key 有效
- 检查 API 地址是否正确
- 查看错误日志

### 3. 连接数据库失败

- 确认 Docker 服务已启动：`docker-compose ps`
- 检查 `config.yaml` 中的连接地址是否正确
- 确认防火墙未阻止端口

## 下一步

- 查看 [README.zh-CN.md](README.zh-CN.md) 了解完整功能
- 查看 [DOCKER_SETUP.md](DOCKER_SETUP.md) 了解 Docker 服务详细配置
- 查看 [ENV_VARIABLES.md](ENV_VARIABLES.md) 了解环境变量配置

