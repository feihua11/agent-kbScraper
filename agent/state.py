from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class AgentState(BaseModel):
    # Request meta
    request_id: str
    user_query: str
    user_id: Optional[str] = None
    dept: Optional[str] = None
    context: Optional[Dict[str, Any]] = None

    # Overall status
    status: Optional[str] = None  # answered | clarified | failed | hitl

    # Router output
    intent: Optional[str] = None  # symptom_triage/medication_info/exam_interpretation/general_health_info/admin/other
    route: Optional[str] = None  # graph_rag | hybrid_rag | fallback

    # Rewrite output
    rewrites: List[str] = Field(default_factory=list)
    entities: List[Dict[str, Any]] = Field(default_factory=list)

    # GraphHint output
    graph_hint: Optional[Dict[str, Any]] = None

    # Recall/Rerank output (Candidate dict)
    candidates: List[Dict[str, Any]] = Field(default_factory=list)
    reranked: List[Dict[str, Any]] = Field(default_factory=list)
    citations: List[Dict[str, Any]] = Field(default_factory=list)

    # Safety / medical context
    safety: Optional[Dict[str, Any]] = None  # {level, red_flag_hit, reason_code, action, ...}
    slots: Dict[str, Any] = Field(default_factory=dict)  # 结构化问诊槽位

    # Verifier output
    verification: Optional[Dict[str, Any]] = None
    clarification_question: Optional[str] = None
    clarify_options: List[Dict[str, Any]] = Field(default_factory=list)
    clarify_slots: List[Dict[str, Any]] = Field(default_factory=list)

    # Answer output
    final_answer: Optional[str] = None
    answer_style: str = "clarify"  # grounded | clarify
    explanation: Optional[str] = None

    # HITL
    hitl_id: Optional[str] = None
    hitl_reason_code: Optional[str] = None

    # Audit/metrics
    metrics: Dict[str, Any] = Field(default_factory=dict)
    errors: List[Dict[str, Any]] = Field(default_factory=list)

    model_config = {
        "extra": "allow",
    }








