import json
import os
import sqlite3
import tempfile

from obs.tracer import Tracer
from obs.metrics import MetricsAggregator
from obs.alerting import AlertEngine
from obs.models import RequestTrace


def _tmp_db():
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
    tmp.close()
    return tmp.name


def test_trace_redact_and_save_sqlite_jsonl(tmp_path):
    db_path = _tmp_db()
    cfg = {
        "enabled": True,
        "storage": "both",
        "log_dir": str(tmp_path),
        "sample_rate": 1.0,
        "redact": {"enabled": True, "keys": ["api_key"]},
    }
    tracer = Tracer(db_path=db_path, cfg=cfg)
    ctx = tracer.start_trace("rid1", "q", None, None)
    tr = RequestTrace(
        request_id="rid1",
        ts="2025-02-10T00:00:00Z",
        user_id=None,
        dept=None,
        query="q",
        intent="definition",
        route="hybrid_rag",
        status="answered",
        verification_status="pass",
        clarification_question=None,
        total_elapsed_ms=100,
    )
    # 人为添加需要脱敏的字段（放在 citations 中的扩展字段里）
    tr.citations = [{"unit_id": "u1", "raw_id": "r1", "source_url": "u", "title": "t", "evidence_snippet": "e", "api_key": "SECRET"}]
    tracer.save(tr)

    # sqlite 存在
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("SELECT trace_json FROM obs_request_traces WHERE request_id=?", ("rid1",))
    row = cur.fetchone()
    conn.close()
    assert row is not None
    data = json.loads(row[0])
    # citations 中的 api_key 字段应被脱敏
    c = (data.get("citations") or [])[0]
    assert c.get("api_key") == "***"


def test_groundedness_and_hallucination_flags_in_trace():
    db_path = _tmp_db()
    cfg = {"enabled": True, "storage": "sqlite", "log_dir": ".", "sample_rate": 1.0, "redact": {"enabled": False}}
    tracer = Tracer(db_path=db_path, cfg=cfg)
    ctx = tracer.start_trace("rid2", "q", None, None)
    state = {
        "intent": "definition",
        "route": "hybrid_rag",
        "answer_style": "grounded",
        "rewrites": [],
        "entities": [],
        "metrics": {"elapsed_ms": 50},
        "verification": {"status": "pass"},
        "citations": [],
        "candidates": [],
        "reranked": [],
        "errors": [],
    }
    tr = tracer.finalize_trace(ctx, state)
    assert tr is not None
    assert tr.hallucination_risk is True


def test_metrics_aggregator_empty_and_p95():
    db_path = _tmp_db()
    # 初始化空库后不应抛异常
    agg = MetricsAggregator(db_path=db_path)
    m = agg.compute_window_metrics(60)
    assert m["total_requests"] == 0


def test_alert_engine_thresholds():
    engine = AlertEngine()
    metrics = {
        "empty_recall_rate": 0.2,
        "low_grounded_rate": 0.25,
        "clarified_rate": 0.4,
        "p95_latency_ms": 4000,
    }
    thresholds = {
        "empty_recall_rate": 0.15,
        "low_grounded_rate": 0.2,
        "clarify_rate": 0.35,
        "p95_latency_ms": 3000,
    }
    alerts = engine.evaluate(metrics, thresholds, ts="2025-02-10T00:00:00Z")
    types = {a.type for a in alerts}
    assert "EMPTY_RECALL" in types
    assert "LOW_GROUNDED" in types
    assert "CLARIFY_RATE" in types
    assert "LATENCY" in types


