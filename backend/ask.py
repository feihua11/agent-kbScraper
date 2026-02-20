"""
问答API（支持会话记忆）
"""
import uuid
import json
import logging
from typing import Optional
from fastapi import APIRouter, HTTPException, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

try:
    from .models import ConversationDB, get_db_instance
    from .memory_service import MemoryService
    from .auth import get_current_user
except ImportError:
    from models import ConversationDB, get_db_instance
    from memory_service import MemoryService
    from auth import get_current_user
import sys
import os
from pathlib import Path

# 确保可以导入agent模块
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
    query: str
    session_id: Optional[str] = None
    mode: str = "auto"
    debug: bool = False


class AskResponse(BaseModel):
    request_id: str
    session_id: str
    message_id: Optional[str] = None  # 新增：assistant消息ID
    status: str
    route: Optional[str] = None
    intent: Optional[str] = None
    answer: Optional[str] = None
    citations: list = []
    graph: Optional[dict] = None
    debug: Optional[dict] = None


# ========== 辅助函数 ==========

def run_agent_with_context(
    query: str,
    user_id: Optional[str] = None,
    dept: Optional[str] = None,
    context: Optional[dict] = None,
    debug: bool = False
) -> AgentState:
    """
    运行Agent并注入上下文
    
    这是对原有 run_agent_once 的包装，支持context注入
    """
    # 调用原有的 run_agent_once
    state = run_agent_once(
        query=query,
        user_id=user_id,
        dept=dept,
        debug=debug
    )
    
    # 注入context到state
    if context:
        state.context = context
    
    return state


# ========== API 端点 ==========

@router.post("", response_model=AskResponse)
async def ask(
    request: AskRequest,
    current_user: dict = Depends(get_current_user)
):
    """
    同步问答接口（支持会话记忆）
    
    执行流程：
    1. 验证session_id属于当前用户
    2. 写入user message
    3. 加载memory（window + summary）
    4. 构建context并注入到Agent
    5. 执行Agent工作流
    6. 写入assistant message
    7. 更新会话摘要（如需要）
    8. 返回响应
    """
    db = get_db_instance()
    memory_service = MemoryService(db)
    user_id = current_user["user_id"]
    
    # 1. 处理session_id
    if not request.session_id:
        # 创建新会话
        session_id = f"s_{uuid.uuid4().hex[:16]}"
        title = request.query[:50] if len(request.query) > 50 else request.query
        db.create_session(session_id, user_id, title)
    else:
        session_id = request.session_id
        # 验证会话属于该用户
        session = db.get_session(session_id, user_id)
        if not session:
            raise HTTPException(status_code=403, detail="会话不存在或无权限")
    
    try:
        # 2. 立即写入user message
        user_msg_id = f"m_{uuid.uuid4().hex[:16]}"
        db.create_message(
            msg_id=user_msg_id,
            session_id=session_id,
            user_id=user_id,
            role="user",
            content=request.query
        )
        db.increment_message_count(session_id, user_id)
        
        # 3. 加载memory
        context = memory_service.build_context(session_id, user_id, current_user)
        
        # 4. 执行Agent工作流
        final_state = run_agent_with_context(
            query=request.query,
            user_id=user_id,
            dept=current_user.get("dept"),
            context=context,
            debug=request.debug
        )
        
        # 5. 写入assistant message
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
        
        # 6. 检查是否需要更新摘要
        if memory_service.should_update_summary(session_id, user_id):
            memory_service.update_summary(session_id, user_id)
        
        # 7. 构建响应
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


@router.get("/stream")
async def ask_stream(
    query: str = Query(..., description="用户问题"),
    session_id: Optional[str] = Query(None, description="会话 ID"),
    mode: str = Query("auto", description="模式"),
    debug: bool = Query(False, description="调试模式"),
    token: Optional[str] = Query(None, description="Token（用于SSE认证）")
):
    """
    流式问答接口 (SSE)（支持会话记忆）
    
    注意：SSE不支持自定义header，所以token通过query参数传递
    """
    # 处理认证（SSE不支持Bearer token，需要从query参数获取）
    current_user = None
    if token:
        try:
            import jwt
            import os
            # 使用与 auth.py 相同的 JWT 配置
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
    
    # 处理session_id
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
            # 1. 写入user message
            user_msg_id = f"m_{uuid.uuid4().hex[:16]}"
            db.create_message(
                msg_id=user_msg_id,
                session_id=session_id,
                user_id=user_id,
                role="user",
                content=query
            )
            db.increment_message_count(session_id, user_id)
            
            # 2. 加载memory
            context = memory_service.build_context(session_id, user_id, current_user)
            
            # 3. 执行Agent（非流式，但可以逐字符输出）
            final_state = run_agent_with_context(
                query=query,
                user_id=user_id,
                dept=current_user.get("dept"),
                context=context,
                debug=debug
            )
            
            # 4. 创建assistant message占位
            assistant_msg_id = f"m_{uuid.uuid4().hex[:16]}"
            answer_content = final_state.final_answer or ""
            
            # 5. 发送元数据
            yield f"event: meta\n"
            yield f"data: {json.dumps({'request_id': final_state.request_id, 'session_id': session_id, 'message_id': assistant_msg_id})}\n\n"
            
            # 6. 发送答案（逐字符流式输出）
            if answer_content:
                for char in answer_content:
                    yield f"event: delta\n"
                    yield f"data: {char}\n\n"
            
            # 7. 发送引用
            if final_state.citations:
                yield f"event: citations\n"
                yield f"data: {json.dumps(final_state.citations, ensure_ascii=False)}\n\n"
            
            # 8. 发送图谱
            if final_state.graph_hint:
                yield f"event: graph\n"
                yield f"data: {json.dumps(final_state.graph_hint, ensure_ascii=False)}\n\n"
            
            # 9. 发送调试信息
            if debug:
                yield f"event: debug\n"
                yield f"data: {json.dumps(final_state.model_dump(), ensure_ascii=False)}\n\n"
            
            # 10. 写入assistant message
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
            
            # 11. 检查是否需要更新摘要
            if memory_service.should_update_summary(session_id, user_id):
                memory_service.update_summary(session_id, user_id)
            
            # 12. 发送完成事件
            yield f"event: done\n"
            yield f"data: {json.dumps({'request_id': final_state.request_id, 'session_id': session_id, 'message_id': assistant_msg_id})}\n\n"
            
        except Exception as e:
            logger.error(f"流式问答失败: {e}", exc_info=True)
            yield f"event: error\n"
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
    
    return StreamingResponse(generate(), media_type="text/event-stream")

