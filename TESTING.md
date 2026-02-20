# 项目测试指南

本文档说明如何测试 KB Scraper 项目是否可以正常运行。

## 快速测试

### 方法 1: 使用测试脚本（推荐）

运行自动化测试脚本：

```bash
python test_project.py
```

这个脚本会：
1. ✅ 检查依赖是否安装
2. ✅ 检查示例文档是否存在
3. ✅ 测试 `fetch` 命令
4. ✅ 测试 `run` 命令
5. ✅ 验证数据库和 JSONL 输出
6. ✅ 测试增量模式

### 方法 2: 手动测试

#### 步骤 1: 安装依赖

```bash
pip install -r requirements.txt
```

#### 步骤 2: 检查示例文档

确保 `samples/sample_docs/` 目录下有 `.md` 或 `.txt` 文件：

```bash
ls samples/sample_docs/
```

如果没有，可以手动创建一些测试文件。

#### 步骤 3: 运行 Fetch 命令

```bash
python -m kb_scraper.cli fetch --limit 3
```

**预期输出：**
- 显示 "开始 fetch，limit=3"
- 显示 "fetch 完成，共处理 3 个 RawItem"
- 生成 `kb_scraper.db` 数据库文件

#### 步骤 4: 运行 Run 命令

```bash
python -m kb_scraper.cli run --limit 3
```

**预期输出：**
- 显示 "开始 run，limit=3"
- 显示每个 RawItem 的处理进度
- 显示 "run 完成，共生成 X 个 KnowledgeUnit"
- 生成 `knowledge_units.jsonl` 文件

#### 步骤 5: 验证输出

**检查数据库：**
```bash
python -c "import sqlite3; conn = sqlite3.connect('kb_scraper.db'); print('raw_items:', conn.execute('SELECT COUNT(*) FROM raw_items').fetchone()[0]); print('knowledge_units:', conn.execute('SELECT COUNT(*) FROM knowledge_units').fetchone()[0])"
```

**检查 JSONL 文件：**
```bash
python -c "import json; lines = open('knowledge_units.jsonl').readlines(); print(f'共 {len(lines)} 条记录'); print(json.dumps(json.loads(lines[0]), indent=2, ensure_ascii=False))"
```

#### 步骤 6: 测试增量模式

```bash
python -m kb_scraper.cli run --limit 3 --incremental
```

**预期输出：**
- 如果内容未变化，应显示 "内容未变化，跳过处理"
- 不会生成新的 KnowledgeUnit

## 验证清单

✅ **依赖检查**
- [ ] `pyyaml` 已安装
- [ ] `jsonschema` 已安装

✅ **文件检查**
- [ ] `samples/sample_docs/` 目录存在且有文件
- [ ] `config.yaml` 存在
- [ ] `kb_scraper.db` 生成（fetch 后）
- [ ] `knowledge_units.jsonl` 生成（run 后）

✅ **功能检查**
- [ ] `fetch` 命令成功执行
- [ ] `run` 命令成功执行
- [ ] 数据库中有数据
- [ ] JSONL 文件格式正确
- [ ] 增量模式正常工作

✅ **数据验证**
- [ ] `knowledge_units.jsonl` 中每条记录包含：
  - `question` (string)
  - `answer` (string)
  - `evidence` (string)
  - `source_url` (string)
  - `tags` (array)
  - `confidence` (number)

## 常见问题

### 问题 1: ModuleNotFoundError

**错误：** `ModuleNotFoundError: No module named 'kb_scraper'`

**解决：** 确保在项目根目录运行命令，或使用 `python -m kb_scraper.cli`

### 问题 2: 找不到示例文档

**错误：** `在 samples/sample_docs 中未找到文件`

**解决：** 创建示例文档：
```bash
mkdir -p samples/sample_docs
echo "# 测试文档\n\n这是测试内容。" > samples/sample_docs/test1.md
```

### 问题 3: 数据库锁定

**错误：** `database is locked`

**解决：** 关闭其他可能正在使用数据库的程序，或删除 `kb_scraper.db` 重新运行

### 问题 4: JSON Schema 校验失败

**错误：** `提取结果经过一次修复仍不符合 schema`

**解决：** 检查 `llm/client.py` 中的 `DummyLLMClient` 实现，确保输出符合 schema

## 详细日志

如果需要查看详细日志，使用 `--log-level DEBUG`：

```bash
python -m kb_scraper.cli run --limit 3 --log-level DEBUG
```

## 性能测试

测试处理大量数据：

```bash
# 抓取更多数据
python -m kb_scraper.cli fetch --limit 100

# 处理所有数据
python -m kb_scraper.cli run
```

## 下一步

测试通过后，可以：
1. 查看 `knowledge_units.jsonl` 了解输出格式
2. 查看 `kb_scraper.db` 了解数据库结构
3. 修改 `config.yaml` 调整配置
4. 替换 `DummyLLMClient` 为真实的 LLM 客户端






























