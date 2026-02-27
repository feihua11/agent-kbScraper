from __future__ import annotations

import logging
import time
from dataclasses import asdict
from typing import Any, Dict, List

from kb_scraper.pipeline.hybrid_recall import Candidate
from kb_scraper.pipeline.rerank import RerankerService

logger = logging.getLogger(__name__)


def make_rerank_node(reranker: RerankerService | None):
    def node(state: Dict[str, Any]) -> Dict[str, Any]:
        # 前置节点已完成回答/澄清时直接跳过
        if state.get("status") in ("answered", "clarified") and state.get("final_answer"):
            return state

        cands_dict = state.get("candidates") or []
        if not cands_dict:
            state["reranked"] = []
            return state

        cands: List[Candidate] = []
        for d in cands_dict:
            try:
                cands.append(
                    Candidate(
                        unit_id=d.get("unit_id", ""),
                        raw_id=d.get("raw_id", ""),
                        source_url=d.get("source_url", ""),
                        question=d.get("question", ""),
                        answer_summary=d.get("answer_summary"),
                        evidence=d.get("evidence"),
                        updated_at=d.get("updated_at"),
                        tags=d.get("tags") or [],
                        entities=d.get("entities"),
                        bm25_score=d.get("bm25_score"),
                        vec_score=d.get("vec_score"),
                        bm25_rank=d.get("bm25_rank"),
                        vec_rank=d.get("vec_rank"),
                        fusion_score=float(d.get("fusion_score") or 0.0),
                        hit_sources=d.get("hit_sources") or [],
                        debug=d.get("debug") or {},
                        rerank_score=d.get("rerank_score"),
                        rerank_rank=d.get("rerank_rank"),
                        final_score=float(d.get("final_score") or 0.0),
                        final_rank=d.get("final_rank"),
                    )
                )
            except Exception:
                continue

        t0 = time.perf_counter()
        if reranker is not None and reranker.enabled:
            rr = reranker.rerank(query=state.get("user_query", ""), candidates=cands, topn=10)
            reranked = rr.reranked
            debug = rr.debug
        else:
            reranked = sorted(cands, key=lambda x: x.fusion_score, reverse=True)[:10]
            debug = {"provider": "none"}
        elapsed_ms = int((time.perf_counter() - t0) * 1000)

        state["reranked"] = [asdict(c) for c in reranked]

        metrics = state.get("metrics") or {}
        metrics.setdefault("rerank", {})
        metrics["rerank"]["input_topk"] = len(cands)
        metrics["rerank"]["topn"] = len(reranked)
        metrics["rerank"]["elapsed_ms"] = elapsed_ms
        metrics["rerank"]["provider"] = debug.get("provider", getattr(reranker, "provider", "none"))
        state["metrics"] = metrics

        logger.info(
            f"[Rerank] input_topk={len(cands)}, topn={len(reranked)}, "
            f"provider={metrics['rerank']['provider']}, elapsed_ms={elapsed_ms}"
        )
        return state

    return node




























