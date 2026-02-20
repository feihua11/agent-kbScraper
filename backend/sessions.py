"""
会话管理API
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
    title: Optional[str] = None


class SessionResponse(BaseModel):
    session_id: str
    title: str
    summary: Optional[str] = None
    message_count: int
    created_at: str
    updated_at: str


class SessionListResponse(BaseModel):
    items: List[SessionResponse]


class UpdateSessionRequest(BaseModel):
    title: str


class MessageResponse(BaseModel):
    msg_id: str
    role: str
    content: str
    created_at: str
    meta: Optional[dict] = None


class MessageListResponse(BaseModel):
    items: List[MessageResponse]


# ========== API 端点 ==========

@router.post("", response_model=SessionResponse)
async def create_session(
    request: CreateSessionRequest,
    current_user: dict = Depends(get_current_user)
):
    """创建新会话"""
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
    """获取会话列表"""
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
    """获取会话详情"""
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
    """更新会话标题"""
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
    """删除会话（软删除）"""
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
    """清空会话消息"""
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
    """获取会话消息列表"""
    db = get_db_instance()
    user_id = current_user["user_id"]
    
    # 验证会话属于该用户
    session = db.get_session(session_id, user_id)
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")
    
    messages = db.list_messages(session_id, user_id, limit, before)
    
    result = []
    for msg in messages:
        meta = None
        if msg["meta_json"]:
            import json
            try:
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

