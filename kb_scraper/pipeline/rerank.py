"""Reranker 重排服务（Step6）

对 Hybrid Recall 返回的 candidates 进行重排，支持 HTTP / local / none 三种后端。
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import requests

from .hybrid_recall import Candidate
from ..store.database import DatabaseStore

logger = logging.getLogger(__name__)


@dataclass
class RerankRequest:
    query: str
    candidates: List[Candidate]
    topn: int


@dataclass
class RerankResult:
    query: str
    reranked: List[Candidate]
    dropped: List[Dict[str, Any]] = field(default_factory=list)
    debug: Dict[str, Any] = field(default_factory=dict)


def _softmax(vals: List[float], temperature: float = 1.0) -> List[float]:
    if not vals:
        return []
    if temperature <= 0:
        temperature = 1.0
    mx = max(vals)
    exps = [math.exp((v - mx) / temperature) for v in vals]
    s = sum(exps)
    if s <= 0:
        return [0.0 for _ in vals]
    return [v / s for v in exps]


def _minmax(vals: List[float]) -> List[float]:
    if not vals:
        return []
    vmin = min(vals)
    vmax = max(vals)
    if math.isclose(vmax, vmin):
        return [1.0 for _ in vals]
    return [(v - vmin) / (vmax - vmin) for v in vals]


class HttpRerankerClient:
    """HTTP Reranker 客户端（OpenAI 兼容风格）。"""

    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.base_url = cfg.get("base_url", "").rstrip("/")
        self.path = cfg.get("path", "/v1/rerank")
        self.model = cfg.get("model", "")
        self.api_key = cfg.get("api_key", "")
        self.timeout = int(cfg.get("timeout", 20))
        self.max_retries = int(cfg.get("max_retries", 2))

    def rerank(self, query: str, docs: List[str]) -> List[float]:
        if not docs:
            return []
        url = f"{self.base_url}{self.path}"
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload: Dict[str, Any] = {
            "model": self.model,
            "query": query,
            "documents": docs,
        }

        for attempt in range(self.max_retries + 1):
            try:
                resp = requests.post(url, json=payload, headers=headers, timeout=self.timeout)
                if resp.status_code >= 500 or resp.status_code == 429:
                    # 重试
                    raise RuntimeError(f"rerank http {resp.status_code}")
                resp.raise_for_status()
                data = resp.json()
                # 优先支持 {"scores":[...]}，兼容部分服务 {"results":[{"score":..},...]}
                if isinstance(data, dict) and "scores" in data:
                    scores = data["scores"]
                elif isinstance(data, dict) and "results" in data:
                    scores = [r.get("score", 0.0) for r in data.get("results", [])]
                else:
                    logger.warning("rerank 响应缺少 scores/results 字段，回退全 0")
                    scores = [0.0 for _ in docs]
                if len(scores) != len(docs):
                    logger.warning("rerank scores 数量与 docs 不一致，截断对齐")
                    scores = list(scores)[: len(docs)]
                    if len(scores) < len(docs):
                        scores.extend([0.0] * (len(docs) - len(scores)))
                return [float(s) for s in scores]
            except Exception as e:
                if attempt >= self.max_retries:
                    logger.error(f"HTTP rerank 调用失败（已达最大重试次数）: {e}")
                    return [0.0 for _ in docs]
                # 指数退避
                sleep_s = min(2 ** attempt, 10)
                logger.warning(f"HTTP rerank 调用失败，{sleep_s}s 后重试: {e}")
                time.sleep(sleep_s)

        return [0.0 for _ in docs]


class LocalReranker:
    """本地 Reranker 占位实现。"""

    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.model_name = cfg.get("model_name", "")

    def rerank(self, query: str, docs: List[str]) -> List[float]:
        raise RuntimeError(
            "本地 Reranker 尚未实现。请配置 reranker.provider='http' 或安装本地模型 "
            "(例如 sentence-transformers / FlagEmbedding) 后再启用。"
        )


class RerankerService:
    """Reranker 重排核心服务。"""

    def __init__(self, cfg: Dict[str, Any], db_store: DatabaseStore) -> None:
        self.cfg = cfg or {}
        self.db_store = db_store

        self.enabled = bool(self.cfg.get("enabled", True))
        self.provider = self.cfg.get("provider", "http")
        self.topn_default = int(self.cfg.get("topn", 10))
        self.input_topk = int(self.cfg.get("input_topk", 80))
        self.timeout = int(self.cfg.get("timeout", 20))
        self.max_retries = int(self.cfg.get("max_retries", 2))
        self.batch_size = int(self.cfg.get("batch_size", 32))

        self.trunc_cfg = self.cfg.get("truncate", {}) or {}
        self.max_q_chars = int(self.trunc_cfg.get("max_question_chars", 120))
        self.max_a_chars = int(self.trunc_cfg.get("max_answer_chars", 800))
        self.max_e_chars = int(self.trunc_cfg.get("max_evidence_chars", 600))
        self.prefer_evidence = bool(self.trunc_cfg.get("prefer_evidence", True))

        self.scoring_cfg = self.cfg.get("scoring", {}) or {}
        self.score_normalize = self.scoring_cfg.get("normalize", "softmax")
        self.temperature = float(self.scoring_cfg.get("temperature", 1.0))
        # 融合权重，未暴露在配置中时默认 0.7
        self.alpha = float(self.scoring_cfg.get("alpha", 0.7))

        self.guard_cfg = self.cfg.get("guards", {}) or {}
        self.drop_empty_payload = bool(self.guard_cfg.get("drop_empty_payload", True))
        self.penalize_low_quality = bool(self.guard_cfg.get("penalize_low_quality", True))
        self.low_quality_threshold = float(self.guard_cfg.get("low_quality_threshold", 80))
        self.low_quality_penalty = float(self.guard_cfg.get("low_quality_penalty", 0.15))

        self.logging_cfg = self.cfg.get("logging", {}) or {}

        http_cfg = dict(self.cfg.get("http", {}) or {})
        http_cfg.setdefault("timeout", self.timeout)
        http_cfg.setdefault("max_retries", self.max_retries)

        if self.provider == "http":
            self.client = HttpRerankerClient(http_cfg)
        elif self.provider == "local":
            self.client = LocalReranker(self.cfg.get("local", {}) or {})
        else:
            self.client = None  # type: ignore[assignment]

    def _build_doc(self, cand: Candidate) -> Tuple[str, bool]:
        """构造用于 rerank 的文档文本，返回 (text, is_empty_payload)。"""
        q = (cand.question or "").strip()
        q = q.replace("\n", " ")
        if len(q) > self.max_q_chars:
            q = q[: self.max_q_chars]

        answer = (cand.answer_summary or "").strip()
        evidence = (cand.evidence or "").strip()

        chosen = ""
        if self.prefer_evidence and evidence:
            chosen = evidence[: self.max_e_chars]
        elif not self.prefer_evidence and answer:
            chosen = answer[: self.max_a_chars]
        elif evidence:
            chosen = evidence[: self.max_e_chars]
        elif answer:
            chosen = answer[: self.max_a_chars]

        is_empty = len(chosen.strip()) == 0
        text = f"候选问题: {q}\n证据: {chosen}\n"
        return text, is_empty

    def _normalize_scores(self, scores: List[float]) -> List[float]:
        if not scores:
            return []
        if self.score_normalize == "none":
            return scores
        if self.score_normalize == "minmax":
            return _minmax(scores)
        # 默认 softmax
        return _softmax(scores, temperature=self.temperature)

    def _load_quality_scores(self, unit_ids: List[str]) -> Dict[str, float]:
        """从 knowledge_units 中加载 quality_score（如存在）。"""
        if not unit_ids:
            return {}
        try:
            conn = self.db_store._get_conn()
            cursor = conn.cursor()
            # 简单 IN 查询，unit_ids 数量有限（<= input_topk）
            placeholders = ",".join("?" for _ in unit_ids)
            cursor.execute(
                f"SELECT unit_id, quality_score FROM knowledge_units WHERE unit_id IN ({placeholders})",
                unit_ids,
            )
            rows = cursor.fetchall()
            conn.close()
            qs: Dict[str, float] = {}
            for uid, score in rows:
                if score is not None:
                    qs[str(uid)] = float(score)
            return qs
        except Exception as e:
            logger.warning(f"加载 quality_score 失败，将不进行低质惩罚: {e}")
            return {}

    def rerank(self, query: str, candidates: List[Candidate], topn: Optional[int] = None) -> RerankResult:
        if not self.enabled or self.provider == "none":
            # 直接按 fusion_score 返回前 topn，并补 final_score/final_rank
            cands = sorted(candidates, key=lambda x: x.fusion_score, reverse=True)
            n = int(topn or self.topn_default)
            for idx, c in enumerate(cands, start=1):
                c.final_score = float(c.fusion_score)
                c.final_rank = idx
            return RerankResult(query=query, reranked=cands[:n])

        if not candidates:
            return RerankResult(query=query, reranked=[])

        t0 = time.perf_counter()

        # 1) input_topk
        sorted_cands = sorted(candidates, key=lambda x: x.fusion_score, reverse=True)
        before_top = sorted_cands[: min(len(sorted_cands), 5)]
        working = sorted_cands[: min(len(sorted_cands), self.input_topk)]

        # 2) 文本拼接 & Guard 过滤
        docs: List[str] = []
        kept_indices: List[int] = []
        dropped: List[Dict[str, Any]] = []

        for idx, cand in enumerate(working):
            doc, is_empty = self._build_doc(cand)
            if is_empty and self.drop_empty_payload:
                dropped.append(
                    {
                        "unit_id": cand.unit_id,
                        "raw_id": cand.raw_id,
                        "reason": "empty_payload",
                    }
                )
                continue
            docs.append(doc)
            kept_indices.append(idx)

        # 仅保留有有效 payload 的候选进入重排
        working_kept = [working[i] for i in kept_indices]

        if not docs or self.client is None:
            # 无合法文档或未配置 client，则直接返回空（所有候选被丢弃或无法重排）
            return RerankResult(query=query, reranked=[], dropped=dropped)

        # 3) 调用 reranker 后端（分批）
        scores: List[float] = [0.0 for _ in kept_indices]
        batch_count = 0
        for start in range(0, len(docs), self.batch_size):
            end = start + self.batch_size
            batch_docs = docs[start:end]
            batch_scores = self.client.rerank(query, batch_docs)
            scores[start:end] = batch_scores[: len(batch_docs)]
            batch_count += 1

        # 4) 分数归一化
        scores_norm = self._normalize_scores(scores)

        # 5) final_score 融合：alpha * rerank + (1-alpha) * fusion_norm
        fusion_scores = [float(c.fusion_score) for c in working_kept]
        fusion_norm = _minmax(fusion_scores) if any(fusion_scores) else [0.0 for _ in fusion_scores]

        # 加载 quality_score 用于低质惩罚
        quality_scores: Dict[str, float] = {}
        if self.penalize_low_quality:
            unit_ids = [c.unit_id for c in working_kept]
            quality_scores = self._load_quality_scores(unit_ids)

        finals: List[float] = []
        for idx_in_list, c in enumerate(working_kept):
            rs = scores_norm[idx_in_list]
            fs = fusion_norm[idx_in_list]
            final = self.alpha * rs + (1.0 - self.alpha) * fs

            uid = c.unit_id
            q_score = quality_scores.get(uid)
            if q_score is not None and q_score < self.low_quality_threshold:
                final *= (1.0 - self.low_quality_penalty)
                c.debug.setdefault("rerank", {})
                c.debug["rerank"]["low_quality_penalized"] = True
                c.debug["rerank"]["quality_score"] = q_score

            c.rerank_score = float(scores[idx_in_list])
            c.final_score = float(final)
            finals.append(final)

        # 6) 排序 & TopN
        all_candidates = sorted(working_kept, key=lambda x: x.final_score, reverse=True)
        for rank, c in enumerate(all_candidates, start=1):
            c.final_rank = rank
        n_out = int(topn or self.topn_default)
        reranked_top = all_candidates[:n_out]

        elapsed_ms = int((time.perf_counter() - t0) * 1000)

        # 7) trace & debug
        score_stats = {
            "min": float(min(finals)) if finals else 0.0,
            "max": float(max(finals)) if finals else 0.0,
            "avg": float(sum(finals) / len(finals)) if finals else 0.0,
        }
        top_before = [
            {"unit_id": c.unit_id, "fusion_score": float(c.fusion_score), "question": c.question[:80]}
            for c in before_top
        ]
        top_after = [
            {
                "unit_id": c.unit_id,
                "final_score": float(c.final_score),
                "rerank_score": float(c.rerank_score or 0.0),
                "question": c.question[:80],
            }
            for c in reranked_top[:5]
        ]
        before_top1 = before_top[0].unit_id if before_top else None
        after_top1 = reranked_top[0].unit_id if reranked_top else None
        delta_top1 = {
            "before": before_top1,
            "after": after_top1,
            "changed": before_top1 != after_top1,
        }

        if self.logging_cfg.get("save_trace", True):
            try:
                self.db_store.save_rerank_trace(
                    ts=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    query=query,
                    input_topk=len(working),
                    topn=n_out,
                    provider=self.provider,
                    elapsed_ms=elapsed_ms,
                    dropped_count=len(dropped),
                    score_stats=score_stats,
                    top_before=top_before,
                    top_after=top_after,
                    delta_top1=delta_top1,
                    run_id=None,
                    user_id=None,
                    dept=None,
                )
            except Exception as e:
                logger.warning(f"保存 rerank_trace 失败: {e}")

        debug = {
            "elapsed_ms": elapsed_ms,
            "batch_count": batch_count,
            "scores_raw": scores,
            "scores_norm": scores_norm,
            "fusion_norm": fusion_norm,
            "score_stats": score_stats,
        }

        logger.info(
            f"Rerank: q='{query[:40]}', input_topk={len(working)}, out_topn={len(reranked_top)}, "
            f"elapsed_ms={elapsed_ms}, dropped={len(dropped)}"
        )

        return RerankResult(query=query, reranked=reranked_top, dropped=dropped, debug=debug)


