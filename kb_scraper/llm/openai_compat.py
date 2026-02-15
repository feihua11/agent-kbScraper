"""
OpenAI 兼容的 HTTP LLM 客户端

本模块实现了 OpenAI 兼容的 HTTP API 客户端，用于调用 LLM 进行信息抽取。

主要功能：
1. 支持 OpenAI 兼容的 API（Chat Completions）
2. 自动重试机制（指数退避，处理 429/5xx 错误）
3. JSON Schema 校验（确保输出符合 KNOWLEDGE_UNIT_SCHEMA）
4. 智能 JSON 提取（兼容 code fence 和多余文字）
5. 修复输出重试（如果首次输出不符合 schema，尝试修复）
6. 优雅降级（失败时回退到 DummyLLMClient）

使用场景：
- 从文档文本中提取结构化知识单元（KnowledgeUnit）
- 要求输出严格符合 JSON Schema
- 需要处理模型输出格式不规范的情况

工作流程：
1. 调用 LLM API 进行信息抽取
2. 从输出中提取 JSON
3. 校验 JSON 是否符合 Schema
4. 如果不符合，尝试修复输出（再次调用 LLM）
5. 如果仍失败，回退到 DummyLLMClient
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, Optional, List

import requests
import jsonschema

from .client import LLMClient, DummyLLMClient
from .schema import KNOWLEDGE_UNIT_SCHEMA
from ..utils.retry import exponential_backoff_retry

logger = logging.getLogger(__name__)


def _extract_json_from_text(text: str) -> Optional[Dict[str, Any]]:
    """
    从模型输出中尽可能提取 JSON 对象
    
    模型输出可能包含：
    - 纯 JSON：{"question": "...", "answer": "..."}
    - Code fence：```json\n{...}\n```
    - 多余文字：这是答案：{"question": "..."}
    - 多个 JSON 对象：{...} {...}
    
    本函数会尝试多种方式提取 JSON：
    1. 去除 code fence 标记
    2. 直接解析整个文本
    3. 查找第一个 {...} 段并解析
    
    Args:
        text: 模型输出的文本（可能包含 JSON）
        
    Returns:
        提取的 JSON 字典，如果无法提取则返回 None
    """
    if not text:
        return None

    s = text.strip()

    # ========== 步骤 1: 去除 code fence ==========
    # 处理 ```json ... ``` 或 ``` ... ``` 格式
    if s.startswith("```"):
        s = s.strip("`")  # 去除所有反引号
        # 可能以 json 开头（```json）
        s = s.lstrip("json").strip()

    # ========== 步骤 2: 尝试直接解析 ==========
    # 如果文本本身就是有效的 JSON
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass

    # ========== 步骤 3: 尝试截取第一个 {...} 段 ==========
    # 如果文本包含多余文字，尝试找到第一个 JSON 对象
    start = s.find("{")
    end = s.rfind("}")
    if start != -1 and end != -1 and end > start:
        candidate = s[start : end + 1]
        try:
            obj = json.loads(candidate)
            return obj if isinstance(obj, dict) else None
        except Exception:
            return None

    return None


class OpenAICompatLLMClient(LLMClient):
    """
    OpenAI 兼容的 HTTP API 客户端（Chat Completions）
    
    实现 LLMClient 接口，通过 HTTP API 调用 OpenAI 兼容的 LLM 服务。
    支持自动重试、JSON Schema 校验、修复输出重试等功能。
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout: int = 30,
        max_retries: int = 3,
        fallback: Optional[LLMClient] = None,
    ) -> None:
        """
        初始化 OpenAI 兼容的 LLM 客户端
        
        Args:
            base_url: API 基础 URL（例如：https://api.openai.com 或 https://dashscope.aliyuncs.com/compatible-mode）
            api_key: API 密钥
            model: 模型名称（例如：gpt-4o-mini、qwen-plus）
            timeout: 请求超时时间（秒）
            max_retries: 最大重试次数
            fallback: 回退客户端（失败时使用，默认 DummyLLMClient）
        """
        # ========== 处理 base_url ==========
        # 确保 base_url 不以 /v1 结尾（代码会自动添加 /v1/chat/completions）
        # 避免出现 https://api.openai.com/v1/v1/chat/completions 这样的错误 URL
        base_url = base_url.rstrip("/")
        if base_url.endswith("/v1"):
            base_url = base_url[:-3]
        self.base_url = base_url.rstrip("/")
        
        # ========== 保存配置 ==========
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.max_retries = max_retries
        
        # ========== 初始化 HTTP 会话 ==========
        # 使用 Session 可以复用连接，提高性能
        self.session = requests.Session()
        
        # ========== 设置回退客户端 ==========
        # 如果 API 调用失败，使用 fallback 客户端（默认返回空结果）
        self.fallback = fallback or DummyLLMClient()

    def _validate_schema(self, data: Any) -> bool:
        """
        校验数据是否符合 JSON Schema
        
        使用 jsonschema 库校验提取的数据是否符合 KNOWLEDGE_UNIT_SCHEMA。
        Schema 要求包含：question, answer, evidence, source_url, tags, confidence 等字段。
        
        Args:
            data: 待校验的数据（通常是提取的 JSON 对象）
            
        Returns:
            True 如果符合 Schema，False 否则
        """
        if not isinstance(data, dict):
            return False
        try:
            jsonschema.validate(instance=data, schema=KNOWLEDGE_UNIT_SCHEMA)
            return True
        except jsonschema.ValidationError as e:
            logger.debug(f"Schema 校验失败: {e.message}")
            return False

    def _chat_completions(self, messages: List[Dict[str, str]]) -> str:
        """
        调用 OpenAI 兼容的 Chat Completions API
        
        发送 HTTP POST 请求到 /v1/chat/completions 端点，获取模型响应。
        支持自动重试（指数退避），处理 429（限流）和 5xx（服务器错误）。
        
        Args:
            messages: 消息列表，格式：[{"role": "system", "content": "..."}, {"role": "user", "content": "..."}]
            
        Returns:
            模型返回的文本内容（从 choices[0].message.content 提取）
            
        Raises:
            requests.RequestException: 如果请求失败且重试次数用尽
        """
        url = f"{self.base_url}/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,  # 较低的温度，确保输出更稳定
        }

        # ========== 使用指数退避重试装饰器 ==========
        # 重试策略：
        # - 初始延迟：1.0 秒
        # - 最大延迟：30.0 秒
        # - 退避因子：2.0（每次重试延迟翻倍）
        # - 重试条件：429（限流）、5xx（服务器错误）
        @exponential_backoff_retry(
            max_retries=self.max_retries,
            initial_delay=1.0,
            max_delay=30.0,
            backoff_factor=2.0,
            retryable_exceptions=(requests.RequestException,),
        )
        def _do():
            # 发送 POST 请求
            resp = self.session.post(url, headers=headers, json=payload, timeout=self.timeout)
            
            # ========== 处理错误状态码 ==========
            # 429（限流）和 5xx（服务器错误）会触发重试
            # raise_for_status() 会抛出 RequestException，触发重试机制
            if resp.status_code in (429, 500, 502, 503, 504):
                resp.raise_for_status()
            resp.raise_for_status()
            
            # ========== 解析响应 ==========
            data = resp.json()
            # OpenAI 兼容格式：choices[0].message.content
            return (
                data.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
            )

        return _do()

    def extract(self, prompt: str, text: str) -> Dict[str, Any]:
        """
        从文本中提取结构化信息（KnowledgeUnit）
        
        调用 LLM API 从文本中提取结构化信息，要求输出符合 KNOWLEDGE_UNIT_SCHEMA。
        
        工作流程：
        1. 首次调用 LLM 进行信息抽取
        2. 提取 JSON 并校验 Schema
        3. 如果不符合，尝试修复输出（再次调用 LLM）
        4. 如果仍失败，回退到 DummyLLMClient
        
        Args:
            prompt: 提示词（指导 LLM 如何提取信息）
            text: 待处理的文本（需要从中提取信息）
            
        Returns:
            提取的结构化数据（符合 KNOWLEDGE_UNIT_SCHEMA 的字典）
        """
        # ========== 步骤 1: 构造首次请求 ==========
        system = (
            "你是一个信息抽取器。请严格输出一个 JSON 对象，且必须符合给定 JSON Schema。"
            "不要输出任何额外解释、不要输出代码块标记。"
        )
        schema_str = json.dumps(KNOWLEDGE_UNIT_SCHEMA, ensure_ascii=False)
        user = (
            f"{prompt}\n\n"
            f"JSON Schema:\n{schema_str}\n\n"
            f"待处理文本:\n{text}\n\n"
            "请仅输出 JSON。"
        )

        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

        # ========== 步骤 2: 首次调用 LLM ==========
        t0 = time.perf_counter()
        try:
            content = self._chat_completions(messages)
            dt = (time.perf_counter() - t0) * 1000
            logger.info(f"LLM 调用完成 model={self.model}, elapsed_ms={dt:.1f}")
        except Exception as e:
            # ========== API 调用失败 ==========
            # 如果 API 调用失败（网络错误、认证失败等），直接回退
            dt = (time.perf_counter() - t0) * 1000
            logger.error(f"LLM 调用失败 model={self.model}, elapsed_ms={dt:.1f}, error={e}")
            logger.warning("回退到 DummyLLMClient（不调用外部模型）")
            return self.fallback.extract(prompt, text)

        # ========== 步骤 3: 提取和校验 JSON ==========
        parsed = _extract_json_from_text(content)
        if parsed is not None and self._validate_schema(parsed):
            # 首次输出就符合 Schema，直接返回
            return parsed

        # ========== 步骤 4: 修复输出重试 ==========
        # 如果首次输出不符合 Schema，尝试修复
        # 将原始输出作为输入，要求 LLM 修复为符合 Schema 的 JSON
        repair_system = (
            "你是一个 JSON 修复器。你会收到一个不符合 schema 的输出，请修复它。"
            "必须只返回符合 schema 的 JSON 对象，禁止输出其他文字。"
        )
        repair_user = (
            f"目标 JSON Schema:\n{schema_str}\n\n"
            f"原始文本:\n{text}\n\n"
            f"模型原输出（可能不合规）:\n{content}\n\n"
            "请输出修复后的 JSON（仅 JSON）。"
        )
        repair_messages = [
            {"role": "system", "content": repair_system},
            {"role": "user", "content": repair_user},
        ]

        t1 = time.perf_counter()
        try:
            repair_content = self._chat_completions(repair_messages)
            dt2 = (time.perf_counter() - t1) * 1000
            logger.info(f"LLM 修复调用完成 model={self.model}, elapsed_ms={dt2:.1f}")
        except Exception as e:
            # ========== 修复调用失败 ==========
            dt2 = (time.perf_counter() - t1) * 1000
            logger.error(f"LLM 修复调用失败 model={self.model}, elapsed_ms={dt2:.1f}, error={e}")
            logger.warning("回退到 DummyLLMClient（不调用外部模型）")
            return self.fallback.extract(prompt, text)

        # ========== 步骤 5: 校验修复后的输出 ==========
        repaired = _extract_json_from_text(repair_content)
        if repaired is not None and self._validate_schema(repaired):
            # 修复后的输出符合 Schema，返回
            return repaired

        # ========== 步骤 6: 最终回退 ==========
        # 如果首次输出和修复输出都不符合 Schema，回退到 DummyLLMClient
        logger.error("LLM 输出与修复输出均未通过 schema 校验，回退 DummyLLMClient")
        return self.fallback.extract(prompt, text)









