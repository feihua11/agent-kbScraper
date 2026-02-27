"""
系统监控相关 API：
- 基于 ragas_metrics 表提供 RAG 质量指标概览与样本下钻接口
"""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

try:
    from .models import get_db_instance
    from .auth import get_current_user
except ImportError:  # 兼容直接运行
    from models import get_db_instance  # type: ignore
    from auth import get_current_user  # type: ignore


router = APIRouter(prefix="/api/monitoring", tags=["monitoring"])


class RagasOverview(BaseModel):
    overview: Dict[str, Any]
    time_series: List[Dict[str, Any]]
    by_kb: List[Dict[str, Any]]
    by_model: List[Dict[str, Any]]


class RagasSample(BaseModel):
    eval_id: str
    request_id: Optional[str] = None
    session_id: Optional[str] = None
    msg_id: Optional[str] = None
    user_id: Optional[str] = None
    kb_id: Optional[str] = None
    model_version: Optional[str] = None
    question: str
    answer: str
    contexts_json: Optional[str] = None
    context_recall: Optional[float] = None
    context_precision: Optional[float] = None
    faithfulness: Optional[float] = None
    answer_relevance: Optional[float] = None
    created_at: str


class RagasSamplesResponse(BaseModel):
    items: List[RagasSample]


@router.get("/ragas/overview", response_model=RagasOverview)
async def get_ragas_overview(
    from_ts: Optional[str] = Query(
        None,
        description="起始时间（ISO8601），例如 2024-01-01T00:00:00",
    ),
    to_ts: Optional[str] = Query(
        None,
        description="结束时间（ISO8601），例如 2024-01-31T23:59:59",
    ),
    kb_id: Optional[str] = Query(None, description="可选：按知识库过滤"),
    model_version: Optional[str] = Query(None, description="可选：按模型版本过滤"),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    获取 RAGAS 指标概览：
    - overview：当前筛选条件下的整体均值与样本数
    - time_series：按天聚合的指标时间序列
    - by_kb：按知识库聚合
    - by_model：按模型版本聚合
    """
    # 如需限制仅管理员可访问，可取消下方注释：
    # if current_user.get("role") != "admin":
    #     raise HTTPException(status_code=403, detail="仅管理员可访问监控概览")

    db = get_db_instance()
    data = db.get_ragas_overview(
        from_ts=from_ts,
        to_ts=to_ts,
        kb_id=kb_id,
        model_version=model_version,
    )
    return RagasOverview(**data)


@router.get("/ragas/samples", response_model=RagasSamplesResponse)
async def get_ragas_samples(
    kb_id: Optional[str] = Query(None, description="可选：按知识库过滤"),
    model_version: Optional[str] = Query(None, description="可选：按模型版本过滤"),
    metric: str = Query(
        "faithfulness",
        description="按哪个指标排序：faithfulness/context_recall/context_precision/answer_relevance",
    ),
    order: str = Query(
        "asc",
        description="排序方向：asc | desc，默认 asc（方便看最差样本）",
    ),
    limit: int = Query(50, ge=1, le=200),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    获取若干条样本，用于在前端监控页下钻查看。

    默认按 faithfulness 升序，方便快速定位“最不忠实”的答案。
    """
    # 如需限制仅管理员可访问，可取消下方注释：
    # if current_user.get("role") != "admin":
    #     raise HTTPException(status_code=403, detail="仅管理员可访问监控样本")

    db = get_db_instance()
    rows = db.list_ragas_samples(
        kb_id=kb_id,
        model_version=model_version,
        metric=metric,
        order=order,
        limit=limit,
    )
    items = [RagasSample(**row) for row in rows]
    return RagasSamplesResponse(items=items)

