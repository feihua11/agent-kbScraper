import sqlite3
import tempfile
import os
from typing import List

from kb_scraper.pipeline.hybrid_recall import Candidate
from kb_scraper.pipeline.rerank import RerankerService, HttpRerankerClient
from kb_scraper.store.database import DatabaseStore


class DummyHttpClient:
    def __init__(self, scores: List[float]):
        self.scores = scores
        self.last_docs = None

    def rerank(self, query: str, docs: List[str]) -> List[float]:
        self.last_docs = docs
        # 截断或补零到 docs 长度
        out = list(self.scores)[: len(docs)]
        if len(out) < len(docs):
            out.extend([0.0] * (len(docs) - len(out)))
        return out


def _build_db() -> DatabaseStore:
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
    tmp.close()
    db = DatabaseStore(db_path=tmp.name)
    return db


def test_text_truncate_and_not_empty():
    db = _build_db()
    try:
        long_q = "q" * 300
        long_a = "a" * 2000
        long_e = "e" * 1500
        cand = Candidate(
            unit_id="u1",
            raw_id="r1",
            source_url="url",
            question=long_q,
            answer_summary=long_a,
            evidence=long_e,
            fusion_score=0.5,
        )
        cfg = {
            "enabled": True,
            "provider": "http",
            "topn": 5,
            "input_topk": 10,
            "truncate": {
                "max_question_chars": 120,
                "max_answer_chars": 800,
                "max_evidence_chars": 600,
                "prefer_evidence": True,
            },
            "scoring": {"normalize": "softmax", "temperature": 1.0},
            "guards": {"drop_empty_payload": True, "penalize_low_quality": False},
            "logging": {"save_trace": False},
        }
        svc = RerankerService(cfg=cfg, db_store=db)
        # 用 DummyClient 替换 HTTP client，方便检查 docs 内容
        dummy = DummyHttpClient(scores=[1.0])
        svc.client = dummy  # type: ignore[assignment]

        res = svc.rerank(query="test query", candidates=[cand], topn=5)
        assert res.reranked, "应返回至少一个候选"
        assert dummy.last_docs is not None
        doc = dummy.last_docs[0]
        assert "候选问题" in doc and "证据" in doc
        # 截断生效：问题和证据长度不超过配置
        assert len(doc) < 120 + 600 + 50
    finally:
        try:
            os.unlink(db.db_path)
        except OSError:
            pass


def test_guard_drop_empty_payload():
    db = _build_db()
    try:
        cand = Candidate(
            unit_id="u1",
            raw_id="r1",
            source_url="url",
            question="q",
            answer_summary="",
            evidence="",
            fusion_score=0.5,
        )
        cfg = {
            "enabled": True,
            "provider": "http",
            "topn": 5,
            "input_topk": 10,
            "truncate": {
                "max_question_chars": 120,
                "max_answer_chars": 800,
                "max_evidence_chars": 600,
                "prefer_evidence": True,
            },
            "scoring": {"normalize": "softmax", "temperature": 1.0},
            "guards": {"drop_empty_payload": True, "penalize_low_quality": False},
            "logging": {"save_trace": False},
        }
        svc = RerankerService(cfg=cfg, db_store=db)
        # 让 HTTP client 不被实际调用
        dummy = DummyHttpClient(scores=[])
        svc.client = dummy  # type: ignore[assignment]

        res = svc.rerank(query="test query", candidates=[cand], topn=5)
        # payload 为空，应被丢弃
        assert not res.reranked
        assert any(d["reason"] == "empty_payload" for d in res.dropped)
    finally:
        try:
            os.unlink(db.db_path)
        except OSError:
            pass


def test_http_client_score_order(monkeypatch):
    # 通过 monkeypatch requests.post 验证 scores 顺序与 docs 顺序一致
    class DummyResp:
        def __init__(self, status_code=200):
            self.status_code = status_code

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError("http error")

        def json(self):
            return {"scores": [0.1, 0.2, 0.3]}

    def fake_post(*args, **kwargs):
        return DummyResp()

    monkeypatch.setattr("kb_scraper.pipeline.rerank.requests.post", fake_post)

    cfg = {
        "base_url": "http://example",
        "path": "/v1/rerank",
        "model": "m",
        "api_key": "",
        "timeout": 5,
        "max_retries": 0,
    }
    client = HttpRerankerClient(cfg)
    docs = ["d1", "d2", "d3"]
    scores = client.rerank("q", docs)
    assert scores == [0.1, 0.2, 0.3]


def test_final_score_fusion_and_low_quality_penalty():
    db = _build_db()
    try:
        c_low = Candidate(
            unit_id="u_low",
            raw_id="r1",
            source_url="url1",
            question="q1",
            answer_summary="a1",
            fusion_score=0.5,
        )
        c_high = Candidate(
            unit_id="u_high",
            raw_id="r2",
            source_url="url2",
            question="q2",
            answer_summary="a2",
            fusion_score=0.5,
        )

        cfg = {
            "enabled": True,
            "provider": "http",
            "topn": 2,
            "input_topk": 2,
            "truncate": {
                "max_question_chars": 120,
                "max_answer_chars": 800,
                "max_evidence_chars": 600,
                "prefer_evidence": False,
            },
            "scoring": {"normalize": "softmax", "temperature": 1.0, "alpha": 0.7},
            "guards": {
                "drop_empty_payload": True,
                "penalize_low_quality": True,
                "low_quality_threshold": 80,
                "low_quality_penalty": 0.5,
            },
            "logging": {"save_trace": False},
        }
        svc = RerankerService(cfg=cfg, db_store=db)

        # mock quality_scores，令 u_low 为低质、u_high 为高质
        svc._load_quality_scores = lambda ids: {"u_low": 60.0, "u_high": 90.0}  # type: ignore[assignment]

        # 让低质得分较高，高质得分较低，便于观察惩罚效果
        dummy = DummyHttpClient(scores=[1.0, 0.1])
        svc.client = dummy  # type: ignore[assignment]

        res = svc.rerank(query="q", candidates=[c_low, c_high], topn=2)
        # 经惩罚后，高质的最终得分应该排在前面
        assert res.reranked[0].unit_id == "u_high"
    finally:
        try:
            os.unlink(db.db_path)
        except OSError:
            pass


def test_rerank_trace_written():
    db = _build_db()
    try:
        c1 = Candidate(
            unit_id="u1",
            raw_id="r1",
            source_url="url1",
            question="q1",
            answer_summary="a1",
            fusion_score=0.5,
        )
        cfg = {
            "enabled": True,
            "provider": "http",
            "topn": 1,
            "input_topk": 1,
            "truncate": {
                "max_question_chars": 120,
                "max_answer_chars": 800,
                "max_evidence_chars": 600,
                "prefer_evidence": False,
            },
            "scoring": {"normalize": "softmax", "temperature": 1.0},
            "guards": {"drop_empty_payload": True, "penalize_low_quality": False},
            "logging": {"save_trace": True},
        }
        svc = RerankerService(cfg=cfg, db_store=db)
        dummy = DummyHttpClient(scores=[0.3])
        svc.client = dummy  # type: ignore[assignment]

        svc.rerank(query="q", candidates=[c1], topn=1)

        conn = sqlite3.connect(db.db_path)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM rerank_trace")
        count = cur.fetchone()[0]
        conn.close()
        assert count >= 1
    finally:
        try:
            os.unlink(db.db_path)
        except OSError:
            pass


