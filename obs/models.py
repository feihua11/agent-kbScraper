from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class RequestTrace(BaseModel):
    # 基本信息
    request_id: str
    ts: str
    user_id: Optional[str] = None
    dept: Optional[str] = None
    query: str
    intent: Optional[str] = None
    route: Optional[str] = None  # graph_rag / hybrid_rag / fallback
    status: str  # answered / clarified / failed
    verification_status: Optional[str] = None
    clarification_question: Optional[str] = None

    # HITL
    hitl_triggered: bool = False
    hitl_reason_code: Optional[str] = None
    hitl_id: Optional[str] = None

    # Rewrite
    rewrites: List[str] = Field(default_factory=list)
    entities: List[Dict[str, Any]] = Field(default_factory=list)
    rewrite_elapsed_ms: Optional[int] = None

    # Graph hint
    graph_scope_size: Optional[int] = None
    graph_scope_raw_ids_sample: Optional[List[str]] = None
    graph_paths_sample: Optional[List[Dict[str, Any]]] = None
    graph_elapsed_ms: Optional[int] = None
    graph_fallback_used: bool = False

    # Recall（Hybrid）
    bm25_hits: int = 0
    vec_hits: int = 0
    deduped_hits: int = 0
    hit_source_distribution: Dict[str, int] = Field(default_factory=dict)
    recall_elapsed_ms: Optional[int] = None

    # Rerank
    rerank_enabled: bool = False
    rerank_input_k: int = 0
    rerank_topn: int = 0
    rerank_elapsed_ms: Optional[int] = None
    rerank_failed: bool = False

    # Top candidates
    top_candidates_before: List[Dict[str, Any]] = Field(default_factory=list)
    top_candidates_after: List[Dict[str, Any]] = Field(default_factory=list)

    # Citations
    citations: List[Dict[str, Any]] = Field(default_factory=list)
    groundedness_score: Optional[float] = None
    hallucination_risk: Optional[bool] = None

    # Latency / Cost
    total_elapsed_ms: int = 0
    llm_calls: int = 0
    embedding_calls: int = 0
    rerank_calls: int = 0
    neo4j_calls: int = 0
    tokens_total: Optional[int] = None
    cost_usd: Optional[float] = None

    # Errors
    errors: List[Dict[str, Any]] = Field(default_factory=list)

    model_config = {
        "extra": "allow",
    }




























