from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Dict

from kb_scraper.config import load_config
from kb_scraper.store.database import DatabaseStore
from obs.tracer import Tracer
from kb_scraper.store.database import DatabaseStore
from kb_scraper.pipeline.hybrid_recall import HybridRecallService
from kb_scraper.pipeline.rerank import RerankerService
from kb_scraper.store.bm25_store import Bm25Store
from kb_scraper.store.milvus_store import MilvusVectorStore
from kb_scraper.llm.embeddings import EmbeddingClient

from .state import AgentState
from .nodes.router import make_router_node
from .nodes.rewrite import make_rewrite_node
from .nodes.graph_hint import make_graph_hint_node
from .nodes.hybrid_recall import make_hybrid_recall_node
from .nodes.rerank import make_rerank_node
from .nodes.verifier import make_verifier_node
from .nodes.answer import make_answer_node
from .nodes.audit import make_audit_node

logger = logging.getLogger(__name__)


def build_agent_graph(config: Dict[str, Any], db_store: DatabaseStore):
    # 延迟导入 langgraph，以便在未安装依赖的环境下仍可导入模块（但构建图会失败）
    try:
        from langgraph.graph import END, StateGraph  # type: ignore
    except Exception as e:  # pragma: no cover - 仅在缺失依赖时触发
        raise RuntimeError("需要安装 langgraph 才能使用 agent-ask 工作流：pip install langgraph") from e
    # 底层服务
    hybrid_cfg = config.get("hybrid", {}) or {}
    bm25_cfg = config.get("bm25", {}) or {}
    milvus_cfg = config.get("milvus", {}) or {}
    embed_cfg = config.get("embedding", {}) or {}
    rerank_cfg = config.get("reranker", {}) or {}

    bm25_store = Bm25Store(bm25_cfg)
    vec_store = MilvusVectorStore(milvus_cfg)
    dim = int(milvus_cfg.get("dim", 1024))
    emb_client = EmbeddingClient(
        base_url=embed_cfg.get("base_url", "https://api.openai.com"),
        api_key=embed_cfg.get("api_key", ""),
        model=embed_cfg.get("model", "text-embedding-3-large"),
        timeout=int(embed_cfg.get("timeout", 30)),
        dim=dim,
        max_retries=int(embed_cfg.get("max_retries", 4) if isinstance(embed_cfg, dict) else 4),
    )
    hybrid_service = HybridRecallService(
        hybrid_cfg=hybrid_cfg,
        bm25_cfg=bm25_cfg,
        milvus_cfg=milvus_cfg,
        embedding_cfg=embed_cfg,
        db_store=db_store,
        bm25_store=bm25_store,
        vec_store=vec_store,
        emb_client=emb_client,
    )

    reranker = RerankerService(cfg=rerank_cfg, db_store=db_store) if rerank_cfg.get("enabled", True) else None

    # LangGraph 节点函数（皆以 dict 形式读写 AgentState）
    router_node = make_router_node(config=config, db_store=db_store)
    rewrite_node = make_rewrite_node(config=config, db_store=db_store)
    graph_hint_node = make_graph_hint_node(config=config, db_store=db_store, neo4j_driver=None)
    recall_node = make_hybrid_recall_node(hybrid_service=hybrid_service)
    rerank_node = make_rerank_node(reranker=reranker)
    verifier_node = make_verifier_node()
    answer_node = make_answer_node(config=config, db_store=db_store)
    audit_node = make_audit_node(db_store=db_store)

    def _wrap(fn):
        def _inner(state: Dict[str, Any]) -> Dict[str, Any]:
            # 用 Pydantic 做一层验证，保证字段齐全
            st = AgentState.model_validate(state)
            out = fn(st.model_dump())
            return AgentState.model_validate(out).model_dump()

        return _inner

    builder = StateGraph(dict)
    builder.add_node("router", _wrap(router_node))
    builder.add_node("rewrite", _wrap(rewrite_node))
    builder.add_node("graph_hint", _wrap(graph_hint_node))
    builder.add_node("hybrid_recall", _wrap(recall_node))
    builder.add_node("rerank", _wrap(rerank_node))
    builder.add_node("verifier", _wrap(verifier_node))
    builder.add_node("answer", _wrap(answer_node))
    builder.add_node("audit", _wrap(audit_node))

    builder.set_entry_point("router")
    builder.add_edge("router", "rewrite")
    builder.add_edge("rewrite", "graph_hint")
    builder.add_edge("graph_hint", "hybrid_recall")
    builder.add_edge("hybrid_recall", "rerank")
    builder.add_edge("rerank", "verifier")
    builder.add_edge("verifier", "answer")
    builder.add_edge("answer", "audit")
    builder.add_edge("audit", END)

    graph = builder.compile()
    return graph


def run_agent_once(
    query: str,
    user_id: str | None = None,
    dept: str | None = None,
    debug: bool = False,
) -> AgentState:
    config = load_config()
    db_path = config.get("store", {}).get("db_path", "kb_scraper.db")
    db_store = DatabaseStore(db_path=db_path)
    graph = build_agent_graph(config=config, db_store=db_store)

    req_id = uuid.uuid4().hex[:8]
    base_state = AgentState(
        request_id=req_id,
        user_query=query,
        user_id=user_id,
        dept=dept,
        context=None,
    )

    # Observability tracer
    obs_cfg = config.get("observability", {}) or {}
    tracer = Tracer(db_path=db_path, cfg=obs_cfg)
    trace_ctx = tracer.start_trace(request_id=req_id, query=query, user_id=user_id, dept=dept)

    t0 = time.perf_counter()
    final_state_dict = graph.invoke(base_state.model_dump())
    elapsed_ms = int((time.perf_counter() - t0) * 1000)

    final_state = AgentState.model_validate(final_state_dict)
    # 记录总耗时到 metrics
    metrics = final_state.metrics or {}
    metrics["elapsed_ms"] = elapsed_ms
    final_state.metrics = metrics

    # 构建并保存 RequestTrace
    try:
        req_trace = tracer.finalize_trace(trace_ctx, final_state.model_dump())
        if req_trace is not None:
            tracer.save(req_trace)
    except Exception as e:
        logger.warning(f"保存 RequestTrace 失败: {e}")

    if debug:
        logger.info(
            f"[AgentDebug] intent={final_state.intent}, route={final_state.route}, "
            f"rewrites={len(final_state.rewrites)}, "
            f"candidates={len(final_state.candidates)}, reranked={len(final_state.reranked)}, "
            f"status={ (final_state.verification or {}).get('status') }, "
            f"elapsed_ms={elapsed_ms}"
        )

    return final_state


