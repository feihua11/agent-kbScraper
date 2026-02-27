from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


def make_hitl_escalation_node():
    """
    HITL 升级节点（医疗版）：
    - 当同一 session 内连续 need_clarify / 空召回 达到 2 次以上时，触发人工协助。
    - 使用 user_memory 记录 streak：hitl:streak:need_clarify:{session_id} / empty_recall:{session_id}
    - 直接在 SQLite hitl_requests 表中创建记录，并在 state 中返回 hitl_id。
    """

    def node(state: Dict[str, Any]) -> Dict[str, Any]:
        # 如果前面已经给出最终答案/澄清或已存在 hitl_id，则不再触发
        if state.get("hitl_id"):
            return state
        if state.get("status") in ("answered", "clarified") and state.get("final_answer"):
            return state

        v = state.get("verification") or {}
        v_status = v.get("status") or "need_clarify"
        candidates: List[Dict[str, Any]] = state.get("candidates") or []

        # 仅在未通过验证的场景考虑 HITL
        if v_status == "pass":
            return state

        ctx = state.get("context") or {}
        memory = (ctx.get("memory") or {}) if isinstance(ctx, dict) else {}
        user_mem = (memory.get("user_memory") or {}) if isinstance(memory, dict) else {}
        session_id = ctx.get("session_id") or ""
        user_info = ctx.get("user") or {}
        user_id = user_info.get("user_id") or state.get("user_id") or ""

        if not session_id or not user_id:
            return state

        nc_key = f"hitl:streak:need_clarify:{session_id}"
        er_key = f"hitl:streak:empty_recall:{session_id}"
        try:
            nc = int(user_mem.get(nc_key, "0") or "0")
        except Exception:
            nc = 0
        try:
            er = int(user_mem.get(er_key, "0") or "0")
        except Exception:
            er = 0

        empty_recall = len(candidates) == 0

        if v_status == "need_clarify":
            nc += 1
        else:
            nc = 0

        if empty_recall:
            er += 1
        else:
            er = 0

        user_mem[nc_key] = str(nc)
        user_mem[er_key] = str(er)
        memory["user_memory"] = user_mem
        ctx["memory"] = memory
        state["context"] = ctx

        should_hitl = (nc >= 2) or (er >= 2)
        if not should_hitl:
            return state

        reason_code = "need_clarify_streak" if nc >= 2 else "empty_recall_streak"

        # 创建 HITL 请求记录（直接写 sqlite，通过 backend.models.ConversationDB）
        hitl_id = f"hitl_{uuid.uuid4().hex[:12]}"
        try:
            from backend.models import get_db_instance  # type: ignore

            db = get_db_instance()
            import json as _json

            ctx_snapshot = {
                "verification": v,
                "metrics": state.get("metrics") or {},
            }
            db.create_hitl_request(
                hitl_id=hitl_id,
                session_id=session_id,
                user_id=user_id,
                query=state.get("user_query", "") or "",
                reason_code=reason_code,
                status="open",
                context_json=_json.dumps(ctx_snapshot, ensure_ascii=False),
            )
        except Exception as e:
            logger.warning(f"[HITLEscalation] 创建 HITL 请求失败（不影响主流程）: {e}")
            return state

        # 更新 state：标记为 clarified，并告知用户已创建人工协助
        state["hitl_id"] = hitl_id
        state["hitl_reason_code"] = reason_code
        state["status"] = "clarified"
        state["answer_style"] = "clarify"
        msg = (
            f"当前根据可用证据仍然无法安全给出具体建议，已为你创建人工协助请求（编号：{hitl_id}）。\n\n"
            "建议你补充：既往疾病史、近期检查结果、正在使用的药物（含剂量和频次）、以及本次症状的详细经过，"
            "以便专业人员进一步评估。"
        )
        state["final_answer"] = msg
        state["citations"] = []

        metrics = state.get("metrics") or {}
        metrics.setdefault("hitl", {})
        metrics["hitl"]["triggered"] = True
        metrics["hitl"]["hitl_id"] = hitl_id
        metrics["hitl"]["reason_code"] = reason_code
        metrics["hitl"]["need_clarify_streak"] = nc
        metrics["hitl"]["empty_recall_streak"] = er
        state["metrics"] = metrics

        logger.info(
            f"[HITLEscalation] triggered hitl_id={hitl_id}, reason={reason_code}, "
            f"need_clarify_streak={nc}, empty_recall_streak={er}"
        )
        return state

    return node

