"""轻量知识图谱节点与关系的逻辑 schema 定义。

仅在 Python 侧用于规范字段命名，Neo4j 侧通过 Cypher MERGE 创建。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class MetricNode:
    metric_id: str
    name: str
    aliases: List[str] = field(default_factory=list)
    description: Optional[str] = None
    source_type: str = "doc"
    raw_id: str = ""
    source_url: str = ""
    updated_at: str = ""


@dataclass
class SystemNode:
    system_id: str
    name: str
    aliases: List[str] = field(default_factory=list)
    owner: Optional[str] = None
    source_url: Optional[str] = None


@dataclass
class TableNode:
    table_id: str
    db: Optional[str] = None
    name: Optional[str] = None
    full_name: Optional[str] = None
    owner: Optional[str] = None
    source_url: Optional[str] = None


@dataclass
class FieldNode:
    field_id: str
    name: str
    type: Optional[str] = None
    description: Optional[str] = None


@dataclass
class DocNode:
    doc_id: str  # = raw_id
    title: Optional[str] = None
    url: Optional[str] = None
    source_type: Optional[str] = None
    updated_at: Optional[str] = None


@dataclass
class TicketNode:
    ticket_id: str  # = raw_id
    title: Optional[str] = None
    status: Optional[str] = None
    url: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


def as_props(obj) -> Dict[str, Any]:
    """将 dataclass 转为可写入 Neo4j 的属性字典（去除 None）。"""
    from dataclasses import asdict

    d = asdict(obj)
    return {k: v for k, v in d.items() if v is not None}































