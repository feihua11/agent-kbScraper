from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict


def _load_report(path: str | Path) -> Dict[str, Any]:
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8"))


def compare_reports(baseline_path: str, current_path: str) -> str:
    base = _load_report(baseline_path)
    cur = _load_report(current_path)
    bm = base.get("metrics_summary", {})
    cm = cur.get("metrics_summary", {})

    def _get(d: Dict[str, Any], key: str, default: float = 0.0) -> float:
        v = d.get(key, default)
        try:
            return float(v)
        except Exception:
            return default

    lines = []
    lines.append("# Evaluation Compare")
    lines.append("")
    lines.append(f"- baseline: `{baseline_path}`")
    lines.append(f"- current : `{current_path}`")
    lines.append("")
    lines.append("| Metric | Baseline | Current | Diff |")
    lines.append("|--------|----------|---------|------|")

    for key in ["retrieval_top1_hit", "final_top1_hit", "avg_groundedness", "avg_latency_ms"]:
        b = _get(bm, key)
        c = _get(cm, key)
        diff = c - b
        lines.append(f"| {key} | {b:.3f} | {c:.3f} | {diff:+.3f} |")

    return "\n".join(lines)




























