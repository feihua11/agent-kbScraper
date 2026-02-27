from __future__ import annotations

import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


def _tokenize(s: str) -> List[str]:
    """分词：支持中文字符级别匹配和英文单词匹配"""
    s = (s or "").strip()
    if not s:
        return []
    # 先按空格分词（英文）
    words = [t for t in s.replace("\n", " ").split(" ") if t]
    # 对中文：如果词长度 > 1，也按字符拆分（支持部分匹配）
    tokens = []
    for word in words:
        tokens.append(word)  # 保留完整词
        # 如果是中文字符串（长度 > 1 且主要是中文），也添加字符级 token
        if len(word) > 1 and any('\u4e00' <= c <= '\u9fff' for c in word):
            tokens.extend([c for c in word if '\u4e00' <= c <= '\u9fff'])
    return tokens


def _keyword_overlap_ratio(a: str, b: str) -> float:
    ta = set(_tokenize(a))
    tb = set(_tokenize(b))
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    return inter / float(max(1, min(len(ta), len(tb))))


def make_verifier_node():
    def node(state: Dict[str, Any]) -> Dict[str, Any]:
        # 前置节点已完成回答/澄清时直接跳过
        if state.get("status") in ("answered", "clarified") and state.get("final_answer"):
            return state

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
            # 降低阈值，因为不使用 reranker 时 fusion_score 可能较低
            if score < 0.2:
                status = "need_clarify"
                reasons.append(f"LOW_SCORE:{score:.3f}")
                confidence = 0.3

        # B) 证据不足（只要有 evidence 即可，source_url 可以为空，因为本地文档可能没有 URL）
        if status == "pass":
            top1 = reranked[0]
            if not top1.get("evidence"):
                status = "need_clarify"
                reasons.append("NO_EVIDENCE")
                confidence = 0.3

        # C) 相关性启发式（同时检查 question、answer 和 evidence）
        if status == "pass":
            top1 = reranked[0]
            question_text = top1.get("question") or ""
            answer_text = top1.get("answer_summary") or top1.get("answer") or ""
            evidence_text = top1.get("evidence") or ""
            # 取三者中重叠率最高的
            ratio_q = _keyword_overlap_ratio(query, question_text)
            ratio_a = _keyword_overlap_ratio(query, answer_text)
            ratio_e = _keyword_overlap_ratio(query, evidence_text)
            ratio = max(ratio_q, ratio_a, ratio_e)
            # 降低阈值到 0.10，允许更多查询通过验证（即使相关性较低也尝试生成答案）
            if ratio < 0.10:  # 降低阈值，因为可能只在 answer/evidence 中匹配
                status = "need_clarify"
                reasons.append(f"LOW_OVERLAP:{ratio:.2f}")
                confidence = 0.4
            elif ratio < 0.15:
                # 重叠率在 0.10-0.15 之间，降低置信度但不阻止生成答案
                confidence = min(confidence, 0.5)
                reasons.append(f"LOW_OVERLAP_WARN:{ratio:.2f}")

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









import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


def _tokenize(s: str) -> List[str]:
    """分词：支持中文字符级别匹配和英文单词匹配"""
    s = (s or "").strip()
    if not s:
        return []
    # 先按空格分词（英文）
    words = [t for t in s.replace("\n", " ").split(" ") if t]
    # 对中文：如果词长度 > 1，也按字符拆分（支持部分匹配）
    tokens = []
    for word in words:
        tokens.append(word)  # 保留完整词
        # 如果是中文字符串（长度 > 1 且主要是中文），也添加字符级 token
        if len(word) > 1 and any('\u4e00' <= c <= '\u9fff' for c in word):
            tokens.extend([c for c in word if '\u4e00' <= c <= '\u9fff'])
    return tokens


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
            # 降低阈值，因为不使用 reranker 时 fusion_score 可能较低
            if score < 0.2:
                status = "need_clarify"
                reasons.append(f"LOW_SCORE:{score:.3f}")
                confidence = 0.3

        # B) 证据不足（只要有 evidence 即可，source_url 可以为空，因为本地文档可能没有 URL）
        if status == "pass":
            top1 = reranked[0]
            if not top1.get("evidence"):
                status = "need_clarify"
                reasons.append("NO_EVIDENCE")
                confidence = 0.3

        # C) 相关性启发式（同时检查 question、answer 和 evidence）
        if status == "pass":
            top1 = reranked[0]
            question_text = top1.get("question") or ""
            answer_text = top1.get("answer_summary") or top1.get("answer") or ""
            evidence_text = top1.get("evidence") or ""
            # 取三者中重叠率最高的
            ratio_q = _keyword_overlap_ratio(query, question_text)
            ratio_a = _keyword_overlap_ratio(query, answer_text)
            ratio_e = _keyword_overlap_ratio(query, evidence_text)
            ratio = max(ratio_q, ratio_a, ratio_e)
            # 降低阈值到 0.10，允许更多查询通过验证（即使相关性较低也尝试生成答案）
            if ratio < 0.10:  # 降低阈值，因为可能只在 answer/evidence 中匹配
                status = "need_clarify"
                reasons.append(f"LOW_OVERLAP:{ratio:.2f}")
                confidence = 0.4
            elif ratio < 0.15:
                # 重叠率在 0.10-0.15 之间，降低置信度但不阻止生成答案
                confidence = min(confidence, 0.5)
                reasons.append(f"LOW_OVERLAP_WARN:{ratio:.2f}")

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





