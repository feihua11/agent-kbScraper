"""信息提取器（包含 schema 校验与重试）"""
import logging
import json
from typing import Dict, Any, Optional

import jsonschema

from ..llm.client import LLMClient
from ..llm.schema import KNOWLEDGE_UNIT_SCHEMA

logger = logging.getLogger(__name__)


class Extractor:
    """信息提取器，使用 LLM 从文本块中提取结构化信息并校验 schema"""

    def __init__(self, llm_client: LLMClient):
        """
        初始化提取器
        
        Args:
            llm_client: LLM 客户端
        """
        self.llm_client = llm_client

    def extract(self, chunk: str, context: Dict[str, Any] = None) -> Optional[Dict[str, Any]]:
        """
        从文本块中提取结构化信息并进行 schema 校验；失败时重试一次（用“修复输出”提示）
        
        Args:
            chunk: 文本块
            context: 上下文信息（如 raw_item 的元数据）
            
        Returns:
            提取的结构化数据（符合 KNOWLEDGE_UNIT_SCHEMA）或 None（表示失败）
        """
        # 构建提示词
        prompt = self._build_prompt(chunk, context)

        # 第一次调用 LLM
        try:
            extracted = self.llm_client.extract(prompt, chunk)
        except Exception as e:
            logger.error(f"LLM 提取失败（第一次调用）: {e}")
            extracted = None

        if not self._validate_extracted(extracted):
            # 第一次校验失败，尝试修复一次
            try:
                repair_prompt = self._build_repair_prompt(extracted, chunk, context)
                logger.info("第一次校验失败，尝试使用“修复输出”提示重试一次")
                extracted = self.llm_client.extract(repair_prompt, chunk)
            except Exception as e:
                logger.error(f"LLM 提取失败（修复尝试）: {e}")
                extracted = None

            if not self._validate_extracted(extracted):
                logger.error("提取结果经过一次修复仍不符合 schema，跳过该块")
                logger.debug(f"Invalid output: {json.dumps(extracted, ensure_ascii=False)}")
                return None

        logger.debug(f"提取完成，数据大小: {len(str(extracted))}")
        return extracted

    def _build_prompt(self, chunk: str, context: Dict[str, Any] = None) -> str:
        """构建提取提示词（要求返回符合 schema 的 JSON）"""
        base_prompt = (
            "请从以下文本中提取一个知识单元，返回严格的 JSON 对象，必须包含字段："
            "question (string), answer (string), evidence (string), source_url (string), tags (array of strings), confidence (number)。\n\n"
            "文本内容：\n"
        )
        base_prompt += chunk + "\n"
        if context:
            base_prompt += f"\n上下文信息: {json.dumps(context, ensure_ascii=False)}\n"
        base_prompt += "\n请仅返回 JSON，不要添加额外注释。"
        return base_prompt

    def _build_repair_prompt(self, previous_output: Any, chunk: str, context: Dict[str, Any] = None) -> str:
        """构建修复提示词，告诉 LLM 修复为符合 schema 的 JSON"""
        repair = (
            "你上次的输出没有严格遵循目标 JSON schema。请修复输出，返回仅符合下面 schema 的 JSON：\n\n"
            f"{json.dumps(KNOWLEDGE_UNIT_SCHEMA, ensure_ascii=False, indent=2)}\n\n"
            "请基于以下原始文本和之前的输出修复 JSON：\n\n"
        )
        repair += "原始文本：\n" + chunk + "\n\n"
        repair += "之前的输出：\n" + (json.dumps(previous_output, ensure_ascii=False) if previous_output is not None else "null") + "\n\n"
        repair += "请仅返回修复后的 JSON。"
        return repair

    def _validate_extracted(self, data: Any) -> bool:
        """使用 jsonschema 校验提取结果是否符合 KNOWLEDGE_UNIT_SCHEMA"""
        if not isinstance(data, dict):
            return False
        try:
            jsonschema.validate(instance=data, schema=KNOWLEDGE_UNIT_SCHEMA)
            return True
        except jsonschema.ValidationError as e:
            logger.debug(f"JSON Schema 校验失败: {e.message}")
            return False

