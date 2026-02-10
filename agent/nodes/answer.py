from __future__ import annotations

import logging
from typing import Any, Dict, List

from kb_scraper.pipeline.graph_rag import ExplanationBuilder, GraphHint
from kb_scraper.store.database import DatabaseStore

logger = logging.getLogger(__name__)


def make_answer_node(config: Dict[str, Any], db_store: DatabaseStore):
    gr_cfg = config.get("graph_rag", {}) or {}
    expl_builder = ExplanationBuilder(cfg={"explanation": gr_cfg.get("explanation", {})})

    def _build_citations_and_answer(state: Dict[str, Any]) -> tuple[str, List[Dict[str, Any]]]:
        reranked: List[Dict[str, Any]] = state.get("reranked") or []
        if not reranked:
            return "当前没有足够相关的知识可以回答你的问题。可以补充更具体的系统、页面或指标名称吗？", []

        topk = reranked[:3]
        citations: List[Dict[str, Any]] = []
        parts: List[str] = []

        for c in topk:
            unit_id = c.get("unit_id") or ""
            ku = db_store.get_unit(unit_id) if unit_id else None
            if not ku:
                continue
            citations.append(
                {
                    "unit_id": ku.unit_id,
                    "raw_id": ku.raw_id,
                    "source_url": ku.source_url,
                    "evidence": ku.evidence,
                    "title": ku.title or "",
                }
            )
            parts.append(f"- 来自《{ku.title or '未知文档'}》中的说明：{ku.answer[:120]}")

        if not citations:
            return "当前找到了一些候选知识，但缺少可回溯的证据内容，建议补充更多背景信息以便继续排查。", []

        conclusion = "根据知识库中的相关文档，综合来看："
        evidence = "主要依据如下：\n" + "\n".join(parts)
        answer = f"{conclusion}\n{evidence}"
        return answer, citations

    def node(state: Dict[str, Any]) -> Dict[str, Any]:
        v = state.get("verification") or {}
        status = v.get("status") or "need_clarify"

        if status in ("need_clarify", "fail"):
            q = state.get("clarification_question") or "当前信息不足，能否补充更具体的系统、页面或指标名称？"
            state["final_answer"] = q
            state["answer_style"] = "clarify"
            state["citations"] = []
        else:
            answer, citations = _build_citations_and_answer(state)
            state["final_answer"] = answer
            state["answer_style"] = "grounded"
            state["citations"] = citations

        # 图谱路径解释（如果有 graph_hint）
        gh = state.get("graph_hint") or None
        if gh and not state.get("explanation"):
            try:
                hint = GraphHint(
                    entities=gh.get("entities") or [],
                    doc_scope_raw_ids=gh.get("doc_scope_raw_ids") or [],
                    related_tables=gh.get("related_tables") or [],
                    related_systems=gh.get("related_systems") or [],
                    paths=gh.get("paths") or [],
                    debug=gh.get("debug") or {},
                )
                state["explanation"] = expl_builder.build(hint)
            except Exception as e:
                logger.warning(f"[Answer] build explanation failed: {e}")

        logger.info(
            f"[Answer] style={state.get('answer_style')}, "
            f"citations={len(state.get('citations') or [])}"
        )
        return state

    return node


