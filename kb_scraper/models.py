"""数据模型定义（RawItem / Chunk / KnowledgeUnit）"""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Dict, Any, List
import json
import hashlib
import re


def normalize_text(text: str) -> str:
    """
    规范化文本：去多余空格、统一换行，便于计算 hash
    
    Args:
        text: 原始文本
        
    Returns:
        规范化后的文本
    """
    if not text:
        return ""
    # 统一换行符
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    # 去除多余空格（保留单个空格）
    text = re.sub(r' +', ' ', text)
    # 去除行首行尾空格
    text = '\n'.join(line.strip() for line in text.split('\n'))
    # 去除多余空行（保留最多一个空行）
    text = re.sub(r'\n{3,}', '\n\n', text)
    # 最终去除首尾空白
    return text.strip()


def build_unit_id(
    raw_id: str,
    source_type: str,
    question: str,
    answer: str,
    source_url: str
) -> str:
    """
    生成稳定的 unit_id（必须稳定可复现）
    
    规则：sha256(raw_id + source_type + normalize(question) + normalize(answer) + source_url)
    
    Args:
        raw_id: 来源对象 id
        source_type: 来源类型
        question: 问题
        answer: 答案
        source_url: 原始链接
        
    Returns:
        unit_id (sha256 hex string)
    """
    normalized_question = normalize_text(question)
    normalized_answer = normalize_text(answer)
    content = f"{raw_id}|{source_type}|{normalized_question}|{normalized_answer}|{source_url}"
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


@dataclass
class RawItem:
    """原始数据项"""
    id: str  # raw_id
    title: str
    url: str
    updated_at: datetime
    content: str
    metadata: Dict[str, Any] = field(default_factory=dict)
    source_type: Optional[str] = None  # "dingtalk_doc" | "ticket" | "sql" 等
    content_hash: Optional[str] = None  # 内容 hash（用于增量/追溯）

    def compute_content_hash(self) -> str:
        """计算内容 hash"""
        normalized = normalize_text(self.content)
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    def to_dict(self) -> Dict[str, Any]:
        """转换为字典，用于数据库存储（保证 datetime 使用 ISO 格式）"""
        return {
            "raw_id": self.id,
            "source_type": self.source_type or "",
            "title": self.title,
            "url": self.url,
            "updated_at": self.updated_at.isoformat(),
            "content": self.content,
            "content_hash": self.content_hash or self.compute_content_hash(),
            "metadata": json.dumps(self.metadata, ensure_ascii=False),
            "created_at": datetime.utcnow().isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RawItem":
        """从字典创建对象"""
        metadata = data.get("metadata", {})
        if isinstance(metadata, str):
            try:
                metadata = json.loads(metadata)
            except Exception:
                metadata = {}

        updated_at_str = data.get("updated_at")
        if isinstance(updated_at_str, str):
            updated_at = datetime.fromisoformat(updated_at_str)
        else:
            updated_at = datetime.utcnow()

        return cls(
            id=data.get("raw_id") or data.get("id", ""),
            title=data.get("title", ""),
            url=data.get("url", ""),
            updated_at=updated_at,
            content=data.get("content", ""),
            metadata=metadata,
            source_type=data.get("source_type"),
            content_hash=data.get("content_hash"),
        )


@dataclass
class Chunk:
    """文本分块的数据结构"""
    chunk_id: str  # 推荐 sha256(raw_id + idx + text)
    raw_id: str
    source_type: str
    section_path: Optional[str] = None  # 章节路径
    text: str = ""  # 分块文本内容
    index: Optional[int] = None  # 分块索引（向后兼容）
    start: Optional[int] = None
    end: Optional[int] = None
    created_at: Optional[str] = None  # ISO 时间字符串

    @classmethod
    def build_chunk_id(cls, raw_id: str, index: int, text: str) -> str:
        """生成 chunk_id"""
        normalized = normalize_text(text)
        content = f"{raw_id}|{index}|{normalized}"
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

    def to_dict(self) -> Dict[str, Any]:
        """转换为字典"""
        return {
            "chunk_id": self.chunk_id,
            "raw_id": self.raw_id,
            "source_type": self.source_type,
            "section_path": self.section_path or "",
            "text": self.text,
            "index": self.index,
            "start": self.start,
            "end": self.end,
            "created_at": self.created_at or datetime.utcnow().isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Chunk":
        """从字典创建对象"""
        return cls(
            chunk_id=data.get("chunk_id", ""),
            raw_id=data.get("raw_id", ""),
            source_type=data.get("source_type", ""),
            section_path=data.get("section_path"),
            text=data.get("text", ""),
            index=data.get("index"),
            start=data.get("start"),
            end=data.get("end"),
            created_at=data.get("created_at"),
        )


@dataclass
class KnowledgeUnit:
    """知识单元（结构化输出）"""

    unit_id: str  # 稳定唯一（推荐 sha256）
    raw_id: str  # 来源对象 id
    source_type: str  # "dingtalk_doc" | "ticket" | "sql" 等
    title: Optional[str] = None  # 来源标题
    section_path: Optional[str] = None  # 章节路径
    chunk_id: Optional[str] = None  # 来自哪个 chunk
    question: str = ""
    answer: str = ""
    evidence: str = ""  # 原文证据片段（必须可回溯）
    source_url: str = ""  # 原始链接（必须可回溯）
    tags: List[str] = field(default_factory=list)  # 结构化标签
    entities: List[Dict[str, Any]] = field(default_factory=list)  # 抽取实体
    updated_at: str = ""  # ISO 时间（来自 raw_item.updated_at 或处理时间）
    created_at: str = ""  # ISO 时间（本条 unit 生成时间）
    content_hash: Optional[str] = None  # 来源内容 hash
    extractor_version: str = "extract_v1"  # 提取器版本
    acl: Optional[Dict[str, Any]] = None  # 预留权限字段
    metadata: Optional[Dict[str, Any]] = None  # 预留扩展字段

    # 向后兼容字段
    id: Optional[str] = None  # 兼容旧代码，映射到 unit_id
    raw_item_id: Optional[str] = None  # 兼容旧代码，映射到 raw_id
    chunk_index: Optional[int] = None  # 兼容旧代码
    content: Optional[str] = None  # 兼容旧代码
    confidence: Optional[float] = None  # 兼容旧代码

    def __post_init__(self):
        """初始化后处理：兼容旧字段"""
        if self.id and not self.unit_id:
            self.unit_id = self.id
        if self.raw_item_id and not self.raw_id:
            self.raw_id = self.raw_item_id
        if not self.created_at:
            self.created_at = datetime.utcnow().isoformat()
        if not self.updated_at:
            self.updated_at = datetime.utcnow().isoformat()

    def compute_unit_hash(self) -> str:
        """计算 unit_hash（向后兼容）"""
        return build_unit_id(
            self.raw_id,
            self.source_type,
            self.question,
            self.answer,
            self.source_url
        )

    def to_dict(self) -> Dict[str, Any]:
        """转换为字典，用于数据库存储和 JSONL 导出"""
        return {
            "unit_id": self.unit_id,
            "raw_id": self.raw_id,
            "source_type": self.source_type,
            "title": self.title or "",
            "section_path": self.section_path or "",
            "chunk_id": self.chunk_id or "",
            "question": self.question,
            "answer": self.answer,
            "evidence": self.evidence,
            "source_url": self.source_url,
            "tags": json.dumps(self.tags, ensure_ascii=False),
            "entities": json.dumps(self.entities, ensure_ascii=False),
            "updated_at": self.updated_at,
            "created_at": self.created_at,
            "content_hash": self.content_hash or "",
            "extractor_version": self.extractor_version,
            "acl": json.dumps(self.acl, ensure_ascii=False) if self.acl else "",
            "metadata": json.dumps(self.metadata, ensure_ascii=False) if self.metadata else "",
            # 向后兼容
            "id": self.unit_id,
            "raw_item_id": self.raw_id,
            "chunk_index": self.chunk_index,
            "content": self.content or "",
            "confidence": float(self.confidence) if self.confidence is not None else 0.0,
            "unit_hash": self.compute_unit_hash(),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "KnowledgeUnit":
        """从字典创建对象（兼容 JSON 字符串字段）"""
        # 解析 JSON 字符串字段
        tags = data.get("tags", [])
        if isinstance(tags, str):
            try:
                tags = json.loads(tags) if tags else []
            except Exception:
                tags = [tags] if tags else []

        entities = data.get("entities", [])
        if isinstance(entities, str):
            try:
                entities = json.loads(entities) if entities else []
            except Exception:
                entities = []

        acl = data.get("acl")
        if isinstance(acl, str):
            try:
                acl = json.loads(acl) if acl else None
            except Exception:
                acl = None

        metadata = data.get("metadata")
        if isinstance(metadata, str):
            try:
                metadata = json.loads(metadata) if metadata else None
            except Exception:
                metadata = None

        # 兼容旧字段名
        unit_id = data.get("unit_id") or data.get("id", "")
        raw_id = data.get("raw_id") or data.get("raw_item_id", "")
        source_type = data.get("source_type", "")

        return cls(
            unit_id=unit_id,
            raw_id=raw_id,
            source_type=source_type,
            title=data.get("title"),
            section_path=data.get("section_path"),
            chunk_id=data.get("chunk_id"),
            question=data.get("question", ""),
            answer=data.get("answer", ""),
            evidence=data.get("evidence", ""),
            source_url=data.get("source_url", ""),
            tags=tags,
            entities=entities,
            updated_at=data.get("updated_at", ""),
            created_at=data.get("created_at", ""),
            content_hash=data.get("content_hash"),
            extractor_version=data.get("extractor_version", "extract_v1"),
            acl=acl,
            metadata=metadata,
            # 向后兼容
            id=unit_id,
            raw_item_id=raw_id,
            chunk_index=data.get("chunk_index"),
            content=data.get("content"),
            confidence=data.get("confidence"),
        )
