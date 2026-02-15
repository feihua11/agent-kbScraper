# 企业智能助手 - 启动文档

本文档说明如何启动和运行企业智能助手的前后端系统。

## 前置要求

1. **Python 3.8+**（在 conda 环境 `ChatgptWechat` 中）
2. **Node.js 16+** 和 npm
3. **已配置的后端服务**（Milvus、OpenSearch/Elasticsearch、Neo4j 等，根据 config.yaml 配置）
4. **Conda** 已安装并配置

## 快速启动

### 步骤 1: 启动后端 API 服务器

**重要：必须先激活 conda 环境 `ChatgptWechat`**

#### 方式一：使用启动脚本（推荐）

**Windows:**
```bash
cd backend
start.bat
```

**Linux/Mac:**
```bash
cd backend
chmod +x start.sh
./start.sh
```

#### 方式二：手动启动

```bash
# 切换到 conda 环境（必需）
conda activate ChatgptWechat

# 进入后端目录
cd backend

# 安装依赖（如果还没安装）
pip install -r requirements.txt
pip install fastapi uvicorn pydantic

# 启动服务器
python main.py
```

后端将在 `http://localhost:8000` 启动

**验证：**
- 访问 `http://localhost:8000/docs` 查看 API 文档
- 访问 `http://localhost:8000/` 查看健康检查

### 步骤 2: 启动前端开发服务器

打开新的终端窗口：

```bash
# 进入前端目录
cd frontend

# 安装依赖（首次运行）
npm install

# 启动开发服务器
npm run dev
```

前端将在 `http://localhost:5173` 启动

**验证：**
- 浏览器访问 `http://localhost:5173`
- 应该能看到企业智能助手界面

## 使用说明

### 1. 基本问答

1. 在输入框中输入问题，例如："请介绍一下公司内部研发流程"
2. 点击"发送"按钮或按 Enter 键
3. 等待流式回答生成
4. 查看右侧的引用证据和召回分析

### 2. 查看引用

- 回答中的 `[1]`、`[2]` 等引用编号可以点击
- 点击后会滚动到右侧对应的证据卡片并高亮
- 点击证据卡片的"查看来源"按钮可以打开原始文档

### 3. 知识图谱回溯

- 当使用 Graph-RAG 模式时，会在回答下方显示"知识图谱回溯"
- 展示从问题到文档的路径关系

### 4. 召回分析

- 右侧面板底部显示本次请求的召回指标：
  - BM25 命中数
  - 向量召回命中数
  - Top1 相似度
  - 总耗时

## 开发模式

### 后端热重载

使用 uvicorn 的 `--reload` 参数：

```bash
# 先激活 conda 环境
conda activate ChatgptWechat

# 进入后端目录
cd backend

# 启动开发服务器（支持热重载）
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

### 前端热重载

Vite 默认支持热重载，修改代码后会自动刷新

## 生产部署

### 后端部署

1. **使用 Gunicorn + Uvicorn workers：**

```bash
conda activate ChatgptWechat
gunicorn main:app -w 4 -k uvicorn.workers.UvicornWorker --bind 0.0.0.0:8000
```

2. **使用 Nginx 反向代理：**

```nginx
server {
    listen 80;
    server_name your-domain.com;

    location /api {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
```

### 前端部署

1. **构建生产版本：**

```bash
cd frontend
npm run build
```

2. **部署 dist/ 目录到静态文件服务器（Nginx、Apache 等）**

3. **配置 API 代理：**

```nginx
server {
    listen 80;
    server_name your-domain.com;
    root /path/to/frontend/dist;

    location / {
        try_files $uri $uri/ /index.html;
    }

    location /api {
        proxy_pass http://127.0.0.1:8000;
    }
}
```

## 故障排查

### 后端无法启动

1. **检查 conda 环境是否激活**（最重要）：
   ```bash
   conda activate ChatgptWechat
   conda info --envs  # 查看当前环境
   ```
   确保当前环境显示为 `ChatgptWechat`

2. 如果 conda 环境不存在，需要先创建：
   ```bash
   conda create -n ChatgptWechat python=3.8
   conda activate ChatgptWechat
   # 然后安装项目依赖
   pip install -r requirements.txt  # 主项目的依赖
   pip install -r backend/requirements.txt  # 后端 API 的依赖
   ```

3. 检查 Python 版本：`python --version`（需要 3.8+）

4. 检查依赖是否安装：`pip list | grep fastapi`

5. 检查端口是否被占用：`netstat -ano | findstr :8000`（Windows）或 `lsof -i :8000`（Linux/Mac）

6. 查看后端日志中的错误信息

### 前端无法连接后端

1. 检查后端是否运行：访问 `http://localhost:8000/docs`
2. 检查 Vite 代理配置：`frontend/vite.config.js`
3. 检查浏览器控制台的网络请求错误
4. 检查 CORS 配置（后端 `main.py` 中的 `allow_origins`）

### SSE 流式输出不工作

1. 检查浏览器是否支持 EventSource（现代浏览器都支持）
2. 检查后端日志，确认 SSE 事件是否正常发送
3. 检查网络代理或防火墙是否阻止了 SSE 连接

### 引用证据不显示

1. 检查后端返回的 `citations` 字段是否为空
2. 检查前端控制台是否有错误
3. 检查 `CitationCard` 组件的 props 传递

## 配置说明

### 后端配置

后端使用主项目的 `config.yaml` 配置文件，确保以下服务已配置：

- **Milvus**: 向量数据库
- **OpenSearch/Elasticsearch**: BM25 检索
- **Neo4j**: 知识图谱（如果使用 Graph-RAG）
- **LLM**: 大语言模型配置
- **Embedding**: 向量模型配置

### 前端配置

前端配置在 `frontend/vite.config.js` 中：

- **API 代理**: `server.proxy` 配置后端地址
- **端口**: `server.port` 配置前端端口（默认 5173）

## 常见问题

**Q: 为什么流式输出是逐字显示而不是逐句？**

A: 当前实现是模拟流式输出，实际逐字显示。如果需要真正的流式输出，需要修改后端 LLM 调用逻辑，使用流式 API。

**Q: file:// 链接无法打开怎么办？**

A: 浏览器安全限制不允许直接打开 file:// 链接。当前实现会复制路径到剪贴板，或者通过后端代理转换为 HTTP 链接。

**Q: 如何修改用户名称和模式？**

A: 编辑 `frontend/src/components/Header.vue` 中的 `userName` 和 `currentMode` 变量。

**Q: 如何添加新的 API 端点？**

A: 在 `backend/main.py` 中添加新的路由函数，参考现有端点的实现。

**Q: conda 环境激活失败怎么办？**

A: 
1. 检查 conda 是否已安装：`conda --version`
2. 检查环境是否存在：`conda env list`
3. 如果不存在，按照上面的步骤创建环境
4. Windows 用户可能需要使用 `conda activate ChatgptWechat` 而不是 `source activate`

## 技术支持

如有问题，请查看：
- 后端日志：控制台输出
- 前端日志：浏览器开发者工具 Console
- API 文档：`http://localhost:8000/docs`
