from __future__ import annotations

import json
import logging
import random
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .models import RequestTrace

logger = logging.getLogger(__name__)


@dataclass
class TraceContext:
    request_id: str
    ts: str
    user_id: Optional[str]
    dept: Optional[str]
    query: str
    nodes: List[Dict[str, Any]] = field(default_factory=list)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _redact(obj: Any, keys: List[str]) -> Any:
    if not isinstance(obj, (dict, list)):
        return obj
    if isinstance(obj, list):
        return [_redact(x, keys) for x in obj]
    out: Dict[str, Any] = {}
    lower_keys = set([k.lower() for k in keys])
    for k, v in obj.items():
        if k.lower() in lower_keys:
            out[k] = "***"
        else:
            out[k] = _redact(v, keys)
    return out


class Tracer:
    """收集每次请求的关键链路信息，并写入 SQLite / JSONL。"""

    def __init__(self, db_path: str, cfg: Dict[str, Any]) -> None:
        self.db_path = db_path
        self.cfg = cfg or {}
        self.enabled = bool(self.cfg.get("enabled", True))
        self.storage = (self.cfg.get("storage") or "sqlite").lower()
        self.log_dir = Path(self.cfg.get("log_dir") or "outputs/obs")
        self.sample_rate = float(self.cfg.get("sample_rate", 1.0))
        redact_cfg = self.cfg.get("redact", {}) or {}
        self.redact_enabled = bool(redact_cfg.get("enabled", True))
        self.redact_keys = list(redact_cfg.get("keys") or [])

    def start_trace(self, request_id: str, query: str, user_id: Optional[str], dept: Optional[str]) -> Optional[TraceContext]:
        if not self.enabled:
            return None
        if self.sample_rate < 1.0 and random.random() > self.sample_rate:
            return None
        return TraceContext(
            request_id=request_id,
            ts=_now_iso(),
            user_id=user_id,
            dept=dept,
            query=query,
        )

    def record_node(
        self,
        trace: Optional[TraceContext],
        node_name: str,
        input_summary: Dict[str, Any],
        output_summary: Dict[str, Any],
        elapsed_ms: int,
        ok: bool,
        error: Optional[str] = None,
    ) -> None:
        if not trace:
            return
        trace.nodes.append(
            {
                "node": node_name,
                "input": input_summary,
                "output": output_summary,
                "elapsed_ms": elapsed_ms,
                "ok": ok,
                "error": error,
            }
        )

    def finalize_trace(self, trace: Optional[TraceContext], state: Any) -> Optional[RequestTrace]:
        if not trace:
            return None
        # AgentState 转 dict
        s = state if isinstance(state, dict) else getattr(state, "model_dump", lambda: {})()
        if not isinstance(s, dict):
            s = {}

        # 基本 & status
        answer_style = s.get("answer_style") or "clarify"
        status = "answered" if answer_style == "grounded" else "clarified"
        v = s.get("verification") or {}
        verification_status = v.get("status")
        # HITL
        hitl_triggered = bool((metrics.get("hitl") or {}).get("triggered"))
        hitl_reason_code = (metrics.get("hitl") or {}).get("reason_code")
        hitl_id = s.get("hitl_id")
        # Rewrite
        metrics = s.get("metrics") or {}
        rewrite_ms = (metrics.get("rewrite") or {}).get("elapsed_ms")
        ghm = metrics.get("graph_hint") or {}
        graph_scope_size = ghm.get("doc_scope_size")
        graph_elapsed_ms = ghm.get("elapsed_ms")
        route = s.get("route")
        graph_fallback_used = bool(route == "graph_rag" and not graph_scope_size)

        # Hybrid recall
        hm = metrics.get("hybrid_recall") or {}
        recall_ms = hm.get("elapsed_ms")
        candidates = s.get("candidates") or []
        deduped_hits = len(candidates)
        # hit_source_distribution（基于 candidates.hit_sources 汇总）
        hdist = {"bm25_only": 0, "vec_only": 0, "both": 0}
        for c in candidates:
            srcs = set(c.get("hit_sources") or [])
            if srcs == {"bm25"}:
                hdist["bm25_only"] += 1
            elif srcs == {"vec"}:
                hdist["vec_only"] += 1
            elif srcs == {"bm25", "vec"}:
                hdist["both"] += 1

        # Rerank
        rm = metrics.get("rerank") or {}
        rerank_enabled = rm.get("provider", "none") != "none"
        rerank_input_k = int(rm.get("input_topk") or 0)
        rerank_topn = int(rm.get("topn") or 0)
        rerank_elapsed_ms = rm.get("elapsed_ms")
        rerank_failed = bool(rerank_enabled and rerank_input_k > 0 and rerank_topn == 0)

        # top candidates
        before = candidates[:5]
        reranked = s.get("reranked") or []
        after = reranked[:5]

        def _snippet(text: str, limit: int = 80) -> str:
            t = (text or "").strip()
            return t[:limit]

        top_before = [
            {
                "unit_id": c.get("unit_id"),
                "raw_id": c.get("raw_id"),
                "score": c.get("fusion_score") or c.get("final_score"),
                "sources": ",".join(c.get("hit_sources") or []),
                "question": _snippet(c.get("question") or ""),
            }
            for c in before
        ]
        top_after = [
            {
                "unit_id": c.get("unit_id"),
                "raw_id": c.get("raw_id"),
                "final_score": c.get("final_score"),
                "rerank_score": c.get("rerank_score"),
                "question": _snippet(c.get("question") or ""),
            }
            for c in after
        ]

        # Citations & groundedness
        citations = s.get("citations") or []
        def _grounded_score(cits: List[Dict[str, Any]]) -> float:
            if not cits:
                return 0.0
            has_full = all((c.get("source_url") and c.get("evidence")) for c in cits)
            if has_full:
                return 0.8
            return 0.6

        groundedness_score = _grounded_score(citations)
        hallucination_risk = bool(status == "answered" and not citations)

        total_ms = int(metrics.get("elapsed_ms") or 0)

        errors = s.get("errors") or []

        graph_hint = s.get("graph_hint") or {}
        gh_raw_ids = (graph_hint.get("doc_scope_raw_ids") or []) if isinstance(graph_hint, dict) else []
        gh_paths = (graph_hint.get("paths") or []) if isinstance(graph_hint, dict) else []

        tr = RequestTrace(
            request_id=trace.request_id,
            ts=trace.ts,
            user_id=trace.user_id,
            dept=trace.dept,
            query=trace.query,
            intent=s.get("intent"),
            route=route,
            status=status,
            verification_status=verification_status,
            clarification_question=s.get("clarification_question"),
            hitl_triggered=hitl_triggered,
            hitl_reason_code=hitl_reason_code,
            hitl_id=hitl_id,
            rewrites=s.get("rewrites") or [],
            entities=s.get("entities") or [],
            rewrite_elapsed_ms=rewrite_ms,
            graph_scope_size=graph_scope_size,
            graph_scope_raw_ids_sample=gh_raw_ids[:10] if gh_raw_ids else None,
            graph_paths_sample=gh_paths[:3] if gh_paths else None,
            graph_elapsed_ms=graph_elapsed_ms,
            graph_fallback_used=graph_fallback_used,
            deduped_hits=deduped_hits,
            hit_source_distribution=hdist,
            recall_elapsed_ms=recall_ms,
            rerank_enabled=rerank_enabled,
            rerank_input_k=rerank_input_k,
            rerank_topn=rerank_topn,
            rerank_elapsed_ms=rerank_elapsed_ms,
            rerank_failed=rerank_failed,
            top_candidates_before=top_before,
            top_candidates_after=top_after,
            citations=[
                {
                    "unit_id": c.get("unit_id"),
                    "raw_id": c.get("raw_id"),
                    "source_url": c.get("source_url"),
                    "title": c.get("title"),
                    "evidence_snippet": _snippet(c.get("evidence") or ""),
                }
                for c in citations
            ],
            groundedness_score=groundedness_score,
            hallucination_risk=hallucination_risk,
            total_elapsed_ms=total_ms,
            llm_calls=0,
            embedding_calls=0,
            rerank_calls=1 if rerank_enabled else 0,
            neo4j_calls=0,
            tokens_total=None,
            cost_usd=None,
            errors=errors,
        )
        return tr

    def save(self, trace: RequestTrace) -> None:
        # Pydantic v1 兼容：优先使用 dict()
        if hasattr(trace, "model_dump"):
            data = trace.model_dump()
        else:
            data = trace.dict()
        # 脱敏
        if self.redact_enabled and self.redact_keys:
            data = _redact(data, self.redact_keys)
        trace_json = json.dumps(data, ensure_ascii=False)

        # SQLite
        if self.storage in ("sqlite", "both"):
            try:
                conn = sqlite3.connect(self.db_path)
                cursor = conn.cursor()
                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS obs_request_traces (
                        request_id TEXT PRIMARY KEY,
                        ts TEXT,
                        status TEXT,
                        route TEXT,
                        intent TEXT,
                        query TEXT,
                        trace_json TEXT,
                        total_elapsed_ms INTEGER,
                        groundedness_score REAL,
                        bm25_hits INTEGER,
                        vec_hits INTEGER,
                        deduped_hits INTEGER,
                        rerank_failed INTEGER,
                        graph_fallback_used INTEGER
                    )
                    """
                )
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS idx_obs_request_traces_ts ON obs_request_traces(ts)"
                )
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS idx_obs_request_traces_status ON obs_request_traces(status)"
                )
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS idx_obs_request_traces_route ON obs_request_traces(route)"
                )
                cursor.execute(
                    """
                    INSERT OR REPLACE INTO obs_request_traces
                        (request_id, ts, status, route, intent, query,
                         trace_json, total_elapsed_ms, groundedness_score,
                         bm25_hits, vec_hits, deduped_hits,
                         rerank_failed, graph_fallback_used)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        trace.request_id,
                        trace.ts,
                        trace.status,
                        trace.route,
                        trace.intent,
                        trace.query,
                        trace_json,
                        trace.total_elapsed_ms,
                        trace.groundedness_score,
                        trace.bm25_hits,
                        trace.vec_hits,
                        trace.deduped_hits,
                        1 if trace.rerank_failed else 0,
                        1 if trace.graph_fallback_used else 0,
                    ),
                )
                conn.commit()
                conn.close()
            except Exception as e:
                logger.warning(f"保存 obs_request_traces 失败: {e}")

        # JSONL
        if self.storage in ("jsonl", "both"):
            try:
                self.log_dir.mkdir(parents=True, exist_ok=True)
                day = trace.ts.split("T", 1)[0].replace("-", "")
                path = self.log_dir / f"requests_{day}.jsonl"
                with path.open("a", encoding="utf-8") as f:
                    f.write(trace_json + "\n")
            except Exception as e:
                logger.warning(f"写入 JSONL 观测日志失败: {e}")


