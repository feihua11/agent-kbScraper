import os
import tempfile

from eval.metrics import recall_at_k_per_sample, top1_hit, weak_term_hit
from eval.judge import GroundednessJudge
from eval.compare import compare_reports
from eval.runner import EvalRunner
from eval.utils import save_json


def test_jsonl_and_default_handling(tmp_path):
    from eval.utils import load_jsonl

    p = tmp_path / "data.jsonl"
    p.write_text('{"id":"1","query":"q1"}\n{"id":"2","query":"q2","expected":{}}\n', encoding="utf-8")
    items = load_jsonl(str(p))
    assert len(items) == 2
    assert items[1].get("expected", {}) == {}


def test_recall_at_k_and_top1():
    gold = ["u1", "u2"]
    preds = ["u1", "u3", "u4"]
    hits = recall_at_k_per_sample(gold, preds, [1, 3])
    assert hits[1] == 1
    assert hits[3] == 1
    assert top1_hit(gold, preds) == 1


def test_weak_term_hit_logic():
    assert weak_term_hit(["支付", "退款"], "支付买家数 退款边界说明")
    assert not weak_term_hit(["支付", "退款"], "只有支付，没有另一个词")


def test_groundedness_rule_judge():
    judge = GroundednessJudge()
    sample = {"expected": {"must_include_terms": ["支付买家数"]}}
    output = {
        "final_answer": "支付买家数 的定义如下。",
        "citations": [{"source_url": "u", "evidence": "支付买家数 的证据"}],
    }
    res = judge.rule_judge(sample, output)
    assert 0.7 <= res["score"] <= 1.0


def test_compare_reports_diff():
    import json
    from pathlib import Path

    tmp = tempfile.mkdtemp()
    b = {
        "metrics_summary": {
            "retrieval_top1_hit": 0.5,
            "final_top1_hit": 0.4,
            "avg_groundedness": 0.8,
            "avg_latency_ms": 100,
        }
    }
    c = {
        "metrics_summary": {
            "retrieval_top1_hit": 0.6,
            "final_top1_hit": 0.5,
            "avg_groundedness": 0.9,
            "avg_latency_ms": 90,
        }
    }
    b_path = Path(tmp) / "b.json"
    c_path = Path(tmp) / "c.json"
    b_path.write_text(json.dumps(b), encoding="utf-8")
    c_path.write_text(json.dumps(c), encoding="utf-8")
    md = compare_reports(str(b_path), str(c_path))
    assert "retrieval_top1_hit" in md
    assert "+0.100" in md or "+0.10" in md


def test_runner_single_failure_not_break_all(tmp_path):
    # stub runner：第一条抛错，第二条成功
    def stub_retrieval(sample, cfg):
        if sample["id"] == "1":
            raise RuntimeError("boom")
        return {"retrieved": [{"unit_id": "u1"}], "latency_ms": 10}

    data_path = tmp_path / "data.jsonl"
    data_path.write_text('{"id":"1","query":"q1","expected":{}}\n{"id":"2","query":"q2","expected":{"unit_ids":["u1"]}}\n', encoding="utf-8")
    out_dir = tmp_path / "out"
    runner = EvalRunner(config={}, retrieval_fn=stub_retrieval)
    res = runner.run(str(data_path), mode="retrieval", k_values=[1], output_dir=str(out_dir))
    per = res["report"]["per_sample_results"]
    assert len(per) == 2
    assert per[0]["error"] is not None
    assert per[1]["error"] is None




























