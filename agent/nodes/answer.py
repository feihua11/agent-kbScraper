"""
Answer 节点：生成最终答案和引用（LLM 生成）

本模块实现了 LangGraph 工作流中的 Answer 节点，负责：
1. 根据验证状态决定返回澄清问题还是生成答案
2. 从重排序后的候选中构建 evidence_pack，调用 LLM 生成 grounded 引用式回答
3. 生成图谱路径解释（如果启用了 Graph-RAG）
4. 记录 LLM 调用指标（耗时、tokens、cost）

工作流程：
- 如果验证状态为 need_clarify 或 fail → 返回澄清问题（不调用 LLM）
- 如果验证状态为 pass → 从 reranked topN 回表获取完整 evidence，调用 LLM 生成答案
- 如果有 graph_hint → 生成图谱路径解释

答案格式：
- grounded: 基于知识库的答案，包含引用（LLM 生成）
- clarify: 澄清问题，要求用户提供更多信息（规则生成）

验收标准：
1. pass 模式必须返回 citations>=1
2. need_clarify 模式 citations 必须为空
3. JSON 解析失败时重试一次，否则降级为 clarify
4. evidence_pack 截断正确（evidence<=800, answer<=1200）
5. answer 中引用标号与 citations 对齐
6. answered 且 citations=0 会触发 hallucination_risk
"""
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


def make_answer_node(config: Dict[str, Any], db_store: DatabaseStore):
    """
    创建 Answer 节点
    
    这是一个工厂函数，用于创建 LangGraph 工作流中的 Answer 节点。
    节点会根据验证状态生成最终答案或澄清问题。
    
    Args:
        config: 配置字典，包含 graph_rag、llm 等配置
        db_store: 数据库存储对象，用于查询知识单元和原始项
        
    Returns:
        node 函数，接受 state 字典，返回更新后的 state
    """
    # ========== 初始化 LLM 客户端 ==========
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
            logger.info(f"[Answer] LLM client initialized: {openai_cfg.get('model')}")
        except Exception as e:
            logger.warning(f"[Answer] Failed to initialize LLM client: {e}, will use clarify mode only")
    
    # ========== 初始化图谱路径解释构建器 ==========
    gr_cfg = config.get("graph_rag", {}) or {}
    expl_builder = ExplanationBuilder(cfg={"explanation": gr_cfg.get("explanation", {})})
    
    # ========== 加载 prompt 模板 ==========
    prompt_dir = Path(__file__).parent.parent / "prompts"
    system_prompt_path = prompt_dir / "answer_system.txt"
    user_prompt_path = prompt_dir / "answer_user.txt"
    
    system_prompt = ""
    user_prompt_template = ""
    if system_prompt_path.exists():
        system_prompt = system_prompt_path.read_text(encoding="utf-8")
    else:
        logger.warning(f"[Answer] System prompt not found: {system_prompt_path}, using default")
        system_prompt = "你是智能问诊助手的答案生成器，负责基于知识库证据生成 grounded 引用式回答。"
    
    if user_prompt_path.exists():
        user_prompt_template = user_prompt_path.read_text(encoding="utf-8")
    else:
        logger.warning(f"[Answer] User prompt template not found: {user_prompt_path}, using default")
        user_prompt_template = "用户问题：{user_query}\n\n用户意图：{intent}\n\n证据包：\n{evidence_pack_json}"

    def _build_evidence_pack(state: Dict[str, Any], max_items: int = 5) -> List[Dict[str, Any]]:
        """
        从重排序后的候选中构建 evidence_pack（用于 LLM 生成回答）
        
        从 state 中获取 reranked 候选列表，取前 max_items 个最相关的候选，
        从数据库查询对应的知识单元，构建 evidence_pack。
        
        每条 evidence_pack 包含：
        - unit_id: 知识单元 ID
        - title: 标题
        - source_url: 来源 URL
        - evidence: 证据片段（截断 <= 800 chars）
        - answer: 答案片段（截断 <= 1200 chars，可选）
        - updated_at: 更新时间
        
        Args:
            state: Agent 状态字典，包含 reranked 候选列表
            max_items: 最多返回多少条证据（默认 5）
            
        Returns:
            evidence_pack 列表，每个元素是一个字典
        """
        reranked: List[Dict[str, Any]] = state.get("reranked") or []
        if not reranked:
            return []
        
        evidence_pack: List[Dict[str, Any]] = []
        topk = reranked[:max_items]
        skipped_count = 0
        skipped_reasons = []
        
        for c in topk:
            unit_id = c.get("unit_id") or ""
            if not unit_id:
                skipped_count += 1
                skipped_reasons.append("no_unit_id")
                continue
            
            # 从数据库查询知识单元
            ku = db_store.get_unit(unit_id)
            if not ku:
                skipped_count += 1
                skipped_reasons.append(f"unit_not_found:{unit_id[:20]}")
                continue
            
            # 获取标题和 URL
            title = ku.title or ""
            source_url = ku.source_url or ""
            
            # 如果知识单元中有 raw_id，尝试从原始项获取标题和 URL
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
            
            # 如果还是没有标题，使用备用标识
            if not title:
                title = ku.raw_id[:20] if ku.raw_id else (ku.unit_id[:20] if ku.unit_id else "未知文档")
            
            # 截断 evidence 和 answer
            evidence = (ku.evidence or "").strip()[:800]
            answer = (ku.answer or "").strip()[:1200]
            question = (ku.question or "").strip()[:200]  # question 作为备用
            
            # 如果 evidence 为空，尝试使用 answer 作为备用
            if not evidence:
                if answer:
                    evidence = answer[:800]  # 使用 answer 作为 evidence
                    logger.debug(f"[Answer] unit_id={unit_id} evidence 为空，使用 answer 作为备用")
                elif question:
                    # 如果 answer 也为空，尝试使用 question 作为最后的备用
                    evidence = question[:800]
                    logger.debug(f"[Answer] unit_id={unit_id} evidence 和 answer 都为空，使用 question 作为备用")
                else:
                    # 如果三者都为空，跳过
                    skipped_count += 1
                    skipped_reasons.append(f"empty_content:{unit_id[:20]}")
                    logger.warning(f"[Answer] unit_id={unit_id} evidence/answer/question 都为空，跳过")
                    continue
            
            evidence_pack.append({
                "unit_id": ku.unit_id,
                "title": title,
                "source_url": source_url,
                "evidence": evidence,
                "answer": answer,
                "updated_at": ku.updated_at or "",
            })
        
        if skipped_count > 0:
            logger.debug(f"[Answer] _build_evidence_pack: 跳过了 {skipped_count} 条候选，原因: {', '.join(set(skipped_reasons))}")
        
        return evidence_pack
    
    def _call_llm_for_answer(
        user_query: str,
        intent: Optional[str],
        evidence_pack: List[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        """
        调用 LLM 生成 grounded 引用式回答
        
        Args:
            user_query: 用户查询
            intent: 用户意图（可选）
            evidence_pack: 证据包列表
            
        Returns:
            LLM 返回的 JSON 字典，包含 answer/citations/confidence 等，失败时返回 None
        """
        if not llm_client:
            logger.warning("[Answer] LLM client not available, cannot generate grounded answer")
            return None
        
        if not evidence_pack:
            logger.warning("[Answer] evidence_pack is empty, cannot generate grounded answer")
            return None
        
        # 构造 user prompt
        evidence_pack_json = json.dumps(evidence_pack, ensure_ascii=False, indent=2)
        
        # 记录传递给 LLM 的 evidence_pack 摘要（用于调试）
        logger.info(f"[Answer] 准备调用 LLM: evidence_pack_count={len(evidence_pack)}, total_chars={len(evidence_pack_json)}")
        if evidence_pack:
            for i, ep in enumerate(evidence_pack[:2]):  # 只记录前2条
                ep_evidence = ep.get("evidence", "")[:100]
                ep_answer = ep.get("answer", "")[:100]
                logger.info(f"[Answer] evidence_pack[{i}]: title={ep.get('title', '')[:30]}, evidence_len={len(ep.get('evidence', ''))}, answer_len={len(ep.get('answer', ''))}, evidence_preview={ep_evidence}...")
        
        user_prompt = user_prompt_template.format(
            user_query=user_query,
            intent=intent or "unknown",
            evidence_pack_json=evidence_pack_json,
        )
        
        # 构造 messages
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        
        # 调用 LLM（使用私有方法 _chat_completions，因为 OpenAICompatLLMClient 没有公开的 chat_completions 方法）
        t0 = time.perf_counter()
        try:
            # 直接访问私有方法（因为 OpenAICompatLLMClient 没有公开的 chat_completions 方法）
            content = llm_client._chat_completions(messages)  # type: ignore[attr-defined]
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            logger.info(f"[Answer] LLM call completed, elapsed_ms={elapsed_ms}")
            # 记录 LLM 返回的原始内容（完整内容，用于调试）
            logger.info(f"[Answer] LLM 原始返回内容（完整，长度={len(content)}）: {content}")
        except Exception as e:
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            logger.error(f"[Answer] LLM call failed, elapsed_ms={elapsed_ms}, error={e}")
            return None
        
        # 解析 JSON
        try:
            # 尝试提取 JSON（兼容 code fence 和多余文字）
            parsed = _extract_json_from_text(content)
            if parsed and isinstance(parsed, dict):
                # 记录 LLM 调用指标
                parsed["_llm_elapsed_ms"] = elapsed_ms
                return parsed
        except Exception as e:
            logger.warning(f"[Answer] Failed to parse LLM JSON response: {e}")
            # 尝试重试一次（修复 JSON）
            try:
                repair_prompt = f"请将以下文本修复为有效的 JSON 对象（只输出 JSON，不要其他文字）：\n\n{content}"
                repair_messages = [
                    {"role": "system", "content": "你是一个 JSON 修复器，只输出修复后的 JSON 对象。"},
                    {"role": "user", "content": repair_prompt},
                ]
                repair_content = llm_client._chat_completions(repair_messages)  # type: ignore[attr-defined]
                parsed = _extract_json_from_text(repair_content)
                if parsed and isinstance(parsed, dict):
                    parsed["_llm_elapsed_ms"] = elapsed_ms
                    return parsed
            except Exception as e2:
                logger.error(f"[Answer] JSON repair failed: {e2}")
        
        return None
    
    def _build_clarify_answer(state: Dict[str, Any]) -> Dict[str, Any]:
        """
        生成澄清问题（不调用 LLM）
        
        Args:
            state: Agent 状态字典
            
        Returns:
            包含 answer/citations/confidence 等的字典
        """
        clarification = state.get("clarification_question") or "当前信息不足，能否补充更具体的系统、页面或指标名称？"
        
        return {
            "answer": f"我还需要确认一些信息：{clarification}",
            "citations": [],
            "confidence": 0.0,
            "needs_clarification": True,
            "clarifying_question": clarification,
        }

    def node(state: Dict[str, Any]) -> Dict[str, Any]:
        """
        Answer 节点主函数
        
        根据验证状态决定返回澄清问题还是生成答案：
        - need_clarify 或 fail → 返回澄清问题（clarify 风格，不调用 LLM）
        - pass → 调用 LLM 生成基于知识库的答案（grounded 风格）
        
        如果启用了 Graph-RAG，还会生成图谱路径解释。
        
        Args:
            state: Agent 状态字典，包含：
                - user_query: 用户查询
                - intent: 用户意图
                - verification: 验证结果（包含 status）
                - clarification_question: 澄清问题（如果需要）
                - reranked: 重排序后的候选列表
                - graph_hint: 图谱提示（如果启用了 Graph-RAG）
                
        Returns:
            更新后的 state 字典，包含：
                - final_answer: 最终答案文本
                - answer_style: 答案风格（grounded 或 clarify）
                - citations: 引用列表（结构化）
                - explanation: 图谱路径解释（如果有）
                - metrics: 包含 LLM 调用指标（elapsed_ms, llm_calls, tokens_total）
        """
        t0 = time.perf_counter()
        
        # 如果前置节点（如 InputSafetyGate/HITLEscalation）已经给出了最终回答/澄清，则直接返回
        if state.get("status") in ("answered", "clarified") and state.get("final_answer"):
            return state

        # ========== 步骤 1: 获取验证状态 ==========
        v = state.get("verification") or {}
        status = v.get("status") or "need_clarify"  # 默认为需要澄清
        reasons = v.get("reasons", [])
        confidence = v.get("confidence", 0.0)
        
        # ========== 步骤 2: 根据验证状态决定输出 ==========
        # 检查是否有 LOW_OVERLAP_WARN（低重叠率警告但不阻止）
        has_low_overlap_warn = any("LOW_OVERLAP_WARN" in r for r in reasons)
        
        if status in ("need_clarify", "fail") and not has_low_overlap_warn:
            # ========== 情况 1: 需要澄清或验证失败（且没有低重叠率警告）==========
            # 不调用 LLM，直接返回澄清问题
            result = _build_clarify_answer(state)
            state["final_answer"] = result["answer"]
            state["answer_style"] = "clarify"
            state["citations"] = []  # 澄清模式没有引用
            llm_elapsed_ms = 0
            llm_calls = 0
        else:
            # 即使状态是 need_clarify，如果有 LOW_OVERLAP_WARN，仍然尝试生成答案
            if status == "need_clarify" and has_low_overlap_warn:
                logger.info(f"[Answer] 验证状态为 need_clarify 但有 LOW_OVERLAP_WARN，仍然尝试生成答案（confidence={confidence:.2f}）")
            # ========== 情况 2: 验证通过，调用 LLM 生成 grounded 回答 ==========
            # 步骤 2.1: 检查 reranked 候选
            reranked: List[Dict[str, Any]] = state.get("reranked") or []
            logger.info(f"[Answer] reranked 候选数量: {len(reranked)}")
            if reranked:
                top1 = reranked[0]
                logger.info(f"[Answer] top1 候选: unit_id={top1.get('unit_id')}, final_score={top1.get('final_score')}, fusion_score={top1.get('fusion_score')}, question={top1.get('question', '')[:50]}, evidence={top1.get('evidence', '')[:50]}")
            
            # 步骤 2.2: 构建 evidence_pack
            evidence_pack = _build_evidence_pack(state, max_items=5)
            
            logger.info(f"[Answer] evidence_pack 构建完成: {len(evidence_pack)} 条证据")
            if evidence_pack:
                for i, ep in enumerate(evidence_pack[:3]):  # 只记录前3条
                    logger.info(f"[Answer] evidence_pack[{i}]: unit_id={ep.get('unit_id')}, title={ep.get('title')[:30]}, evidence_len={len(ep.get('evidence', ''))}, answer_len={len(ep.get('answer', ''))}")
            
            if not evidence_pack:
                # 如果没有证据，降级为 clarify
                reranked_count = len(state.get("reranked") or [])
                logger.warning(f"[Answer] evidence_pack is empty (reranked={reranked_count}), falling back to clarify")
                result = _build_clarify_answer(state)
                state["final_answer"] = result["answer"]
                state["answer_style"] = "clarify"
                state["citations"] = []
                llm_elapsed_ms = 0
                llm_calls = 0
            else:
                # 步骤 2.2: 调用 LLM 生成回答
                user_query = state.get("user_query", "")
                intent = state.get("intent")
                llm_result = _call_llm_for_answer(user_query, intent, evidence_pack)
                
                if llm_result is None:
                    # LLM 调用失败，降级为 clarify
                    logger.warning("[Answer] LLM call failed, falling back to clarify")
                    result = _build_clarify_answer(state)
                    state["final_answer"] = result["answer"]
                    state["answer_style"] = "clarify"
                    state["citations"] = []
                    llm_elapsed_ms = 0  # 失败时无法获取耗时
                    llm_calls = 1  # 即使失败也算一次调用
                else:
                    # 步骤 2.3: 解析 LLM 返回的 JSON
                    answer_text = llm_result.get("answer", "")
                    llm_citations = llm_result.get("citations", [])
                    confidence = llm_result.get("confidence", 0.0)
                    needs_clarification = llm_result.get("needs_clarification", False)
                    llm_elapsed_ms = llm_result.get("_llm_elapsed_ms", 0)
                    llm_calls = 1
                    
                    # 记录 LLM 返回的完整结果（用于调试）
                    logger.info(f"[Answer] LLM 返回的完整结果: {json.dumps(llm_result, ensure_ascii=False, indent=2)}")
                    
                    # 更宽松的判断：即使 needs_clarification=true，如果答案不为空且有内容，仍然返回答案
                    # 只有在答案完全为空时才 fallback 到 clarify
                    if not answer_text or len(answer_text.strip()) == 0:
                        logger.warning(f"[Answer] LLM returned empty answer, needs_clarification={needs_clarification}, confidence={confidence}, falling back to clarify")
                        result = _build_clarify_answer(state)
                        state["final_answer"] = result["answer"]
                        state["answer_style"] = "clarify"
                        state["citations"] = []
                    elif needs_clarification and confidence < 0.3 and len(llm_citations) == 0:
                        # 只有在同时满足以下条件时才 fallback：
                        # 1. needs_clarification=true
                        # 2. confidence < 0.3（非常低）
                        # 3. 没有 citations（完全没有引用）
                        logger.warning(f"[Answer] LLM returned needs_clarification={needs_clarification}, low confidence={confidence}, no citations, falling back to clarify")
                        result = _build_clarify_answer(state)
                        state["final_answer"] = result["answer"]
                        state["answer_style"] = "clarify"
                        state["citations"] = []
                    else:
                        # 即使 needs_clarification=true，只要答案不为空，仍然使用答案
                        if needs_clarification:
                            logger.info(f"[Answer] LLM returned needs_clarification={needs_clarification} but answer is not empty (len={len(answer_text)}), confidence={confidence}, using answer anyway")
                        
                        # 步骤 2.4: 转换 citations 格式
                        # LLM 返回的 citations 格式：{"id": 1, "unit_id": "...", "source_url": "...", "title": "...", "evidence_snippet": "..."}
                        # state 需要的格式：{"unit_id": "...", "raw_id": "...", "source_url": "...", "evidence": "...", "title": "..."}
                        citations: List[Dict[str, Any]] = []
                        for llm_cit in llm_citations:
                            cit_id = llm_cit.get("id")
                            unit_id = llm_cit.get("unit_id") or ""
                            if not unit_id:
                                continue
                            
                            # 从 evidence_pack 中查找对应的 unit_id，获取完整信息
                            ep_item = next((ep for ep in evidence_pack if ep.get("unit_id") == unit_id), None)
                            if ep_item:
                                citations.append({
                                    "id": cit_id,  # 保留 LLM 返回的 id，用于引用标号对齐
                                    "unit_id": unit_id,
                                    "raw_id": "",  # 可以从 ku 获取，但暂时留空
                                    "source_url": ep_item.get("source_url", ""),
                                    "evidence": llm_cit.get("evidence_snippet", ep_item.get("evidence", "")),
                                    "title": ep_item.get("title", ""),
                                })
                        
                        # 如果 citations 为空，标记 hallucination_risk
                        hallucination_risk = len(citations) == 0
                        
                        state["final_answer"] = answer_text
                        state["answer_style"] = "grounded"
                        state["citations"] = citations
                        
                        # 计算 groundedness_score（规则版）
                        # citations>=1 且 evidence_snippet 非空 -> >=0.6
                        groundedness_score = 0.0
                        if len(citations) >= 1:
                            groundedness_score = 0.6
                            # 如果所有 citations 都有 evidence_snippet，再加分
                            if all(c.get("evidence") for c in citations):
                                groundedness_score = min(0.9, 0.6 + len(citations) * 0.1)
                        
                        # 记录到 metrics
                        metrics = state.get("metrics") or {}
                        metrics.setdefault("answer", {})
                        metrics["answer"]["groundedness_score"] = groundedness_score
                        metrics["answer"]["hallucination_risk"] = hallucination_risk
                        metrics["answer"]["confidence"] = confidence
                        state["metrics"] = metrics
        
        # ========== 步骤 3: 记录 LLM 调用指标 ==========
        metrics = state.get("metrics") or {}
        metrics.setdefault("answer", {})
        metrics["answer"]["elapsed_ms"] = int((time.perf_counter() - t0) * 1000)
        metrics["answer"]["llm_calls"] = llm_calls
        metrics["answer"]["llm_elapsed_ms"] = llm_elapsed_ms
        # tokens_total 和 cost 暂时无法从 OpenAICompatLLMClient 获取，留空
        state["metrics"] = metrics
        
        # ========== 步骤 4: 生成图谱路径解释（如果启用了 Graph-RAG） ==========
        gh = state.get("graph_hint") or None
        if gh and not state.get("explanation"):
            try:
                # 构建 GraphHint 对象
                hint = GraphHint(
                    entities=gh.get("entities") or [],
                    doc_scope_raw_ids=gh.get("doc_scope_raw_ids") or [],
                    related_tables=gh.get("related_tables") or [],
                    related_systems=gh.get("related_systems") or [],
                    paths=gh.get("paths") or [],
                    debug=gh.get("debug") or {},
                )
                # 使用 ExplanationBuilder 生成解释文本
                state["explanation"] = expl_builder.build(hint)
            except Exception as e:
                logger.warning(f"[Answer] build explanation failed: {e}")

        # ========== 步骤 5: 记录日志 ==========
        logger.info(
            f"[Answer] style={state.get('answer_style')}, "
            f"citations={len(state.get('citations') or [])}, "
            f"elapsed_ms={metrics.get('answer', {}).get('elapsed_ms', 0)}, "
            f"llm_calls={llm_calls}"
        )
        return state

    return node






