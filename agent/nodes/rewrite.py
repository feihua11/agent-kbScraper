from __future__ import annotations

import logging
import time
from dataclasses import asdict
from typing import Any, Dict

from kb_scraper.pipeline.rewrite import QueryRewriteService, RewriteRequest
from kb_scraper.store.database import DatabaseStore

logger = logging.getLogger(__name__)


def make_rewrite_node(config: Dict[str, Any], db_store: DatabaseStore):
    rewrite_cfg = config.get("rewrite", {}) or {}
    llm_cfg = config.get("llm", {}) or {}
    service = QueryRewriteService(cfg=rewrite_cfg, db_store=db_store, llm_cfg=llm_cfg)

    def node(state: Dict[str, Any]) -> Dict[str, Any]:
        q = (state.get("user_query") or "").strip()
        t0 = time.perf_counter()
        req = RewriteRequest(query=q, user_id=state.get("user_id"), dept=state.get("dept"))
        try:
            res = service.rewrite(req=req, run_id=state.get("request_id"))
        except Exception as e:
            logger.warning(f"[Rewrite] failed, fallback to original query: {e}")
            res = type("X", (), {"rewrites": [q] if q else [], "entities": []})()  # minimal fallback

        state["rewrites"] = list(res.rewrites or [])
        state["entities"] = list(res.entities or [])

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        metrics = state.get("metrics") or {}
        metrics.setdefault("rewrite", {})
        metrics["rewrite"]["rewrite_count"] = len(state["rewrites"])
        metrics["rewrite"]["elapsed_ms"] = elapsed_ms
        state["metrics"] = metrics

        logger.info(f"[Rewrite] rewrites={len(state['rewrites'])}, elapsed_ms={elapsed_ms}")
        return state

    return node


