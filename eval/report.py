from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List

from .utils import save_json, now_iso


def build_report_json(
    config: Dict[str, Any],
    dataset: List[Dict[str, Any]],
    per_sample: List[Dict[str, Any]],
    metrics_summary: Dict[str, Any],
) -> Dict[str, Any]:
    type_counter = Counter([s.get("type") or "" for s in dataset])
    dataset_stats = {
        "num_samples": len(dataset),
        "type_distribution": dict(type_counter),
    }
    cfg_snapshot = {k: config.get(k) for k in ["rewrite", "hybrid", "reranker", "graph_rag"]}
    return {
        "ts": now_iso(),
        "config_snapshot": cfg_snapshot,
        "dataset_stats": dataset_stats,
        "metrics_summary": metrics_summary,
        "per_sample_results": per_sample,
    }


def build_report_md(report: Dict[str, Any]) -> str:
    ds = report.get("dataset_stats", {})
    ms = report.get("metrics_summary", {})
    lines: List[str] = []
    lines.append(f"# Offline Evaluation Report")
    lines.append("")
    lines.append(f"- 样本数: {ds.get('num_samples', 0)}")
    lines.append("")
    lines.append("## 指标总览")
    lines.append("")
    ra = ms.get("recall_at_k", {})
    lines.append("- **Recall@K**:")
    for k, v in sorted(ra.items()):
        lines.append(f"  - K={k}: {v:.3f}")
    lines.append(f"- **retrieval_top1_hit**: {ms.get('retrieval_top1_hit', 0.0):.3f}")
    lines.append(f"- **final_top1_hit**: {ms.get('final_top1_hit', 0.0):.3f}")
    lines.append(f"- **avg_groundedness**: {ms.get('avg_groundedness', 0.0):.3f}")
    lines.append(f"- **avg_latency_ms**: {ms.get('avg_latency_ms', 0.0):.1f}")
    lines.append(f"- **clarify_rate**: {ms.get('clarify_rate', 0.0):.3f}")
    lines.append("")
    return "\n".join(lines)


def save_report_files(base_dir: str, report: Dict[str, Any]) -> Dict[str, str]:
    from pathlib import Path

    base = Path(base_dir)
    base.mkdir(parents=True, exist_ok=True)
    json_path = base / "report.json"
    md_path = base / "report.md"
    save_json(json_path, report)
    md_content = build_report_md(report)
    md_path.write_text(md_content, encoding="utf-8")
    return {"json": str(json_path), "md": str(md_path)}




























