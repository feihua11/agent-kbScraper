"""
问答 API 模块（支持会话记忆 + Planner 多 Agent 编排）

提供三类接口：
- POST /api/ask：同步问答，单轮调用 CoreMedicalAgent
- POST /api/ask/planner：同步问答，先 NLU 规划再单/多 Agent 调度
- GET /api/ask/stream：流式问答（SSE），单轮 CoreMedicalAgent，逐字输出答案
"""
import uuid
import json
import logging
import asyncio
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

# 兼容直接运行与包内导入
try:
    from .models import ConversationDB, get_db_instance
    from .memory_service import MemoryService
    from .auth import get_current_user
    from .planner import (
        PlannerPlan,
        Subtask,
        compose_multi_agent_answer,
        nlu_and_planning,
    )
    from .ragas_eval import evaluate_interaction
except ImportError:
    from models import ConversationDB, get_db_instance
    from memory_service import MemoryService
    from auth import get_current_user
    from planner import (
        PlannerPlan,
        Subtask,
        compose_multi_agent_answer,
        nlu_and_planning,
    )
    from ragas_eval import evaluate_interaction
import sys
import os
from pathlib import Path

# 将项目根目录加入路径，确保可导入 agent 包（LangGraph 工作流）
project_root = Path(__file__).parent.parent
os.chdir(project_root)
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from agent.graph import run_agent_once
from agent.state import AgentState

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/ask", tags=["ask"])


# ========== 请求/响应模型 ==========

class AskRequest(BaseModel):
    """同步问答请求体"""
    query: str                          # 用户问题
    session_id: Optional[str] = None    # 会话 ID，空则自动创建新会话
    mode: str = "auto"                  # 模式（预留）
    debug: bool = False                 # 是否在响应中返回完整 debug（含 state/plan）
    slots: Optional[dict] = None        # 结构化问诊槽位（年龄段/性别/主诉等），由前端 PatientCard/ClarifyForm 传入


class AskResponse(BaseModel):
    """同步问答响应体"""
    request_id: str                     # 本次请求 ID（来自 AgentState）
    session_id: str                     # 会话 ID
    message_id: Optional[str] = None   # 本条 assistant 消息 ID，用于前端展示/引用
    status: str                         # answered | clarified | failed
    route: Optional[str] = None         # 路由结果，如 hybrid_rag / planner_multi_agent
    intent: Optional[str] = None        # 意图或组合意图
    answer: Optional[str] = None        # 最终回答文本（Markdown）
    citations: list = []                # 引用列表（unit_id/title/source_url/evidence）
    graph: Optional[dict] = None        # 图谱提示（若启用 Graph-RAG）
    debug: Optional[dict] = None       # 调试信息（仅当请求 debug=true 时填充）


# ========== 辅助函数 ==========

def run_agent_with_context(
    query: str,
    user_id: Optional[str] = None,
    dept: Optional[str] = None,
    context: Optional[dict] = None,
    debug: bool = False,
    slots: Optional[dict] = None,
) -> AgentState:
    """
    运行核心医疗 Agent（LangGraph 工作流）并注入上下文。

    对 run_agent_once 的薄包装：将 context（含 session/memory/user）、slots（问诊槽位）
    传入，供 InputSafetyGate / ClinicalClarify / MedicalVerifier / MedicalAnswer 等节点使用。
    """
    return run_agent_once(
        query=query,
        user_id=user_id,
        dept=dept,
        debug=debug,
        context=context,
        slots=slots or None,
    )


# ========== API 端点 ==========

@router.post("", response_model=AskResponse)
async def ask(
    request: AskRequest,
    current_user: dict = Depends(get_current_user)
):
    """
    同步问答接口（支持会话记忆 + slots + HITL 记忆写回）。

    流程：校验/创建会话 → 写 user 消息 → 构建 context（memory + slots）→ 跑 Agent
    → 写回 HITL user_memory（跨轮次连续计数）→ 写 assistant 消息 → 按需更新摘要 → 返回 AskResponse。
    """
    db = get_db_instance()
    memory_service = MemoryService(db)
    user_id = current_user["user_id"]

    # --- 1. 会话：无 session_id 则新建，有则校验归属 ---
    if not request.session_id:
        session_id = f"s_{uuid.uuid4().hex[:16]}"
        title = request.query[:50] if len(request.query) > 50 else request.query
        db.create_session(session_id, user_id, title)
    else:
        session_id = request.session_id
        session = db.get_session(session_id, user_id)
        if not session:
            raise HTTPException(status_code=403, detail="会话不存在或无权限")

    try:
        # --- 2. 先写入 user 消息，保证对话顺序与条数统计正确 ---
        user_msg_id = f"m_{uuid.uuid4().hex[:16]}"
        db.create_message(
            msg_id=user_msg_id,
            session_id=session_id,
            user_id=user_id,
            role="user",
            content=request.query
        )
        db.increment_message_count(session_id, user_id)

        # --- 3. 构建 context：memory（近期消息 + 摘要）+ 合并前端 slots ---
        context = memory_service.build_context(session_id, user_id, current_user)
        if request.slots:
            ctx_slots = context.get("slots") or {}
            ctx_slots.update(request.slots or {})
            context["slots"] = ctx_slots

        # --- 4. 执行核心医疗 Agent（LangGraph），得到 final_state ---
        final_state = run_agent_with_context(
            query=request.query,
            user_id=user_id,
            dept=current_user.get("dept"),
            context=context,
            debug=request.debug,
            slots=request.slots or None,
        )
        # HITL 相关 user_memory（如 hitl:streak）写回 DB，下一轮可读取以做连续计数
        try:
            ctx_after = final_state.context or {}
            mem_after = (ctx_after.get("memory") or {}).get("user_memory") or {}
            for k, v in mem_after.items():
                if k.startswith("hitl:"):
                    db.set_user_memory(user_id, k, str(v))
        except Exception as e:
            logger.warning(f"持久化 HITL 记忆失败（忽略）: {e}")

        # --- 5. 写入 assistant 消息（content + meta：route/intent/citations/graph/debug）---
        assistant_msg_id = f"m_{uuid.uuid4().hex[:16]}"
        meta_json = json.dumps({
            "route": final_state.route,
            "intent": final_state.intent,
            "citations": final_state.citations,
            "request_id": final_state.request_id,
            "graph": final_state.graph_hint,
            "debug": final_state.model_dump() if request.debug else None
        }, ensure_ascii=False)

        db.create_message(
            msg_id=assistant_msg_id,
            session_id=session_id,
            user_id=user_id,
            role="assistant",
            content=final_state.final_answer or "",
            meta_json=meta_json
        )
        db.increment_message_count(session_id, user_id)

        # --- 6. 按策略判断是否更新会话摘要（用于后续轮次 memory）---
        if memory_service.should_update_summary(session_id, user_id):
            memory_service.update_summary(session_id, user_id)

        # 6.5 异步触发 RAGAS 评估（不阻塞主请求）
        try:
            asyncio.create_task(
                evaluate_interaction(
                    request_id=final_state.request_id,
                    session_id=session_id,
                    msg_id=assistant_msg_id,
                    user_id=user_id,
                    question=request.query,
                    answer=final_state.final_answer or "",
                    citations=final_state.citations or [],
                    kb_id=None,
                    model_version=None,
                )
            )
        except RuntimeError:
            # 在无事件循环环境下（例如脚本直接调用）忽略评估
            logger.warning("当前无可用事件循环，跳过本轮 RAGAS 评估。")

        # --- 7. 组装并返回 AskResponse ---
        response = AskResponse(
            request_id=final_state.request_id,
            session_id=session_id,
            message_id=assistant_msg_id,
            status="answered" if final_state.final_answer else "failed",
            route=final_state.route,
            intent=final_state.intent,
            answer=final_state.final_answer,
            citations=final_state.citations or [],
            graph=final_state.graph_hint,
            debug=final_state.model_dump() if request.debug else None
        )
        return response

    except Exception as e:
        logger.error(f"问答失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"问答时出错: {str(e)}")


@router.post("/planner", response_model=AskResponse)
async def ask_with_planner(
    request: AskRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    基于 Planner 的同步问答接口（实验性多 Agent 编排）。

    - simple_single_intent：单意图，等价于 /api/ask，一次 run_agent_with_context。
    - complex_multi_intent：多意图，拆成多个 Subtask，逐子任务调用 run_agent_once，再 compose_multi_agent_answer 合成答案。
    """
    db = get_db_instance()
    memory_service = MemoryService(db)
    user_id = current_user["user_id"]

    # --- 1. 会话：同 ask()，无则创建、有则校验归属 ---
    if not request.session_id:
        session_id = f"s_{uuid.uuid4().hex[:16]}"
        title = request.query[:50] if len(request.query) > 50 else request.query
        db.create_session(session_id, user_id, title)
    else:
        session_id = request.session_id
        session = db.get_session(session_id, user_id)
        if not session:
            raise HTTPException(status_code=403, detail="会话不存在或无权限")

    try:
        # --- 2. 写入 user 消息 ---
        user_msg_id = f"m_{uuid.uuid4().hex[:16]}"
        db.create_message(
            msg_id=user_msg_id,
            session_id=session_id,
            user_id=user_id,
            role="user",
            content=request.query,
        )
        db.increment_message_count(session_id, user_id)

        # --- 3. 构建 context（memory + slots）---
        context = memory_service.build_context(session_id, user_id, current_user)
        if request.slots:
            ctx_slots = context.get("slots") or {}
            ctx_slots.update(request.slots or {})
            context["slots"] = ctx_slots

        # --- 4. NLU + 规划：得到 task_mode（simple_single_intent / complex_multi_intent）与 subtasks ---
        plan: PlannerPlan = nlu_and_planning(
            query=request.query,
            slots=request.slots or {},
            context=context,
        )

        # ========== 单意图：直接走一次 CoreMedicalAgent，逻辑与 /api/ask 一致 ==========
        if plan.task_mode == "simple_single_intent" or not plan.subtasks:
            final_state = run_agent_with_context(
                query=request.query,
                user_id=user_id,
                dept=current_user.get("dept"),
                context=context,
                debug=request.debug,
                slots=request.slots or None,
            )
            # 将命中的 HITL 相关 user_memory 写回数据库（跨轮次连续计数）
            try:
                ctx_after = final_state.context or {}
                mem_after = (ctx_after.get("memory") or {}).get("user_memory") or {}
                for k, v in mem_after.items():
                    if k.startswith("hitl:"):
                        db.set_user_memory(user_id, k, str(v))
            except Exception as e:
                logger.warning(f"[planner] 持久化 HITL 记忆失败（忽略）: {e}")

            # 组装 debug_payload：包含原始 final_state + planner 的 plan
            debug_payload: Optional[Dict[str, Any]] = None
            if request.debug:
                debug_payload = final_state.model_dump()
                debug_payload["plan"] = plan.model_dump()

            # 写入 assistant 消息并更新计数
            assistant_msg_id = f"m_{uuid.uuid4().hex[:16]}"
            meta_json = json.dumps(
                {
                    "route": final_state.route,
                    "intent": final_state.intent,
                    "citations": final_state.citations,
                    "request_id": final_state.request_id,
                    "graph": final_state.graph_hint,
                    "debug": debug_payload,
                    "plan": plan.model_dump(),
                },
                ensure_ascii=False,
            )

            db.create_message(
                msg_id=assistant_msg_id,
                session_id=session_id,
                user_id=user_id,
                role="assistant",
                content=final_state.final_answer or "",
                meta_json=meta_json,
            )
            db.increment_message_count(session_id, user_id)

            # 按需更新会话摘要
            if memory_service.should_update_summary(session_id, user_id):
                memory_service.update_summary(session_id, user_id)

            # 异步触发 RAGAS 评估（单意图场景）
            try:
                asyncio.create_task(
                    evaluate_interaction(
                        request_id=final_state.request_id,
                        session_id=session_id,
                        msg_id=assistant_msg_id,
                        user_id=user_id,
                        question=request.query,
                        answer=final_state.final_answer or "",
                        citations=final_state.citations or [],
                        kb_id=None,
                        model_version=None,
                    )
                )
            except RuntimeError:
                logger.warning("[planner] 当前无可用事件循环，跳过本轮 RAGAS 评估。")

            return AskResponse(
                request_id=final_state.request_id,
                session_id=session_id,
                message_id=assistant_msg_id,
                status="answered" if final_state.final_answer else "failed",
                route=final_state.route,
                intent=final_state.intent,
                answer=final_state.final_answer,
                citations=final_state.citations or [],
                graph=final_state.graph_hint,
                debug=debug_payload,
            )

        # ========== 多意图：按 subtasks 逐个调用 CoreMedicalAgent，再合成答案 ==========
        sub_results: List[Dict[str, Any]] = []

        for sub in plan.subtasks:
            if not isinstance(sub, Subtask):
                sub = Subtask.model_validate(sub)  # type: ignore[arg-type]

            # 子任务槽位：基础 request.slots + 子任务 slots_override，供 ClinicalClarify 等使用
            sub_slots: Dict[str, Any] = dict(request.slots or {})
            if sub.slots_override:
                sub_slots.update(sub.slots_override)

            # 本子任务专用 context，slots 与 sub_slots 一致
            sub_context: Dict[str, Any] = dict(context) if context else {}
            if "slots" not in sub_context:
                sub_context["slots"] = {}
            sub_context["slots"] = dict(sub_slots)

            st = run_agent_once(
                query=sub.query,
                user_id=user_id,
                dept=current_user.get("dept"),
                debug=request.debug,
                context=sub_context,
                slots=sub_slots or None,
            )

            sub_results.append(
                {"id": sub.id, "intent": sub.intent, "state": st}
            )

            # 每个子任务执行后写回 HITL user_memory（跨轮次连续计数）
            try:
                ctx_after = st.context or {}
                mem_after = (ctx_after.get("memory") or {}).get("user_memory") or {}
                for k, v in mem_after.items():
                    if k.startswith("hitl:"):
                        db.set_user_memory(user_id, k, str(v))
            except Exception as e:
                logger.warning(f"[planner] 子任务持久化 HITL 记忆失败（忽略）: {e}")

        # 多子任务答案与引用合成（compose_multi_agent_answer）
        final_answer, citations = compose_multi_agent_answer(
            user_query=request.query,
            subtasks=sub_results,
        )

        assistant_msg_id = f"m_{uuid.uuid4().hex[:16]}"

        # 整体 request_id 取第一个子任务；组合意图为各子任务 intent 用 " + " 拼接
        if sub_results:
            first_state: AgentState = sub_results[0]["state"]  # type: ignore[assignment]
            request_id = first_state.request_id
        else:
            request_id = "planner"
        combined_intent = (
            " + ".join({sr["intent"] for sr in sub_results}) or plan.primary_intent
        )

        # 若任一子任务触发 HITL，status 设为 clarified，便于前端展示 HitlCard
        hitl_ids: List[str] = []
        for sr in sub_results:
            hid = getattr(sr["state"], "hitl_id", None)
            if hid:
                hitl_ids.append(hid)
        has_hitl = len(hitl_ids) > 0
        status = "clarified" if has_hitl else ("answered" if final_answer else "failed")

        # debug 信息：plan + 各子任务 state；有 HITL 时带上 hitl_id/hitl_ids 供前端 HitlCard 使用
        debug_payload: Optional[Dict[str, Any]] = None
        if request.debug or has_hitl:
            debug_payload = {}
            if request.debug:
                debug_payload["plan"] = plan.model_dump()
                debug_payload["sub_results"] = [
                    {
                        "id": sr["id"],
                        "intent": sr["intent"],
                        "state": sr["state"].model_dump(),
                    }
                    for sr in sub_results
                ]
            if has_hitl:
                debug_payload["hitl_id"] = hitl_ids[0]
                debug_payload["hitl_ids"] = hitl_ids

        meta_json = json.dumps(
            {
                "route": "planner_multi_agent",
                "intent": combined_intent,
                "citations": citations,
                "request_id": request_id,
                "graph": None,
                "debug": debug_payload,
            },
            ensure_ascii=False,
        )

        # 写入多意图合成的 assistant 消息
        db.create_message(
            msg_id=assistant_msg_id,
            session_id=session_id,
            user_id=user_id,
            role="assistant",
            content=final_answer or "",
            meta_json=meta_json,
        )
        db.increment_message_count(session_id, user_id)

        if memory_service.should_update_summary(session_id, user_id):
            memory_service.update_summary(session_id, user_id)

        # 异步触发 RAGAS 评估（多意图场景：使用合成后的最终答案与 citations）
        try:
            asyncio.create_task(
                evaluate_interaction(
                    request_id=request_id,
                    session_id=session_id,
                    msg_id=assistant_msg_id,
                    user_id=user_id,
                    question=request.query,
                    answer=final_answer or "",
                    citations=citations or [],
                    kb_id=None,
                    model_version=None,
                )
            )
        except RuntimeError:
            logger.warning("[planner-multi] 当前无可用事件循环，跳过本轮 RAGAS 评估。")

        return AskResponse(
            request_id=request_id,
            session_id=session_id,
            message_id=assistant_msg_id,
            status=status,
            route="planner_multi_agent",
            intent=combined_intent,
            answer=final_answer,
            citations=citations,
            graph=None,
            debug=debug_payload,
        )

    except Exception as e:
        logger.error(f"[planner] 问答失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"问答时出错: {str(e)}")


@router.get("/stream")
async def ask_stream(
    query: str = Query(..., description="用户问题"),
    session_id: Optional[str] = Query(None, description="会话 ID"),
    mode: str = Query("auto", description="模式"),
    debug: bool = Query(False, description="调试模式"),
    token: Optional[str] = Query(None, description="Token（用于SSE认证）"),
    slots: Optional[str] = Query(None, description="结构化问诊槽位（JSON 编码，可选）"),
):
    """
    流式问答接口 (SSE)，支持会话记忆与 slots。

    SSE 无法带自定义 Header，因此通过 query 参数 token 做认证；slots 为 JSON 字符串（可 URL 编码）。
    事件顺序：meta → delta（逐字）→ citations → graph → debug（可选）→ 写库与更新摘要 → done；异常时发送 error。
    """
    # --- 认证：从 query 的 token 解析 JWT，与 auth.py 配置一致 ---
    current_user = None
    if token:
        try:
            import jwt
            import os
            SECRET_KEY = os.getenv("JWT_SECRET_KEY", "your-secret-key-change-in-production")
            ALGORITHM = "HS256"
            payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
            user_id_from_token = payload.get("sub")
            if user_id_from_token:
                db_temp = get_db_instance()
                user = db_temp.get_user_by_id(user_id_from_token)
                if user:
                    current_user = {
                        "user_id": user["user_id"],
                        "username": user["username"],
                        "dept": user.get("dept"),
                        "role": user.get("role", "user")
                    }
        except Exception as e:
            logger.warning(f"从token解析用户失败: {e}", exc_info=True)

    if not current_user:
        raise HTTPException(status_code=401, detail="未认证，请提供有效的token")

    db = get_db_instance()
    memory_service = MemoryService(db)
    user_id = current_user["user_id"]

    # --- 会话：无则创建、有则校验归属 ---
    if not session_id:
        session_id = f"s_{uuid.uuid4().hex[:16]}"
        title = query[:50] if len(query) > 50 else query
        db.create_session(session_id, user_id, title)
    else:
        session = db.get_session(session_id, user_id)
        if not session:
            raise HTTPException(status_code=403, detail="会话不存在或无权限")

    async def generate():
        assistant_msg_id = None
        try:
            # 1. 写入 user 消息
            user_msg_id = f"m_{uuid.uuid4().hex[:16]}"
            db.create_message(
                msg_id=user_msg_id,
                session_id=session_id,
                user_id=user_id,
                role="user",
                content=query
            )
            db.increment_message_count(session_id, user_id)

            # 2. 构建 context；slots 从 query 参数解析（JSON，可选 URL 解码）
            context = memory_service.build_context(session_id, user_id, current_user)
            parsed_slots = None
            if slots:
                try:
                    import urllib.parse
                    decoded = urllib.parse.unquote(slots)
                    parsed_slots = json.loads(decoded)
                except Exception as e:
                    logger.warning(f"SSE slots 解析失败，将忽略 slots 参数: {e}")
                    parsed_slots = None
            if parsed_slots:
                ctx_slots = context.get("slots") or {}
                ctx_slots.update(parsed_slots or {})
                context["slots"] = ctx_slots

            # 3. 执行 Agent（内部仍为单次完整运行，流式仅体现在答案逐字推送）
            final_state = run_agent_with_context(
                query=query,
                user_id=user_id,
                dept=current_user.get("dept"),
                context=context,
                debug=debug,
                slots=parsed_slots or None,
            )

            assistant_msg_id = f"m_{uuid.uuid4().hex[:16]}"
            answer_content = final_state.final_answer or ""

            # 4. SSE：meta（request_id / session_id / message_id）
            yield f"event: meta\n"
            yield f"data: {json.dumps({'request_id': final_state.request_id, 'session_id': session_id, 'message_id': assistant_msg_id})}\n\n"

            # 5. SSE：delta 逐字推送答案
            if answer_content:
                for char in answer_content:
                    yield f"event: delta\n"
                    yield f"data: {char}\n\n"

            # 6. SSE：citations
            if final_state.citations:
                yield f"event: citations\n"
                yield f"data: {json.dumps(final_state.citations, ensure_ascii=False)}\n\n"

            # 7. SSE：graph
            if final_state.graph_hint:
                yield f"event: graph\n"
                yield f"data: {json.dumps(final_state.graph_hint, ensure_ascii=False)}\n\n"

            # 8. SSE：debug（仅当 debug=true）
            if debug:
                yield f"event: debug\n"
                yield f"data: {json.dumps(final_state.model_dump(), ensure_ascii=False)}\n\n"

            # 9. 写入 assistant 消息并更新计数
            meta_json = json.dumps({
                "route": final_state.route,
                "intent": final_state.intent,
                "citations": final_state.citations,
                "request_id": final_state.request_id,
                "graph": final_state.graph_hint,
                "debug": final_state.model_dump() if debug else None
            }, ensure_ascii=False)

            db.create_message(
                msg_id=assistant_msg_id,
                session_id=session_id,
                user_id=user_id,
                role="assistant",
                content=answer_content,
                meta_json=meta_json
            )
            db.increment_message_count(session_id, user_id)

            # 10. 按需更新会话摘要
            if memory_service.should_update_summary(session_id, user_id):
                memory_service.update_summary(session_id, user_id)

            # 10.5 异步触发 RAGAS 评估（流式接口）
            try:
                asyncio.create_task(
                    evaluate_interaction(
                        request_id=final_state.request_id,
                        session_id=session_id,
                        msg_id=assistant_msg_id,
                        user_id=user_id,
                        question=query,
                        answer=answer_content,
                        citations=final_state.citations or [],
                        kb_id=None,
                        model_version=None,
                    )
                )
            except RuntimeError:
                logger.warning("[stream] 当前无可用事件循环，跳过本轮 RAGAS 评估。")

            # 11. SSE：done
            yield f"event: done\n"
            yield f"data: {json.dumps({'request_id': final_state.request_id, 'session_id': session_id, 'message_id': assistant_msg_id})}\n\n"

        except Exception as e:
            logger.error(f"流式问答失败: {e}", exc_info=True)
            yield f"event: error\n"
            yield f"data: {json.dumps({'error': str(e)})}\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")

