from __future__ import annotations

import logging
import time
from dataclasses import asdict
from typing import Any, Dict, List

from kb_scraper.pipeline.hybrid_recall import HybridRecallService, RetrievalFilters, Candidate

logger = logging.getLogger(__name__)


def make_hybrid_recall_node(hybrid_service: HybridRecallService):
    def node(state: Dict[str, Any]) -> Dict[str, Any]:
        # 前置节点已完成回答/澄清时直接跳过
        if state.get("status") in ("answered", "clarified") and state.get("final_answer"):
            return state

        q = (state.get("user_query") or "").strip()
        rewrites: List[str] = state.get("rewrites") or []

        # 从 graph_hint / context 构造 filters
        filters = RetrievalFilters()
        gh = state.get("graph_hint") or {}
        doc_scope = gh.get("doc_scope_raw_ids") or []
        if doc_scope:
            filters.raw_ids = list(doc_scope)

        ctx = state.get("context") or {}
        if isinstance(ctx, dict):
            if ctx.get("tags"):
                filters.tags = list(ctx.get("tags") or [])
            if ctx.get("entities"):
                filters.entities = list(ctx.get("entities") or [])
            if ctx.get("updated_after"):
                filters.updated_after = str(ctx.get("updated_after"))
            if ctx.get("updated_before"):
                filters.updated_before = str(ctx.get("updated_before"))

        t0 = time.perf_counter()
        cands: List[Candidate] = hybrid_service.hybrid_recall(
            query=q,
            rewrites=rewrites or None,
            filters=filters,
            user_id=state.get("user_id"),
            dept=state.get("dept"),
        )
        elapsed_ms = int((time.perf_counter() - t0) * 1000)

        state["candidates"] = [asdict(c) for c in cands]

        metrics = state.get("metrics") or {}
        metrics.setdefault("hybrid_recall", {})
        metrics["hybrid_recall"]["candidate_count"] = len(cands)
        metrics["hybrid_recall"]["elapsed_ms"] = elapsed_ms
        metrics["hybrid_recall"]["used_doc_scope"] = bool(filters.raw_ids)
        state["metrics"] = metrics

        logger.info(
            f"[HybridRecall] q='{q[:30]}', rewrites={len(rewrites)}, "
            f"candidates={len(cands)}, used_doc_scope={bool(filters.raw_ids)}, elapsed_ms={elapsed_ms}"
        )
        return state

    return node




























