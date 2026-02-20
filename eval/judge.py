from __future__ import annotations

from typing import Any, Dict, List


class GroundednessJudge:
    """规则版 Groundedness 判定（0~1），支持 must_include_terms 弱标注。"""

    def rule_judge(self, sample: Dict[str, Any], output: Dict[str, Any]) -> Dict[str, Any]:
        expected = sample.get("expected") or {}
        must_terms: List[str] = [str(t) for t in expected.get("must_include_terms") or [] if t]

        final_answer: str = output.get("final_answer") or ""
        citations: List[Dict[str, Any]] = output.get("citations") or []

        score = 0.0
        reasons: List[str] = []
        flags: List[str] = []

        if citations:
            score += 0.4
        else:
            reasons.append("NO_CITATIONS")

        if citations and all((c.get("source_url") and c.get("evidence")) for c in citations):
            score += 0.3
        else:
            reasons.append("INCOMPLETE_CITATIONS")

        if must_terms:
            text = (final_answer or "") + "\n" + "\n".join(
                [str(c.get("evidence") or "") for c in citations]
            )
            text_l = text.lower()
            if all(str(t).lower() in text_l for t in must_terms):
                score += 0.3
            else:
                reasons.append("MISSING_MUST_TERMS")

        score = min(1.0, max(0.0, score))

        # 简单 hallucination 风险：无引用却强肯定措辞
        strong_words = ["肯定", "一定", "就是", "唯一原因", "毫无疑问"]
        if not citations and any(w in final_answer for w in strong_words):
            flags.append("HALLUCINATION_RISK")

        return {
            "score": score,
            "reasons": reasons,
            "flags": flags,
        }




























