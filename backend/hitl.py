from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

try:
    from .models import get_db_instance, ConversationDB
    from .auth import get_current_user
except ImportError:
    from models import get_db_instance, ConversationDB  # type: ignore
    from auth import get_current_user  # type: ignore

from kb_scraper.config import load_config
from kb_scraper.store.database import DatabaseStore
from kb_scraper.models import KnowledgeUnit

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/hitl", tags=["hitl"])


class HitlCreateRequest(BaseModel):
    session_id: str
    query: str
    reason_code: str
    context_json: Optional[Dict[str, Any]] = None


class HitlCommentRequest(BaseModel):
    content: str


class HitlResolveRequest(BaseModel):
    answer: str
    evidence_source: Optional[str] = None
    extra: Optional[Dict[str, Any]] = None


@router.post("/create")
async def create_hitl(
    body: HitlCreateRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    db: ConversationDB = get_db_instance()
    user_id = current_user["user_id"]
    hitl_id = f"h_{user_id[:4]}_{body.session_id[:4]}"

    ok = db.create_hitl_request(
        hitl_id=hitl_id,
        session_id=body.session_id,
        user_id=user_id,
        query=body.query,
        reason_code=body.reason_code,
        status="open",
        context_json=(body.context_json and __import__("json").dumps(body.context_json, ensure_ascii=False)) or "{}",
    )
    if not ok:
        raise HTTPException(status_code=500, detail="创建 HITL 请求失败")
    return {"hitl_id": hitl_id, "status": "open"}


@router.get("/{hitl_id}")
async def get_hitl(
    hitl_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    db: ConversationDB = get_db_instance()
    rec = db.get_hitl_request(hitl_id)
    if not rec:
        raise HTTPException(status_code=404, detail="HITL 请求不存在")
    # 简单权限：只能看自己的 HITL，或管理员
    if rec["user_id"] != current_user["user_id"] and current_user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="无权查看该 HITL 请求")
    comments = db.list_hitl_comments(hitl_id)
    rec["comments"] = comments
    return rec


@router.post("/{hitl_id}/comment")
async def add_comment(
    hitl_id: str,
    body: HitlCommentRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    db: ConversationDB = get_db_instance()
    rec = db.get_hitl_request(hitl_id)
    if not rec:
        raise HTTPException(status_code=404, detail="HITL 请求不存在")
    role = "staff" if current_user.get("role") in ("admin", "staff") else "user"
    ok = db.add_hitl_comment(hitl_id=hitl_id, user_id=current_user["user_id"], role=role, content=body.content)
    if not ok:
        raise HTTPException(status_code=500, detail="添加评论失败")
    return {"ok": True}


@router.post("/{hitl_id}/resolve")
async def resolve_hitl(
    hitl_id: str,
    body: HitlResolveRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    # 仅管理员/客服可标记解决
    if current_user.get("role") not in ("admin", "staff"):
        raise HTTPException(status_code=403, detail="仅管理员或客服可以解决 HITL 请求")

    db: ConversationDB = get_db_instance()
    rec = db.get_hitl_request(hitl_id)
    if not rec:
        raise HTTPException(status_code=404, detail="HITL 请求不存在")

    ok = db.resolve_hitl_request(
        hitl_id=hitl_id,
        resolver_user_id=current_user["user_id"],
        answer=body.answer,
        evidence_source=body.evidence_source,
        extra=body.extra,
    )
    if not ok:
        raise HTTPException(status_code=500, detail="更新 HITL 状态失败")

    # 将人工答案写入知识库（仅保存结构化记录，向量同步由离线任务处理）
    try:
        cfg = load_config()
        db_path = cfg.get("store", {}).get("db_path", "kb_scraper.db")
        kb_store = DatabaseStore(db_path=db_path)
        # 简单构造一个 KnowledgeUnit
        raw_id = rec.get("session_id") or hitl_id
        ku = KnowledgeUnit(
            unit_id=f"hitl_{hitl_id}",
            raw_id=raw_id,
            source_type="hitl_manual",
            title=body.evidence_source or f"HITL 手工回答 {hitl_id}",
            question=rec.get("query", ""),
            answer=body.answer,
            evidence=body.answer,
            source_url=body.evidence_source or "",
            tags=["hitl", "manual"],
            entities=[],
        )
        kb_store.save_knowledge_unit(ku)
    except Exception as e:
        logger.warning(f"写入 HITL KnowledgeUnit 失败（不影响主流程）: {e}")

    return {"hitl_id": hitl_id, "status": "resolved"}

