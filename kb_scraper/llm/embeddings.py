"""Embedding 客户端

目前实现 OpenAI 兼容 HTTP API 的 embedding 调用。
"""

from __future__ import annotations

import logging
import time
from typing import List, Any, Dict

import requests

from ..utils.retry import exponential_backoff_retry

logger = logging.getLogger(__name__)


class EmbeddingClient:
    """Embedding 客户端（OpenAI 兼容接口）。"""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout: int,
        dim: int,
        max_retries: int = 3,
    ) -> None:
        # 确保 base_url 不以 /v1 结尾（代码会自动添加）
        base_url = base_url.rstrip("/")
        if base_url.endswith("/v1"):
            base_url = base_url[:-3]
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.dim = dim
        self.max_retries = max_retries
        self.session = requests.Session()

    def _embed_batch(self, texts: List[str]) -> List[List[float]]:
        if not self.api_key:
            raise ValueError(
                "Embedding API Key 未配置。请在 config.yaml 中设置 embedding.api_key，"
                "或通过环境变量 EMBEDDING_API_KEY 设置。"
            )
        
        url = f"{self.base_url}/v1/embeddings"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload: Dict[str, Any] = {
            "model": self.model,
            "input": texts,
        }

        @exponential_backoff_retry(
            max_retries=self.max_retries,
            initial_delay=1.0,
            max_delay=30.0,
            backoff_factor=2.0,
            retryable_exceptions=(requests.RequestException,),
        )
        def _do() -> List[List[float]]:
            t0 = time.perf_counter()
            resp = self.session.post(url, headers=headers, json=payload, timeout=self.timeout)
            
            # 如果是 400 错误，记录详细错误信息
            if resp.status_code == 400:
                error_detail = resp.text[:500] if resp.text else "无详细信息"
                logger.error(f"Embedding API 400 错误: {error_detail}, payload: {payload}")
            
            resp.raise_for_status()
            dt = (time.perf_counter() - t0) * 1000
            logger.info(f"Embedding 调用完成 model={self.model}, batch={len(texts)}, elapsed_ms={dt:.1f}")
            data = resp.json()
            embeds = [item["embedding"] for item in data.get("data", [])]
            if not embeds:
                raise RuntimeError("Embedding API 返回空结果")
            # 维度检查
            dim = len(embeds[0])
            if dim != self.dim:
                raise ValueError(
                    f"embedding 维度不匹配: config.dim={self.dim}, api_dim={dim}，"
                    "请修改 config.yaml 中 milvus.dim 或 embedding.model"
                )
            return embeds

        return _do()

    def embed_texts(self, texts: List[str]) -> List[List[float]]:
        """批量生成向量（保持顺序）。"""
        if not texts:
            return []
        return self._embed_batch(texts)









