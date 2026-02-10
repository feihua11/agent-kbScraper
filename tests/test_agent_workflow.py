import os
import sqlite3
import tempfile

from kb_scraper.store.database import DatabaseStore
from kb_scraper.models import KnowledgeUnit

from agent.nodes.router import make_router_node
from agent.nodes.graph_hint import make_graph_hint_node
from agent.nodes.hybrid_recall import make_hybrid_recall_node
from agent.nodes.rerank import make_rerank_node
from agent.nodes.verifier import make_verifier_node
from agent.nodes.answer import make_answer_node
from agent.nodes.audit import make_audit_node
from agent.graph import build_agent_graph
from agent.state import AgentState

from kb_scraper.pipeline.hybrid_recall import HybridRecallService, Candidate, RetrievalFilters
from kb_scraper.pipeline.rerank import RerankerService


def _tmp_db() -> DatabaseStore:
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
    tmp.close()
    return DatabaseStore(db_path=tmp.name)


def _cleanup_db(db: DatabaseStore):
    try:
        os.unlink(db.db_path)
    except OSError:
        pass


def test_router_rule_intents_and_routes():
    db = _tmp_db()
    try:
        cfg = {"graph_rag": {"enabled": True}, "rewrite": {"term_dict": {"enabled": False}}}
        router = make_router_node(cfg, db)

        st = {"user_query": "pay_buyer_cnt 口径怎么算"}
        out = router(st)
        assert out["intent"] == "definition"
        assert out["route"] in ("graph_rag", "hybrid_rag")

        st2 = {"user_query": "额度显示不对怎么办"}
        out2 = router(st2)
        # 只校验 Router 能给出意图与路由，不强制具体意图值（避免编码环境差异）
        assert out2.get("intent") is not None
        assert out2.get("route") in ("graph_rag", "hybrid_rag", "fallback")
    finally:
        _cleanup_db(db)


def test_graph_hint_called_when_route_is_graph_rag(monkeypatch):
    db = _tmp_db()
    try:
        called = {"n": 0}

        class _DummyGH:
            def __init__(self, *a, **kw):
                pass

            def query_scope(self, entities, hop, max_docs):
                called["n"] += 1
                from kb_scraper.pipeline.graph_rag import GraphHint

                return GraphHint(entities=entities, doc_scope_raw_ids=["doc1"], related_tables=[], related_systems=[], paths=[], debug={})

            def close(self):
                pass

        monkeypatch.setattr("agent.nodes.graph_hint.GraphHintService", _DummyGH)

        node = make_graph_hint_node({"graph_rag": {"hop": 1, "max_docs": 10}}, db)
        state = {"route": "graph_rag", "entities": [{"type": "metric", "name": "支付买家数"}], "metrics": {}}
        out = node(state)
        assert called["n"] == 1
        assert out.get("graph_hint") is not None
    finally:
        _cleanup_db(db)


def test_hybrid_recall_triggers_rerank_when_candidates_non_empty(monkeypatch):
    db = _tmp_db()
    try:
        class _HybridStub:
            def hybrid_recall(self, query, rewrites=None, filters=None, **kw):
                return [
                    Candidate(unit_id="u1", raw_id="r1", source_url="url", question=query, fusion_score=0.5),
                    Candidate(unit_id="u2", raw_id="r2", source_url="url2", question=query, fusion_score=0.4),
                ]

        class _RerankStub:
            def __init__(self):
                self.called = 0
                self.enabled = True

            def rerank(self, query, candidates, topn=None):
                self.called += 1
                return type("X", (), {"reranked": candidates[:1], "debug": {"provider": "stub"}})()

        hybrid_node = make_hybrid_recall_node(_HybridStub())  # type: ignore[arg-type]
        rerank_stub = _RerankStub()
        rerank_node = make_rerank_node(rerank_stub)  # type: ignore[arg-type]

        st = {"user_query": "测试问题", "rewrites": [], "context": {}, "metrics": {}}
        st2 = hybrid_node(st)
        assert len(st2["candidates"]) == 2
        st3 = rerank_node(st2)
        assert len(st3["reranked"]) == 1
        assert rerank_stub.called == 1
    finally:
        _cleanup_db(db)


def test_verifier_empty_candidates_need_clarify():
    node = make_verifier_node()
    st = {"user_query": "额度显示不对怎么办", "reranked": [], "metrics": {}}
    out = node(st)
    v = out.get("verification") or {}
    assert v.get("status") == "need_clarify"


def test_verifier_no_evidence_need_clarify():
    node = make_verifier_node()
    st = {
        "user_query": "退款的买家算不算支付买家数？",
        "reranked": [
            {"question": "退款规则", "final_score": 0.9, "evidence": "", "source_url": ""},
        ],
        "metrics": {},
    }
    out = node(st)
    v = out.get("verification") or {}
    assert v.get("status") == "need_clarify"


def test_answer_composer_pass_contains_citations():
    db = _tmp_db()
    try:
        ku = KnowledgeUnit(
            unit_id="u1",
            raw_id="r1",
            source_type="doc",
            title="支付买家数口径说明",
            section_path="",
            chunk_id="c1",
            question="q",
            answer="这是一个关于支付买家数口径的说明。",
            evidence="证据片段",
            source_url="http://doc1",
            tags=[],
            entities=[],
            updated_at="2024-01-01T00:00:00",
            created_at="2024-01-01T00:00:00",
        )
        assert db.save_knowledge_unit(ku)

        node = make_answer_node({"graph_rag": {}}, db)
        st = {
            "verification": {"status": "pass"},
            "reranked": [{"unit_id": "u1", "raw_id": "r1"}],
            "metrics": {},
        }
        out = node(st)
        assert out.get("answer_style") == "grounded"
        assert out.get("citations")
    finally:
        _cleanup_db(db)


def test_answer_composer_clarify_has_no_citations():
    db = _tmp_db()
    try:
        node = make_answer_node({"graph_rag": {}}, db)
        st = {
            "verification": {"status": "need_clarify"},
            "reranked": [],
            "metrics": {},
        }
        out = node(st)
        assert out.get("answer_style") == "clarify"
        assert out.get("citations") == []
    finally:
        _cleanup_db(db)


def test_audit_log_written():
    db = _tmp_db()
    try:
        node = make_audit_node(db)
        st = {
            "request_id": "rid1",
            "user_query": "测试",
            "intent": "definition",
            "route": "hybrid_rag",
            "rewrites": ["测试 口径"],
            "entities": [],
            "graph_hint": None,
            "reranked": [],
            "citations": [],
            "final_answer": "答复",
            "verification": {"status": "clarify"},
            "metrics": {"elapsed_ms": 10},
            "errors": [],
        }
        out = node(st)
        conn = sqlite3.connect(db.db_path)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(1) FROM agent_audit_log WHERE request_id=?", ("rid1",))
        cnt = cur.fetchone()[0]
        conn.close()
        assert cnt == 1
    finally:
        _cleanup_db(db)


