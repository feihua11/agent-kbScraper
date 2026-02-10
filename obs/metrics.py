from __future__ import annotations

import json
import sqlite3
import time
from typing import Any, Dict, List


class MetricsAggregator:
    """从 obs_request_traces 聚合窗口指标。"""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path

    def compute_window_metrics(self, window_minutes: int) -> Dict[str, Any]:
        now_ts = time.time()
        cutoff_ts = now_ts - window_minutes * 60
        # 简化：通过比较 ts 文本前缀大致过滤（UTC ISO8601，精度够用），这里直接取全部再在 Python 过滤
        # 如果表不存在，返回空指标
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='obs_request_traces'")
            exists = cur.fetchone() is not None
            if not exists:
                conn.close()
                return {
                    "total_requests": 0,
                    "answered_rate": 0.0,
                    "clarified_rate": 0.0,
                    "failed_rate": 0.0,
                    "empty_recall_rate": 0.0,
                    "low_grounded_rate": 0.0,
                    "rerank_fail_rate": 0.0,
                    "graph_fallback_rate": 0.0,
                    "avg_latency_ms": 0.0,
                    "p50_latency_ms": 0.0,
                    "p95_latency_ms": 0.0,
                    "hit_source_distribution": {},
                }

            cur.execute("SELECT * FROM obs_request_traces")
            rows = cur.fetchall()
            conn.close()
        except Exception:
            return {
                "total_requests": 0,
                "answered_rate": 0.0,
                "clarified_rate": 0.0,
                "failed_rate": 0.0,
                "empty_recall_rate": 0.0,
                "low_grounded_rate": 0.0,
                "rerank_fail_rate": 0.0,
                "graph_fallback_rate": 0.0,
                "avg_latency_ms": 0.0,
                "p50_latency_ms": 0.0,
                "p95_latency_ms": 0.0,
                "hit_source_distribution": {},
            }

        from datetime import datetime

        def _to_epoch(ts: str) -> float:
            try:
                return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
            except Exception:
                return 0.0

        recent: List[Dict[str, Any]] = []
        for r in rows:
            ts = r["ts"] or ""
            if _to_epoch(ts) >= cutoff_ts:
                recent.append(dict(r))

        total = len(recent)
        if not recent:
            return {
                "total_requests": 0,
                "answered_rate": 0.0,
                "clarified_rate": 0.0,
                "failed_rate": 0.0,
                "empty_recall_rate": 0.0,
                "low_grounded_rate": 0.0,
                "rerank_fail_rate": 0.0,
                "graph_fallback_rate": 0.0,
                "avg_latency_ms": 0.0,
                "p50_latency_ms": 0.0,
                "p95_latency_ms": 0.0,
                "hit_source_distribution": {},
            }

        statuses = [r["status"] or "" for r in recent]
        answered = statuses.count("answered")
        clarified = statuses.count("clarified")
        failed = statuses.count("failed")

        empty_recall = sum(1 for r in recent if int(r["deduped_hits"] or 0) == 0)
        low_grounded = 0
        rerank_fail = sum(1 for r in recent if int(r["rerank_failed"] or 0) == 1)
        graph_fb = sum(
            1 for r in recent if (r["route"] == "graph_rag" and int(r["graph_fallback_used"] or 0) == 1)
        )

        latencies = [int(r["total_elapsed_ms"] or 0) for r in recent]
        latencies_sorted = sorted(latencies)

        def _percentile(vals: List[int], q: float) -> float:
            if not vals:
                return 0.0
            k = int(round((len(vals) - 1) * q))
            return float(vals[k])

        # grounded 从 JSON 中解析
        for r in recent:
            g = r.get("groundedness_score")
            if g is None:
                # 从 trace_json 解析
                try:
                    tj = json.loads(r["trace_json"])
                    g = tj.get("groundedness_score")
                except Exception:
                    g = None
            if isinstance(g, (int, float)) and g < 0.6:
                low_grounded += 1

        # hit_source_distribution 聚合
        hdist = {"bm25_only": 0, "vec_only": 0, "both": 0}
        for r in recent:
            try:
                tj = json.loads(r["trace_json"])
                hd = tj.get("hit_source_distribution") or {}
                for k in hdist:
                    hdist[k] += int(hd.get(k) or 0)
            except Exception:
                continue

        return {
            "total_requests": total,
            "answered_rate": answered / float(total),
            "clarified_rate": clarified / float(total),
            "failed_rate": failed / float(total),
            "empty_recall_rate": empty_recall / float(total),
            "low_grounded_rate": low_grounded / float(total),
            "rerank_fail_rate": rerank_fail / float(total),
            "graph_fallback_rate": graph_fb / float(total),
            "avg_latency_ms": sum(latencies) / float(len(latencies) or 1),
            "p50_latency_ms": _percentile(latencies_sorted, 0.5),
            "p95_latency_ms": _percentile(latencies_sorted, 0.95),
            "hit_source_distribution": hdist,
        }


