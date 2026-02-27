from __future__ import annotations

import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


REQUIRED_CORE_SLOTS = ["age_group", "sex", "chief_complaint", "onset", "severity"]


def _slots_from_state(state: Dict[str, Any]) -> Dict[str, Any]:
    slots = state.get("slots") or {}
    ctx = state.get("context") or {}
    ctx_slots = (ctx.get("slots") or {}) if isinstance(ctx, dict) else {}
    merged = {}
    merged.update(ctx_slots)
    merged.update(slots)
    return merged


def _build_clarify_payload(missing: List[str]) -> Dict[str, Any]:
    clarify_slots: List[Dict[str, Any]] = []

    if "age_group" in missing:
        clarify_slots.append(
            {
                "key": "age_group",
                "label": "年龄段",
                "type": "single",
                "options": ["<1", "1-6", "7-17", "18-64", "65+"],
            }
        )
    if "sex" in missing:
        clarify_slots.append(
            {
                "key": "sex",
                "label": "性别",
                "type": "single",
                "options": ["男", "女", "其他/不便透露"],
            }
        )
    if "chief_complaint" in missing:
        clarify_slots.append(
            {
                "key": "chief_complaint",
                "label": "主要不适",
                "type": "text",
            }
        )
    if "onset" in missing:
        clarify_slots.append(
            {
                "key": "onset",
                "label": "持续时间",
                "type": "single",
                "options": ["<24小时", "1-3天", ">3天", ">2周"],
            }
        )
    if "severity" in missing:
        clarify_slots.append(
            {
                "key": "severity",
                "label": "严重程度",
                "type": "single",
                "options": ["轻", "中", "重", "0-10评分"],
            }
        )

    question_parts = []
    if "age_group" in missing:
        question_parts.append("你的年龄段")
    if "sex" in missing:
        question_parts.append("性别")
    if "chief_complaint" in missing:
        question_parts.append("最主要的不适")
    if "onset" in missing:
        question_parts.append("大概从什么时候开始、持续多久")
    if "severity" in missing:
        question_parts.append("目前觉得症状有多重")

    clarifying_question = "为了更准确评估风险并给出导诊建议，我需要先确认：" + "、".join(question_parts) + "。"

    example_inputs = [
        "例如：我35岁男，发烧2天，最高39度，伴咳嗽和咽痛，无胸痛、呼吸困难或意识不清。",
    ]

    return {
        "clarifying_question": clarifying_question,
        "clarify_slots": clarify_slots,
        "example_inputs": example_inputs,
        "missing_slots": missing,
    }


def make_clinical_clarify_node():
    """
    结构化问诊节点：
    - 将用户输入转成可用于导诊的结构化信息（slots）
    - 若关键信息缺失（年龄段/性别/主诉/起病/严重度），进入 clarified 状态并返回表单配置
    """

    def node(state: Dict[str, Any]) -> Dict[str, Any]:
        # 若前置已给出最终答案/澄清（含 ER_NOW），直接跳过
        if state.get("status") in ("answered", "clarified") and state.get("final_answer"):
            return state

        slots = _slots_from_state(state)
        missing = [k for k in REQUIRED_CORE_SLOTS if not slots.get(k)]

        # 信息已经足够，不打断流程
        if not missing:
            state["slots"] = slots
            return state

        payload = _build_clarify_payload(missing)

        state["status"] = "clarified"
        state["answer_style"] = "clarify"
        state["clarification_question"] = payload["clarifying_question"]
        state["clarify_slots"] = payload["clarify_slots"]
        state["clarify_options"] = []
        state["final_answer"] = (
            "为了安全起见，我需要先了解一些基本情况，再给出健康建议。\n\n"
            + payload["clarifying_question"]
        )
        state["citations"] = []

        metrics = state.get("metrics") or {}
        metrics.setdefault("clinical_clarify", {})
        metrics["clinical_clarify"]["missing_slots"] = missing
        state["metrics"] = metrics

        # 将当前已有的 slots 写回，便于后续合并
        state["slots"] = slots

        logger.info(f"[ClinicalClarify] triggered, missing_slots={missing}")
        return state

    return node

