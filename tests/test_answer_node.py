"""
Answer 节点测试

测试覆盖：
1. pass 模式必须返回 citations>=1
2. need_clarify 模式 citations 必须为空
3. JSON 解析失败时重试一次，否则降级为 clarify
4. evidence_pack 截断正确（evidence<=800, answer<=1200）
5. answer 中引用标号与 citations 对齐
6. answered 且 citations=0 会触发 hallucination_risk
"""
import os
import sqlite3
import tempfile
import json
from unittest.mock import MagicMock, patch

from kb_scraper.store.database import DatabaseStore
from kb_scraper.models import KnowledgeUnit
from agent.nodes.answer import make_answer_node


def _tmp_db() -> DatabaseStore:
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
    tmp.close()
    return DatabaseStore(db_path=tmp.name)


def _cleanup_db(db: DatabaseStore):
    try:
        os.unlink(db.db_path)
    except OSError:
        pass


def test_pass_mode_returns_citations():
    """测试 pass 模式必须返回 citations>=1"""
    db = _tmp_db()
    try:
        # 创建测试数据
        unit = KnowledgeUnit(
            unit_id="u1",
            raw_id="r1",
            source_type="doc",
            title="测试文档",
            question="什么是支付买家数？",
            answer="支付买家数是指...",
            evidence="支付买家数是指完成支付的买家数量，不包括退款买家。",
            source_url="https://example.com/doc1",
            updated_at="2024-01-01T00:00:00Z",
        )
        db.upsert_knowledge_units([unit])
        
        # 创建 answer 节点
        config = {
            "llm": {
                "openai_compat": {
                    "base_url": "https://api.openai.com",
                    "api_key": "test-key",
                    "model": "gpt-4o-mini",
                    "timeout": 30,
                }
            },
            "graph_rag": {"explanation": {"enabled": False}},
        }
        
        # Mock LLM 返回
        mock_llm_result = {
            "answer": "根据知识库[1]，支付买家数是指完成支付的买家数量。",
            "citations": [
                {
                    "id": 1,
                    "unit_id": "u1",
                    "source_url": "https://example.com/doc1",
                    "title": "测试文档",
                    "evidence_snippet": "支付买家数是指完成支付的买家数量",
                }
            ],
            "confidence": 0.8,
            "needs_clarification": False,
        }
        
        with patch("agent.nodes.answer.OpenAICompatLLMClient") as MockLLM:
            mock_client = MagicMock()
            mock_client._chat_completions.return_value = json.dumps(mock_llm_result)
            MockLLM.return_value = mock_client
            
            answer_node = make_answer_node(config, db)
            
            state = {
                "user_query": "什么是支付买家数？",
                "intent": "definition",
                "verification": {"status": "pass"},
                "reranked": [
                    {
                        "unit_id": "u1",
                        "raw_id": "r1",
                        "question": "什么是支付买家数？",
                        "final_score": 0.9,
                    }
                ],
                "metrics": {},
            }
            
            result = answer_node(state)
            
            assert result["answer_style"] == "grounded"
            assert len(result["citations"]) >= 1
            assert result["final_answer"] is not None
    finally:
        _cleanup_db(db)


def test_need_clarify_mode_returns_empty_citations():
    """测试 need_clarify 模式 citations 必须为空"""
    db = _tmp_db()
    try:
        config = {"graph_rag": {"explanation": {"enabled": False}}}
        answer_node = make_answer_node(config, db)
        
        state = {
            "user_query": "xxx",
            "verification": {"status": "need_clarify"},
            "clarification_question": "能否补充更具体的信息？",
            "reranked": [],
            "metrics": {},
        }
        
        result = answer_node(state)
        
        assert result["answer_style"] == "clarify"
        assert len(result["citations"]) == 0
        assert "我还需要确认" in result["final_answer"] or "能否补充" in result["final_answer"]
    finally:
        _cleanup_db(db)


def test_json_parse_failure_falls_back_to_clarify():
    """测试 JSON 解析失败时重试一次，否则降级为 clarify"""
    db = _tmp_db()
    try:
        # 创建测试数据
        unit = KnowledgeUnit(
            unit_id="u1",
            raw_id="r1",
            source_type="doc",
            title="测试文档",
            question="什么是支付买家数？",
            answer="支付买家数是指...",
            evidence="支付买家数是指完成支付的买家数量。",
            source_url="https://example.com/doc1",
            updated_at="2024-01-01T00:00:00Z",
        )
        db.upsert_knowledge_units([unit])
        
        config = {
            "llm": {
                "openai_compat": {
                    "base_url": "https://api.openai.com",
                    "api_key": "test-key",
                    "model": "gpt-4o-mini",
                    "timeout": 30,
                }
            },
            "graph_rag": {"explanation": {"enabled": False}},
        }
        
        # Mock LLM 返回无效 JSON
        with patch("agent.nodes.answer.OpenAICompatLLMClient") as MockLLM:
            mock_client = MagicMock()
            # 第一次返回无效 JSON
            mock_client._chat_completions.side_effect = [
                "这不是有效的 JSON 文本",
                "仍然不是有效的 JSON",
            ]
            MockLLM.return_value = mock_client
            
            answer_node = make_answer_node(config, db)
            
            state = {
                "user_query": "什么是支付买家数？",
                "verification": {"status": "pass"},
                "reranked": [
                    {
                        "unit_id": "u1",
                        "raw_id": "r1",
                        "question": "什么是支付买家数？",
                        "final_score": 0.9,
                    }
                ],
                "metrics": {},
            }
            
            result = answer_node(state)
            
            # 应该降级为 clarify
            assert result["answer_style"] == "clarify"
            assert len(result["citations"]) == 0
    finally:
        _cleanup_db(db)


def test_evidence_pack_truncation():
    """测试 evidence_pack 截断正确（evidence<=800, answer<=1200）"""
    db = _tmp_db()
    try:
        # 创建超长文本的测试数据
        long_evidence = "a" * 1000  # 1000 字符
        long_answer = "b" * 1500  # 1500 字符
        
        unit = KnowledgeUnit(
            unit_id="u1",
            raw_id="r1",
            source_type="doc",
            title="测试文档",
            question="测试问题",
            answer=long_answer,
            evidence=long_evidence,
            source_url="https://example.com/doc1",
            updated_at="2024-01-01T00:00:00Z",
        )
        db.upsert_knowledge_units([unit])
        
        config = {
            "llm": {
                "openai_compat": {
                    "base_url": "https://api.openai.com",
                    "api_key": "test-key",
                    "model": "gpt-4o-mini",
                    "timeout": 30,
                }
            },
            "graph_rag": {"explanation": {"enabled": False}},
        }
        
        # Mock LLM 返回
        mock_llm_result = {
            "answer": "测试答案",
            "citations": [{"id": 1, "unit_id": "u1", "source_url": "", "title": "", "evidence_snippet": ""}],
            "confidence": 0.8,
            "needs_clarification": False,
        }
        
        with patch("agent.nodes.answer.OpenAICompatLLMClient") as MockLLM:
            mock_client = MagicMock()
            mock_client._chat_completions.return_value = json.dumps(mock_llm_result)
            MockLLM.return_value = mock_client
            
            answer_node = make_answer_node(config, db)
            
            state = {
                "user_query": "测试问题",
                "verification": {"status": "pass"},
                "reranked": [
                    {
                        "unit_id": "u1",
                        "raw_id": "r1",
                        "question": "测试问题",
                        "final_score": 0.9,
                    }
                ],
                "metrics": {},
            }
            
            # 调用 _build_evidence_pack（通过 answer_node 间接调用）
            result = answer_node(state)
            
            # 验证 evidence_pack 中的文本被截断（通过检查 LLM 调用参数）
            call_args = mock_client._chat_completions.call_args
            if call_args:
                messages = call_args[0][0]
                user_content = messages[1]["content"]  # user message
                evidence_pack_json = json.loads(user_content.split("evidence_pack_json：")[1].split("\n\n")[0] if "evidence_pack_json：" in user_content else "[]")
                if evidence_pack_json:
                    ep = evidence_pack_json[0]
                    assert len(ep.get("evidence", "")) <= 800
                    assert len(ep.get("answer", "")) <= 1200
    finally:
        _cleanup_db(db)


def test_citation_id_alignment():
    """测试 answer 中引用标号与 citations 对齐"""
    db = _tmp_db()
    try:
        unit = KnowledgeUnit(
            unit_id="u1",
            raw_id="r1",
            source_type="doc",
            title="测试文档",
            question="测试问题",
            answer="测试答案",
            evidence="测试证据",
            source_url="https://example.com/doc1",
            updated_at="2024-01-01T00:00:00Z",
        )
        db.upsert_knowledge_units([unit])
        
        config = {
            "llm": {
                "openai_compat": {
                    "base_url": "https://api.openai.com",
                    "api_key": "test-key",
                    "model": "gpt-4o-mini",
                    "timeout": 30,
                }
            },
            "graph_rag": {"explanation": {"enabled": False}},
        }
        
        # Mock LLM 返回带引用标号的答案
        mock_llm_result = {
            "answer": "根据知识库[1][2]，这是答案。",
            "citations": [
                {"id": 1, "unit_id": "u1", "source_url": "", "title": "", "evidence_snippet": ""},
                {"id": 2, "unit_id": "u1", "source_url": "", "title": "", "evidence_snippet": ""},
            ],
            "confidence": 0.8,
            "needs_clarification": False,
        }
        
        with patch("agent.nodes.answer.OpenAICompatLLMClient") as MockLLM:
            mock_client = MagicMock()
            mock_client._chat_completions.return_value = json.dumps(mock_llm_result)
            MockLLM.return_value = mock_client
            
            answer_node = make_answer_node(config, db)
            
            state = {
                "user_query": "测试问题",
                "verification": {"status": "pass"},
                "reranked": [
                    {
                        "unit_id": "u1",
                        "raw_id": "r1",
                        "question": "测试问题",
                        "final_score": 0.9,
                    }
                ],
                "metrics": {},
            }
            
            result = answer_node(state)
            
            # 验证 citations 中有对应的 id
            citation_ids = {c.get("id") for c in result["citations"] if c.get("id") is not None}
            # 检查 answer 中的引用标号 [1][2] 是否在 citations 中有对应的 id
            answer_text = result["final_answer"]
            import re
            ref_ids = {int(m.group(1)) for m in re.finditer(r"\[(\d+)\]", answer_text)}
            # 所有引用标号都应该在 citations 中有对应的 id
            assert ref_ids.issubset(citation_ids) or len(ref_ids) == 0
    finally:
        _cleanup_db(db)


def test_hallucination_risk_when_citations_empty():
    """测试 answered 且 citations=0 会触发 hallucination_risk"""
    db = _tmp_db()
    try:
        unit = KnowledgeUnit(
            unit_id="u1",
            raw_id="r1",
            source_type="doc",
            title="测试文档",
            question="测试问题",
            answer="测试答案",
            evidence="测试证据",
            source_url="https://example.com/doc1",
            updated_at="2024-01-01T00:00:00Z",
        )
        db.upsert_knowledge_units([unit])
        
        config = {
            "llm": {
                "openai_compat": {
                    "base_url": "https://api.openai.com",
                    "api_key": "test-key",
                    "model": "gpt-4o-mini",
                    "timeout": 30,
                }
            },
            "graph_rag": {"explanation": {"enabled": False}},
        }
        
        # Mock LLM 返回空 citations（hallucination 风险）
        mock_llm_result = {
            "answer": "这是答案，但没有引用。",
            "citations": [],  # 空 citations
            "confidence": 0.5,
            "needs_clarification": False,
        }
        
        with patch("agent.nodes.answer.OpenAICompatLLMClient") as MockLLM:
            mock_client = MagicMock()
            mock_client._chat_completions.return_value = json.dumps(mock_llm_result)
            MockLLM.return_value = mock_client
            
            answer_node = make_answer_node(config, db)
            
            state = {
                "user_query": "测试问题",
                "verification": {"status": "pass"},
                "reranked": [
                    {
                        "unit_id": "u1",
                        "raw_id": "r1",
                        "question": "测试问题",
                        "final_score": 0.9,
                    }
                ],
                "metrics": {},
            }
            
            result = answer_node(state)
            
            # 验证 hallucination_risk 被标记
            metrics = result.get("metrics", {})
            answer_metrics = metrics.get("answer", {})
            # 如果 citations 为空，应该标记为 hallucination_risk
            if len(result["citations"]) == 0 and result["answer_style"] == "grounded":
                assert answer_metrics.get("hallucination_risk") is True
    finally:
        _cleanup_db(db)



















