from __future__ import annotations

import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


def _tokenize(s: str) -> List[str]:
    s = (s or "").strip()
    if not s:
        return []
    return [t for t in s.replace("\n", " ").split(" ") if t]


def _keyword_overlap_ratio(a: str, b: str) -> float:
    ta = set(_tokenize(a))
    tb = set(_tokenize(b))
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    return inter / float(max(1, min(len(ta), len(tb))))


def make_verifier_node():
    def node(state: Dict[str, Any]) -> Dict[str, Any]:
        query: str = state.get("user_query", "") or ""
        reranked: List[Dict[str, Any]] = state.get("reranked") or []

        status = "pass"
        reasons: List[str] = []
        confidence = 0.8
        clarification = None

        # A) 空召回或 top1 分数过低
        if not reranked:
            status = "need_clarify"
            reasons.append("NO_CANDIDATE")
            confidence = 0.1
        else:
            top1 = reranked[0]
            score = float(top1.get("final_score") or top1.get("fusion_score") or 0.0)
            if score < 0.35:
                status = "need_clarify"
                reasons.append(f"LOW_SCORE:{score:.3f}")
                confidence = 0.3

        # B) 证据不足
        if status == "pass":
            top1 = reranked[0]
            if not (top1.get("evidence") and top1.get("source_url")):
                status = "need_clarify"
                reasons.append("NO_EVIDENCE_OR_URL")
                confidence = 0.3

        # C) 相关性启发式
        if status == "pass":
            top1 = reranked[0]
            ratio = _keyword_overlap_ratio(query, top1.get("question") or "")
            if ratio < 0.2:
                status = "need_clarify"
                reasons.append(f"LOW_OVERLAP:{ratio:.2f}")
                confidence = 0.4

        # D) 多候选冲突（不同 metric/system）
        if status == "pass" and len(reranked) >= 2:
            ents1 = (reranked[0].get("entities") or []) or []
            ents2 = (reranked[1].get("entities") or []) or []
            core1 = {e.get("type"): e.get("name") for e in ents1 if e.get("type") in ("metric", "system")}
            core2 = {e.get("type"): e.get("name") for e in ents2 if e.get("type") in ("metric", "system")}
            if core1 and core2 and core1 != core2:
                status = "need_clarify"
                reasons.append("CONFLICT_ENTITIES")
                confidence = 0.5

        # 简单反问生成
        if status == "need_clarify":
            clarification = "当前证据不足，能否补充具体的系统名称、页面或指标名称？"

        verification = {
            "status": status,
            "reasons": reasons,
            "confidence": confidence,
        }
        state["verification"] = verification
        state["clarification_question"] = clarification

        metrics = state.get("metrics") or {}
        metrics.setdefault("verifier", {})
        metrics["verifier"]["status"] = status
        metrics["verifier"]["reasons"] = reasons
        metrics["verifier"]["confidence"] = confidence
        state["metrics"] = metrics

        logger.info(f"[Verifier] status={status}, reasons={reasons}, confidence={confidence:.2f}")
        return state

    return node


