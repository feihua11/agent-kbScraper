"""
Planner 相关的数据结构与 NLU/规划逻辑。

- Subtask / PlannerPlan：任务规划结果的数据结构
- nlu_and_planning()：规则 + LLM 结合的 Planner 实现
"""

from typing import Any, Dict, List, Optional
import logging
import json
import os

from pydantic import BaseModel

from kb_scraper.config import load_config
from kb_scraper.llm.openai_compat import OpenAICompatLLMClient, _extract_json_from_text  # type: ignore[attr-defined]


logger = logging.getLogger(__name__)


class Subtask(BaseModel):
    """
    Planner 生成的子任务结构。

    - id: 子任务 ID（如 "t1"、"t2"）
    - intent: 医疗意图标签（如 symptom_triage / lifestyle_nutrition 等）
    - query: 针对该子任务的具体查询文案
    - slots_override: 可选的槽位覆盖/补充，用于传递结构化问诊信息
    """

    id: str
    intent: str
    query: str
    slots_override: Optional[Dict[str, Any]] = None


class PlannerPlan(BaseModel):
    """
    Planner 的整体规划结果。

    - task_mode: 任务模式（simple_single_intent / complex_multi_intent）
    - primary_intent: 主意图标签
    - subtasks: 子任务列表（complex_multi_intent 时非空）
    """

    task_mode: str
    primary_intent: str
    subtasks: List[Subtask] = []


def dedup_citations(citations: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    按 unit_id + source_url 去重 citations。
    """

    seen = set()
    result: List[Dict[str, Any]] = []

    for c in citations:
        if not isinstance(c, dict):
            continue
        unit_id = c.get("unit_id")
        source_url = c.get("source_url")
        key = (unit_id, source_url)
        if key in seen:
            continue
        seen.add(key)
        result.append(c)

    return result


def compose_multi_agent_answer(
    user_query: str,
    subtasks: List[Dict[str, Any]],
) -> tuple[str, List[Dict[str, Any]]]:
    """
    多 Agent 子任务结果的合成逻辑（Composer）。

    输入:
    - user_query: 原始用户问题
    - subtasks: 若干 { "id", "intent", "state": AgentState }

    输出:
    - (final_answer_markdown, merged_citations)
    """

    parts: List[str] = []
    parts.append(f"**我理解的情况**：\n{user_query}\n")

    def _find_first(intent_value: str) -> Optional[Dict[str, Any]]:
        return next(
            (s for s in subtasks if (s.get("intent") or "") == intent_value),
            None,
        )

    # 1) 症状导诊部分
    triage = _find_first("symptom_triage")
    if triage:
        st = triage.get("state")
        triage_answer = getattr(st, "final_answer", None) or ""
        parts.append(f"**症状风险评估与导诊建议**：\n{triage_answer}")

    # 2) 用药安全部分
    med = _find_first("medication_info")
    if med:
        st = med.get("state")
        med_answer = getattr(st, "final_answer", None) or ""
        parts.append(f"**用药安全提示（不提供剂量）**：\n{med_answer}")

    # 3) 生活方式/营养部分
    life = _find_first("lifestyle_nutrition")
    if life:
        st = life.get("state")
        life_answer = getattr(st, "final_answer", None) or ""
        parts.append(f"**饮食与生活方式建议**：\n{life_answer}")

    # 4) 其他未覆盖意图（如 exam_interpretation/general_health_info/admin 等）
    used_ids = {
        triage.get("id") if isinstance(triage, dict) else None,
        med.get("id") if isinstance(med, dict) else None,
        life.get("id") if isinstance(life, dict) else None,
    }
    for s in subtasks:
        sid = s.get("id")
        if sid in used_ids:
            continue
        st = s.get("state")
        if st is None:
            continue
        intent = s.get("intent") or "other"
        header = f"**其他相关信息（{intent}）**："
        body = getattr(st, "final_answer", None) or ""
        if body:
            parts.append(f"{header}\n{body}")

    # 合并 citations，按 unit_id + source_url 去重
    all_cits: List[Dict[str, Any]] = []
    for s in subtasks:
        st = s.get("state")
        if not st:
            continue
        cits = getattr(st, "citations", None) or []
        if isinstance(cits, list):
            all_cits.extend(cits)

    merged_cits = dedup_citations(all_cits)

    final_answer = "\n\n".join(parts)
    return final_answer, merged_cits


_planner_llm_client: Optional[OpenAICompatLLMClient] = None


def _get_planner_llm() -> Optional[OpenAICompatLLMClient]:
    """
    初始化 / 获取用于 Planner 的小型 LLM 客户端。

    优先使用 config.yaml 中的 llm.openai_compat 配置；
    若未配置或缺少 api_key，则返回 None（仅使用规则）。
    """

    global _planner_llm_client
    if _planner_llm_client is not None:
        return _planner_llm_client

    try:
        config = load_config()
    except Exception as e:  # pragma: no cover - 配置异常时兜底
        logger.warning(f"[planner] 加载配置失败，仅使用规则规划: {e}")
        return None

    llm_cfg = (config.get("llm") or {}) if isinstance(config, dict) else {}
    provider = (llm_cfg.get("provider") or "dummy").lower()
    if provider != "openai_compat":
        logger.info(f"[planner] llm.provider={provider}，不使用 LLM Planner，仅规则规划")
        return None

    ocfg = (llm_cfg.get("openai_compat") or {}) if isinstance(llm_cfg, dict) else {}
    api_key = ocfg.get("api_key") or os.getenv("LLM_API_KEY", "")
    if not api_key:
        logger.warning("[planner] LLM api_key 未配置，仅使用规则规划")
        return None

    base_url = ocfg.get("base_url", "https://api.openai.com")
    model = ocfg.get("model", "gpt-4o-mini")
    timeout = int(ocfg.get("timeout", 20) or 20)
    max_retries = int(ocfg.get("max_retries", 3) or 3)

    _planner_llm_client = OpenAICompatLLMClient(
        base_url=base_url,
        api_key=api_key,
        model=model,
        timeout=timeout,
        max_retries=max_retries,
    )
    logger.info(f"[planner] Planner LLM 已初始化 base_url={base_url}, model={model}")
    return _planner_llm_client


def _call_planner_llm(user_query: str, slots: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    调用小型 LLM，根据给定 Prompt 返回 PlannerPlan 的 JSON 结构。

    异常或解析失败时返回 None，由上层回退到规则规划。
    """

    client = _get_planner_llm()
    if client is None:
        return None

    try:
        slots_json = json.dumps(slots or {}, ensure_ascii=False)
    except Exception:
        slots_json = "{}"

    system_prompt = (
        "你是智能问诊助手的任务规划模块（Planner）。\n"
        "你的目标是：\n"
        "1. 识别用户问题属于哪一类医疗意图（symptom_triage / medication_info / "
        "exam_interpretation / lifestyle_nutrition / general_health_info / admin）。\n"
        "2. 判断这是单一意图问题，还是包含多个子意图的复杂问题。\n"
        "3. 对多意图问题，将其拆分为多个独立的子任务，每个子任务用一两句话描述清楚，"
        "便于下游专职 Agent 处理。\n"
        "硬性约束：\n"
        "- 只输出 JSON，不要包括任何解释或自然语言。\n"
        "- 不做医学诊断、不提供任何治疗建议，只做意图识别与任务规划。"
    )

    user_prompt = (
        "用户原始问题：\n"
        f"{user_query}\n\n"
        "已知结构化信息（slots）：\n"
        f"{slots_json}\n\n"
        "请根据上述信息，仅输出一个 JSON 对象，格式如下：\n"
        "{\n"
        '  "task_mode": "simple_single_intent" | "complex_multi_intent",\n'
        '  "primary_intent": "symptom_triage" | "medication_info" | '
        '"exam_interpretation" | "lifestyle_nutrition" | "general_health_info" | "admin",\n'
        '  "subtasks": [\n'
        "    {\n"
        '      "id": "t1",\n'
        '      "intent": "<上述枚举之一>",\n'
        '      "query": "<为该子任务准备的简明中文指令，可基于原始问题重写>",\n'
        '      "slots_override": { "可选字段": "覆盖或新增的槽位" }\n'
        "    }\n"
        "  ]\n"
        "}\n\n"
        "约束：\n"
        '1. 当用户问题简单明确且只涉及一个意图时，task_mode 设为 "simple_single_intent"，subtasks 可以为空。\n'
        '2. 当问题明显包含多个意图或多个子目标时（例如“既要评估症状风险又要给饮食/运动建议”），'
        'task_mode 设为 "complex_multi_intent"，并在 subtasks 中列出 2-3 个子任务。\n'
        '3. 对于涉及症状评估的子任务，intent 通常为 "symptom_triage"；涉及用药安全的为 "medication_info"；'
        '涉及化验/影像解释的为 "exam_interpretation"；涉及饮食/营养/运动建议的为 "lifestyle_nutrition"。'
    )

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    try:
        raw = client._chat_completions(messages)  # type: ignore[attr-defined]
    except Exception as e:  # pragma: no cover - 外部 API 调用失败
        logger.warning(f"[planner] 调用 Planner LLM 失败，将仅使用规则规划: {e}")
        return None

    # 尽可能从输出中抽取 JSON
    data = _extract_json_from_text(raw)
    if data is None:
        try:
            data = json.loads(raw)
        except Exception:
            logger.warning("[planner] LLM 输出无法解析为 JSON，将仅使用规则规划")
            return None

    if not isinstance(data, dict):
        logger.warning("[planner] LLM 输出不是 JSON 对象，将仅使用规则规划")
        return None

    return data


def _rule_based_planning(query: str, slots: Dict[str, Any]) -> PlannerPlan:
    """
    基于简单规则的任务模式/意图识别与子任务拆解。

    先用规则识别明显多意图场景，再由 LLM 做精细拆解与兜底。
    """

    q = (query or "").strip()
    q_lower = q.lower()

    # 关键字粗分领域
    symptom_kw = [
        "疼",
        "痛",
        "不舒服",
        "不适",
        "发烧",
        "发热",
        "咳嗽",
        "咳痰",
        "气短",
        "胸闷",
        "胸痛",
        "心慌",
        "失眠",
        "乏力",
        "恶心",
        "呕吐",
        "腹泻",
        "腹痛",
        "拉肚子",
        "便秘",
        "头晕",
        "头痛",
        "头疼",
        "出血",
        "肿胀",
        "红肿",
        "痒",
        "瘙痒",
    ]
    lifestyle_kw = [
        "吃什么",
        "饮食",
        "菜谱",
        "注意什么",
        "不能吃",
        "少吃",
        "多吃",
        "忌口",
        "营养",
        "运动",
        "锻炼",
        "作息",
        "生活方式",
        "减肥",
        "体重控制",
    ]
    exam_kw = [
        "化验",
        "检查",
        "指标",
        "血常规",
        "血脂",
        "血糖",
        "肝功能",
        "肾功能",
        "ct",
        "核磁",
        "mri",
        "b超",
        "超声",
        "x光",
        "片子",
        "报告",
        "单子",
        "结果",
        "数值",
    ]
    medication_kw = [
        "用药",
        "吃药",
        "药物",
        "药名",
        "药",
        "片",
        "胶囊",
        "抗生素",
        "激素",
        "阿莫西林",
        "头孢",
        "布洛芬",
        "对乙酰氨基酚",
        "加量",
        "减量",
        "停药",
        "换药",
        "剂量",
        "几片",
        "mg",
        "毫克",
    ]
    admin_kw = [
        "账号",
        "帐户",
        "登录",
        "登陆",
        "注册",
        "密码",
        "打不开",
        "访问不了",
        "无法使用",
        "崩溃",
        "报错",
        "错误",
        "系统",
        "平台",
        "界面",
        "按钮",
        "提问次数",
        "会员",
        "套餐",
        "收费",
    ]

    def _contains_any(text: str, keywords: List[str]) -> bool:
        return any(k in text for k in keywords)

    has_admin = _contains_any(q, admin_kw)
    has_symptom = _contains_any(q, symptom_kw)
    has_lifestyle = _contains_any(q, lifestyle_kw)
    has_exam = _contains_any(q, exam_kw)
    has_med = _contains_any(q, medication_kw) or "drug" in q_lower

    # Admin 问题优先直接归类
    if has_admin:
        return PlannerPlan(
            task_mode="simple_single_intent",
            primary_intent="admin",
            subtasks=[],
        )

    # 组合规则识别明显多意图
    intents: List[str] = []
    if has_symptom:
        intents.append("symptom_triage")
    if has_exam:
        intents.append("exam_interpretation")
    if has_med:
        intents.append("medication_info")
    if has_lifestyle:
        intents.append("lifestyle_nutrition")

    # 单意图：仅一个 intent
    if len(intents) <= 1:
        if intents:
            primary = intents[0]
        else:
            # 默认视作一般健康问答
            primary = "general_health_info"

        return PlannerPlan(
            task_mode="simple_single_intent",
            primary_intent=primary,
            subtasks=[],
        )

    # 多意图：构造简单的子任务骨架
    primary_intent = intents[0]
    subtasks: List[Subtask] = []

    intent_to_desc: Dict[str, str] = {
        "symptom_triage": "专注于【症状风险评估和就诊建议】，在不做诊断、不给具体处方和剂量的前提下，结合知识库证据给出安全的导诊建议。",
        "exam_interpretation": "专注于【化验/检查结果的解释】，仅解释指标可能代表的含义和风险，不做诊断、不给治疗方案。",
        "medication_info": "专注于【用药安全与注意事项】，不提供任何剂量或处方，仅说明是否适合使用、常见风险以及需要就医咨询的情况。",
        "lifestyle_nutrition": "专注于【饮食、运动和生活方式建议】，结合用户情况给出一般性、保守的生活方式建议。",
    }

    ordered_intents = [
        "symptom_triage",
        "exam_interpretation",
        "medication_info",
        "lifestyle_nutrition",
    ]
    idx = 1
    for it in ordered_intents:
        if it not in intents:
            continue
        desc = intent_to_desc.get(it, "")
        sub_query = (
            f"针对用户的问题：{q}\n"
            f"{desc}\n"
            "回答时必须基于知识库证据，不做诊断、不提供具体处方或剂量，"
            "遇到高风险或红旗症状要优先提醒及时就医或急诊。"
        )
        subtasks.append(
            Subtask(
                id=f"t{idx}",
                intent=it,
                query=sub_query,
                slots_override=None,
            )
        )
        idx += 1

    logger.info(
        "[planner] 规则识别为 complex_multi_intent, intents=%s",
        ",".join(intents),
    )

    return PlannerPlan(
        task_mode="complex_multi_intent",
        primary_intent=primary_intent,
        subtasks=subtasks,
    )


def dedup_citations(citations: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    按 unit_id + source_url 去重 citations。
    """

    seen = set()
    result: List[Dict[str, Any]] = []

    for c in citations:
        if not isinstance(c, dict):
            continue
        unit_id = c.get("unit_id")
        source_url = c.get("source_url")
        key = (unit_id, source_url)
        if key in seen:
            continue
        seen.add(key)
        result.append(c)

    return result


def nlu_and_planning(
    query: str,
    slots: Optional[Dict[str, Any]] = None,
    context: Optional[Dict[str, Any]] = None,
) -> PlannerPlan:
    """
    基于查询/槽位/上下文进行轻量 NLU 与任务规划。

    当前为占位实现，仅返回 simple_single_intent + symptom_triage，
    后续可在此处接入 LLM 或规则系统，识别 complex_multi_intent 等场景。

    参数:
    - query: 原始用户问题
    - slots: 结构化问诊槽位（可选）
    - context: 会话/用户上下文（可选）

    返回:
    - PlannerPlan 实例
    """

    try:
        base_slots: Dict[str, Any] = dict(slots or {})
    except Exception:
        base_slots = {}

    # 1) 先用规则识别明显多意图 / 单意图场景
    rule_plan = _rule_based_planning(query, base_slots)

    # 2) 再尝试调用小型 LLM，做更精细的拆解与兜底
    llm_result = _call_planner_llm(query, base_slots)
    if not llm_result:
        # 无法调用或解析 LLM 输出时，直接返回规则规划结果
        return rule_plan

    try:
        task_mode = str(llm_result.get("task_mode") or rule_plan.task_mode)
        primary_intent = str(
            llm_result.get("primary_intent") or rule_plan.primary_intent
        )
        subtasks_raw = llm_result.get("subtasks") or []
        if not isinstance(subtasks_raw, list):
            subtasks_raw = []
    except Exception as e:
        logger.warning(f"[planner] 解析 LLM Planner 输出异常，退回规则规划: {e}")
        return rule_plan

    # 如果规则已经判定为 complex_multi_intent，而 LLM 却给出 simple_single_intent，
    # 为了保持多 Agent 能力，这里优先保留规则结果。
    if rule_plan.task_mode == "complex_multi_intent" and task_mode != "complex_multi_intent":
        return rule_plan

    # 将 LLM 返回的 subtasks 转换为模型对象
    parsed_subtasks: List[Subtask] = []
    for idx, item in enumerate(subtasks_raw, start=1):
        if not isinstance(item, dict):
            continue
        sid = str(item.get("id") or f"t{idx}")
        intent = str(item.get("intent") or primary_intent or rule_plan.primary_intent)
        q = str(item.get("query") or query)
        so = item.get("slots_override")
        if so is not None and not isinstance(so, dict):
            so = None
        try:
            parsed_subtasks.append(
                Subtask(
                    id=sid,
                    intent=intent,
                    query=q,
                    slots_override=so,
                )
            )
        except Exception:
            # 单个子任务解析失败不影响整体
            continue

    # LLM 明确给出 complex_multi_intent 且有有效子任务时，使用其规划；
    # 否则回退到规则规划（包括 simple_single_intent 场景）。
    if task_mode == "complex_multi_intent" and parsed_subtasks:
        logger.info(
            "[planner] 使用 LLM Planner 结果: task_mode=complex_multi_intent, subtasks=%d",
            len(parsed_subtasks),
        )
        return PlannerPlan(
            task_mode="complex_multi_intent",
            primary_intent=primary_intent,
            subtasks=parsed_subtasks,
        )

    # 否则保持规则规划（通常为 simple_single_intent）
    return rule_plan

