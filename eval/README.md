# Offline Evaluation (Step 10)

数据集放在 `eval/datasets/` 目录，采用 JSONL，每行一个样本：

```json
{
  "id": "q_0001",
  "query": "退款的买家算不算支付买家数？",
  "type": "metric_boundary",
  "expected": {
    "unit_ids": ["<unit_id1>", "<unit_id2>"],
    "raw_ids": ["<raw_id>"],
    "source_urls": ["https://example.com/doc"],
    "must_include_terms": ["支付买家数", "退款"]
  },
  "constraints": {
    "route": "graph_rag"
  },
  "notes": "口径边界问题"
}
```

- 若暂时没有 `unit_ids`，可以只填 `raw_ids` 或 `source_urls`，回退弱标注。
- `must_include_terms` 用于 Groundedness 规则评估。

验收示例：

```bash
python -m kb_scraper.cli eval-run --dataset eval/datasets/dev.jsonl --mode retrieval --k 1,3,5,10,20
python -m kb_scraper.cli eval-run --dataset eval/datasets/dev.jsonl --mode e2e --k 1,3,5,10

# 修改策略（例如关闭 reranker 或调整 hybrid 权重）后再次运行
python -m kb_scraper.cli eval-compare --baseline eval/reports/run_xxx/report.json --current eval/reports/run_yyy/report.json
```




























