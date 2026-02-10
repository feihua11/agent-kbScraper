from __future__ import annotations

import json
import logging
from typing import Any, Dict

from kb_scraper.pipeline.rewrite import IntentClassifier, EntityCandidateProvider
from kb_scraper.store.database import DatabaseStore

logger = logging.getLogger(__name__)


def make_router_node(config: Dict[str, Any], db_store: DatabaseStore):
    """构造 Router 节点函数：意图分类 + 路由决策（graph_rag / hybrid_rag / fallback）。"""

    intent_cls = IntentClassifier()
    rewrite_cfg = config.get("rewrite", {}) or {}
    term_dict_cfg = (rewrite_cfg.get("term_dict") or {}) if isinstance(rewrite_cfg, dict) else {}
    ent_provider = EntityCandidateProvider(term_dict_cfg, db_store=db_store)
    graph_rag_enabled = bool(config.get("graph_rag", {}).get("enabled", True))

    def _simple_intent(query: str) -> str:
        intents = intent_cls.classify(query)
        if intents:
            return intents[0]
        return "other"

    def _route(query: str, entities: list[dict]) -> str:
        q = (query or "").strip()
        has_entity = any((e.get("type") in ("metric", "system", "table", "field")) for e in entities)

        # 明显缺信息的空洞表达（无实体+泛指+很短）
        low_info = (len(q) <= 8) and any(x in q for x in ["这个", "那边", "这里", "不对", "有问题"]) and not has_entity
        if low_info:
            return "fallback"

        if has_entity and graph_rag_enabled:
            return "graph_rag"
        return "hybrid_rag"

    def node(state: Dict[str, Any]) -> Dict[str, Any]:
        user_query: str = (state.get("user_query") or "").strip()
        if not user_query:
            state["intent"] = "other"
            state["route"] = "fallback"
            return state

        # 轻量实体识别（仅用于判断是否适合 Graph-RAG 路由）
        ents = ent_provider.find_candidates(user_query, topk=6)
        # Router 只关心 type/name，不写入 state.entities（由 Rewrite/GraphRAG 再做一次完整识别）
        intent = _simple_intent(user_query)
        route = _route(user_query, ents)

        state["intent"] = intent
        state["route"] = route

        # metrics 记录
        metrics = state.get("metrics") or {}
        metrics.setdefault("router", {})
        metrics["router"]["entity_hit_count"] = len(ents)
        metrics["router"]["route"] = route
        metrics["router"]["intent"] = intent
        state["metrics"] = metrics

        logger.info(f"[Router] intent={intent}, route={route}, entities={len(ents)}")
        return state

    return node


