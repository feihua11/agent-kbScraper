"""信息提取器"""
import logging
from typing import Dict, Any

from ..llm.client import LLMClient

logger = logging.getLogger(__name__)


class Extractor:
    """信息提取器，使用 LLM 从文本块中提取结构化信息"""

    def __init__(self, llm_client: LLMClient):
        """
        初始化提取器
        
        Args:
            llm_client: LLM 客户端
        """
        self.llm_client = llm_client

    def extract(self, chunk: str, context: Dict[str, Any] = None) -> Dict[str, Any]:
        """
        从文本块中提取结构化信息
        
        Args:
            chunk: 文本块
            context: 上下文信息（如 raw_item 的元数据）
            
        Returns:
            提取的结构化数据
        """
        # 构建提示词
        prompt = self._build_prompt(chunk, context)
        
        # 调用 LLM
        extracted_data = self.llm_client.extract(prompt, chunk)
        
        logger.debug(f"提取完成，数据大小: {len(str(extracted_data))}")
        return extracted_data

    def _build_prompt(self, chunk: str, context: Dict[str, Any] = None) -> str:
        """构建提取提示词"""
        base_prompt = """请从以下文本中提取关键信息，返回 JSON 格式，包含：
- 主题/标题
- 关键概念
- 重要实体
- 摘要

文本内容：
"""
        if context:
            base_prompt += f"\n上下文信息: {context}\n"
        return base_prompt

