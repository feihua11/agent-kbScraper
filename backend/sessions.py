"""
会话管理 API

负责「对话列表页」相关的增删改查：
- 创建会话
- 获取会话列表 / 会话详情
- 更新会话标题
- 删除/清空会话
- 获取某个会话下的消息列表
"""
import uuid
from typing import Optional, List
from fastapi import APIRouter, HTTPException, Depends, Query
from pydantic import BaseModel
import logging

try:
    from .models import ConversationDB, get_db_instance
    from .auth import get_current_user
except ImportError:
    from models import ConversationDB, get_db_instance
    from auth import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


# ========== 请求/响应模型 ==========

class CreateSessionRequest(BaseModel):
    """创建会话时前端可指定标题；为空则使用默认“新会话”"""
    title: Optional[str] = None


class SessionResponse(BaseModel):
    """单个会话的基本信息（用于会话列表和详情）"""
    session_id: str              # 会话 ID（s_xxx）
    title: str                   # 会话标题
    summary: Optional[str] = None  # 会话摘要（由后端定期生成，可为空）
    message_count: int           # 会话内消息条数
    created_at: str              # 创建时间
    updated_at: str              # 最近更新时间


class SessionListResponse(BaseModel):
    """会话列表响应"""
    items: List[SessionResponse]


class UpdateSessionRequest(BaseModel):
    """更新会话标题"""
    title: str


class MessageResponse(BaseModel):
    """单条消息的结构"""
    msg_id: str                  # 消息 ID（m_xxx）
    role: str                    # 角色：user / assistant / system 等
    content: str                 # 文本内容（通常为 Markdown）
    created_at: str              # 消息创建时间
    meta: Optional[dict] = None  # 额外元信息（从 meta_json 反序列化），如 route/intent/citations/hitl 等


class MessageListResponse(BaseModel):
    """消息列表响应"""
    items: List[MessageResponse]


# ========== API 端点 ==========

@router.post("", response_model=SessionResponse)
async def create_session(
    request: CreateSessionRequest,
    current_user: dict = Depends(get_current_user)
):
    """创建新会话，返回完整会话信息"""
    db = get_db_instance()
    user_id = current_user["user_id"]
    
    session_id = f"s_{uuid.uuid4().hex[:16]}"
    title = request.title or "新会话"
    
    success = db.create_session(session_id, user_id, title)
    if not success:
        raise HTTPException(status_code=500, detail="创建会话失败")
    
    session = db.get_session(session_id, user_id)
    if not session:
        raise HTTPException(status_code=500, detail="获取会话失败")
    
    return SessionResponse(
        session_id=session["session_id"],
        title=session["title"],
        summary=session["summary"],
        message_count=session["message_count"],
        created_at=session["created_at"],
        updated_at=session["updated_at"]
    )


@router.get("", response_model=SessionListResponse)
async def list_sessions(
    limit: int = Query(50, ge=1, le=100),
    current_user: dict = Depends(get_current_user)
):
    """
    获取当前用户的会话列表（按时间倒序，带上摘要和消息数量）。

    - limit：最多返回多少条，用于前端分页/无限滚动。
    """
    db = get_db_instance()
    user_id = current_user["user_id"]
    
    sessions = db.list_sessions(user_id, limit)
    
    return SessionListResponse(
        items=[
            SessionResponse(
                session_id=s["session_id"],
                title=s["title"],
                summary=s["summary"],
                message_count=s["message_count"],
                created_at=s["created_at"],
                updated_at=s["updated_at"]
            )
            for s in sessions
        ]
    )


@router.get("/{session_id}", response_model=SessionResponse)
async def get_session(
    session_id: str,
    current_user: dict = Depends(get_current_user)
):
    """获取单个会话详情（需保证会话属于当前登录用户）"""
    db = get_db_instance()
    user_id = current_user["user_id"]
    
    session = db.get_session(session_id, user_id)
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")
    
    return SessionResponse(
        session_id=session["session_id"],
        title=session["title"],
        summary=session["summary"],
        message_count=session["message_count"],
        created_at=session["created_at"],
        updated_at=session["updated_at"]
    )


@router.patch("/{session_id}", response_model=SessionResponse)
async def update_session(
    session_id: str,
    request: UpdateSessionRequest,
    current_user: dict = Depends(get_current_user)
):
    """更新会话标题（只允许修改标题字段）"""
    db = get_db_instance()
    user_id = current_user["user_id"]
    
    success = db.update_session_title(session_id, user_id, request.title)
    if not success:
        raise HTTPException(status_code=404, detail="会话不存在")
    
    session = db.get_session(session_id, user_id)
    return SessionResponse(
        session_id=session["session_id"],
        title=session["title"],
        summary=session["summary"],
        message_count=session["message_count"],
        created_at=session["created_at"],
        updated_at=session["updated_at"]
    )


@router.delete("/{session_id}")
async def delete_session(
    session_id: str,
    current_user: dict = Depends(get_current_user)
):
    """
    删除会话（通常为软删除）。

    - 删除后前端不再展示该会话；
    - 实际实现由 DB 层决定：可能是打删除标记，或级联删除消息。
    """
    db = get_db_instance()
    user_id = current_user["user_id"]
    
    success = db.delete_session(session_id, user_id)
    if not success:
        raise HTTPException(status_code=404, detail="会话不存在")
    
    return {"message": "删除成功"}


@router.post("/{session_id}/clear")
async def clear_session(
    session_id: str,
    current_user: dict = Depends(get_current_user)
):
    """
    清空会话内的所有消息，但保留会话本身（session 记录仍然存在）。

    常见用法：用户希望“从头开始问诊”，但不想新建一个会话。
    """
    db = get_db_instance()
    user_id = current_user["user_id"]
    
    success = db.clear_session(session_id, user_id)
    if not success:
        raise HTTPException(status_code=404, detail="会话不存在")
    
    return {"message": "清空成功"}


@router.get("/{session_id}/messages", response_model=MessageListResponse)
async def list_messages(
    session_id: str,
    limit: int = Query(50, ge=1, le=100),
    before: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user)
):
    """
    获取某个会话下的消息列表，按时间倒序（或游标）返回。

    - limit：最多返回多少条；
    - before：游标（msg_id 或时间），用于向上翻页。
    """
    db = get_db_instance()
    user_id = current_user["user_id"]
    
    # 验证会话属于该用户，防止越权访问他人的会话
    session = db.get_session(session_id, user_id)
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")
    
    # 从数据库获取消息列表，底层可根据 limit 和 before 做分页
    messages = db.list_messages(session_id, user_id, limit, before)
    
    result = []
    for msg in messages:
        meta = None  # 默认无元数据
        if msg["meta_json"]:
            import json
            try:
                # meta_json 是字符串，这里反序列化成 dict，前端可直接使用
                meta = json.loads(msg["meta_json"])
            except:
                pass
        
        result.append(MessageResponse(
            msg_id=msg["msg_id"],
            role=msg["role"],
            content=msg["content"],
            created_at=msg["created_at"],
            meta=meta
        ))
    
    return MessageListResponse(items=result)

