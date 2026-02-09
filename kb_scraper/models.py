"""数据模型定义"""
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Optional, Dict, Any
import json


@dataclass
class RawItem:
    """原始数据项"""
    id: str
    title: str
    url: str
    updated_at: datetime
    content: str
    metadata: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        """转换为字典，用于数据库存储"""
        return {
            'id': self.id,
            'title': self.title,
            'url': self.url,
            'updated_at': self.updated_at.isoformat(),
            'content': self.content,
            'metadata': json.dumps(self.metadata, ensure_ascii=False)
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'RawItem':
        """从字典创建对象"""
        return cls(
            id=data['id'],
            title=data['title'],
            url=data['url'],
            updated_at=datetime.fromisoformat(data['updated_at']),
            content=data['content'],
            metadata=json.loads(data['metadata']) if isinstance(data['metadata'], str) else data['metadata']
        )


@dataclass
class KnowledgeUnit:
    """知识单元"""
    id: str
    raw_item_id: str
    chunk_index: int
    content: str
    extracted_data: Dict[str, Any]
    metadata: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        """转换为字典，用于数据库存储和 JSONL 导出"""
        return {
            'id': self.id,
            'raw_item_id': self.raw_item_id,
            'chunk_index': self.chunk_index,
            'content': self.content,
            'extracted_data': self.extracted_data,
            'metadata': self.metadata
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'KnowledgeUnit':
        """从字典创建对象"""
        return cls(
            id=data['id'],
            raw_item_id=data['raw_item_id'],
            chunk_index=data['chunk_index'],
            content=data['content'],
            extracted_data=data['extracted_data'] if isinstance(data['extracted_data'], dict) else json.loads(data['extracted_data']),
            metadata=data['metadata'] if isinstance(data['metadata'], dict) else json.loads(data['metadata'])
        )

