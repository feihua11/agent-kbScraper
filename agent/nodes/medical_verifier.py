from __future__ import annotations

import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


def _tokenize(s: str) -> List[str]:
    """分词：支持中文字符级别匹配和英文单词匹配"""
    s = (s or "").strip()
    if not s:
        return []
    words = [t for t in s.replace("\n", " ").split(" ") if t]
    tokens: List[str] = []
    for word in words:
        tokens.append(word)
        if len(word) > 1 and any("\u4e00" <= c <= "\u9fff" for c in word):
            tokens.extend([c for c in word if "\u4e00" <= c <= "\u9fff"])
    return tokens


def _keyword_overlap_ratio(a: str, b: str) -> float:
    ta = set(_tokenize(a))
    tb = set(_tokenize(b))
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    return inter / float(max(1, min(len(ta), len(tb))))


REQUIRED_MED_HIGH_SLOTS = ["age_group", "pregnant_or_lactating", "allergies", "meds_current"]


def make_medical_verifier_node(config: Dict[str, Any]):
    """
    医疗版 Verifier：
    - 检查证据覆盖与相关性
    - 结合安全等级（急诊红旗 / 用药高风险）
    - 在信息不足时返回 need_clarify，并列出 missing_slots
    """
    med_cfg = config.get("medical", {}) or {}
    safety_cfg = med_cfg.get("safety") or {}
    min_k_default = int(med_cfg.get("min_recall_k", 3))
    score_threshold_default = float(med_cfg.get("top1_score_threshold", 0.25))

    def node(state: Dict[str, Any]) -> Dict[str, Any]:
        # 前置节点已完成回答/澄清时直接跳过
        if state.get("status") in ("answered", "clarified") and state.get("final_answer"):
            return state

        query: str = state.get("user_query", "") or ""
        reranked: List[Dict[str, Any]] = state.get("reranked") or []
        candidates: List[Dict[str, Any]] = state.get("candidates") or []
        safety = state.get("safety") or {}
        slots = state.get("slots") or {}

        # 基础参数
        min_k = int(safety_cfg.get("min_recall_k", min_k_default))
        score_threshold = float(safety_cfg.get("top1_score_threshold", score_threshold_default))

        status = "pass"
        reasons: List[str] = []
        confidence = 0.8
        missing_slots: List[str] = []
        risk_level = "low"

        # 安全：急诊红旗不允许继续自动回答
        if (safety.get("level") or "").lower() in ("er_now", "er", "emergency"):
            status = "fail"
            reasons.append("ER_NOW_RED_FLAG")
            confidence = 0.0
            risk_level = "high"
        else:
            # A) 召回数量 / top1 分数
            if len(candidates) < min_k:
                status = "need_clarify"
                reasons.append(f"LOW_RECALL:{len(candidates)}/{min_k}")
                confidence = 0.2
            elif not reranked:
                status = "need_clarify"
                reasons.append("NO_RERANKED")
                confidence = 0.2
            else:
                top1 = reranked[0]
                score = float(top1.get("final_score") or top1.get("fusion_score") or 0.0)
                if score < score_threshold:
                    status = "need_clarify"
                    reasons.append(f"LOW_SCORE:{score:.3f}")
                    confidence = 0.3

            # B) 证据存在性
            if status == "pass":
                top1 = reranked[0]
                if not top1.get("evidence"):
                    status = "need_clarify"
                    reasons.append("NO_EVIDENCE")
                    confidence = 0.3

            # C) 相关性（问题 / 答案 / 证据）
            if status == "pass":
                top1 = reranked[0]
                question_text = top1.get("question") or ""
                answer_text = top1.get("answer_summary") or top1.get("answer") or ""
                evidence_text = top1.get("evidence") or ""
                ratio_q = _keyword_overlap_ratio(query, question_text)
                ratio_a = _keyword_overlap_ratio(query, answer_text)
                ratio_e = _keyword_overlap_ratio(query, evidence_text)
                ratio = max(ratio_q, ratio_a, ratio_e)
                if ratio < 0.10:
                    status = "need_clarify"
                    reasons.append(f"LOW_OVERLAP:{ratio:.2f}")
                    confidence = 0.4
                elif ratio < 0.15:
                    confidence = min(confidence, 0.5)
                    reasons.append(f"LOW_OVERLAP_WARN:{ratio:.2f}")

            # D) 高风险场景：用药/孕妇/儿童，强制要求关键信息
            safety_level = (safety.get("level") or "").lower()
            if safety_level == "high":
                for k in REQUIRED_MED_HIGH_SLOTS:
                    if not slots.get(k):
                        missing_slots.append(k)
                if missing_slots:
                    status = "need_clarify"
                    reasons.append("MISSING_HIGH_RISK_SLOTS")
                    confidence = 0.3
                    risk_level = "high"

            # 简单风险等级：召回低 / 证据弱 / 高风险用药 都视为中高风险
            if risk_level != "high":
                if any(r.startswith(("LOW_RECALL", "LOW_SCORE", "NO_EVIDENCE", "LOW_OVERLAP")) for r in reasons):
                    risk_level = "medium"
                else:
                    risk_level = "low"

        # 澄清问题（不指向诊断或剂量）
        clarification = None
        if status in ("need_clarify", "fail"):
            if missing_slots:
                clarification = (
                    "当前信息还不足以安全给出具体建议，请先补充："
                    + "、".join(
                        {
                            "age_group": "年龄段",
                            "pregnant_or_lactating": "是否妊娠或哺乳",
                            "allergies": "已知药物/食物过敏史",
                            "meds_current": "当前正在使用的药物",
                        }.get(k, k)
                        for k in missing_slots
                    )
                    + "。"
                )
            else:
                clarification = "为了更安全地给出健康建议，能否再补充一下症状发生时间、持续情况以及是否伴有其他明显不适？"

        verification = {
            "status": status,
            "reasons": reasons,
            "confidence": confidence,
            "missing_slots": missing_slots,
            "risk_level": risk_level,
        }
        state["verification"] = verification
        state["clarification_question"] = clarification

        metrics = state.get("metrics") or {}
        metrics.setdefault("verifier", {})
        metrics["verifier"]["status"] = status
        metrics["verifier"]["reasons"] = reasons
        metrics["verifier"]["confidence"] = confidence
        metrics["verifier"]["missing_slots"] = missing_slots
        metrics["verifier"]["risk_level"] = risk_level
        state["metrics"] = metrics

        logger.info(
            f"[MedicalVerifier] status={status}, reasons={reasons}, "
            f"risk_level={risk_level}, confidence={confidence:.2f}, missing_slots={missing_slots}"
        )
        return state

    return node

