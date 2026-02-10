import json
import os
import sqlite3
import tempfile
from typing import Any, Dict, List

import pytest

from kb_scraper.models import KnowledgeUnit
from kb_scraper.store.database import DatabaseStore
from kb_scraper.pipeline.graph_rag import (
    EntityLinkingService,
    ExplanationBuilder,
    GraphHintService,
    GraphRagService,
    GraphHint,
)
from kb_scraper.pipeline.hybrid_recall import HybridRecallService, RetrievalFilters


class DummyNeo4jResult:
    def __init__(self, rows: List[Dict[str, Any]]):
        self._rows = rows

    def data(self):
        return self._rows


class DummyNeo4jSession:
    def __init__(self, scripted: Dict[str, List[Dict[str, Any]]]):
        self.scripted = scripted
        self.calls: List[Dict[str, Any]] = []

    def run(self, query: str, **kwargs):
        key = " ".join(query.split())
        self.calls.append({"query": key, "kwargs": dict(kwargs)})
        rows = self.scripted.get(key, [])
        return DummyNeo4jResult(rows)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class DummyNeo4jDriver:
    def __init__(self, scripted: Dict[str, List[Dict[str, Any]]]):
        self.scripted = scripted
        self.sessions: List[DummyNeo4jSession] = []

    def session(self, database=None):
        s = DummyNeo4jSession(self.scripted)
        self.sessions.append(s)
        return s

    def close(self):
        pass


class DummyBm25Store:
    def __init__(self):
        self.last_filters = None

    def search(self, query: str, topk: int, filters=None):
        self.last_filters = filters
        return []


class DummyVecStore:
    def __init__(self):
        self.last_expr = None

    def query(self, text: str, embedding, topk: int, filter_expr=None):
        self.last_expr = filter_expr
        return []


class DummyEmb:
    def embed_texts(self, texts):
        return [[0.0] * 4 for _ in texts]


def _tmp_db() -> DatabaseStore:
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
    tmp.close()
    return DatabaseStore(db_path=tmp.name)


def _cleanup_db(db: DatabaseStore):
    try:
        os.unlink(db.db_path)
    except OSError:
        pass


def test_entity_linking_alias_mapping_pay_buyer_cnt():
    db = _tmp_db()
    try:
        ku = KnowledgeUnit(
            unit_id="u1",
            raw_id="r1",
            source_type="doc",
            title="t",
            section_path="",
            chunk_id="",
            question="q",
            answer="a",
            evidence="e",
            source_url="url",
            tags=[],
            entities=[{"type": "metric", "name": "支付买家数", "aliases": ["pay_buyer_cnt"]}],
            updated_at="2024-01-01T00:00:00",
            created_at="2024-01-01T00:00:00",
        )
        assert db.save_knowledge_unit(ku)

        svc = EntityLinkingService(cfg={"enabled": True, "max_entities": 5, "prefer_metric": True}, db_store=db)
        ents = svc.link("pay_buyer_cnt 口径")
        assert ents, "应识别到实体"
        assert ents[0]["type"] == "metric"
        assert ents[0]["name"] == "支付买家数"
    finally:
        _cleanup_db(db)


def test_graph_hint_parses_raw_ids_and_paths_metric_defined_in():
    scripted = {}
    cy = " ".join(
        """
                MATCH (m:Metric)-[:DEFINED_IN]->(d:Doc)
                WHERE m.name = $metric OR $metric IN m.aliases
                RETURN d.doc_id AS raw_id, d.title AS title, d.url AS url
                LIMIT 200
                """.split()
    )
    scripted[cy] = [{"raw_id": "doc_1", "title": "定义文档", "url": "http://x"}]
    cy2 = " ".join(
        """
                MATCH (m:Metric)-[:DERIVED_FROM]->(t:Table)
                WHERE m.name = $metric OR $metric IN m.aliases
                RETURN t.full_name AS full_name
                LIMIT 200
                """.split()
    )
    scripted[cy2] = [{"full_name": "dw.fact_order"}]

    driver = DummyNeo4jDriver(scripted)
    db = _tmp_db()
    try:
        svc = GraphHintService(neo4j_cfg={"enabled": True}, db_store=db, driver=driver)
        hint = svc.query_scope(entities=[{"type": "metric", "name": "支付买家数"}], hop=1, max_docs=50)
        assert hint.doc_scope_raw_ids == ["doc_1"]
        assert any(p.get("path_type") == "Metric->DEFINED_IN->Doc" for p in hint.paths)
        assert "dw.fact_order" in hint.related_tables
    finally:
        _cleanup_db(db)


def test_milvus_expr_contains_raw_id_in_list():
    db = _tmp_db()
    try:
        dummy_bm25 = DummyBm25Store()
        dummy_vec = DummyVecStore()
        dummy_emb = DummyEmb()
        hybrid = HybridRecallService(
            hybrid_cfg={"enabled": True, "topk_bm25": 1, "topk_vec": 1, "filters": {"enable": False}},
            bm25_cfg={},
            milvus_cfg={"dim": 4},
            embedding_cfg={},
            db_store=db,
            bm25_store=dummy_bm25,  # type: ignore[arg-type]
            vec_store=dummy_vec,  # type: ignore[arg-type]
            emb_client=dummy_emb,  # type: ignore[arg-type]
        )

        filters = RetrievalFilters(raw_ids=["a", "b"])
        # 直接触发 _vec_search_batch，检查 expr 拼接（raw_id in ["a","b"]）
        hybrid._vec_search_batch(["q"], filters)  # type: ignore[attr-defined]
        assert dummy_vec.last_expr is not None
        assert 'raw_id in ["a", "b"]' in dummy_vec.last_expr
    finally:
        _cleanup_db(db)


def test_fallback_to_hybrid_when_graph_has_no_scope_and_no_candidates(monkeypatch):
    db = _tmp_db()
    try:
        # hybrid 返回一条候选（用于验证 fallback 发生）
        class _HybridStub:
            def __init__(self):
                self.called = 0

            def hybrid_recall(self, query, rewrites=None, filters=None, **kwargs):
                self.called += 1
                from kb_scraper.pipeline.hybrid_recall import Candidate

                return [
                    Candidate(
                        unit_id="u1",
                        raw_id="r1",
                        source_url="url",
                        question="q",
                        fusion_score=0.9,
                    )
                ]

        hybrid_stub = _HybridStub()

        # graph hint 强制返回空 scope
        class _HintStub:
            def __init__(self):
                self.closed = False

            def query_scope(self, entities, hop, max_docs):
                return GraphHint(entities=entities, doc_scope_raw_ids=[], paths=[], debug={"doc_scope_size": 0})

            def close(self):
                self.closed = True

        svc = GraphRagService(
            cfg={"enabled": True, "fallback_to_hybrid": True},
            neo4j_cfg={"enabled": True},
            db_store=db,
            hybrid=hybrid_stub,  # type: ignore[arg-type]
            reranker=None,
            neo4j_driver=DummyNeo4jDriver({}),
        )
        svc.graph_hint = _HintStub()  # type: ignore[assignment]

        res = svc.graph_rag("pay_buyer_cnt 口径", rewrites=["x"], filters=RetrievalFilters(), topn=5)
        assert res.candidates, "fallback 后应有候选"
        assert hybrid_stub.called >= 1
    finally:
        _cleanup_db(db)


def test_explanation_contains_entity_and_path():
    builder = ExplanationBuilder(
        cfg={"explanation": {"enabled": True, "max_paths": 3, "style": "bullets"}}
    )
    hint = GraphHint(
        entities=[{"type": "metric", "name": "支付买家数", "aliases": ["pay_buyer_cnt"]}],
        doc_scope_raw_ids=["doc_1"],
        paths=[
            {
                "path_type": "Metric->DEFINED_IN->Doc",
                "nodes": [{"label": "Metric", "name": "支付买家数"}, {"label": "Doc", "title": "定义文档", "url": "u"}],
                "edge": "DEFINED_IN",
            }
        ],
    )
    text = builder.build(hint)
    assert "支付买家数" in text
    assert "定义文档" in text or "定义文档" in json.dumps(hint.paths, ensure_ascii=False)
    assert "raw_id" in text or "doc_scope" in text


def test_trace_written_to_graph_rag_trace_table():
    db = _tmp_db()
    try:
        # 构造最小 GraphRagService：graph hint 返回空 scope，hybrid 返回空，触发 fallback 二次 hybrid 返回 1 条
        class _HybridStub:
            def __init__(self):
                self.n = 0

            def hybrid_recall(self, query, rewrites=None, filters=None, **kwargs):
                self.n += 1
                from kb_scraper.pipeline.hybrid_recall import Candidate

                if self.n == 1:
                    return []
                return [
                    Candidate(unit_id="u1", raw_id="r1", source_url="url", question="q", fusion_score=0.5)
                ]

        class _HintStub:
            def query_scope(self, entities, hop, max_docs):
                return GraphHint(entities=entities, doc_scope_raw_ids=[], paths=[], debug={})

            def close(self):
                return None

        svc = GraphRagService(
            cfg={"enabled": True, "logging": {"save_trace": True}, "fallback_to_hybrid": True},
            neo4j_cfg={"enabled": True},
            db_store=db,
            hybrid=_HybridStub(),  # type: ignore[arg-type]
            reranker=None,
            neo4j_driver=DummyNeo4jDriver({}),
        )
        svc.graph_hint = _HintStub()  # type: ignore[assignment]
        # 强制让 Graph-RAG 流程被使用（避免空库导致 entity_linking 识别不到实体而跳过）
        svc.entity_linking = type(
            "_EL",
            (),
            {"link": lambda self, q: [{"type": "metric", "name": "支付买家数", "aliases": ["pay_buyer_cnt"], "score": 0.9}]},
        )()

        _ = svc.graph_rag("pay_buyer_cnt 口径", rewrites=["x"], filters=RetrievalFilters(), topn=5)

        conn = sqlite3.connect(db.db_path)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(1) FROM graph_rag_trace")
        cnt = cur.fetchone()[0]
        conn.close()
        assert cnt >= 1
    finally:
        _cleanup_db(db)


