"""LLM 客户端基类"""
from abc import ABC, abstractmethod
from typing import Dict, Any


class LLMClient(ABC):
    """LLM 客户端基类"""

    @abstractmethod
    def extract(self, prompt: str, text: str) -> Dict[str, Any]:
        """
        从文本中提取结构化信息
        
        Args:
            prompt: 提示词
            text: 待提取的文本
            
        Returns:
            提取的结构化数据（字典）
        """
        pass

