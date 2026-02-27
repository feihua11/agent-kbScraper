from __future__ import annotations

import logging
import time
from dataclasses import asdict
from typing import Any, Dict

from kb_scraper.pipeline.graph_rag import GraphHintService
from kb_scraper.store.database import DatabaseStore

logger = logging.getLogger(__name__)


def make_graph_hint_node(config: Dict[str, Any], db_store: DatabaseStore, neo4j_driver=None):
    neo4j_cfg = config.get("neo4j", {}) or {}

    def node(state: Dict[str, Any]) -> Dict[str, Any]:
        # 前置节点已完成回答/澄清时直接跳过
        if state.get("status") in ("answered", "clarified") and state.get("final_answer"):
            return state

        if state.get("route") != "graph_rag":
            return state

        entities = state.get("entities") or []
        if not entities:
            return state

        hop = int(config.get("graph_rag", {}).get("hop", 2))
        max_docs = int(config.get("graph_rag", {}).get("max_docs", 50))

        t0 = time.perf_counter()
        svc = GraphHintService(neo4j_cfg=neo4j_cfg, db_store=db_store, driver=neo4j_driver)
        try:
            hint = svc.query_scope(entities=entities, hop=hop, max_docs=max_docs)
        finally:
            svc.close()

        state["graph_hint"] = asdict(hint)

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        metrics = state.get("metrics") or {}
        metrics.setdefault("graph_hint", {})
        metrics["graph_hint"]["doc_scope_size"] = len(hint.doc_scope_raw_ids or [])
        metrics["graph_hint"]["elapsed_ms"] = elapsed_ms
        state["metrics"] = metrics

        logger.info(
            f"[GraphHint] center={hint.debug.get('center_entity') if hint.debug else {}} "
            f"doc_scope={len(hint.doc_scope_raw_ids)}, elapsed_ms={elapsed_ms}"
        )
        return state

    return node




























