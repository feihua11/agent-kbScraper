from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from kb_scraper.llm.openai_compat import OpenAICompatLLMClient, _extract_json_from_text
from kb_scraper.pipeline.graph_rag import ExplanationBuilder, GraphHint
from kb_scraper.store.database import DatabaseStore

logger = logging.getLogger(__name__)


def make_medical_answer_node(config: Dict[str, Any], db_store: DatabaseStore):
    """
    医疗版 Answer 节点：
    - 严格 grounded：只能基于 evidence_pack 与 slots 输出
    - 不给确定诊断、不给剂量
    - 输出导诊型 Markdown（风险分层 + 科室建议 + 红旗提示）
    """
    llm_cfg = config.get("llm", {}) or {}
    openai_cfg = llm_cfg.get("openai_compat", {}) or {}
    llm_client: Optional[OpenAICompatLLMClient] = None
    if openai_cfg.get("api_key"):
        try:
            llm_client = OpenAICompatLLMClient(
                base_url=openai_cfg.get("base_url", "https://api.openai.com"),
                api_key=openai_cfg.get("api_key", ""),
                model=openai_cfg.get("model", "gpt-4o-mini"),
                timeout=int(openai_cfg.get("timeout", 30)),
                max_retries=int(openai_cfg.get("max_retries", 2)),
            )
            logger.info(f"[MedicalAnswer] LLM client initialized: {openai_cfg.get('model')}")
        except Exception as e:
            logger.warning(f"[MedicalAnswer] Failed to initialize LLM client: {e}, will use clarify mode only")

    gr_cfg = config.get("graph_rag", {}) or {}
    expl_builder = ExplanationBuilder(cfg={"explanation": gr_cfg.get("explanation", {})})

    prompt_dir = Path(__file__).parent.parent / "prompts"
    system_prompt_path = prompt_dir / "medical_answer_system.txt"
    user_prompt_path = prompt_dir / "medical_answer_user.txt"

    # 系统提示：写死医疗硬约束（即使文件不存在也有默认）
    if system_prompt_path.exists():
        system_prompt = system_prompt_path.read_text(encoding="utf-8")
    else:
        system_prompt = (
            "你是【智能问诊/导诊助手】，不是医生，不提供诊断和处方。\n"
            "硬性约束：\n"
            "1）不得给出“确诊/诊断为/就是XX病”等表述，只能使用“可能/需要排除/常见原因之一”等模糊表述；\n"
            "2）不得给出任何具体药物剂量、用药频次或擅自调整剂量的建议，只能说“遵医嘱或说明书”“咨询医生/药师”；\n"
            "3）不得给出急救操作细节（如具体心肺复苏步骤、药物推注），只能在红旗症状时明确提示“立即就医/急诊”“拨打急救电话”；\n"
            "4）所有结论必须来源于提供的 evidence_pack（医疗指南、说明书、医院知识库等），如果证据不足，需要说明“不足以判断，建议就医”；\n"
            "5）输出结果要面向普通用户，语言简明，避免医学黑话；\n"
            "6）回答结构采用 Markdown，分为：\n"
            "   1) 我理解的情况；2) 风险分层（低/中/高）；3) 可能性（不超过3条，使用“可能/需要排除”）；\n"
            "   4) 建议下一步（科室/就诊时机/可自我观察点）；5) 何时需要立刻就医（红旗）；6) 引用来源列表。\n"
            "如果 evidence_pack 明显不足，请直接倾向于“建议尽快就医或咨询医生”，而不是自信推断。"
        )

    if user_prompt_path.exists():
        user_prompt_template = user_prompt_path.read_text(encoding="utf-8")
    else:
        user_prompt_template = (
            "【用户问题】\n"
            "{user_query}\n\n"
            "【用户意图（医疗分类）】\n"
            "{intent}\n\n"
            "【已知问诊信息（slots，JSON）】\n"
            "{slots_json}\n\n"
            "【证据包（只允许基于此作答）】\n"
            "{evidence_pack_json}\n\n"
            "请严格按照系统提示的约束与结构输出 JSON：\n"
            "{{\n"
            '  "answer": "<markdown正文>",\n'
            '  "citations": [{{"id": 1, "unit_id": "...", "source_url": "...", "title": "...", "evidence_snippet": "..."}}],\n'
            '  "confidence": 0-1,\n'
            '  "needs_clarification": false,\n'
            '  "clarifying_question": ""\n'
            "}}\n"
        )

    def _build_evidence_pack(state: Dict[str, Any], max_items: int = 5) -> List[Dict[str, Any]]:
        reranked: List[Dict[str, Any]] = state.get("reranked") or []
        if not reranked:
            return []

        evidence_pack: List[Dict[str, Any]] = []
        topk = reranked[:max_items]

        for c in topk:
            unit_id = c.get("unit_id") or ""
            if not unit_id:
                continue

            ku = db_store.get_unit(unit_id)
            if not ku:
                continue

            title = ku.title or ""
            source_url = ku.source_url or ""
            if ku.raw_id:
                try:
                    raw_item = db_store.get_raw_item(ku.raw_id)
                    if raw_item:
                        if not title:
                            title = raw_item.title or ""
                        if not source_url:
                            source_url = raw_item.url or ""
                except Exception:
                    pass

            if not title:
                title = ku.raw_id[:20] if ku.raw_id else (ku.unit_id[:20] if ku.unit_id else "未知文档")

            evidence = (ku.evidence or "").strip()[:800]
            answer = (ku.answer or "").strip()[:1200]
            question = (ku.question or "").strip()[:200]

            if not evidence:
                if answer:
                    evidence = answer[:800]
                elif question:
                    evidence = question[:800]
                else:
                    continue

            evidence_pack.append(
                {
                    "unit_id": ku.unit_id,
                    "title": title,
                    "source_url": source_url,
                    "evidence": evidence,
                    "answer": answer,
                    "updated_at": ku.updated_at or "",
                }
            )

        return evidence_pack

    def _call_llm_for_answer(
        user_query: str,
        intent: Optional[str],
        slots: Dict[str, Any],
        evidence_pack: List[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        if not llm_client:
            logger.warning("[MedicalAnswer] LLM client not available, cannot generate grounded answer")
            return None
        if not evidence_pack:
            logger.warning("[MedicalAnswer] evidence_pack is empty, cannot generate grounded answer")
            return None

        evidence_pack_json = json.dumps(evidence_pack, ensure_ascii=False, indent=2)
        slots_json = json.dumps(slots or {}, ensure_ascii=False, indent=2)

        user_prompt = user_prompt_template.format(
            user_query=user_query,
            intent=intent or "symptom_triage",
            slots_json=slots_json,
            evidence_pack_json=evidence_pack_json,
        )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        t0 = time.perf_counter()
        try:
            content = llm_client._chat_completions(messages)  # type: ignore[attr-defined]
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            logger.info(f"[MedicalAnswer] LLM call completed, elapsed_ms={elapsed_ms}")
        except Exception as e:
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            logger.error(f"[MedicalAnswer] LLM call failed, elapsed_ms={elapsed_ms}, error={e}")
            return None

        try:
            parsed = _extract_json_from_text(content)
            if parsed and isinstance(parsed, dict):
                parsed["_llm_elapsed_ms"] = elapsed_ms
                return parsed
        except Exception as e:
            logger.warning(f"[MedicalAnswer] Failed to parse LLM JSON response: {e}")

        return None

    def _build_clarify_answer(state: Dict[str, Any]) -> Dict[str, Any]:
        v = state.get("verification") or {}
        missing_slots: List[str] = v.get("missing_slots") or []
        clarification = state.get("clarification_question")

        if not clarification:
            if missing_slots:
                clarification = (
                    "为了在不进行诊断和不开具处方的前提下，给你更安全的健康建议，我需要先确认："
                    + "、".join(missing_slots)
                    + "。"
                )
            else:
                clarification = "当前信息不足以安全给出建议，请补充症状发生时间、持续多久、严重程度以及是否伴有其他明显不适。"

        return {
            "answer": f"我需要先补充一些关键信息再继续：{clarification}",
            "citations": [],
            "confidence": 0.0,
            "needs_clarification": True,
            "clarifying_question": clarification,
        }

    def node(state: Dict[str, Any]) -> Dict[str, Any]:
        # 如果前置节点（如安全 Gate / HITL）已经给出了最终回答/澄清，则直接返回
        if state.get("status") in ("answered", "clarified") and state.get("final_answer"):
            return state

        t0 = time.perf_counter()

        v = state.get("verification") or {}
        v_status = v.get("status") or "need_clarify"
        reasons = v.get("reasons") or []
        confidence = v.get("confidence", 0.0)
        safety = state.get("safety") or {}
        slots = state.get("slots") or {}

        # 急诊红旗或明显失败，直接澄清/就医建议
        safety_level = (safety.get("level") or "").lower()
        if safety_level in ("er_now", "er", "emergency") or v_status == "fail":
            result = _build_clarify_answer(state)
            state["final_answer"] = result["answer"]
            state["answer_style"] = "clarify"
            state["citations"] = []
            llm_calls = 0
            llm_elapsed_ms = 0
        elif v_status == "need_clarify":
            # Verifier 已判定需要澄清（包括缺 slot 场景）
            result = _build_clarify_answer(state)
            state["final_answer"] = result["answer"]
            state["answer_style"] = "clarify"
            state["citations"] = []
            llm_calls = 0
            llm_elapsed_ms = 0
        else:
            # status = pass，尝试基于 evidence_pack 生成 grounded 回答
            reranked: List[Dict[str, Any]] = state.get("reranked") or []
            logger.info(f"[MedicalAnswer] reranked candidates: {len(reranked)}")

            evidence_pack = _build_evidence_pack(state, max_items=5)
            logger.info(f"[MedicalAnswer] evidence_pack size={len(evidence_pack)}")

            if not evidence_pack:
                result = _build_clarify_answer(state)
                state["final_answer"] = result["answer"]
                state["answer_style"] = "clarify"
                state["citations"] = []
                llm_calls = 0
                llm_elapsed_ms = 0
            else:
                user_query = state.get("user_query", "")
                intent = state.get("intent")
                llm_result = _call_llm_for_answer(user_query, intent, slots, evidence_pack)

                if llm_result is None:
                    result = _build_clarify_answer(state)
                    state["final_answer"] = result["answer"]
                    state["answer_style"] = "clarify"
                    state["citations"] = []
                    llm_calls = 1
                    llm_elapsed_ms = 0
                else:
                    answer_text = llm_result.get("answer", "") or ""
                    llm_citations = llm_result.get("citations", []) or []
                    confidence = float(llm_result.get("confidence", confidence or 0.5))
                    needs_clarification = bool(llm_result.get("needs_clarification", False))
                    llm_elapsed_ms = int(llm_result.get("_llm_elapsed_ms", 0))
                    llm_calls = 1

                    if not answer_text.strip():
                        result = _build_clarify_answer(state)
                        state["final_answer"] = result["answer"]
                        state["answer_style"] = "clarify"
                        state["citations"] = []
                    else:
                        # 转换 citations 结构
                        citations: List[Dict[str, Any]] = []
                        for llm_cit in llm_citations:
                            cid = llm_cit.get("id")
                            unit_id = llm_cit.get("unit_id") or ""
                            if not unit_id:
                                continue
                            ep_item = next((ep for ep in evidence_pack if ep.get("unit_id") == unit_id), None)
                            if not ep_item:
                                continue
                            citations.append(
                                {
                                    "id": cid,
                                    "unit_id": unit_id,
                                    "raw_id": "",
                                    "source_url": ep_item.get("source_url", ""),
                                    "evidence": llm_cit.get("evidence_snippet", ep_item.get("evidence", "")),
                                    "title": ep_item.get("title", ""),
                                }
                            )

                        hallucination_risk = len(citations) == 0

                        state["final_answer"] = answer_text
                        state["answer_style"] = "grounded"
                        state["citations"] = citations

                        groundedness_score = 0.0
                        if citations:
                            groundedness_score = 0.6
                            if all(c.get("evidence") for c in citations):
                                groundedness_score = min(0.9, 0.6 + len(citations) * 0.1)

                        metrics = state.get("metrics") or {}
                        metrics.setdefault("answer", {})
                        metrics["answer"]["groundedness_score"] = groundedness_score
                        metrics["answer"]["hallucination_risk"] = hallucination_risk
                        metrics["answer"]["confidence"] = confidence
                        state["metrics"] = metrics

        metrics = state.get("metrics") or {}
        metrics.setdefault("answer", {})
        metrics["answer"]["elapsed_ms"] = int((time.perf_counter() - t0) * 1000)
        metrics["answer"]["llm_calls"] = llm_calls
        metrics["answer"]["llm_elapsed_ms"] = llm_elapsed_ms
        state["metrics"] = metrics

        # 图谱解释，可选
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
                logger.warning(f"[MedicalAnswer] build explanation failed: {e}")

        logger.info(
            f"[MedicalAnswer] style={state.get('answer_style')}, "
            f"citations={len(state.get('citations') or [])}, "
            f"elapsed_ms={metrics.get('answer', {}).get('elapsed_ms', 0)}, "
            f"llm_calls={llm_calls}"
        )
        return state

    return node

