# 钉钉文档连接器使用说明

## 功能特性

✅ **分页支持**：自动处理分页，获取所有文档  
✅ **限流重试**：指数退避重试机制，应对 API 限流  
✅ **富文本清洗**：自动清洗 Markdown/HTML，保留标题层级  
✅ **幂等保存**：使用 `INSERT OR REPLACE` 确保数据一致性  
✅ **单元测试**：完整的测试覆盖

## 配置

在 `config.yaml` 中配置：

```yaml
connector:
  type: dingtalk  # 使用钉钉连接器
  dingtalk:
    base_url: https://oapi.dingtalk.com  # 钉钉 API 基础 URL
    token: YOUR_DINGTALK_TOKEN  # 访问令牌
    space_id: null  # 知识库空间 ID（可选）
    page_size: 50  # 每页大小
    timeout: 30  # 请求超时（秒）
```

## 使用方法

### 1. 获取钉钉访问令牌

根据钉钉开放平台文档获取访问令牌（Access Token）。

### 2. 配置连接器

编辑 `config.yaml`，填入你的 `token` 和 `base_url`。

### 3. 运行 Fetch

```bash
python -m kb_scraper.cli fetch --limit 10
```

## API 响应格式

连接器支持以下 API 响应格式：

### 文档列表响应

```json
{
  "items": [
    {
      "id": "doc_123",
      "title": "文档标题",
      "url": "https://dingtalk.com/doc/doc_123",
      "updated_at": "2024-01-01T10:00:00Z",
      "content": "# 文档内容",
      "format": "markdown"
    }
  ],
  "next_page_token": "token_123"
}
```

### 文档内容响应

```json
{
  "content": "# 文档内容\n\n这是文档正文。"
}
```

## 数据清洗

### Markdown 清洗

- 保留标题层级（`#` 开头）
- 去除多余空行（保留最多两个连续换行）
- 去除行尾空白
- 去除 HTML 标签

### 富文本清洗

- 去除所有 HTML 标签
- 转换 HTML 实体（`&nbsp;` → 空格等）
- 统一换行符
- 去除多余空白

## 重试机制

连接器使用指数退避重试策略：

- **初始延迟**：1 秒
- **最大延迟**：60 秒
- **退避因子**：2.0
- **最大重试次数**：3 次

自动重试以下情况：
- HTTP 429 (Too Many Requests)
- HTTP 500, 502, 503, 504 (服务器错误)
- 网络超时

## 单元测试

运行测试：

```bash
python -m unittest tests.test_dingtalk_connector -v
```

测试覆盖：
- ✅ 基本文档解析
- ✅ 无 ID 文档处理（自动生成 hash）
- ✅ Markdown 内容清洗
- ✅ 富文本内容清洗
- ✅ 单页获取
- ✅ 分页获取
- ✅ 单独获取内容
- ✅ 不同时间戳格式解析

## 输出格式

每个文档被转换为 `RawItem`：

```python
RawItem(
    id="doc_123",  # 文档 ID（幂等）
    title="文档标题",
    url="https://dingtalk.com/doc/doc_123",
    updated_at=datetime(2024, 1, 1, 10, 0, 0),
    content="# 清洗后的内容",  # 已清洗
    metadata={
        "source": "dingtalk",
        "document_id": "doc_123",
        "format": "markdown",
        "space_id": "test_space",
        "original_length": 1000,
        "cleaned_length": 950
    }
)
```

## 注意事项

1. **API 兼容性**：当前实现基于通用 API 格式，可能需要根据实际钉钉 API 调整
2. **限流**：每页请求后自动延迟 0.5 秒，避免触发限流
3. **幂等性**：使用 `INSERT OR REPLACE` 确保相同 ID 的文档会被更新而不是重复
4. **错误处理**：单个文档解析失败不会中断整个流程

## 切换到 Demo 模式

如果需要切换回 Demo 模式（从本地文件读取）：

```yaml
connector:
  type: demo
  base_path: samples/sample_docs
```






























