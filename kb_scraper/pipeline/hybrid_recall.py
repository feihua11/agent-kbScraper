"""Hybrid Recall（多路召回融合）

对同一个 query（以及 rewrites）并行执行：
- BM25（OpenSearch/ES）
- 向量检索（Milvus）
并将两路结果去重、加权融合为统一候选 Candidate 列表，供 Step6 rerank 使用。

CLI 验收示例（见 kb_scraper/cli.py 中 hybrid-test 命令注释）：
1) python -m kb_scraper.cli hybrid-test --q "额度显示不对怎么办" --topk 10 --show-trace
2) python -m kb_scraper.cli hybrid-test --q "退款的买家算不算支付买家数" --topk 10 --show-trace
3) python -m kb_scraper.cli hybrid-test --q "pay_buyer_cnt 口径" --topk 10 --show-trace
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from ..store.bm25_store import Bm25Store
from ..store.milvus_store import MilvusVectorStore
from ..llm.embeddings import EmbeddingClient
from ..store.database import DatabaseStore

logger = logging.getLogger(__name__)


@dataclass
class RetrievalFilters:
    tags: List[str] = field(default_factory=list)
    entities: List[str] = field(default_factory=list)
    updated_after: Optional[str] = None
    updated_before: Optional[str] = None
    user_id: Optional[str] = None
    user_dept: Optional[str] = None
    raw_ids: Optional[List[str]] = None  # Graph-RAG 用于按 raw_id 收缩候选范围


@dataclass
class Candidate:
    unit_id: str
    raw_id: str
    source_url: str
    question: str
    answer_summary: Optional[str] = None
    evidence: Optional[str] = None
    updated_at: Optional[str] = None
    tags: List[str] = field(default_factory=list)
    entities: Optional[List[Dict[str, Any]]] = None
    bm25_score: Optional[float] = None
    vec_score: Optional[float] = None
    bm25_rank: Optional[int] = None
    vec_rank: Optional[int] = None
    fusion_score: float = 0.0
    hit_sources: List[str] = field(default_factory=list)  # ["bm25","vec"]
    debug: Dict[str, Any] = field(default_factory=dict)
    # Step6 Rerank 相关字段
    rerank_score: Optional[float] = None
    rerank_rank: Optional[int] = None
    final_score: float = 0.0
    final_rank: Optional[int] = None


def _minmax_norm(vals: List[float]) -> List[float]:
    if not vals:
        return []
    vmin = min(vals)
    vmax = max(vals)
    if math.isclose(vmax, vmin):
        return [1.0 for _ in vals]
    return [(v - vmin) / (vmax - vmin) for v in vals]


def _zscore_norm(vals: List[float]) -> List[float]:
    if not vals:
        return []
    mean = sum(vals) / len(vals)
    var = sum((v - mean) ** 2 for v in vals) / max(1, len(vals))
    std = math.sqrt(var) if var > 0 else 1.0
    return [(v - mean) / std for v in vals]


def _rank_norm(vals: List[float]) -> List[float]:
    if not vals:
        return []
    # 越大 rank 越前，映射到 (0,1]
    pairs = sorted(((v, i) for i, v in enumerate(vals)), reverse=True)
    ranks = [0.0] * len(vals)
    for r, (_, idx) in enumerate(pairs, start=1):
        ranks[idx] = 1.0 / r
    return ranks


class HybridRecallService:
    """Hybrid Recall 核心服务。"""

    def __init__(
        self,
        hybrid_cfg: Dict[str, Any],
        bm25_cfg: Dict[str, Any],
        milvus_cfg: Dict[str, Any],
        embedding_cfg: Dict[str, Any],
        db_store: DatabaseStore,
        bm25_store: Optional[Bm25Store] = None,
        vec_store: Optional[MilvusVectorStore] = None,
        emb_client: Optional[EmbeddingClient] = None,
    ) -> None:
        self.cfg = hybrid_cfg or {}
        self.db_store = db_store

        self.enabled = bool(self.cfg.get("enabled", True))
        self.topk_bm25 = int(self.cfg.get("topk_bm25", 50))
        self.topk_vec = int(self.cfg.get("topk_vec", 50))
        fusion_cfg = self.cfg.get("fusion", {}) or {}
        self.fusion_method = fusion_cfg.get("method", "weighted_sum")
        self.w_bm25 = float(fusion_cfg.get("w_bm25", 0.55))
        self.w_vec = float(fusion_cfg.get("w_vec", 0.45))
        self.norm_method = fusion_cfg.get("normalize", "minmax")
        self.dedup_key = fusion_cfg.get("dedup_key", "unit_id")
        self.max_candidates = int(fusion_cfg.get("max_candidates", 120))

        self.use_rewrites = bool(self.cfg.get("use_rewrites", True))
        self.max_rewrites_used = int(self.cfg.get("max_rewrites_used", 4))
        self.logging_cfg = self.cfg.get("logging", {}) or {}

        self.bm25_store = bm25_store or Bm25Store(bm25_cfg or {})
        self.vec_store = vec_store or MilvusVectorStore(milvus_cfg or {})

        dim = int(milvus_cfg.get("dim", 1024))
        if emb_client is not None:
            self.emb_client = emb_client
        else:
            self.emb_client = EmbeddingClient(
                base_url=embedding_cfg.get("base_url", "https://api.openai.com"),
                api_key=embedding_cfg.get("api_key", ""),
                model=embedding_cfg.get("model", "text-embedding-3-large"),
                timeout=int(embedding_cfg.get("timeout", 30)),
                dim=dim,
                max_retries=int(embedding_cfg.get("max_retries", 4)),
            )

    def _normalize_scores(self, vals: List[float]) -> List[float]:
        if self.norm_method == "zscore":
            return _zscore_norm(vals)
        if self.norm_method == "rank":
            return _rank_norm(vals)
        return _minmax_norm(vals)

    def _bm25_search_batch(
        self,
        queries: List[str],
        filters: Optional[RetrievalFilters],
    ) -> Dict[str, Dict[str, Any]]:
        """对每个 query 调 BM25，返回 key=unit_id 的聚合结果。"""
        agg: Dict[str, Dict[str, Any]] = {}
        tag_filters = filters.tags if filters and filters.tags else None
        updated_range = None
        if filters and (filters.updated_after or filters.updated_before):
            updated_range = {"gte": filters.updated_after, "lte": filters.updated_before}
        raw_ids = filters.raw_ids if filters and filters.raw_ids else None

        for q in queries:
            if not q.strip():
                continue
            bm25_filters: Dict[str, Any] = {}
            if tag_filters:
                bm25_filters["tags"] = tag_filters
            if updated_range:
                bm25_filters["updated_at_range"] = updated_range
            if raw_ids:
                bm25_filters["raw_ids"] = raw_ids
            if filters and filters.user_dept:
                bm25_filters["user_dept"] = filters.user_dept
            if filters and filters.user_id:
                bm25_filters["user_id"] = filters.user_id

            hits = self.bm25_store.search(query=q, topk=self.topk_bm25, filters=bm25_filters or None)
            for rank, h in enumerate(hits, start=1):
                unit_id = h.get("unit_id") or ""
                raw_id = h.get("raw_id") or ""
                if not unit_id and not raw_id:
                    continue
                key = unit_id or raw_id
                score = float(h.get("score") or 0.0)
                rec = agg.get(key)
                if rec is None or score > rec["bm25_score"]:
                    agg[key] = {
                        "unit_id": unit_id,
                        "raw_id": raw_id,
                        "source_url": h.get("source_url") or "",
                        "question": h.get("q_text") or "",
                        "title": h.get("title"),
                        "answer_summary": h.get("answer_summary") or "",
                        "tags": h.get("tags") or [],
                        "bm25_score": score,
                        "bm25_rank": rank,
                        "best_query": q,
                        "hit_sources": ["bm25"],
                        "vec_score": None,
                        "vec_rank": None,
                    }
        return agg

    def _vec_search_batch(
        self,
        queries: List[str],
        filters: Optional[RetrievalFilters],
    ) -> Dict[str, Dict[str, Any]]:
        agg: Dict[str, Dict[str, Any]] = {}

        if not queries:
            return agg
        # 一次性 embed 所有 rewrites，保持顺序
        embeddings = self.emb_client.embed_texts(queries)
        if len(embeddings) != len(queries):
            logger.warning("embedding 数量与 queries 不一致，向量召回可能不完整")

        # 构造 Milvus 过滤表达式（仅实现时间与 ACL，tags/实体已由上游过滤）
        expr_parts: List[str] = []
        if filters and filters.updated_after:
            expr_parts.append(f'updated_at >= "{filters.updated_after}"')
        if filters and filters.updated_before:
            expr_parts.append(f'updated_at <= "{filters.updated_before}"')
        if filters and filters.raw_ids:
            ids_str = ", ".join([f'"{i}"' for i in filters.raw_ids])
            expr_parts.append(f"raw_id in [{ids_str}]")
        # ACL 预留：假定有 acl_depts/acl_users
        if filters and filters.user_dept:
            expr_parts.append(f'"{filters.user_dept}" in acl_depts')
        if filters and filters.user_id:
            expr_parts.append(f'"{filters.user_id}" in acl_users')
        expr = " and ".join(expr_parts) if expr_parts else None

        for q, emb in zip(queries, embeddings):
            if not q.strip():
                continue
            try:
                results = self.vec_store.query(text=q, embedding=emb, topk=self.topk_vec, filter_expr=expr)
            except Exception as e:
                logger.error(f"Milvus search 失败: {e}")
                continue
            for hits in results:
                for rank, hit in enumerate(hits, start=1):
                    info = hit.entity
                    unit_id = info.get("unit_id") or ""
                    raw_id = info.get("raw_id") or ""
                    if not unit_id and not raw_id:
                        continue
                    key = unit_id or raw_id
                    score = float(hit.score or 0.0)
                    rec = agg.get(key)
                    if rec is None or score > rec["vec_score"]:
                        agg[key] = {
                            "unit_id": unit_id,
                            "raw_id": raw_id,
                            "source_url": info.get("source_url") or "",
                            "question": info.get("question") or "",
                            "answer": info.get("answer") or "",
                            "evidence": info.get("evidence") or "",
                            "tags": info.get("tags") or [],
                            "updated_at": info.get("updated_at"),
                            "vec_score": score,
                            "vec_rank": rank,
                            "best_query": q,
                            "hit_sources": ["vec"],
                            "bm25_score": None,
                            "bm25_rank": None,
                        }
        return agg

    def hybrid_recall(
        self,
        query: str,
        rewrites: Optional[List[str]] = None,
        filters: Optional[RetrievalFilters] = None,
        run_id: Optional[str] = None,
        user_id: Optional[str] = None,
        dept: Optional[str] = None,
    ) -> List[Candidate]:
        if not self.enabled:
            return []
        base_q = (query or "").strip()
        if not base_q:
            return []

        t0 = time.perf_counter()

        # 1) 构造 queries_to_search
        queries: List[str] = [base_q]
        if self.use_rewrites and rewrites:
            for r in rewrites[: self.max_rewrites_used]:
                r = (r or "").strip()
                if r and r not in queries:
                    queries.append(r)

        # 2) 双路召回
        bm25_dict = self._bm25_search_batch(queries, filters)
        vec_dict = self._vec_search_batch(queries, filters)

        bm25_hits = len(bm25_dict)
        vec_hits = len(vec_dict)

        # 3) 合并到 keyed by unit_id/raw_id
        merged: Dict[str, Dict[str, Any]] = {}
        for key, rec in bm25_dict.items():
            merged[key] = rec.copy()
        for key, rec in vec_dict.items():
            if key in merged:
                m = merged[key]
                # 合并 vec 信息
                m["vec_score"] = rec.get("vec_score")
                m["vec_rank"] = rec.get("vec_rank")
                if "hit_sources" in m:
                    if "vec" not in m["hit_sources"]:
                        m["hit_sources"].append("vec")
                else:
                    m["hit_sources"] = ["bm25", "vec"]
                # question/answer/evidence 优先使用 BM25 question+Milvus answer
                if not m.get("question") and rec.get("question"):
                    m["question"] = rec["question"]
                if rec.get("answer"):
                    m["answer"] = rec["answer"]
                if rec.get("evidence"):
                    m["evidence"] = rec["evidence"]
                if not m.get("updated_at") and rec.get("updated_at"):
                    m["updated_at"] = rec["updated_at"]
            else:
                merged[key] = rec.copy()
        merged_hits = len(merged)

        # 4) 分数归一化 + 融合
        bm25_scores = [float(v.get("bm25_score") or 0.0) for v in merged.values()]
        vec_scores = [float(v.get("vec_score") or 0.0) for v in merged.values()]
        bm25_norm = self._normalize_scores(bm25_scores) if any(bm25_scores) else [0.0] * len(merged)
        vec_norm = self._normalize_scores(vec_scores) if any(vec_scores) else [0.0] * len(merged)

        for (key, rec), b_n, v_n in zip(merged.items(), bm25_norm, vec_norm):
            if self.fusion_method == "rrf":
                # Reciprocal Rank Fusion
                k = 60
                br = rec.get("bm25_rank") or 10**6
                vr = rec.get("vec_rank") or 10**6
                fusion = 1.0 / (k + br) + 1.0 / (k + vr)
            else:
                fusion = self.w_bm25 * b_n + self.w_vec * v_n
            rec["fusion_score"] = fusion
            rec.setdefault("debug", {})
            rec["debug"]["bm25_norm"] = b_n
            rec["debug"]["vec_norm"] = v_n

        # 5) 过滤 tags/entities/time（若配置启用）
        flt_cfg = self.cfg.get("filters", {}) or {}
        enable_filter = bool(flt_cfg.get("enable", True))
        final: List[Candidate] = []
        deduped_hits = 0

        # 用于 tags/entities 过滤的期望列表（filters 参数优先生效）
        filter_tags = (filters.tags if filters and filters.tags else flt_cfg.get("tags") or []) or []
        filter_entities = (filters.entities if filters and filters.entities else flt_cfg.get("entities") or []) or []
        filter_tags_l = [t.lower() for t in filter_tags]
        filter_entities_l = [e.lower() for e in filter_entities]

        for rec in merged.values():
            unit_id = rec.get("unit_id") or ""
            raw_id = rec.get("raw_id") or ""
            if not unit_id and not raw_id:
                continue
            deduped_hits += 1

            # 回表补全 answer/evidence/tags/entities/updated_at
            answer = rec.get("answer") or rec.get("answer_summary") or ""
            evidence = rec.get("evidence") or ""
            tags = rec.get("tags") or []
            entities = None
            updated_at = rec.get("updated_at")

            if not answer or not evidence or not updated_at:
                try:
                    ku = self.db_store.get_unit(unit_id) if unit_id else None
                    if ku:
                        if not answer:
                            answer = ku.answer
                        if not evidence:
                            evidence = ku.evidence
                        if not tags:
                            tags = ku.tags
                        if entities is None:
                            entities = ku.entities
                        if not updated_at:
                            updated_at = ku.updated_at
                except Exception as e:
                    rec.setdefault("debug", {})
                    rec["debug"]["missing_payload_error"] = str(e)

            # 过滤
            passed = True
            if enable_filter:
                # tags OR 过滤（若配置 tags）
                if filter_tags_l:
                    cand_tags_l = [str(t).lower() for t in tags]
                    if not any(t in cand_tags_l for t in filter_tags_l):
                        passed = False
                # entities 简单 name 匹配
                if passed and filter_entities_l and entities:
                    cand_ent_names = [str(e.get("name", "")).lower() for e in entities]
                    if not any(e in cand_ent_names for e in filter_entities_l):
                        passed = False
                # 时间边界（二次保护）
                if passed and (filters and (filters.updated_after or filters.updated_before)) and updated_at:
                    ua = filters.updated_after
                    ub = filters.updated_before
                    if ua and updated_at < ua:
                        passed = False
                    if ub and updated_at > ub:
                        passed = False

            if not passed:
                continue

            c = Candidate(
                unit_id=unit_id or raw_id,
                raw_id=raw_id or unit_id,
                source_url=rec.get("source_url") or "",
                question=rec.get("question") or "",
                answer_summary=(answer or "")[:200],
                evidence=(evidence or "")[:200],
                updated_at=updated_at,
                tags=tags or [],
                entities=entities,
                bm25_score=rec.get("bm25_score"),
                vec_score=rec.get("vec_score"),
                bm25_rank=rec.get("bm25_rank"),
                vec_rank=rec.get("vec_rank"),
                fusion_score=float(rec.get("fusion_score") or 0.0),
                hit_sources=list(set(rec.get("hit_sources") or [])),
                debug=rec.get("debug") or {},
            )
            final.append(c)

        # 排序 & 截断
        final.sort(key=lambda x: x.fusion_score, reverse=True)
        if len(final) > self.max_candidates:
            final = final[: self.max_candidates]

        elapsed_ms = int((time.perf_counter() - t0) * 1000)

        # 可观测 trace
        if self.logging_cfg.get("save_trace", True):
            try:
                rewrites = rewrites or []
                hit_dist = {"bm25_only": 0, "vec_only": 0, "both": 0}
                for r in merged.values():
                    src = set(r.get("hit_sources") or [])
                    if src == {"bm25"}:
                        hit_dist["bm25_only"] += 1
                    elif src == {"vec"}:
                        hit_dist["vec_only"] += 1
                    elif src == {"bm25", "vec"}:
                        hit_dist["both"] += 1
                top_cands = [
                    {
                        "unit_id": c.unit_id,
                        "raw_id": c.raw_id,
                        "fusion_score": c.fusion_score,
                        "hit_sources": c.hit_sources,
                    }
                    for c in final[:5]
                ]
                self.db_store.save_retrieval_trace(
                    ts=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    query=query,
                    rewrites=rewrites,
                    filters={
                        "tags": filters.tags if filters else [],
                        "entities": filters.entities if filters else [],
                        "updated_after": filters.updated_after if filters else None,
                        "updated_before": filters.updated_before if filters else None,
                        "user_id": filters.user_id if filters else None,
                        "user_dept": filters.user_dept if filters else None,
                    },
                    bm25_hits=bm25_hits,
                    vec_hits=vec_hits,
                    merged_hits=merged_hits,
                    deduped_hits=deduped_hits,
                    candidates_returned=len(final),
                    hit_source_distribution=hit_dist,
                    top_candidates=top_cands,
                    elapsed_ms=elapsed_ms,
                    run_id=run_id,
                    user_id=user_id,
                    dept=dept,
                )
            except Exception as e:
                logger.warning(f"保存 retrieval_trace 失败: {e}")

        logger.info(
            f"HybridRecall: q='{query[:40]}', bm25={bm25_hits}, vec={vec_hits}, "
            f"merged={merged_hits}, deduped={deduped_hits}, returned={len(final)}, elapsed_ms={elapsed_ms}"
        )
        return final


