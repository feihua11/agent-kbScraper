"""向量相关数据模型"""
from dataclasses import dataclass
from typing import List, Optional


@dataclass
class VectorRecord:
    """用于向量库同步的一条记录"""

    id: str
    raw_id: str
    unit_id: str
    question: str
    answer: str
    evidence: str
    source_url: str
    tags: List[str]
    updated_at: str
    embedding: Optional[List[float]] = None








