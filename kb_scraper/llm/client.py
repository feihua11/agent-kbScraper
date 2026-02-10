"""LLM 客户端基类及 Dummy 实现（不调用外部模型）"""
from abc import ABC, abstractmethod
from typing import Dict, Any, List


class LLMClient(ABC):
    """LLM 客户端基类"""

    @abstractmethod
    def extract(self, prompt: str, text: str) -> Dict[str, Any]:
        """
        从文本中提取结构化信息

        Args:
            prompt: 提示词（可选，具体实现可选择忽略）
            text: 待提取的文本（chunk 文本）

        Returns:
            提取的结构化数据（字典），需符合 KnowledgeUnit schema
        """
        raise NotImplementedError


class DummyLLMClient(LLMClient):
    """
    Dummy LLM 客户端：
    - 不调用外部模型
    - 仅基于简单规则从 chunk 文本生成符合 schema 的 JSON

    规则：
    - question: 使用文本第一行（非空）
    - answer:   使用除第一行之外的剩余文本做摘要（截断到 400 字）
    - evidence: 使用原文前 200 字
    - source_url: 留空字符串（由上层 metadata 维护）
    - tags:     从前几行里抽取若干“词”（简单分词，去重）
    - confidence: 固定 0.8
    """

    def extract(self, prompt: str, text: str) -> Dict[str, Any]:
        # 预处理文本
        raw_text = text or ""
        lines: List[str] = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]

        if lines:
            first_line = lines[0]
            rest_lines = lines[1:]
        else:
            first_line = ""
            rest_lines = []

        # question: 直接用第一行
        question = first_line[:200]

        # answer: 其余行合并并做截断
        rest_text = "\n".join(rest_lines).strip()
        if not rest_text:
            rest_text = raw_text
        answer = rest_text[:400]

        # evidence: 原文前 200 字
        evidence = raw_text[:200]

        # source_url: 不在此层处理，先留空，让上层 metadata 提供
        source_url = ""

        # tags: 从前若干行简单切分，去重
        tag_candidates: List[str] = []
        head_text = "\n".join(lines[:5])
        for token in head_text.replace("，", " ").replace("。", " ").split():
            token = token.strip(".,;:()[]{}\"'“”‘’")
            if len(token) >= 2:
                tag_candidates.append(token)
        # 去重保持顺序
        seen = set()
        tags: List[str] = []
        for t in tag_candidates:
            if t not in seen:
                seen.add(t)
                tags.append(t)
            if len(tags) >= 10:
                break

        confidence = 0.8

        return {
            "question": question,
            "answer": answer,
            "evidence": evidence,
            "source_url": source_url,
            "tags": tags,
            "confidence": confidence,
        }

