# 智能问诊助手 - 后端 API

FastAPI 构建的后端 API 服务器，对接 Agent 工作流

## 功能特性

- ✅ 同步问答 API
- ✅ 流式问答 API (SSE)
- ✅ 反馈接口
- ✅ 来源链接代理
- ✅ CORS 支持

## 技术栈

- FastAPI
- Uvicorn
- Pydantic

## 快速开始

### 1. 激活 conda 环境（必需）

```bash
conda activate ChatgptWechat
```

**重要：** 后端必须在 `ChatgptWechat` conda 环境中运行，否则无法正常工作。

### 2. 安装依赖

```bash
cd backend
pip install -r requirements.txt
```

或者手动安装：
```bash
pip install fastapi uvicorn pydantic
```

### 3. 启动服务器

#### 方式一：使用启动脚本（推荐）

**Windows:**
```bash
start.bat
```

**Linux/Mac:**
```bash
chmod +x start.sh
./start.sh
```

#### 方式二：直接运行

```bash
python main.py
```

#### 方式三：使用 uvicorn（推荐开发模式）

```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

API 文档将在 `http://localhost:8000/docs` 可访问

## API 端点

### POST /api/ask

同步问答接口

**请求体：**
```json
{
  "query": "请介绍一下公司内部研发流程",
  "session_id": "optional",
  "user_id": "optional",
  "dept": "optional",
  "mode": "auto",
  "debug": false
}
```

**响应：**
```json
{
  "request_id": "uuid",
  "session_id": "uuid",
  "status": "answered",
  "route": "hybrid_rag",
  "intent": "definition",
  "answer": "markdown string",
  "citations": [...],
  "graph": {...},
  "debug": {...}
}
```

### GET /api/ask/stream

流式问答接口 (SSE)

**查询参数：**
- `query`: 用户问题（必需）
- `session_id`: 会话 ID（可选）
- `user_id`: 用户 ID（可选）
- `dept`: 部门（可选）
- `mode`: 模式（可选，默认 "auto"）
- `debug`: 调试模式（可选，默认 false）

**SSE 事件：**
- `meta`: 元数据（request_id, session_id, route, intent）
- `delta`: 答案增量文本
- `citations`: 引用列表
- `graph`: 图谱数据
- `debug`: 调试信息
- `done`: 完成事件

### POST /api/feedback

反馈接口

**请求体：**
```json
{
  "request_id": "uuid",
  "session_id": "optional",
  "vote": "up|down",
  "reason": "optional",
  "comment": "optional"
}
```

### GET /api/source/open

打开来源链接（代理 file:// 链接）

**查询参数：**
- `raw_id`: 原始文档 ID

## 注意事项

1. **必须激活 conda 环境**：`conda activate ChatgptWechat`
2. 确保 Agent 工作流依赖已安装（参考主项目 requirements.txt）
3. 确保配置文件 `config.yaml` 已正确配置
4. 生产环境建议使用 Gunicorn + Uvicorn workers
5. 建议配置反向代理（Nginx）处理静态文件和负载均衡

## 故障排查

### 无法启动服务器

1. **检查 conda 环境**：
   ```bash
   conda activate ChatgptWechat
   conda info --envs
   ```

2. 检查 Python 版本：`python --version`

3. 检查依赖：`pip list | grep fastapi`

4. 检查端口占用：`netstat -ano | findstr :8000`（Windows）

### 导入错误

如果遇到模块导入错误，确保：
1. 在正确的 conda 环境中
2. 主项目的依赖已安装
3. 后端目录的依赖已安装
