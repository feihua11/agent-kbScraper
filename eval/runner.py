from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from kb_scraper.config import load_config

from .metrics import _choose_gold, recall_at_k_per_sample, top1_hit
from .judge import GroundednessJudge
from .report import build_report_json, save_report_files
from .utils import load_jsonl, elapsed_ms, now_iso

logger = logging.getLogger(__name__)


class EvalRunner:
    """离线评测 Runner：mode=retrieval | e2e。

    为了方便测试，本类允许通过依赖注入覆盖底层系统调用：
    - retrieval_fn(sample, config) -> {"retrieved":[...], "latency_ms":int}
    - e2e_fn(sample, config) -> {"final_answer":..., "citations":[...], "verification":{...}, "latency_ms":int}
    """

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        retrieval_fn=None,
        e2e_fn=None,
    ) -> None:
        self.config = config or load_config()
        self.retrieval_fn = retrieval_fn
        self.e2e_fn = e2e_fn
        self.judge = GroundednessJudge()

    # 默认系统调用（仅在未注入 stub 时使用）
    def _default_retrieval(self, sample: Dict[str, Any]) -> Dict[str, Any]:
        from kb_scraper.store.database import DatabaseStore
        from kb_scraper.store.bm25_store import Bm25Store
        from kb_scraper.store.milvus_store import MilvusVectorStore
        from kb_scraper.llm.embeddings import EmbeddingClient
        from kb_scraper.pipeline.hybrid_recall import HybridRecallService, RetrievalFilters
        from kb_scraper.pipeline.rerank import RerankerService

        cfg = self.config
        db_path = cfg.get("store", {}).get("db_path", "kb_scraper.db")
        db_store = DatabaseStore(db_path=db_path)
        hybrid_cfg = cfg.get("hybrid", {}) or {}
        bm25_cfg = cfg.get("bm25", {}) or {}
        milvus_cfg = cfg.get("milvus", {}) or {}
        embed_cfg = cfg.get("embedding", {}) or {}
        rerank_cfg = cfg.get("reranker", {}) or {}

        bm25_store = Bm25Store(bm25_cfg)
        vec_store = MilvusVectorStore(milvus_cfg)
        dim = int(milvus_cfg.get("dim", 1024))
        emb_client = EmbeddingClient(
            base_url=embed_cfg.get("base_url", "https://api.openai.com"),
            api_key=embed_cfg.get("api_key", ""),
            model=embed_cfg.get("model", "text-embedding-3-large"),
            timeout=int(embed_cfg.get("timeout", 30)),
            dim=dim,
            max_retries=int(embed_cfg.get("max_retries", 4) if isinstance(embed_cfg, dict) else 4),
        )
        hybrid = HybridRecallService(
            hybrid_cfg=hybrid_cfg,
            bm25_cfg=bm25_cfg,
            milvus_cfg=milvus_cfg,
            embedding_cfg=embed_cfg,
            db_store=db_store,
            bm25_store=bm25_store,
            vec_store=vec_store,
            emb_client=emb_client,
        )
        reranker = RerankerService(cfg=rerank_cfg, db_store=db_store)

        q = sample.get("query") or ""
        t0 = time.perf_counter()
        cands = hybrid.hybrid_recall(q, rewrites=None, filters=RetrievalFilters())
        rr = reranker.rerank(q, cands, topn=20)
        latency = elapsed_ms(t0)
        retrieved = [
            {
                "unit_id": c.unit_id,
                "raw_id": c.raw_id,
                "source_url": c.source_url,
                "score": c.final_score or c.fusion_score,
            }
            for c in rr.reranked
        ]
        return {"retrieved": retrieved, "latency_ms": latency}

    def _default_e2e(self, sample: Dict[str, Any]) -> Dict[str, Any]:
        from agent.graph import run_agent_once

        q = sample.get("query") or ""
        t0 = time.perf_counter()
        st = run_agent_once(q, user_id=None, dept=None, debug=False)
        latency = elapsed_ms(t0)
        return {
            "final_answer": st.final_answer,
            "citations": st.citations,
            "verification": st.verification,
            "latency_ms": latency,
            "metrics": st.metrics,
        }

    def run(
        self,
        dataset_path: str,
        mode: str,
        k_values: List[int],
        output_dir: str,
    ) -> Dict[str, Any]:
        mode = (mode or "retrieval").lower()
        samples = load_jsonl(dataset_path)
        per_sample: List[Dict[str, Any]] = []

        for s in samples:
            sid = s.get("id") or ""
            expected = s.get("expected") or {}
            gold_ids, gold_type = _choose_gold(expected)
            result: Dict[str, Any] = {
                "id": sid,
                "query": s.get("query"),
                "type": s.get("type"),
                "gold_type": gold_type,
                "gold_ids": gold_ids,
                "error": None,
            }
            try:
                if mode == "retrieval":
                    fn = self.retrieval_fn or self._default_retrieval
                    out = fn(s, self.config) if self.retrieval_fn else fn(s)
                    retrieved = out.get("retrieved") or []
                    pred_ids = [r.get("unit_id") or "" for r in retrieved]
                    result["retrieved"] = retrieved
                    result["latency_ms"] = out.get("latency_ms", 0)
                    result["recall_hits"] = recall_at_k_per_sample(gold_ids, pred_ids, k_values)
                    result["retrieval_top1_hit"] = top1_hit(gold_ids, pred_ids)
                else:
                    fn = self.e2e_fn or self._default_e2e
                    out = fn(s, self.config) if self.e2e_fn else fn(s)
                    citations = out.get("citations") or []
                    pred_ids = [c.get("unit_id") or "" for c in citations]
                    result["citations"] = citations
                    result["latency_ms"] = out.get("latency_ms", 0)
                    result["final_answer"] = out.get("final_answer")
                    result["verification"] = out.get("verification")
                    result["final_top1_hit"] = top1_hit(gold_ids, pred_ids)
                    judge_out = self.judge.rule_judge(s, out)
                    result["groundedness"] = judge_out
            except Exception as e:
                result["error"] = str(e)
            per_sample.append(result)

        # 汇总指标
        metrics_summary: Dict[str, Any] = {}
        if mode == "retrieval":
            # Recall@K
            if samples:
                recall_samples = [r for r in per_sample if r.get("recall_hits") is not None]
                recall = {}
                for k in k_values:
                    hits = sum(int(bool(r.get("recall_hits", {}).get(k))) for r in recall_samples)
                    recall[k] = hits / float(len(recall_samples) or 1)
                metrics_summary["recall_at_k"] = recall
                # Top1
                top1_hits = sum(int(r.get("retrieval_top1_hit") or 0) for r in recall_samples)
                metrics_summary["retrieval_top1_hit"] = top1_hits / float(len(recall_samples) or 1)
        else:
            # e2e：Top1 final + groundedness
            if samples:
                final_samples = [r for r in per_sample if r.get("final_top1_hit") is not None]
                if final_samples:
                    top1_hits = sum(int(r.get("final_top1_hit") or 0) for r in final_samples)
                    metrics_summary["final_top1_hit"] = top1_hits / float(len(final_samples))
                g_scores: List[float] = []
                clarify = 0
                total = 0
                for r in per_sample:
                    total += 1
                    v = (r.get("verification") or {}).get("status")
                    if v != "pass":
                        clarify += 1
                    g = (r.get("groundedness") or {}).get("score")
                    if isinstance(g, (int, float)):
                        g_scores.append(float(g))
                metrics_summary["avg_groundedness"] = (sum(g_scores) / len(g_scores)) if g_scores else 0.0
                metrics_summary["clarify_rate"] = clarify / float(total or 1)

        # 通用 latency
        latencies = [int(r.get("latency_ms") or 0) for r in per_sample]
        metrics_summary["avg_latency_ms"] = (sum(latencies) / len(latencies)) if latencies else 0.0

        report = build_report_json(self.config, samples, per_sample, metrics_summary)
        paths = save_report_files(output_dir, report)
        logger.info(f"Eval report saved: {paths['json']} , {paths['md']}")
        return {"report": report, "paths": paths}




























