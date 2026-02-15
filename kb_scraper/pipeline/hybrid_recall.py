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
    """
    检索过滤器
    
    用于在检索过程中过滤知识单元，支持多种过滤条件：
    - tags: 标签过滤（OR 逻辑，匹配任一标签即可）
    - entities: 实体过滤（匹配实体名称）
    - updated_after/updated_before: 时间范围过滤
    - user_id/user_dept: 用户权限过滤（ACL）
    - raw_ids: 文档范围过滤（Graph-RAG 用于按文档 ID 收缩候选范围）
    """
    tags: List[str] = field(default_factory=list)
    entities: List[str] = field(default_factory=list)
    updated_after: Optional[str] = None
    updated_before: Optional[str] = None
    user_id: Optional[str] = None
    user_dept: Optional[str] = None
    raw_ids: Optional[List[str]] = None  # Graph-RAG 用于按 raw_id 收缩候选范围


@dataclass
class Candidate:
    """
    检索候选结果
    
    表示一个从知识库中检索到的候选知识单元，包含：
    - 基本信息：unit_id, raw_id, source_url, question, answer, evidence
    - 检索分数：bm25_score（关键词匹配分数）, vec_score（向量相似度分数）
    - 排名信息：bm25_rank, vec_rank（在各自检索结果中的排名）
    - 融合分数：fusion_score（BM25 和向量检索的加权融合分数）
    - 命中来源：hit_sources（["bm25"], ["vec"], 或 ["bm25", "vec"]）
    - 重排序信息：rerank_score, rerank_rank, final_score, final_rank（用于后续重排序步骤）
    """
    unit_id: str  # 知识单元 ID
    raw_id: str  # 原始文档 ID
    source_url: str  # 源文档 URL
    question: str  # 问题文本
    answer_summary: Optional[str] = None  # 答案摘要（前 200 字符）
    evidence: Optional[str] = None  # 证据文本（前 200 字符）
    updated_at: Optional[str] = None  # 更新时间
    tags: List[str] = field(default_factory=list)  # 标签列表
    entities: Optional[List[Dict[str, Any]]] = None  # 实体列表
    bm25_score: Optional[float] = None  # BM25 检索分数
    vec_score: Optional[float] = None  # 向量检索分数
    bm25_rank: Optional[int] = None  # BM25 检索排名
    vec_rank: Optional[int] = None  # 向量检索排名
    fusion_score: float = 0.0  # 融合分数（BM25 和向量检索的加权融合）
    hit_sources: List[str] = field(default_factory=list)  # 命中来源：["bm25"], ["vec"], 或 ["bm25", "vec"]
    debug: Dict[str, Any] = field(default_factory=dict)  # 调试信息（归一化分数等）
    # Step6 Rerank 相关字段（用于后续重排序步骤）
    rerank_score: Optional[float] = None  # 重排序分数
    rerank_rank: Optional[int] = None  # 重排序排名
    final_score: float = 0.0  # 最终分数（融合分数或重排序分数）
    final_rank: Optional[int] = None  # 最终排名


def _minmax_norm(vals: List[float]) -> List[float]:
    """
    Min-Max 归一化
    
    将分数归一化到 [0, 1] 区间：
    normalized = (value - min) / (max - min)
    
    如果所有值相同，返回全 1.0
    """
    if not vals:
        return []
    vmin = min(vals)
    vmax = max(vals)
    if math.isclose(vmax, vmin):
        return [1.0 for _ in vals]
    return [(v - vmin) / (vmax - vmin) for v in vals]


def _zscore_norm(vals: List[float]) -> List[float]:
    """
    Z-Score 归一化（标准化）
    
    将分数转换为标准正态分布：
    normalized = (value - mean) / std
    
    结果均值为 0，标准差为 1
    """
    if not vals:
        return []
    mean = sum(vals) / len(vals)
    var = sum((v - mean) ** 2 for v in vals) / max(1, len(vals))
    std = math.sqrt(var) if var > 0 else 1.0
    return [(v - mean) / std for v in vals]


def _rank_norm(vals: List[float]) -> List[float]:
    """
    排名归一化
    
    根据排名将分数映射到 (0, 1] 区间：
    - 排名第 1 的分数映射为 1.0
    - 排名第 2 的分数映射为 0.5
    - 排名第 3 的分数映射为 0.333...
    - 公式：normalized = 1 / rank
    
    这种方法不依赖原始分数的大小，只关注相对排名
    """
    if not vals:
        return []
    # 越大 rank 越前，映射到 (0,1]
    pairs = sorted(((v, i) for i, v in enumerate(vals)), reverse=True)
    ranks = [0.0] * len(vals)
    for r, (_, idx) in enumerate(pairs, start=1):
        ranks[idx] = 1.0 / r
    return ranks


class HybridRecallService:
    """
    Hybrid Recall 核心服务
    
    实现混合检索（Hybrid Retrieval）功能，结合 BM25 和向量检索两种方法：
    1. BM25 检索：基于关键词匹配的全文检索（适合精确匹配）
    2. 向量检索：基于语义相似度的检索（适合语义理解）
    3. 结果融合：将两路结果去重、归一化、加权融合
    
    工作流程：
    1. 对查询（及重写查询）并行执行 BM25 和向量检索
    2. 合并两路结果（按 unit_id/raw_id 去重）
    3. 归一化分数（minmax/zscore/rank）
    4. 加权融合（weighted_sum 或 RRF）
    5. 过滤和排序
    6. 返回 Top-K 候选结果
    """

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
        """
        初始化混合检索服务
        
        Args:
            hybrid_cfg: 混合检索配置（融合方法、权重、归一化方法等）
            bm25_cfg: BM25 检索配置（OpenSearch/Elasticsearch）
            milvus_cfg: Milvus 向量数据库配置
            embedding_cfg: Embedding 模型配置
            db_store: 数据库存储对象（用于回表补全数据）
            bm25_store: BM25 存储对象（可选，未提供则自动创建）
            vec_store: 向量存储对象（可选，未提供则自动创建）
            emb_client: Embedding 客户端（可选，未提供则自动创建）
        """
        self.cfg = hybrid_cfg or {}
        self.db_store = db_store

        # ========== 基础配置 ==========
        self.enabled = bool(self.cfg.get("enabled", True))  # 是否启用混合检索
        self.topk_bm25 = int(self.cfg.get("topk_bm25", 50))  # BM25 检索返回的 Top-K
        self.topk_vec = int(self.cfg.get("topk_vec", 50))  # 向量检索返回的 Top-K
        
        # ========== 融合配置 ==========
        fusion_cfg = self.cfg.get("fusion", {}) or {}
        self.fusion_method = fusion_cfg.get("method", "weighted_sum")  # 融合方法：weighted_sum 或 rrf
        self.w_bm25 = float(fusion_cfg.get("w_bm25", 0.55))  # BM25 权重（默认 55%）
        self.w_vec = float(fusion_cfg.get("w_vec", 0.45))  # 向量检索权重（默认 45%）
        self.norm_method = fusion_cfg.get("normalize", "minmax")  # 归一化方法：minmax, zscore, rank
        self.dedup_key = fusion_cfg.get("dedup_key", "unit_id")  # 去重键：unit_id 或 raw_id
        self.max_candidates = int(fusion_cfg.get("max_candidates", 120))  # 最终返回的最大候选数

        # ========== 查询重写配置 ==========
        self.use_rewrites = bool(self.cfg.get("use_rewrites", True))  # 是否使用查询重写
        self.max_rewrites_used = int(self.cfg.get("max_rewrites_used", 4))  # 最多使用的重写查询数
        self.logging_cfg = self.cfg.get("logging", {}) or {}  # 日志配置

        # ========== 初始化存储服务 ==========
        self.bm25_store = bm25_store or Bm25Store(bm25_cfg or {})
        self.vec_store = vec_store or MilvusVectorStore(milvus_cfg or {})

        # ========== 初始化 Embedding 客户端 ==========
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
        """
        归一化分数列表
        
        根据配置的归一化方法（minmax/zscore/rank）对分数进行归一化，
        使得 BM25 和向量检索的分数可以在同一尺度下进行融合。
        
        Args:
            vals: 原始分数列表
            
        Returns:
            归一化后的分数列表
        """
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
        """
        批量执行 BM25 检索
        
        对每个查询（包括原始查询和重写查询）执行 BM25 检索，
        并将结果按 unit_id/raw_id 聚合（如果同一个知识单元被多个查询命中，保留最高分）。
        
        Args:
            queries: 查询列表（原始查询 + 重写查询）
            filters: 检索过滤器（标签、时间范围、权限等）
            
        Returns:
            聚合结果字典，key 为 unit_id/raw_id，value 为检索结果信息
        """
        agg: Dict[str, Dict[str, Any]] = {}
        
        # ========== 提取过滤条件 ==========
        tag_filters = filters.tags if filters and filters.tags else None
        updated_range = None
        if filters and (filters.updated_after or filters.updated_before):
            updated_range = {"gte": filters.updated_after, "lte": filters.updated_before}
        raw_ids = filters.raw_ids if filters and filters.raw_ids else None

        # ========== 对每个查询执行 BM25 检索 ==========
        for q in queries:
            if not q.strip():
                continue
            
            # 构造 BM25 过滤条件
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

            # 执行 BM25 检索
            hits = self.bm25_store.search(query=q, topk=self.topk_bm25, filters=bm25_filters or None)
            
            # ========== 聚合结果 ==========
            for rank, h in enumerate(hits, start=1):
                unit_id = h.get("unit_id") or ""
                raw_id = h.get("raw_id") or ""
                if not unit_id and not raw_id:
                    continue
                key = unit_id or raw_id
                score = float(h.get("score") or 0.0)
                rec = agg.get(key)
                
                # 如果该知识单元未被命中，或当前分数更高，则更新记录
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
                        "best_query": q,  # 记录命中该知识单元的最佳查询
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
        """
        批量执行向量检索
        
        对每个查询（包括原始查询和重写查询）执行向量检索，
        并将结果按 unit_id/raw_id 聚合（如果同一个知识单元被多个查询命中，保留最高分）。
        
        Args:
            queries: 查询列表（原始查询 + 重写查询）
            filters: 检索过滤器（时间范围、权限等）
            
        Returns:
            聚合结果字典，key 为 unit_id/raw_id，value 为检索结果信息
        """
        agg: Dict[str, Dict[str, Any]] = {}

        if not queries:
            return agg
        
        # ========== 批量生成 Embedding ==========
        # 一次性 embed 所有查询，保持顺序，提高效率
        embeddings = self.emb_client.embed_texts(queries)
        if len(embeddings) != len(queries):
            logger.warning("embedding 数量与 queries 不一致，向量召回可能不完整")

        # ========== 构造 Milvus 过滤表达式 ==========
        # 注意：tags/实体过滤已在 BM25 阶段处理，这里只处理时间和 ACL 过滤
        expr_parts: List[str] = []
        if filters and filters.updated_after:
            expr_parts.append(f'updated_at >= "{filters.updated_after}"')
        if filters and filters.updated_before:
            expr_parts.append(f'updated_at <= "{filters.updated_before}"')
        if filters and filters.raw_ids:
            ids_str = ", ".join([f'"{i}"' for i in filters.raw_ids])
            expr_parts.append(f"raw_id in [{ids_str}]")
        # ACL 权限过滤（预留功能）
        if filters and filters.user_dept:
            expr_parts.append(f'"{filters.user_dept}" in acl_depts')
        if filters and filters.user_id:
            expr_parts.append(f'"{filters.user_id}" in acl_users')
        expr = " and ".join(expr_parts) if expr_parts else None

        # ========== 对每个查询执行向量检索 ==========
        for q, emb in zip(queries, embeddings):
            if not q.strip():
                continue
            try:
                # 执行向量检索
                results = self.vec_store.query(text=q, embedding=emb, topk=self.topk_vec, filter_expr=expr)
            except Exception as e:
                logger.error(f"Milvus search 失败: {e}")
                continue
            
            # ========== 聚合结果 ==========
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
                    
                    # 如果该知识单元未被命中，或当前分数更高，则更新记录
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
                            "best_query": q,  # 记录命中该知识单元的最佳查询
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
        """
        执行混合检索
        
        主要流程：
        1. 构造查询列表（原始查询 + 重写查询）
        2. 并行执行 BM25 和向量检索
        3. 合并两路结果（按 unit_id/raw_id 去重）
        4. 归一化分数并融合
        5. 过滤和排序
        6. 返回 Top-K 候选结果
        
        Args:
            query: 原始查询
            rewrites: 查询重写列表（可选）
            filters: 检索过滤器（可选）
            run_id: 运行 ID（用于追踪）
            user_id: 用户 ID（用于权限过滤）
            dept: 部门（用于权限过滤）
            
        Returns:
            候选结果列表（按融合分数排序）
        """
        if not self.enabled:
            return []
        base_q = (query or "").strip()
        if not base_q:
            return []

        t0 = time.perf_counter()

        # ========== 步骤 1: 构造查询列表 ==========
        # 包含原始查询和重写查询（用于扩展检索范围）
        queries: List[str] = [base_q]
        if self.use_rewrites and rewrites:
            for r in rewrites[: self.max_rewrites_used]:
                r = (r or "").strip()
                if r and r not in queries:
                    queries.append(r)

        # ========== 步骤 2: 双路召回 ==========
        # 并行执行 BM25 和向量检索（实际执行顺序取决于实现，但逻辑上是并行的）
        bm25_dict = self._bm25_search_batch(queries, filters)
        vec_dict = self._vec_search_batch(queries, filters)

        bm25_hits = len(bm25_dict)
        vec_hits = len(vec_dict)

        # ========== 步骤 3: 合并结果 ==========
        # 将两路结果按 unit_id/raw_id 合并（去重）
        merged: Dict[str, Dict[str, Any]] = {}
        
        # 先添加 BM25 结果
        for key, rec in bm25_dict.items():
            merged[key] = rec.copy()
        
        # 再合并向量检索结果
        for key, rec in vec_dict.items():
            if key in merged:
                # 如果该知识单元已被 BM25 命中，合并向量检索信息
                m = merged[key]
                # 合并向量检索分数和排名
                m["vec_score"] = rec.get("vec_score")
                m["vec_rank"] = rec.get("vec_rank")
                # 更新命中来源（标记为同时被两路检索命中）
                if "hit_sources" in m:
                    if "vec" not in m["hit_sources"]:
                        m["hit_sources"].append("vec")
                else:
                    m["hit_sources"] = ["bm25", "vec"]
                # 合并文本信息（优先使用更完整的信息）
                # question 优先使用 BM25 的（通常更准确），answer/evidence 优先使用 Milvus 的（通常更完整）
                if not m.get("question") and rec.get("question"):
                    m["question"] = rec["question"]
                if rec.get("answer"):
                    m["answer"] = rec["answer"]
                if rec.get("evidence"):
                    m["evidence"] = rec["evidence"]
                if not m.get("updated_at") and rec.get("updated_at"):
                    m["updated_at"] = rec["updated_at"]
            else:
                # 如果该知识单元只被向量检索命中，直接添加
                merged[key] = rec.copy()
        merged_hits = len(merged)

        # ========== 步骤 4: 分数归一化 + 融合 ==========
        # 提取原始分数
        bm25_scores = [float(v.get("bm25_score") or 0.0) for v in merged.values()]
        vec_scores = [float(v.get("vec_score") or 0.0) for v in merged.values()]
        
        # 归一化分数（使得 BM25 和向量检索的分数在同一尺度下）
        bm25_norm = self._normalize_scores(bm25_scores) if any(bm25_scores) else [0.0] * len(merged)
        vec_norm = self._normalize_scores(vec_scores) if any(vec_scores) else [0.0] * len(merged)

        # 融合分数
        for (key, rec), b_n, v_n in zip(merged.items(), bm25_norm, vec_norm):
            if self.fusion_method == "rrf":
                # Reciprocal Rank Fusion（倒数排名融合）
                # 不依赖原始分数，只基于排名进行融合
                k = 60  # RRF 参数（通常为 60）
                br = rec.get("bm25_rank") or 10**6  # BM25 排名（未命中则使用大值）
                vr = rec.get("vec_rank") or 10**6  # 向量检索排名（未命中则使用大值）
                fusion = 1.0 / (k + br) + 1.0 / (k + vr)
            else:
                # 加权求和（默认方法）
                # fusion = w_bm25 * normalized_bm25_score + w_vec * normalized_vec_score
                fusion = self.w_bm25 * b_n + self.w_vec * v_n
            rec["fusion_score"] = fusion
            rec.setdefault("debug", {})
            rec["debug"]["bm25_norm"] = b_n  # 保存归一化后的分数（用于调试）
            rec["debug"]["vec_norm"] = v_n

        # ========== 步骤 5: 过滤和构建候选结果 ==========
        flt_cfg = self.cfg.get("filters", {}) or {}
        enable_filter = bool(flt_cfg.get("enable", True))  # 是否启用过滤
        final: List[Candidate] = []
        deduped_hits = 0

        # 提取过滤条件（filters 参数优先于配置）
        filter_tags = (filters.tags if filters and filters.tags else flt_cfg.get("tags") or []) or []
        filter_entities = (filters.entities if filters and filters.entities else flt_cfg.get("entities") or []) or []
        filter_tags_l = [t.lower() for t in filter_tags]  # 转换为小写（用于不区分大小写匹配）
        filter_entities_l = [e.lower() for e in filter_entities]

        # 遍历合并后的结果，构建候选对象
        for rec in merged.values():
            unit_id = rec.get("unit_id") or ""
            raw_id = rec.get("raw_id") or ""
            if not unit_id and not raw_id:
                continue
            deduped_hits += 1

            # ========== 回表补全数据 ==========
            # 如果检索结果中缺少某些字段，从数据库回表补全
            answer = rec.get("answer") or rec.get("answer_summary") or ""
            evidence = rec.get("evidence") or ""
            tags = rec.get("tags") or []
            entities = None
            updated_at = rec.get("updated_at")

            if not answer or not evidence or not updated_at:
                try:
                    ku = self.db_store.get_unit(unit_id) if unit_id else None
                    if ku:
                        # 补全缺失的字段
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

            # ========== 应用过滤 ==========
            passed = True
            if enable_filter:
                # tags OR 过滤：候选知识单元只要包含任一指定标签即可通过
                if filter_tags_l:
                    cand_tags_l = [str(t).lower() for t in tags]
                    if not any(t in cand_tags_l for t in filter_tags_l):
                        passed = False
                
                # entities 过滤：候选知识单元必须包含指定实体
                if passed and filter_entities_l and entities:
                    cand_ent_names = [str(e.get("name", "")).lower() for e in entities]
                    if not any(e in cand_ent_names for e in filter_entities_l):
                        passed = False
                
                # 时间范围过滤（二次保护，确保时间过滤生效）
                if passed and (filters and (filters.updated_after or filters.updated_before)) and updated_at:
                    ua = filters.updated_after
                    ub = filters.updated_before
                    if ua and updated_at < ua:
                        passed = False
                    if ub and updated_at > ub:
                        passed = False

            if not passed:
                continue

            # ========== 构建 Candidate 对象 ==========
            c = Candidate(
                unit_id=unit_id or raw_id,
                raw_id=raw_id or unit_id,
                source_url=rec.get("source_url") or "",
                question=rec.get("question") or "",
                answer_summary=(answer or "")[:200],  # 截断到 200 字符
                evidence=(evidence or "")[:200],
                updated_at=updated_at,
                tags=tags or [],
                entities=entities,
                bm25_score=rec.get("bm25_score"),
                vec_score=rec.get("vec_score"),
                bm25_rank=rec.get("bm25_rank"),
                vec_rank=rec.get("vec_rank"),
                fusion_score=float(rec.get("fusion_score") or 0.0),
                hit_sources=list(set(rec.get("hit_sources") or [])),  # 去重
                debug=rec.get("debug") or {},
            )
            final.append(c)

        # ========== 步骤 6: 排序和截断 ==========
        # 按融合分数降序排序
        final.sort(key=lambda x: x.fusion_score, reverse=True)
        # 截断到最大候选数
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


