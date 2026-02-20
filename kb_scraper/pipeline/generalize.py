"""问题泛化模块

对每个 KnowledgeUnit 生成多条变体 question：
- 口语化 / 同义表达
- 反问
- 边界条件
- 对比 / 场景化

并在上层结合 SQLite 存储到 knowledge_questions 表。
"""

import logging
import re
from typing import List, Set

from ..models import KnowledgeUnit

logger = logging.getLogger(__name__)


class QuestionGeneralizer:
    """基于规则的 Question 泛化器（无外部 LLM 依赖）。"""

    def __init__(self, min_len: int = 6, max_questions: int = 15) -> None:
        self.min_len = min_len
        self.max_questions = max_questions

    def _normalize(self, q: str) -> str:
        """标准化问句用于去重。"""
        q = q.strip()
        q = re.sub(r"\s+", "", q)  # 去掉所有空白做去重
        return q

    def _is_noise(self, q: str) -> bool:
        """判定是否为无意义占位或太短的问句。"""
        if len(q) < self.min_len:
            return True
        lower = q.lower()
        noise_keywords = ["todo", "占位", "待补充", "n/a", "测试", "test", "示例问题"]
        return any(k in lower for k in noise_keywords)

    def generate(self, unit: KnowledgeUnit) -> List[str]:
        """为单个 KnowledgeUnit 生成一组问句变体。"""
        base_q = (unit.question or "").strip()
        if not base_q:
            base_q = f"{unit.answer[:30]} 是什么含义？"

        questions: List[str] = []

        # 1. 原始问题 & 简单变体
        questions.append(base_q)
        questions.append(f"能用通俗一点的话解释一下：{base_q}")
        questions.append(f"如果我不懂专业术语，{base_q} 应该怎么理解？")

        # 2. 反问 / 本质追问
        questions.append(f"是不是可以这样理解：{base_q}？如果不是，正确的理解是什么？")
        questions.append(f"关于「{base_q}」，哪些是大家常见的误解？")

        # 3. 边界条件
        questions.append(f"{base_q} 在什么情况下会失效或者不适用？")
        questions.append(f"有没有一些极端场景可以帮助理解 {base_q}？")

        # 4. 对比 / 场景化
        questions.append(f"{base_q} 和常见做法有什么区别？")
        questions.append(f"能不能举一个实际业务场景来说明 {base_q}？")

        # 5. 安全 / 风险视角
        questions.append(f"如果忽略 {base_q}，在系统设计或使用中可能会带来什么问题？")

        # 6. 进一步思考
        questions.append(f"在已经理解 {base_q} 的前提下，还有哪些进阶问题值得继续思考？")

        # 去重和过滤
        uniq: List[str] = []
        seen: Set[str] = set()
        for q in questions:
            q = q.strip()
            if not q:
                continue
            if self._is_noise(q):
                continue
            key = self._normalize(q)
            if key in seen:
                continue
            seen.add(key)
            uniq.append(q)
            if len(uniq) >= self.max_questions:
                break

        logger.debug(f"Generalize {unit.id}: 生成 {len(uniq)} 条问句变体")
        return uniq































