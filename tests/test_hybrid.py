import math
from typing import List, Dict, Any

from kb_scraper.pipeline.hybrid_recall import (
    HybridRecallService,
    RetrievalFilters,
    Candidate,
    _minmax_norm,
    _zscore_norm,
    _rank_norm,
)
from kb_scraper.store.database import DatabaseStore


class DummyBm25Store:
    def __init__(self, hits: Dict[str, List[Dict[str, Any]]]):
        """
        hits: {query: [ {unit_id, raw_id, score, source_url, q_text, tags, answer_summary}, ... ]}
        """
        self.hits = hits

    def search(self, query: str, topk: int, filters: Dict[str, Any] | None = None) -> List[Dict[str, Any]]:
        return self.hits.get(query, [])[:topk]


class DummyVecStore:
    def __init__(self, hits: Dict[str, List[Dict[str, Any]]]):
        """
        hits: {query: [ {'entity': {raw_id, unit_id, question, answer, source_url, tags, updated_at}, 'score': float}, ... ]}
        """
        self.hits = hits

    def query(self, text: str, embedding: List[float], topk: int = 5, filter_expr: str | None = None):
        class Hit:
            def __init__(self, entity, score):
                self.entity = entity
                self.score = score

        class HitList(list):
            pass

        out = HitList()
        for item in self.hits.get(text, [])[:topk]:
            out.append(Hit(item["entity"], item["score"]))
        return [out]


class DummyEmbClient:
    def __init__(self, dim: int = 4):
        self.dim = dim

    def embed_texts(self, texts: List[str]) -> List[List[float]]:
        # deterministic pseudo embeddings: length based
        return [[float(len(t))] * self.dim for t in texts]


def test_minmax_norm_bounds():
    vals = [1.0, 2.0, 3.0]
    norm = _minmax_norm(vals)
    assert all(0.0 <= v <= 1.0 for v in norm)
    assert math.isclose(norm[0], 0.0)
    assert math.isclose(norm[-1], 1.0)


def test_rrf_and_weighted_sum_fusion_and_dedup():
    # 准备一个临时数据库
    import tempfile
    import os

    with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as f:
        db_path = f.name
    db_store = DatabaseStore(db_path=db_path)

    try:
        # bm25: 同一个 unit_id 命中两次（不同 query），vec: 只命中一次
        bm25_hits = {
            "q1": [
                {"unit_id": "u1", "raw_id": "r1", "score": 10.0, "source_url": "url1", "q_text": "q1", "tags": ["t1"],
                 "answer_summary": "a1"},
                {"unit_id": "u2", "raw_id": "r2", "score": 5.0, "source_url": "url2", "q_text": "q1", "tags": [],
                 "answer_summary": "a2"},
            ],
            "q2": [
                {"unit_id": "u1", "raw_id": "r1", "score": 8.0, "source_url": "url1", "q_text": "q2", "tags": [],
                 "answer_summary": "a1-2"},
            ],
        }
        vec_hits = {
            "q1": [
                {"entity": {"unit_id": "u1", "raw_id": "r1", "question": "q1", "answer": "a1v", "source_url": "url1",
                            "tags": ["t1"], "updated_at": "2024-01-01T00:00:00"}, "score": 0.9},
                {"entity": {"unit_id": "u3", "raw_id": "r3", "question": "q1", "answer": "a3v", "source_url": "url3",
                            "tags": [], "updated_at": "2024-01-02T00:00:00"}, "score": 0.8},
            ]
        }

        bm25_store = DummyBm25Store(bm25_hits)
        vec_store = DummyVecStore(vec_hits)
        emb_client = DummyEmbClient(dim=4)

        hybrid_cfg = {
            "enabled": True,
            "topk_bm25": 10,
            "topk_vec": 10,
            "fusion": {
                "method": "weighted_sum",
                "w_bm25": 0.5,
                "w_vec": 0.5,
                "normalize": "minmax",
                "dedup_key": "unit_id",
                "max_candidates": 10,
            },
            "filters": {"enable": False},
            "logging": {"save_trace": False},
            "use_rewrites": False,
            "max_rewrites_used": 0,
        }

        svc = HybridRecallService(
            hybrid_cfg=hybrid_cfg,
            bm25_cfg={},
            milvus_cfg={"dim": 4},
            embedding_cfg={},
            db_store=db_store,
            bm25_store=bm25_store,  # type: ignore[arg-type]
            vec_store=vec_store,    # type: ignore[arg-type]
            emb_client=emb_client,  # type: ignore[arg-type]
        )

        cands = svc.hybrid_recall("q1", rewrites=None, filters=RetrievalFilters(), run_id=None)

        # 去重后只应保留 u1, u2, u3 三个 unit
        units = {c.unit_id for c in cands}
        assert units == {"u1", "u2", "u3"}
        # u1 命中两路
        u1 = next(c for c in cands if c.unit_id == "u1")
        assert "bm25" in u1.hit_sources and "vec" in u1.hit_sources
        assert u1.bm25_score is not None and u1.vec_score is not None
        # 所有候选都有 fusion_score
        assert all(isinstance(c.fusion_score, float) for c in cands)

        # 再测试 RRF 模式
        hybrid_cfg["fusion"]["method"] = "rrf"
        svc_rrf = HybridRecallService(
            hybrid_cfg=hybrid_cfg,
            bm25_cfg={},
            milvus_cfg={"dim": 4},
            embedding_cfg={},
            db_store=db_store,
            bm25_store=bm25_store,  # type: ignore[arg-type]
            vec_store=vec_store,    # type: ignore[arg-type]
            emb_client=emb_client,  # type: ignore[arg-type]
        )
        cands_rrf = svc_rrf.hybrid_recall("q1", rewrites=None, filters=RetrievalFilters(), run_id=None)
        assert all(c.fusion_score > 0 for c in cands_rrf)
    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass


def test_filters_by_tags_and_time():
    import tempfile
    import os
    from kb_scraper.models import KnowledgeUnit
    from datetime import datetime

    with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as f:
        db_path = f.name
    db_store = DatabaseStore(db_path=db_path)

    try:
        # 插入一个 KU，便于补全
        ku = KnowledgeUnit(
            unit_id="u1",
            raw_id="r1",
            source_type="test",
            title="t",
            section_path=None,
            chunk_id=None,
            question="q",
            answer="answer long text",
            evidence="evi",
            source_url="url",
            tags=["x"],
            entities=[],
            updated_at="2024-01-02T00:00:00",
            created_at=datetime.utcnow().isoformat(),
            content_hash=None,
            extractor_version="v1",
            acl=None,
            metadata={},
        )
        db_store.save_knowledge_unit(ku)

        bm25_store = DummyBm25Store({"q": [{"unit_id": "u1", "raw_id": "r1", "score": 1.0, "source_url": "url",
                                            "q_text": "q", "tags": ["x"], "answer_summary": ""}]})
        vec_store = DummyVecStore({})
        emb_client = DummyEmbClient(dim=4)

        hybrid_cfg = {
            "enabled": True,
            "topk_bm25": 10,
            "topk_vec": 0,
            "fusion": {
                "method": "weighted_sum",
                "w_bm25": 1.0,
                "w_vec": 0.0,
                "normalize": "minmax",
                "dedup_key": "unit_id",
                "max_candidates": 10,
            },
            "filters": {"enable": True},
            "logging": {"save_trace": False},
            "use_rewrites": False,
            "max_rewrites_used": 0,
        }

        svc = HybridRecallService(
            hybrid_cfg=hybrid_cfg,
            bm25_cfg={},
            milvus_cfg={"dim": 4},
            embedding_cfg={},
            db_store=db_store,
            bm25_store=bm25_store,  # type: ignore[arg-type]
            vec_store=vec_store,    # type: ignore[arg-type]
            emb_client=emb_client,  # type: ignore[arg-type]
        )

        # tags 匹配通过
        filters = RetrievalFilters(tags=["x"])
        cands = svc.hybrid_recall("q", rewrites=None, filters=filters, run_id=None)
        assert len(cands) == 1

        # 时间过滤：早于 updated_after 被滤掉
        filters = RetrievalFilters(tags=["x"], updated_after="2024-02-01T00:00:00")
        cands2 = svc.hybrid_recall("q", rewrites=None, filters=filters, run_id=None)
        assert len(cands2) == 0
    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass































