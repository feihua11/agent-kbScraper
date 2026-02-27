# 智能问诊助手 - 会话历史记忆功能使用说明

## 功能概述

已实现完整的会话历史记忆（Conversation Memory）功能，包括：

1. ✅ 用户认证（JWT + bcrypt）
2. ✅ 会话管理（创建、重命名、删除、清空）
3. ✅ 消息持久化（user/assistant消息入库）
4. ✅ Window Memory（最近N条消息）
5. ✅ Summary Memory（会话摘要，自动生成）
6. ✅ 上下文注入（memory注入到AgentState.context）
7. ✅ 前端三栏布局（会话列表、聊天区、证据面板）
8. ✅ 权限隔离（用户只能访问自己的会话）

## 数据库表结构

系统会自动创建以下4张表：

1. **users** - 用户表
2. **sessions** - 会话表
3. **messages** - 消息表
4. **user_memory** - 用户记忆表

所有表都存储在 `kb_scraper.db` 中。

## 后端API

### 认证API

- `POST /api/auth/register` - 注册用户
- `POST /api/auth/login` - 登录
- `POST /api/auth/logout` - 登出
- `GET /api/auth/me` - 获取当前用户信息

### 会话管理API

- `POST /api/sessions` - 创建会话
- `GET /api/sessions` - 获取会话列表
- `GET /api/sessions/{session_id}` - 获取会话详情
- `PATCH /api/sessions/{session_id}` - 更新会话标题
- `DELETE /api/sessions/{session_id}` - 删除会话
- `POST /api/sessions/{session_id}/clear` - 清空会话消息
- `GET /api/sessions/{session_id}/messages` - 获取消息列表

### 问答API（已改造）

- `POST /api/ask` - 同步问答（支持会话记忆）
- `GET /api/ask/stream` - 流式问答（支持会话记忆）

**请求格式：**
```json
{
  "query": "请介绍研发流程",
  "session_id": "s_xxx",  // 可选，不提供则自动创建
  "mode": "auto",
  "debug": false
}
```

**响应格式（向后兼容，新增字段）：**
```json
{
  "request_id": "...",
  "session_id": "s_xxx",      // 新增
  "message_id": "m_xxx",      // 新增
  "status": "answered",
  "route": "...",
  "intent": "...",
  "answer": "...",
  "citations": [...],
  "graph": {...},
  "debug": {...}
}
```

## 配置说明

在 `config.yaml` 中添加了 `memory` 配置：

```yaml
memory:
  enable_summary: true               # 是否启用摘要功能
  window_size: 16                    # 最近N条消息（window memory）
  summary_threshold: 30              # 消息数阈值（达到此数量开始生成摘要）
  summary_interval: 10               # 每N条消息更新一次摘要
```

## 安装依赖

### 后端

```bash
pip install bcrypt PyJWT python-dotenv
```

### 前端

```bash
cd frontend
npm install
# 或
npm install @element-plus/icons-vue
```

## 使用流程

### 1. 启动后端

```bash
cd backend
python main.py
```

后端会在 `http://localhost:8000` 启动。

### 2. 启动前端

```bash
cd frontend
npm run dev
```

前端会在 `http://localhost:5173` 启动。

### 3. 首次使用

1. 访问 `http://localhost:5173`
2. 自动跳转到登录页面
3. 注册新账号（或使用已有账号登录）
4. 登录成功后进入聊天页面

### 4. 创建会话

- 点击左侧"新建会话"按钮
- 或直接发送消息（会自动创建会话）

### 5. 多轮对话

- 每次问答都会自动保存到数据库
- 系统会自动加载最近16条消息作为上下文
- 当消息数达到30条时，会自动生成会话摘要

### 6. 会话管理

- **重命名**：右键会话 → 重命名
- **清空**：右键会话 → 清空（删除所有消息）
- **删除**：右键会话 → 删除（软删除）

## 技术实现

### 后端架构

- `backend/models.py` - 数据库模型和操作
- `backend/auth.py` - 认证API
- `backend/sessions.py` - 会话管理API
- `backend/ask.py` - 问答API（支持会话记忆）
- `backend/memory_service.py` - 记忆服务（window + summary）

### 前端架构

- `frontend/src/stores/auth.ts` - 认证store
- `frontend/src/stores/chat.ts` - 聊天store
- `frontend/src/api/auth.ts` - 认证API客户端
- `frontend/src/api/sessions.ts` - 会话API客户端
- `frontend/src/components/LoginView.vue` - 登录页面
- `frontend/src/components/SessionSidebar.vue` - 会话列表
- `frontend/src/components/ChatPage.vue` - 聊天页面（三栏布局）

### 记忆注入流程

1. 用户发送消息 → 写入user message
2. 加载memory（window + summary + user_memory）
3. 构建context并注入到AgentState
4. 执行Agent工作流
5. 写入assistant message
6. 检查是否需要更新摘要

## 安全特性

1. **数据隔离**：所有查询都带user_id过滤，确保用户只能访问自己的数据
2. **JWT认证**：使用JWT token进行身份验证
3. **密码加密**：使用bcrypt加密存储密码
4. **权限预留**：预留了dept/role字段，可用于未来ACL扩展

## 注意事项

1. **SSE认证**：由于EventSource不支持自定义header，SSE请求的token通过query参数传递（`?token=xxx`）
2. **摘要成本**：摘要生成会调用LLM，注意控制成本（通过threshold和interval配置）
3. **数据库**：使用SQLite，生产环境建议迁移到PostgreSQL
4. **向后兼容**：新的AskResponse扩展了字段，但不破坏原有字段

## 故障排查

### 1. 登录失败

- 检查后端是否启动
- 检查数据库是否正常创建
- 查看后端日志

### 2. 会话列表为空

- 检查是否已登录
- 检查token是否有效
- 查看浏览器控制台错误

### 3. 消息不保存

- 检查数据库权限
- 查看后端日志
- 确认session_id是否正确

### 4. 摘要不生成

- 检查LLM配置是否正确
- 检查消息数是否达到阈值
- 查看后端日志

## 后续扩展

1. **ACL权限**：基于dept/role实现知识库访问控制
2. **Trace回放**：实现request_id的trace查看功能
3. **消息搜索**：支持在历史消息中搜索
4. **导出功能**：支持导出会话记录
5. **多设备同步**：支持多设备会话同步


