"""质检模块：对 KnowledgeUnit 进行质量评估和评分"""
import logging
import re
import hashlib
from dataclasses import dataclass
from typing import List, Optional, Dict, Any
from datetime import datetime

from ..models import KnowledgeUnit

logger = logging.getLogger(__name__)


@dataclass
class QualityResult:
    """质检结果"""
    score: float  # 0-100
    level: str  # "pass" | "warn" | "fail"
    flags: List[str]  # 质量标志列表
    suggestions: List[str]  # 改进建议（可选）


class QualityEvaluator:
    """
    基于规则的质量评估器
    
    评分规则说明：
    1. 基础分：100 分
    2. 结构完整性（hard fail）：
       - question 为空/过短（<6字）-> FAIL，扣到 <=40
       - answer 为空/过短（<20字）-> FAIL，扣到 <=40
       - evidence 为空 -> WARN，扣 15
       - source_url 为空 -> WARN，扣 10
    3. 反常模式：
       - 拒答模板 -> WARN，扣 20
       - 低相关性 -> WARN，扣 15
       - 乱码/异常字符 -> WARN，扣 20
    4. 长度合理性：
       - answer 过长 -> WARN，扣 10
       - evidence 过长 -> WARN，扣 5
       - question 过长 -> WARN，扣 5
    5. 质量等级：
       - score >= 80 -> pass
       - 60-79 -> warn
       - <60 -> fail
    """

    def __init__(
        self,
        min_question_len: int = 6,
        min_answer_len: int = 20,
        max_answer_chars: int = 4000,
        max_evidence_chars: int = 2000,
        max_question_chars: int = 200,
        enable_llm_judge: bool = False,
        llm_client: Optional[Any] = None,
        llm_judge_model: str = "",
        sample_rate: float = 0.1,
        judge_timeout: int = 20,
    ):
        """
        初始化质量评估器

        Args:
            min_question_len: 问题最小长度
            min_answer_len: 答案最小长度
            max_answer_chars: 答案最大长度
            max_evidence_chars: 证据最大长度
            max_question_chars: 问题最大长度
            enable_llm_judge: 是否启用 LLM 质检
            llm_client: LLM 客户端（用于 LLM 质检）
            llm_judge_model: LLM 质检模型
            sample_rate: LLM 质检采样率
            judge_timeout: LLM 质检超时时间
        """
        self.min_question_len = min_question_len
        self.min_answer_len = min_answer_len
        self.max_answer_chars = max_answer_chars
        self.max_evidence_chars = max_evidence_chars
        self.max_question_chars = max_question_chars
        self.enable_llm_judge = enable_llm_judge
        self.llm_client = llm_client
        self.llm_judge_model = llm_judge_model
        self.sample_rate = sample_rate
        self.judge_timeout = judge_timeout

        # 拒答模板关键词
        self.refusal_keywords = [
            "无法确定",
            "不知道",
            "抱歉",
            "请提供更多信息",
            "无法回答",
            "不清楚",
            "不了解",
            "没有相关信息",
            "无法获取",
            "无法找到",
        ]

    def evaluate_unit(self, unit: KnowledgeUnit) -> QualityResult:
        """
        评估单个 KnowledgeUnit 的质量

        Args:
            unit: 知识单元

        Returns:
            QualityResult 对象
        """
        flags: List[str] = []
        suggestions: List[str] = []
        score = 100.0  # 基础分

        question = (unit.question or "").strip()
        answer = (unit.answer or "").strip()
        evidence = (unit.evidence or "").strip()
        source_url = (unit.source_url or "").strip()

        # A. 结构完整性检查（hard fail 优先）
        if not question or len(question) < self.min_question_len:
            flags.append("QUESTION_TOO_SHORT")
            score = min(score, 40.0)  # FAIL
            suggestions.append(f"问题过短（<{self.min_question_len}字），请补充完整问题")

        if not answer or len(answer) < self.min_answer_len:
            flags.append("ANSWER_TOO_SHORT")
            score = min(score, 40.0)  # FAIL
            suggestions.append(f"答案过短（<{self.min_answer_len}字），请补充完整答案")

        if not evidence:
            flags.append("NO_EVIDENCE")
            score -= 15.0  # WARN
            suggestions.append("缺少证据（evidence），建议补充原文引用")

        if not source_url:
            flags.append("NO_SOURCE_URL")
            score -= 10.0  # WARN
            suggestions.append("缺少来源 URL（source_url），建议补充")

        # B. 反常模式检测
        if self._has_refusal_pattern(answer):
            flags.append("LLM_REFUSAL")
            score -= 20.0  # WARN/FAIL
            suggestions.append("答案包含拒答模板，可能未正确提取信息")

        relevance_score = self._check_relevance(question, answer)
        if relevance_score < 0.3:
            flags.append("LOW_RELEVANCE_HEURISTIC")
            score -= 15.0  # WARN
            suggestions.append("问题与答案相关性较低，请检查提取结果")

        if self._is_garbled_text(answer):
            flags.append("GARBLED_TEXT")
            score -= 20.0  # WARN
            suggestions.append("答案包含乱码或异常字符，请检查数据质量")

        # C. 长度合理性检查
        if len(answer) > self.max_answer_chars:
            flags.append("ANSWER_TOO_LONG")
            score -= 10.0  # WARN
            suggestions.append(f"答案过长（>{self.max_answer_chars}字），建议截断或摘要")

        if len(evidence) > self.max_evidence_chars:
            flags.append("EVIDENCE_TOO_LONG")
            score -= 5.0  # WARN
            suggestions.append(f"证据过长（>{self.max_evidence_chars}字），已截断保存")

        if len(question) > self.max_question_chars:
            flags.append("QUESTION_TOO_LONG")
            score -= 5.0  # WARN
            suggestions.append(f"问题过长（>{self.max_question_chars}字），建议简化")

        # D. 可选：LLM 质检
        if self.enable_llm_judge and self.llm_client:
            import random
            if random.random() < self.sample_rate:
                llm_result = self._llm_judge(question, answer, evidence)
                if llm_result:
                    if llm_result.get("should_block", False):
                        flags.append("LLM_BLOCKED")
                        score = min(score, 40.0)  # FAIL
                    if llm_result.get("relevance", 5) < 3:
                        flags.append("LLM_LOW_RELEVANCE")
                        score -= 10.0
                    if llm_result.get("grounded", 5) < 3:
                        flags.append("LLM_LOW_GROUNDED")
                        score -= 10.0

        # 确保分数在 0-100 范围内
        score = max(0.0, min(100.0, score))

        # 确定质量等级
        if score >= 80:
            level = "pass"
        elif score >= 60:
            level = "warn"
        else:
            level = "fail"

        return QualityResult(
            score=round(score, 2),
            level=level,
            flags=flags,
            suggestions=suggestions,
        )

    def _has_refusal_pattern(self, text: str) -> bool:
        """检查是否包含拒答模板"""
        text_lower = text.lower()
        return any(keyword in text_lower for keyword in self.refusal_keywords)

    def _check_relevance(self, question: str, answer: str) -> float:
        """
        检查问题与答案的相关性（简单启发式：共享关键词比率）

        Returns:
            相关性分数 0-1
        """
        if not question or not answer:
            return 0.0

        # 提取关键词（简单分词，去除停用词）
        q_words = set(re.findall(r"\w+", question.lower()))
        a_words = set(re.findall(r"\w+", answer.lower()))

        # 去除常见停用词
        stopwords = {"的", "是", "在", "有", "和", "与", "或", "the", "a", "an", "is", "are", "was", "were"}
        q_words = q_words - stopwords
        a_words = a_words - stopwords

        if not q_words:
            return 0.0

        # 计算共享关键词比率
        shared = len(q_words & a_words)
        total = len(q_words)
        return shared / total if total > 0 else 0.0

    def _is_garbled_text(self, text: str) -> bool:
        """检查是否包含乱码或异常字符"""
        if not text:
            return False

        # 检查重复字符（连续相同字符超过 5 个）
        if re.search(r"(.)\1{5,}", text):
            return True

        # 检查特殊符号过多（超过 30%）
        special_chars = len(re.findall(r"[^\w\s\u4e00-\u9fff]", text))
        if len(text) > 0 and special_chars / len(text) > 0.3:
            return True

        # 检查是否包含明显的乱码模式
        garbled_patterns = [
            r"[\x00-\x08\x0b-\x0c\x0e-\x1f]",  # 控制字符
            r"+",  # 替换字符
        ]
        for pattern in garbled_patterns:
            if re.search(pattern, text):
                return True

        return False

    def _llm_judge(self, question: str, answer: str, evidence: str) -> Optional[Dict[str, Any]]:
        """
        使用 LLM 进行质量判断（可选）

        Returns:
            LLM 判断结果字典，或 None（失败时）
        """
        if not self.llm_client:
            return None

        try:
            # 截断输入以避免过长
            question_trunc = question[:200]
            answer_trunc = answer[:500]
            evidence_trunc = evidence[:500]

            prompt = f"""请评估以下知识单元的质量，返回 JSON 格式：

问题：{question_trunc}
答案：{answer_trunc}
证据：{evidence_trunc}

请从以下维度评分（0-5分）：
- relevance: 问题与答案的相关性
- grounded: 答案是否有证据支撑
- clarity: 答案的清晰度
- actionable: 答案的可操作性

返回格式：
{{
  "relevance": 0-5,
  "grounded": 0-5,
  "clarity": 0-5,
  "actionable": 0-5,
  "notes": "备注",
  "should_block": true/false
}}"""

            # 调用 LLM（这里假设 llm_client 有 extract 方法）
            result = self.llm_client.extract(prompt, "")
            if isinstance(result, dict):
                return result
        except Exception as e:
            logger.debug(f"LLM 质检失败: {e}")

        return None

    @staticmethod
    def normalize_for_hash(text: str) -> str:
        """标准化文本用于哈希计算（去重）"""
        if not text:
            return ""
        # 去除首尾空白，统一空白字符
        text = re.sub(r"\s+", " ", text.strip())
        return text.lower()

    @staticmethod
    def compute_unit_hash(unit: KnowledgeUnit) -> str:
        """计算 unit_hash（用于去重）"""
        q_norm = QualityEvaluator.normalize_for_hash(unit.question or "")
        a_norm = QualityEvaluator.normalize_for_hash(unit.answer or "")
        url = unit.source_url or ""
        content = f"{q_norm}|{a_norm}|{url}"
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

