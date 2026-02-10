"""OpenAI compatible HTTP LLM Client

- 读取 config.yaml 的 base_url/api_key/model/timeout
- 支持 429/5xx 重试（指数退避）
- 输出做 JSON Schema 校验
- 失败后进行一次“修复输出”重试（把模型原输出作为输入，要求仅返回符合 schema 的 JSON）
- 记录每次调用耗时与失败原因（不打印 api_key）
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
    """从模型输出中尽可能提取 JSON 对象（兼容 code fence / 多余文字）。"""
    if not text:
        return None

    s = text.strip()

    # 去掉 ```json ... ``` fence
    if s.startswith("```"):
        s = s.strip("`")
        # 可能以 json 开头
        s = s.lstrip("json").strip()

    # 尝试直接解析
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass

    # 尝试截取第一个 { ... } 段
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
    """OpenAI compatible HTTP API 客户端（Chat Completions）。"""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout: int = 30,
        max_retries: int = 3,
        fallback: Optional[LLMClient] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.max_retries = max_retries
        self.session = requests.Session()
        self.fallback = fallback or DummyLLMClient()

    def _validate_schema(self, data: Any) -> bool:
        if not isinstance(data, dict):
            return False
        try:
            jsonschema.validate(instance=data, schema=KNOWLEDGE_UNIT_SCHEMA)
            return True
        except jsonschema.ValidationError as e:
            logger.debug(f"Schema 校验失败: {e.message}")
            return False

    def _chat_completions(self, messages: List[Dict[str, str]]) -> str:
        url = f"{self.base_url}/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
        }

        @exponential_backoff_retry(
            max_retries=self.max_retries,
            initial_delay=1.0,
            max_delay=30.0,
            backoff_factor=2.0,
            retryable_exceptions=(requests.RequestException,),
        )
        def _do():
            resp = self.session.post(url, headers=headers, json=payload, timeout=self.timeout)
            # 429/5xx 触发重试（raise_for_status 会抛 RequestException）
            if resp.status_code in (429, 500, 502, 503, 504):
                resp.raise_for_status()
            resp.raise_for_status()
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
        调用 OpenAI compatible API，要求仅返回符合 schema 的 JSON。
        若失败，做一次“修复输出”重试；仍失败则回退 DummyLLMClient。
        """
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

        t0 = time.perf_counter()
        try:
            content = self._chat_completions(messages)
            dt = (time.perf_counter() - t0) * 1000
            logger.info(f"LLM 调用完成 model={self.model}, elapsed_ms={dt:.1f}")
        except Exception as e:
            dt = (time.perf_counter() - t0) * 1000
            logger.error(f"LLM 调用失败 model={self.model}, elapsed_ms={dt:.1f}, error={e}")
            logger.warning("回退到 DummyLLMClient（不调用外部模型）")
            return self.fallback.extract(prompt, text)

        parsed = _extract_json_from_text(content)
        if parsed is not None and self._validate_schema(parsed):
            return parsed

        # 修复输出重试一次（把原输出作为输入）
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
            dt2 = (time.perf_counter() - t1) * 1000
            logger.error(f"LLM 修复调用失败 model={self.model}, elapsed_ms={dt2:.1f}, error={e}")
            logger.warning("回退到 DummyLLMClient（不调用外部模型）")
            return self.fallback.extract(prompt, text)

        repaired = _extract_json_from_text(repair_content)
        if repaired is not None and self._validate_schema(repaired):
            return repaired

        logger.error("LLM 输出与修复输出均未通过 schema 校验，回退 DummyLLMClient")
        return self.fallback.extract(prompt, text)






