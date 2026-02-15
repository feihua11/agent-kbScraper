# Docker 环境配置指南

本文档说明如何使用 Docker Compose 启动项目所需的外部服务（Milvus、OpenSearch、Neo4j 等）。

## 前置要求

- 已安装 Docker（版本 20.10+）
- 已安装 Docker Compose（版本 2.0+）
- 至少 8GB 可用内存（推荐 16GB+）

## 快速启动

### 1. 启动所有服务

```bash
docker-compose up -d
```

这将启动以下服务：
- **Milvus**（向量数据库）：`http://localhost:19530`
- **OpenSearch**（BM25 检索）：`http://localhost:9200`
- **OpenSearch Dashboards**（可视化管理）：`http://localhost:5601`
- **Neo4j**（知识图谱）：`http://localhost:7474`（Web UI）、`bolt://localhost:7687`（Bolt 协议）

### 2. 检查服务状态

```bash
docker-compose ps
```

所有服务应显示为 `Up (healthy)` 状态。

### 3. 查看日志

```bash
# 查看所有服务日志
docker-compose logs -f

# 查看特定服务日志
docker-compose logs -f milvus
docker-compose logs -f opensearch
docker-compose logs -f neo4j
```

### 4. 停止服务

```bash
docker-compose down
```

### 5. 停止并删除数据卷（清理所有数据）

```bash
docker-compose down -v
```

⚠️ **警告**：此操作会删除所有数据库数据，请谨慎使用！

## 服务访问地址

| 服务 | 访问地址 | 说明 |
|------|---------|------|
| Milvus | `http://localhost:19530` | 向量数据库 gRPC 端口 |
| OpenSearch | `http://localhost:19200` | BM25 检索服务（端口已改为 19200 避免冲突） |
| OpenSearch Dashboards | `http://localhost:5601` | OpenSearch 可视化管理界面 |
| Neo4j Browser | `http://localhost:7474` | Neo4j 图数据库 Web UI |
| Neo4j Bolt | `bolt://localhost:7687` | Neo4j Bolt 协议端口 |
| MinIO Console | `http://localhost:9001` | MinIO 对象存储管理界面（默认账号：minioadmin/minioadmin） |

## 配置项目使用 Docker 服务

### 1. 修改 `config.yaml`

确保以下配置指向 Docker 服务：

```yaml
# Milvus 配置
milvus:
  uri: "http://127.0.0.1:19530"  # 或使用 localhost:19530

# OpenSearch 配置
bm25:
  base_url: "http://127.0.0.1:19200"  # 或使用 localhost:19200（端口已改为 19200）

# Neo4j 配置
neo4j:
  uri: "bolt://localhost:7687"
  username: "neo4j"
  password: "your_neo4j_password"  # 修改为 docker-compose.yml 中设置的密码
```

### 2. 设置环境变量（可选）

创建 `.env` 文件（参考 `.env.example`）：

```bash
cp .env.example .env
# 编辑 .env 文件，填入你的 API Key 等配置
```

## 服务配置说明

### Milvus

- **默认端口**：19530（gRPC）、9091（HTTP）
- **数据持久化**：存储在 Docker volume `milvus_data`
- **依赖服务**：etcd（元数据）、MinIO（对象存储）

### OpenSearch

- **默认端口**：9200（HTTP）、9600（性能分析）
- **数据持久化**：存储在 Docker volume `opensearch_data`
- **内存配置**：默认 512MB（可在 `docker-compose.yml` 中调整 `OPENSEARCH_JAVA_OPTS`）
- **安全插件**：开发环境已禁用（`plugins.security.disabled=true`），生产环境请启用

### Neo4j

- **默认端口**：7474（HTTP）、7687（Bolt）
- **数据持久化**：存储在 Docker volume `neo4j_data`
- **默认密码**：在 `docker-compose.yml` 中通过 `NEO4J_AUTH` 环境变量设置
- **内存配置**：默认堆内存 2GB、页缓存 1GB（可在环境变量中调整）

## 常见问题

### 1. 服务启动失败

**问题**：服务无法启动或健康检查失败

**解决方案**：
- 检查端口是否被占用：`netstat -an | grep <端口号>`
- 查看服务日志：`docker-compose logs <服务名>`
- 确保有足够的内存和磁盘空间
- 尝试重启服务：`docker-compose restart <服务名>`

### 2. OpenSearch 内存不足

**问题**：OpenSearch 启动失败，提示内存不足

**解决方案**：
- 在 `docker-compose.yml` 中降低 `OPENSEARCH_JAVA_OPTS` 的值（如 `-Xms256m -Xmx256m`）
- 或增加系统可用内存

### 3. Neo4j 密码忘记

**问题**：无法连接 Neo4j

**解决方案**：
- 查看 `docker-compose.yml` 中的 `NEO4J_AUTH` 环境变量
- 或通过 Neo4j Browser（`http://localhost:7474`）重置密码

### 4. 数据持久化

所有数据存储在 Docker volumes 中，即使容器删除，数据也不会丢失（除非使用 `docker-compose down -v`）。

查看 volumes：
```bash
docker volume ls | grep kb_scraper
```

备份数据：
```bash
# 备份 Milvus 数据
docker run --rm -v kb_scraper_milvus_data:/data -v $(pwd):/backup alpine tar czf /backup/milvus_backup.tar.gz /data

# 备份 OpenSearch 数据
docker run --rm -v kb_scraper_opensearch_data:/data -v $(pwd):/backup alpine tar czf /backup/opensearch_backup.tar.gz /data

# 备份 Neo4j 数据
docker run --rm -v kb_scraper_neo4j_data:/data -v $(pwd):/backup alpine tar czf /backup/neo4j_backup.tar.gz /data
```

## 生产环境建议

1. **启用安全认证**：
   - OpenSearch：启用安全插件，配置用户名密码
   - Neo4j：使用强密码，启用访问控制

2. **资源限制**：
   - 在 `docker-compose.yml` 中为每个服务设置 `deploy.resources.limits`
   - 根据实际负载调整内存和 CPU 限制

3. **数据备份**：
   - 定期备份 Docker volumes
   - 配置自动备份脚本

4. **监控告警**：
   - 使用 Prometheus + Grafana 监控服务状态
   - 配置告警规则

5. **网络隔离**：
   - 使用自定义网络，限制服务间通信
   - 仅暴露必要的端口

## 仅启动部分服务

如果不需要所有服务，可以只启动需要的服务：

```bash
# 只启动 Milvus
docker-compose up -d milvus etcd minio

# 只启动 OpenSearch
docker-compose up -d opensearch opensearch-dashboards

# 只启动 Neo4j
docker-compose up -d neo4j
```

## 相关文档

- [Milvus 官方文档](https://milvus.io/docs)
- [OpenSearch 官方文档](https://opensearch.org/docs)
- [Neo4j 官方文档](https://neo4j.com/docs)

