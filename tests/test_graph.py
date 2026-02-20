import sqlite3
import tempfile
import os
from typing import List, Dict, Any

from kb_scraper.graph.neo4j_writer import GraphWriter
from kb_scraper.models import KnowledgeUnit
from kb_scraper.store.database import DatabaseStore


class DummySession:
    def __init__(self):
        self.queries = []

    def run(self, query, **kwargs):
        self.queries.append((query.strip(), kwargs))
        return []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class DummyDriver:
    def __init__(self):
        self.sessions: List[DummySession] = []

    def session(self, database=None):
        s = DummySession()
        self.sessions.append(s)
        return s

    def close(self):
        pass


def _build_db() -> DatabaseStore:
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
    tmp.close()
    db = DatabaseStore(db_path=tmp.name)
    return db


def test_metric_node_idempotent():
    """同一 metric 多次 sync 不重复（Python 侧去重，调用 MERGE 幂等）。"""
    db = _build_db()
    try:
        driver = DummyDriver()
        cfg = {"enabled": True, "batch_size": 100}
        writer = GraphWriter(cfg=cfg, db_store=db, driver=driver)

        ku = KnowledgeUnit(
            unit_id="u1",
            raw_id="r1",
            source_type="doc",
            title="t",
            section_path=None,
            chunk_id=None,
            question="q",
            answer="a",
            evidence="e",
            source_url="url",
            tags=[],
            entities=[{"type": "metric", "name": "支付买家数"}],
            updated_at="2024-01-01T00:00:00",
            created_at="2024-01-01T00:00:00",
            content_hash=None,
            extractor_version="v1",
            acl=None,
            metadata={},
        )

        n1, r1 = writer.sync_from_knowledge_units([ku])
        n2, r2 = writer.sync_from_knowledge_units([ku])

        # 每次调用 sync_from_knowledge_units 返回的 nodes 数量一致，但图中不会重复（MERGE）——这里只检查 Python 侧不膨胀
        assert n1 == n2 > 0
    finally:
        try:
            os.unlink(db.db_path)
        except OSError:
            pass


def test_relationship_idempotent():
    """同一 raw_id 重跑不会生成额外关系（关系按 (metric_id,table_id) 等去重）。"""
    db = _build_db()
    try:
        driver = DummyDriver()
        cfg = {"enabled": True, "batch_size": 100}
        writer = GraphWriter(cfg=cfg, db_store=db, driver=driver)

        ku = KnowledgeUnit(
            unit_id="u1",
            raw_id="r1",
            source_type="doc",
            title="t",
            section_path=None,
            chunk_id=None,
            question="q",
            answer="a",
            evidence="e",
            source_url="url",
            tags=[],
            entities=[
                {"type": "metric", "name": "支付买家数"},
                {"type": "table", "db": "ods", "name": "order"},
            ],
            updated_at="2024-01-01T00:00:00",
            created_at="2024-01-01T00:00:00",
            content_hash=None,
            extractor_version="v1",
            acl=None,
            metadata={},
        )

        n1, r1 = writer.sync_from_knowledge_units([ku])
        n2, r2 = writer.sync_from_knowledge_units([ku])
        # 同一 raw_id 再次 sync 时，关系数量保持稳定
        assert r1 == r2 > 0
    finally:
        try:
            os.unlink(db.db_path)
        except OSError:
            pass


def test_missing_table_for_field_is_skipped():
    """缺失 table 时，Field 不会挂到未知表上（安全跳过）。"""
    db = _build_db()
    try:
        driver = DummyDriver()
        cfg = {"enabled": True, "batch_size": 100}
        writer = GraphWriter(cfg=cfg, db_store=db, driver=driver)

        ku = KnowledgeUnit(
            unit_id="u1",
            raw_id="r1",
            source_type="doc",
            title="t",
            section_path=None,
            chunk_id=None,
            question="q",
            answer="a",
            evidence="e",
            source_url="url",
            tags=[],
            entities=[
                {"type": "field", "name": "pay_buyer_cnt"},
            ],
            updated_at="2024-01-01T00:00:00",
            created_at="2024-01-01T00:00:00",
            content_hash=None,
            extractor_version="v1",
            acl=None,
            metadata={},
        )

        n, r = writer.sync_from_knowledge_units([ku])
        # 没有表实体，field 不应产生 HAS_FIELD 关系
        assert r == 0
    finally:
        try:
            os.unlink(db.db_path)
        except OSError:
            pass


def test_recreate_clears_all():
    """recreate=true 时能够执行清空图谱的 Cypher。"""
    db = _build_db()
    try:
        driver = DummyDriver()
        cfg = {"enabled": True, "batch_size": 100, "recreate": True}
        writer = GraphWriter(cfg=cfg, db_store=db, driver=driver)

        writer.recreate_all()

        # 第一个 session 用于 MATCH (n) DETACH DELETE n
        assert driver.sessions, "应创建至少一个 session"
        delete_queries = [q for s in driver.sessions for (q, _) in s.queries if "DETACH DELETE" in q]
        assert delete_queries, "应执行 MATCH (n) DETACH DELETE n 语句"
    finally:
        try:
            os.unlink(db.db_path)
        except OSError:
            pass































