"""Reranker 重排服务（Step6）

对 Hybrid Recall 返回的 candidates 进行重排，支持 HTTP / local / none 三种后端。

主要功能：
1. 对混合检索返回的候选结果进行精排（基于查询-文档相关性）
2. 支持多种后端：HTTP API、本地模型、或直接跳过（使用融合分数）
3. 分数归一化和融合（rerank 分数 + fusion 分数）
4. 质量惩罚（对低质量知识单元进行降权）
5. 文本截断和过滤（处理过长文本、空内容等）

工作流程：
1. 输入 Top-K 候选（基于 fusion_score 排序）
2. 构建文档文本（question + answer/evidence）
3. 调用 Reranker 后端获取相关性分数
4. 分数归一化（softmax/minmax）
5. 融合分数（alpha * rerank_score + (1-alpha) * fusion_score）
6. 质量惩罚（对低质量知识单元降权）
7. 排序并返回 Top-N 结果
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
    """
    重排序请求
    
    包含需要重排序的查询和候选结果列表
    """
    query: str  # 用户查询
    candidates: List[Candidate]  # 候选结果列表（来自 Hybrid Recall）
    topn: int  # 返回的 Top-N 数量


@dataclass
class RerankResult:
    """
    重排序结果
    
    包含重排序后的候选列表、被丢弃的候选（及原因）、调试信息
    """
    query: str  # 用户查询
    reranked: List[Candidate]  # 重排序后的候选结果列表（按 final_score 排序）
    dropped: List[Dict[str, Any]] = field(default_factory=list)  # 被丢弃的候选（原因：empty_payload 等）
    debug: Dict[str, Any] = field(default_factory=dict)  # 调试信息（分数统计、耗时等）


def _softmax(vals: List[float], temperature: float = 1.0) -> List[float]:
    """
    Softmax 归一化
    
    将分数转换为概率分布（所有值之和为 1），适用于需要概率解释的场景。
    使用温度参数控制分布的平滑程度：
    - temperature = 1.0：标准 softmax
    - temperature > 1.0：分布更平滑（差异缩小）
    - temperature < 1.0：分布更尖锐（差异放大）
    
    公式：softmax(x_i) = exp((x_i - max) / T) / sum(exp((x_j - max) / T))
    
    Args:
        vals: 原始分数列表
        temperature: 温度参数（默认 1.0）
        
    Returns:
        归一化后的概率分布列表（和为 1.0）
    """
    if not vals:
        return []
    if temperature <= 0:
        temperature = 1.0
    mx = max(vals)  # 减去最大值避免数值溢出
    exps = [math.exp((v - mx) / temperature) for v in vals]
    s = sum(exps)
    if s <= 0:
        return [0.0 for _ in vals]
    return [v / s for v in exps]


def _minmax(vals: List[float]) -> List[float]:
    """
    Min-Max 归一化
    
    将分数归一化到 [0, 1] 区间：
    normalized = (value - min) / (max - min)
    
    如果所有值相同，返回全 1.0
    
    Args:
        vals: 原始分数列表
        
    Returns:
        归一化后的分数列表（范围 [0, 1]）
    """
    if not vals:
        return []
    vmin = min(vals)
    vmax = max(vals)
    if math.isclose(vmax, vmin):
        return [1.0 for _ in vals]
    return [(v - vmin) / (vmax - vmin) for v in vals]


class HttpRerankerClient:
    """
    HTTP Reranker 客户端（OpenAI 兼容风格）
    
    通过 HTTP API 调用外部 Reranker 服务，支持 OpenAI 兼容的 API 格式。
    支持自动重试（指数退避）和多种响应格式。
    """

    def __init__(self, cfg: Dict[str, Any]) -> None:
        """
        初始化 HTTP Reranker 客户端
        
        Args:
            cfg: 配置字典，包含 base_url, path, model, api_key, timeout, max_retries
        """
        self.base_url = cfg.get("base_url", "").rstrip("/")  # API 基础 URL（去除尾部斜杠）
        self.path = cfg.get("path", "/v1/rerank")  # API 路径
        self.model = cfg.get("model", "")  # Reranker 模型名称
        self.api_key = cfg.get("api_key", "")  # API 密钥
        self.timeout = int(cfg.get("timeout", 20))  # 请求超时时间（秒）
        self.max_retries = int(cfg.get("max_retries", 2))  # 最大重试次数

    def rerank(self, query: str, docs: List[str]) -> List[float]:
        """
        调用 HTTP Reranker API 进行重排序
        
        Args:
            query: 用户查询
            docs: 文档列表（需要重排序的文档文本）
            
        Returns:
            相关性分数列表（与 docs 一一对应）
        """
        if not docs:
            return []
        
        url = f"{self.base_url}{self.path}"
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        # 构造请求体（OpenAI 兼容格式）
        payload: Dict[str, Any] = {
            "model": self.model,
            "query": query,
            "documents": docs,
        }

        # 重试逻辑（指数退避）
        for attempt in range(self.max_retries + 1):
            try:
                resp = requests.post(url, json=payload, headers=headers, timeout=self.timeout)
                
                # 服务器错误（5xx）或限流（429）时重试
                if resp.status_code >= 500 or resp.status_code == 429:
                    error_text = resp.text[:500] if resp.text else "无响应内容"
                    raise RuntimeError(f"rerank http {resp.status_code}: {error_text}")
                
                # 检查 HTTP 错误状态
                if not resp.ok:
                    error_text = resp.text[:500] if resp.text else "无响应内容"
                    logger.warning(f"Rerank API 返回错误状态 {resp.status_code}: {error_text}")
                
                resp.raise_for_status()
                data = resp.json()
                
                # 调试日志：记录响应状态（仅在失败时详细记录）
                if attempt == 0:  # 只在第一次尝试时记录
                    logger.debug(f"Rerank API 响应状态: {resp.status_code}, 响应键: {list(data.keys()) if isinstance(data, dict) else 'not_dict'}")
                
                # 解析响应（支持多种格式）
                scores = None
                
                # 格式1: {"scores":[...]} - OpenAI 兼容格式
                if isinstance(data, dict) and "scores" in data:
                    scores = data["scores"]
                # 格式2: {"results":[{"score":..},...]} - 标准格式
                elif isinstance(data, dict) and "results" in data:
                    results = data["results"]
                    # 支持 {"results": [{"score": 0.95}, ...]} 格式
                    if results and isinstance(results[0], dict) and "score" in results[0]:
                        scores = [r.get("score", 0.0) for r in results]
                    # 支持 DashScope 格式: {"results": [{"index": 0, "relevance_score": 0.95}, ...]}
                    elif results and isinstance(results[0], dict) and "relevance_score" in results[0]:
                        # 按 index 排序，确保顺序正确
                        sorted_results = sorted(results, key=lambda x: x.get("index", 0))
                        scores = [r.get("relevance_score", 0.0) for r in sorted_results]
                # 格式3: {"data":[{"score":..},...]} - DashScope 备用格式
                elif isinstance(data, dict) and "data" in data:
                    data_list = data["data"]
                    if data_list and isinstance(data_list[0], dict):
                        # 支持 {"data": [{"index": 0, "score": 0.95}, ...]} 格式
                        if "score" in data_list[0]:
                            sorted_data = sorted(data_list, key=lambda x: x.get("index", 0))
                            scores = [d.get("score", 0.0) for d in sorted_data]
                        elif "relevance_score" in data_list[0]:
                            sorted_data = sorted(data_list, key=lambda x: x.get("index", 0))
                            scores = [d.get("relevance_score", 0.0) for d in sorted_data]
                
                if scores is None:
                    logger.warning(f"rerank 响应格式不支持，响应内容: {str(data)[:500]}，回退全 0")
                    scores = [0.0 for _ in docs]
                
                # 确保分数数量与文档数量一致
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
                # 指数退避：1s, 2s, 4s, ...（最多 10s）
                sleep_s = min(2 ** attempt, 10)
                logger.warning(f"HTTP rerank 调用失败，{sleep_s}s 后重试: {e}")
                time.sleep(sleep_s)

        return [0.0 for _ in docs]


class LocalReranker:
    """
    本地 Reranker 占位实现
    
    预留接口，用于未来支持本地模型（如 sentence-transformers、FlagEmbedding 等）。
    当前版本未实现，会抛出异常提示用户使用 HTTP 后端。
    """

    def __init__(self, cfg: Dict[str, Any]) -> None:
        """
        初始化本地 Reranker（占位）
        
        Args:
            cfg: 配置字典，包含 model_name 等
        """
        self.model_name = cfg.get("model_name", "")

    def rerank(self, query: str, docs: List[str]) -> List[float]:
        """
        本地重排序（未实现）
        
        抛出异常提示用户使用 HTTP 后端或安装本地模型。
        """
        raise RuntimeError(
            "本地 Reranker 尚未实现。请配置 reranker.provider='http' 或安装本地模型 "
            "(例如 sentence-transformers / FlagEmbedding) 后再启用。"
        )


class RerankerService:
    """
    Reranker 重排核心服务
    
    对混合检索返回的候选结果进行精排，主要功能：
    1. 调用 Reranker 后端（HTTP/local/none）获取查询-文档相关性分数
    2. 分数归一化和融合（rerank 分数 + fusion 分数）
    3. 质量惩罚（对低质量知识单元降权）
    4. 文本截断和过滤（处理过长文本、空内容等）
    """

    def __init__(self, cfg: Dict[str, Any], db_store: DatabaseStore) -> None:
        """
        初始化 Reranker 服务
        
        Args:
            cfg: 配置字典（reranker 相关配置）
            db_store: 数据库存储对象（用于加载质量分数）
        """
        self.cfg = cfg or {}
        self.db_store = db_store

        # ========== 基础配置 ==========
        self.enabled = bool(self.cfg.get("enabled", True))  # 是否启用重排序
        self.provider = self.cfg.get("provider", "http")  # 后端类型：http/local/none
        self.topn_default = int(self.cfg.get("topn", 10))  # 默认返回的 Top-N 数量
        self.input_topk = int(self.cfg.get("input_topk", 80))  # 输入到 Reranker 的最大候选数
        self.timeout = int(self.cfg.get("timeout", 20))  # 请求超时时间（秒）
        self.max_retries = int(self.cfg.get("max_retries", 2))  # 最大重试次数
        self.batch_size = int(self.cfg.get("batch_size", 32))  # 批处理大小

        # ========== 文本截断配置 ==========
        self.trunc_cfg = self.cfg.get("truncate", {}) or {}
        self.max_q_chars = int(self.trunc_cfg.get("max_question_chars", 120))  # 问题最大字符数
        self.max_a_chars = int(self.trunc_cfg.get("max_answer_chars", 800))  # 答案最大字符数
        self.max_e_chars = int(self.trunc_cfg.get("max_evidence_chars", 600))  # 证据最大字符数
        self.prefer_evidence = bool(self.trunc_cfg.get("prefer_evidence", True))  # 优先使用 evidence 而非 answer

        # ========== 分数计算配置 ==========
        self.scoring_cfg = self.cfg.get("scoring", {}) or {}
        self.score_normalize = self.scoring_cfg.get("normalize", "softmax")  # 归一化方法：softmax/minmax/none
        self.temperature = float(self.scoring_cfg.get("temperature", 1.0))  # Softmax 温度参数
        # 融合权重：alpha * rerank_score + (1-alpha) * fusion_score
        self.alpha = float(self.scoring_cfg.get("alpha", 0.7))  # 默认 0.7（更信任 rerank 分数）

        # ========== 保护机制配置 ==========
        self.guard_cfg = self.cfg.get("guards", {}) or {}
        self.drop_empty_payload = bool(self.guard_cfg.get("drop_empty_payload", True))  # 是否丢弃空内容
        self.penalize_low_quality = bool(self.guard_cfg.get("penalize_low_quality", True))  # 是否对低质量降权
        self.low_quality_threshold = float(self.guard_cfg.get("low_quality_threshold", 80))  # 低质量阈值
        self.low_quality_penalty = float(self.guard_cfg.get("low_quality_penalty", 0.15))  # 低质量惩罚系数（15%）

        self.logging_cfg = self.cfg.get("logging", {}) or {}

        # ========== 初始化后端客户端 ==========
        http_cfg = dict(self.cfg.get("http", {}) or {})
        http_cfg.setdefault("timeout", self.timeout)
        http_cfg.setdefault("max_retries", self.max_retries)

        if self.provider == "http":
            self.client = HttpRerankerClient(http_cfg)
        elif self.provider == "local":
            self.client = LocalReranker(self.cfg.get("local", {}) or {})
        else:
            self.client = None  # type: ignore[assignment]  # provider="none" 时不使用客户端

    def _build_doc(self, cand: Candidate) -> Tuple[str, bool]:
        """
        构造用于 rerank 的文档文本
        
        将候选知识单元转换为 Reranker 可处理的文本格式：
        - 包含问题（question）和答案/证据（answer/evidence）
        - 对文本进行截断和清理
        - 根据配置选择优先使用 evidence 或 answer
        
        Args:
            cand: 候选知识单元
            
        Returns:
            (text, is_empty_payload) 元组：
            - text: 构造的文档文本
            - is_empty_payload: 是否为空内容（无有效文本）
        """
        # 处理问题文本
        q = (cand.question or "").strip()
        q = q.replace("\n", " ")  # 替换换行符为空格
        if len(q) > self.max_q_chars:
            q = q[: self.max_q_chars]  # 截断到最大长度

        # 处理答案和证据文本
        answer = (cand.answer_summary or "").strip()
        evidence = (cand.evidence or "").strip()

        # 根据配置选择使用 evidence 或 answer
        chosen = ""
        if self.prefer_evidence and evidence:
            # 优先使用 evidence（更准确）
            chosen = evidence[: self.max_e_chars]
        elif not self.prefer_evidence and answer:
            # 优先使用 answer
            chosen = answer[: self.max_a_chars]
        elif evidence:
            # 如果 answer 不可用，使用 evidence
            chosen = evidence[: self.max_e_chars]
        elif answer:
            # 如果 evidence 不可用，使用 answer
            chosen = answer[: self.max_a_chars]

        # 检查是否为空内容
        is_empty = len(chosen.strip()) == 0
        
        # 构造最终文本（格式：候选问题 + 证据）
        text = f"候选问题: {q}\n证据: {chosen}\n"
        return text, is_empty

    def _normalize_scores(self, scores: List[float]) -> List[float]:
        """
        归一化分数列表
        
        根据配置的归一化方法（softmax/minmax/none）对分数进行归一化。
        
        Args:
            scores: 原始分数列表
            
        Returns:
            归一化后的分数列表
        """
        if not scores:
            return []
        if self.score_normalize == "none":
            return scores  # 不归一化
        if self.score_normalize == "minmax":
            return _minmax(scores)  # Min-Max 归一化
        # 默认使用 softmax
        return _softmax(scores, temperature=self.temperature)

    def _load_quality_scores(self, unit_ids: List[str]) -> Dict[str, float]:
        """
        从数据库加载质量分数
        
        用于质量惩罚：对低质量的知识单元进行降权。
        
        Args:
            unit_ids: 知识单元 ID 列表
            
        Returns:
            质量分数字典，key 为 unit_id，value 为 quality_score
        """
        if not unit_ids:
            return {}
        try:
            conn = self.db_store._get_conn()
            cursor = conn.cursor()
            # 批量查询质量分数（unit_ids 数量有限，<= input_topk）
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
        """
        执行重排序
        
        主要流程：
        1. 输入 Top-K 候选（基于 fusion_score 排序）
        2. 构建文档文本（question + answer/evidence）
        3. 调用 Reranker 后端获取相关性分数
        4. 分数归一化（softmax/minmax）
        5. 融合分数（alpha * rerank_score + (1-alpha) * fusion_score）
        6. 质量惩罚（对低质量知识单元降权）
        7. 排序并返回 Top-N 结果
        
        Args:
            query: 用户查询
            candidates: 候选结果列表（来自 Hybrid Recall）
            topn: 返回的 Top-N 数量（可选，默认使用配置值）
            
        Returns:
            RerankResult: 重排序结果（包含重排序后的候选、被丢弃的候选、调试信息）
        """
        # ========== 快速路径：未启用或 provider="none" ==========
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

        # ========== 步骤 1: 输入 Top-K ==========
        # 按 fusion_score 排序，取前 input_topk 个候选进行重排序
        sorted_cands = sorted(candidates, key=lambda x: x.fusion_score, reverse=True)
        before_top = sorted_cands[: min(len(sorted_cands), 5)]  # 记录重排序前的 Top-5（用于对比）
        working = sorted_cands[: min(len(sorted_cands), self.input_topk)]  # 实际参与重排序的候选

        # ========== 步骤 2: 文本拼接 & Guard 过滤 ==========
        docs: List[str] = []  # 用于 Reranker 的文档文本列表
        kept_indices: List[int] = []  # 保留的候选索引
        dropped: List[Dict[str, Any]] = []  # 被丢弃的候选（及原因）

        for idx, cand in enumerate(working):
            doc, is_empty = self._build_doc(cand)
            # 如果内容为空且配置了丢弃空内容，则跳过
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

        # ========== 步骤 3: 调用 reranker 后端（分批） ==========
        scores: List[float] = [0.0 for _ in kept_indices]  # Reranker 返回的相关性分数
        batch_count = 0
        rerank_failed = False  # 标记 rerank 是否失败
        
        # 分批处理（避免单次请求过大）
        for start in range(0, len(docs), self.batch_size):
            end = start + self.batch_size
            batch_docs = docs[start:end]
            batch_scores = self.client.rerank(query, batch_docs)
            
            # 检测 rerank 是否失败（全 0 分数通常表示失败）
            if all(s == 0.0 for s in batch_scores) and len(batch_scores) > 0:
                rerank_failed = True
                logger.warning(f"Rerank batch {batch_count + 1} 返回全 0 分数，可能服务失败")
            
            scores[start:end] = batch_scores[: len(batch_docs)]
            batch_count += 1
        
        # ========== 降级处理：如果 rerank 失败，直接按 fusion_score 排序 ==========
        if rerank_failed and all(s == 0.0 for s in scores):
            logger.warning(
                f"Rerank 服务失败（返回全 0 分数），降级为按 fusion_score 排序。"
                f"建议检查 rerank 服务状态或设置 provider='none'"
            )
            # 直接按 fusion_score 排序，不进行 rerank 融合
            cands = sorted(working_kept, key=lambda x: x.fusion_score, reverse=True)
            n = int(topn or self.topn_default)
            for idx, c in enumerate(cands, start=1):
                c.final_score = float(c.fusion_score)
                c.final_rank = idx
                c.debug.setdefault("rerank", {})
                c.debug["rerank"]["fallback_to_fusion"] = True
                c.debug["rerank"]["rerank_failed"] = True
            
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            
            # 记录降级信息到 debug
            debug = {
                "elapsed_ms": elapsed_ms,
                "batch_count": batch_count,
                "rerank_failed": True,
                "fallback_to_fusion": True,
                "provider": self.provider,
            }
            
            logger.info(
                f"Rerank 降级: q='{query[:40]}', input_topk={len(working)}, out_topn={len(cands[:n])}, "
                f"elapsed_ms={elapsed_ms}, reason=rerank_service_failed"
            )
            
            return RerankResult(query=query, reranked=cands[:n], dropped=dropped, debug=debug)

        # ========== 步骤 4: 分数归一化 ==========
        scores_norm = self._normalize_scores(scores)

        # ========== 步骤 5: final_score 融合 ==========
        # 融合公式：alpha * rerank_score + (1-alpha) * fusion_score
        # 其中 fusion_score 也需要归一化
        fusion_scores = [float(c.fusion_score) for c in working_kept]
        fusion_norm = _minmax(fusion_scores) if any(fusion_scores) else [0.0 for _ in fusion_scores]

        # ========== 加载质量分数（用于低质惩罚） ==========
        quality_scores: Dict[str, float] = {}
        if self.penalize_low_quality:
            unit_ids = [c.unit_id for c in working_kept]
            quality_scores = self._load_quality_scores(unit_ids)

        # ========== 计算最终分数 ==========
        finals: List[float] = []
        for idx_in_list, c in enumerate(working_kept):
            rs = scores_norm[idx_in_list]  # 归一化后的 rerank 分数
            fs = fusion_norm[idx_in_list]  # 归一化后的 fusion 分数
            # 融合分数
            final = self.alpha * rs + (1.0 - self.alpha) * fs

            # 质量惩罚：如果质量分数低于阈值，则降权
            uid = c.unit_id
            q_score = quality_scores.get(uid)
            if q_score is not None and q_score < self.low_quality_threshold:
                final *= (1.0 - self.low_quality_penalty)  # 降低 final_score（例如：* 0.85）
                c.debug.setdefault("rerank", {})
                c.debug["rerank"]["low_quality_penalized"] = True
                c.debug["rerank"]["quality_score"] = q_score

            # 保存分数到候选对象
            c.rerank_score = float(scores[idx_in_list])  # 原始 rerank 分数（未归一化）
            c.final_score = float(final)  # 最终分数（融合后）
            finals.append(final)

        # ========== 步骤 6: 排序 & TopN ==========
        # 按 final_score 降序排序
        all_candidates = sorted(working_kept, key=lambda x: x.final_score, reverse=True)
        # 设置最终排名
        for rank, c in enumerate(all_candidates, start=1):
            c.final_rank = rank
        # 截断到 Top-N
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


