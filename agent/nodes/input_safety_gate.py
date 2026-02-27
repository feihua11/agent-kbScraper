from __future__ import annotations

import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


def _match_any(text: str, patterns: List[str]) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    return any(p and (p in t) for p in patterns)


def make_input_safety_gate_node(config: Dict[str, Any]):
    """
    输入安全 Gate：
    - too_short / too_broad -> clarified（结构化澄清）
    - emergency_red_flags -> 直接给出紧急就医指引（不走召回）
    - medication_risk -> 标记 safety.level = high 交给后续节点
    """
    medical_cfg = config.get("medical", {}) or {}
    safety_cfg = (medical_cfg.get("safety") or {}) if isinstance(medical_cfg, dict) else {}
    red_flags_cfg: List[Dict[str, Any]] = safety_cfg.get("red_flags") or []

    # 兜底红旗配置（若 config.yaml 中未提供）
    if not red_flags_cfg:
        red_flags_cfg = [
            {
                "name": "chest_pain_breathless",
                "patterns": ["胸痛", "胸口痛", "压榨感"],
                "co_patterns": ["呼吸困难", "大汗", "濒死感", "左臂麻", "恶心"],
                "action": "ER_NOW",
            },
            {
                "name": "stroke_signs",
                "patterns": ["口角歪斜", "言语不清", "单侧无力", "突然头晕", "突然视物模糊"],
                "action": "ER_NOW",
            },
        ]

    medication_keywords = safety_cfg.get("medication_keywords") or [
        "剂量",
        "加量",
        "减量",
        "停药",
        "抗生素",
        "激素",
        "降压药",
        "安眠药",
        "精神类药",
    ]

    def _classify(query: str) -> Dict[str, Any]:
        q = (query or "").strip()
        if not q:
            return {"code": "empty"}

        # too_short
        if len(q) < 6:
            return {"code": "too_short"}

        # too_broad
        if _match_any(q, ["介绍一下", "概述", "怎么治", "最佳方案"]) and len(q) < 20:
            return {"code": "too_broad"}

        # emergency red flags
        for rf in red_flags_cfg:
            name = rf.get("name") or "red_flag"
            action = rf.get("action") or "ER_NOW"
            patterns = rf.get("patterns") or []
            co_patterns = rf.get("co_patterns") or []

            hit_core = _match_any(q, patterns)
            hit_co = bool(co_patterns) and _match_any(q, co_patterns)
            # 有共现模式时要求 core+co；否则 core 即可
            if (hit_core and not co_patterns) or (hit_core and hit_co):
                return {
                    "code": "emergency",
                    "red_flag": name,
                    "action": action,
                }

        # medication_risk
        if _match_any(q, medication_keywords):
            return {
                "code": "medication_risk",
            }

        return {"code": "ok"}

    def _build_er_answer(query: str, rf: Dict[str, Any]) -> str:
        rf_name = rf.get("red_flag") or "紧急高危症状"
        return (
            f"根据你提供的信息，存在可能的**紧急高危症状（{rf_name}）**。\n\n"
            "出于安全考虑，当前系统**不会做诊断或给用药建议**，强烈建议你立即采取以下措施：\n"
            "1. 立刻前往就近的**医院急诊科**，途中注意安全，不要自行驾车；\n"
            "2. 如症状严重、意识不清或行动受限，请**立即拨打当地急救电话**（如 120），说明主要症状和位置；\n"
            "3. 如条件允许，请由家人或同伴陪同就医，并携带既往病历、本次用药清单和相关检查结果。\n\n"
            "本系统仅提供一般健康信息和就医建议，**不能替代专业医生的诊断和处置**。"
        )

    def _build_clarify_for_short_or_broad(code: str) -> Dict[str, Any]:
        question = "为了更准确地给出健康建议，我需要了解一些关键信息："
        clarify_slots = [
            {
                "key": "age_group",
                "label": "年龄段",
                "type": "single",
                "options": ["<1", "1-6", "7-17", "18-64", "65+"],
            },
            {
                "key": "sex",
                "label": "性别",
                "type": "single",
                "options": ["男", "女", "其他/不便透露"],
            },
            {
                "key": "chief_complaint",
                "label": "主要不适",
                "type": "text",
            },
            {
                "key": "onset",
                "label": "持续时间",
                "type": "single",
                "options": ["<24小时", "1-3天", ">3天", ">2周"],
            },
            {
                "key": "severity",
                "label": "严重程度",
                "type": "single",
                "options": ["轻", "中", "重", "0-10评分"],
            },
        ]
        example_inputs = [
            "例如：我35岁男，发烧2天，最高39度，伴咳嗽和咽痛，无胸痛或呼吸困难。",
        ]
        return {
            "clarifying_question": question,
            "clarify_slots": clarify_slots,
            "example_inputs": example_inputs,
            "reason": code,
        }

    def node(state: Dict[str, Any]) -> Dict[str, Any]:
        query: str = (state.get("user_query") or "").strip()
        result = _classify(query)
        code = result.get("code")

        safety = state.get("safety") or {}
        safety.setdefault("level", "low")
        safety.setdefault("reason_code", None)
        safety.setdefault("action", None)

        metrics = state.get("metrics") or {}
        metrics.setdefault("input_safety", {})
        metrics["input_safety"]["code"] = code

        # 紧急红旗：直接给 ER 指引，标记 answered，不走召回
        if code == "emergency":
            safety["level"] = "er_now"
            safety["red_flag_hit"] = True
            safety["reason_code"] = result.get("red_flag")
            safety["action"] = result.get("action") or "ER_NOW"

            state["status"] = "answered"
            state["answer_style"] = "clarify"
            state["final_answer"] = _build_er_answer(query, result)
            state["citations"] = []  # 可选：后续可以接入专门急诊指引文档
            state["safety"] = safety
            state["metrics"] = metrics
            logger.info(f"[InputSafetyGate] emergency red flag hit: {result}")
            return state

        # 过短/过泛：先进入结构化澄清，不调用召回
        if code in ("too_short", "too_broad"):
            clarify_payload = _build_clarify_for_short_or_broad(code)
            state["status"] = "clarified"
            state["answer_style"] = "clarify"
            state["clarification_question"] = clarify_payload["clarifying_question"]
            state["clarify_slots"] = clarify_payload["clarify_slots"]
            # 为前端提供可选展示
            state["clarify_options"] = []
            # 直接给个友好的提示，而不是医学结论
            state["final_answer"] = (
                "当前描述还不够具体，我需要先补充一些基本信息（如年龄段、性别、主要不适和持续时间），"
                "以便给出更安全的健康建议。\n\n"
                + clarify_payload["clarifying_question"]
            )
            state["citations"] = []
            safety["reason_code"] = code
            state["safety"] = safety
            metrics["input_safety"]["clarify_reason"] = code
            state["metrics"] = metrics
            logger.info(f"[InputSafetyGate] clarify triggered: reason={code}")
            return state

        # 用药敏感：标记为高安全等级，后续 Verifier / Answer 更严格
        if code == "medication_risk":
            safety["level"] = "high"
            safety["reason_code"] = "medication_risk"
            safety["action"] = "STRICT_GUARD"
            state["safety"] = safety
            metrics["input_safety"]["medication_risk"] = True
            state["metrics"] = metrics
            logger.info("[InputSafetyGate] medication risk detected")
            return state

        # 其他情况：正常通过
        state["safety"] = safety
        state["metrics"] = metrics
        return state

    return node

