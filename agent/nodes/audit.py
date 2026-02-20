from __future__ import annotations

import logging
import time
from typing import Any, Dict, List

from kb_scraper.store.database import DatabaseStore

logger = logging.getLogger(__name__)


def make_audit_node(db_store: DatabaseStore):
    def node(state: Dict[str, Any]) -> Dict[str, Any]:
        request_id = state.get("request_id") or ""
        ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        user_query = state.get("user_query") or ""
        intent = state.get("intent")
        route = state.get("route")
        rewrites = state.get("rewrites") or []
        entities = state.get("entities") or []
        graph_hint = state.get("graph_hint")
        reranked: List[Dict[str, Any]] = state.get("reranked") or []
        citations = state.get("citations") or []
        final_answer = state.get("final_answer") or ""
        verification = state.get("verification") or {}
        metrics = state.get("metrics") or {}
        errors = state.get("errors") or []

        top_candidates = [
            {
                "unit_id": c.get("unit_id"),
                "raw_id": c.get("raw_id"),
                "final_score": c.get("final_score") or c.get("fusion_score"),
            }
            for c in reranked[:5]
        ]

        elapsed_ms = int(metrics.get("elapsed_ms", 0))
        style = state.get("answer_style") or "clarify"
        if style == "grounded":
            status = "answered"
        else:
            status = "clarified"

        error_obj = {"errors": errors} if errors else None

        db_store.save_agent_audit_log(
            request_id=request_id,
            ts=ts,
            user_query=user_query,
            intent=intent,
            route=route,
            rewrites=rewrites,
            entities=entities,
            graph_hint=graph_hint,
            top_candidates=top_candidates,
            citations=citations,
            final_answer=final_answer,
            verification=verification,
            metrics=metrics,
            elapsed_ms=elapsed_ms,
            status=status,
            error=error_obj,
        )

        # 控制台摘要
        top1 = reranked[0]["unit_id"] if reranked else None
        logger.info(
            f"[AgentAudit] route={route}, candidates={len(reranked)}, top1={top1}, "
            f"status={status}, elapsed_ms={elapsed_ms}"
        )
        return state

    return node




























