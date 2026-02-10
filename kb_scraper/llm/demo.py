"""Demo LLM 客户端 - 模拟 LLM 调用"""
import logging
import json
from typing import Dict, Any

from .client import LLMClient

logger = logging.getLogger(__name__)


class DemoLLMClient(LLMClient):
    """Demo LLM 客户端：模拟提取，不调用真实 API，输出符合 KnowledgeUnit schema 的字段"""

    def extract(self, prompt: str, text: str) -> Dict[str, Any]:
        """
        模拟提取过程，返回包含 question, answer, evidence, source_url, tags, confidence 的 dict
        """
        words = [w.strip() for w in text.replace('\\n', ' ').split() if w.strip()][:50]
        first_sentence = text.split('。')[0] if '。' in text else text.split('\\n')[0][:120]

        question = f"关于“{first_sentence.strip()}”的关键问题是什么？"
        answer = (text.strip().replace('\\n', ' ')[:240]).strip()
        evidence = (text.strip().replace('\\n', ' ')[:300]).strip()
        source_url = ""  # Demo 模式下可能为空或 file:// 路径
        tags = list({w.strip(',.。，()[]') for w in words if len(w) > 2})[:8]
        confidence = 0.85

        result = {
            'question': question,
            'answer': answer,
            'evidence': evidence,
            'source_url': source_url,
            'tags': tags,
            'confidence': confidence
        }

        logger.debug(f"模拟提取完成，文本长度: {len(text)}")
        return result

