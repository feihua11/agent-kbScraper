"""Demo LLM 客户端 - 模拟 LLM 调用"""
import logging
import json
from typing import Dict, Any

from .client import LLMClient

logger = logging.getLogger(__name__)


class DemoLLMClient(LLMClient):
    """Demo LLM 客户端：模拟提取，不调用真实 API"""

    def extract(self, prompt: str, text: str) -> Dict[str, Any]:
        """
        模拟提取过程
        
        Args:
            prompt: 提示词（未使用）
            text: 待提取的文本
            
        Returns:
            模拟的提取结果
        """
        # 简单的模拟提取逻辑
        words = text.split()
        first_sentence = text.split('。')[0] if '。' in text else text[:100]
        
        extracted = {
            '主题': first_sentence[:50] if len(first_sentence) > 50 else first_sentence,
            '关键概念': words[:5] if len(words) >= 5 else words,
            '重要实体': [w for w in words if len(w) > 3][:3],
            '摘要': text[:200] if len(text) > 200 else text,
            '文本长度': len(text),
            '词数': len(words)
        }
        
        logger.debug(f"模拟提取完成，文本长度: {len(text)}")
        return extracted

