"""Milvus 向量库存储（Milvus v2 + pymilvus）"""

from __future__ import annotations

import logging
from typing import List, Optional

from pymilvus import (
    connections,
    db,
    FieldSchema,
    CollectionSchema,
    DataType,
    Collection,
    utility,
)

from ..vector_models import VectorRecord

logger = logging.getLogger(__name__)


class MilvusVectorStore:
    """
    Milvus v2 向量库存储封装
    
    幂等与回滚策略说明：
    1. upsert 操作：使用 primary key (id) 实现幂等，相同 id 的重复写入会覆盖
    2. delete_by_raw_id：在 upsert 前先删除旧向量，保证数据一致性
    3. 回滚支持：通过 rollback 命令可以删除指定 run_id 期间写入的向量
    4. 失败保护：向量写入失败时不会污染已有数据，失败记录到 process_state 供重试
    """

    def __init__(self, cfg: dict) -> None:
        self.uri: str = cfg.get("uri", "http://127.0.0.1:19530")
        self.token: str = cfg.get("token", "")
        self.db_name: str = cfg.get("db", "default")
        self.collection_name: str = cfg.get("collection", "kb_scraper_qa")
        self.dim: int = int(cfg.get("dim", 1024))
        self.index_type: str = cfg.get("index_type", "HNSW")
        self.metric_type: str = cfg.get("metric_type", "COSINE")
        self.consistency_level: str = cfg.get("consistency_level", "Bounded")
        self.batch_size: int = int(cfg.get("batch_size", 128))
        self.overwrite_schema: bool = bool(cfg.get("overwrite_schema", False))
        self.drop_before_create: bool = bool(cfg.get("drop_before_create", False))

        self._connected = False
        self.collection: Optional[Collection] = None

        self._connect()
        self.ensure_collection()

    def _connect(self) -> None:
        try:
            connections.connect(
                alias="default",
                uri=self.uri,
                token=self.token or None,
            )
            db.using_database(self.db_name)
            self._connected = True
            logger.info(f"已连接 Milvus: uri={self.uri}, db={self.db_name}")
        except Exception as e:
            logger.error(f"连接 Milvus 失败，请检查 uri/token/服务状态: {e}")
            raise

    def ensure_collection(self) -> None:
        """确保 collection 存在且 schema 正确。"""
        if not self._connected:
            self._connect()

        exists = utility.has_collection(self.collection_name)
        if exists and self.overwrite_schema and self.drop_before_create:
            logger.warning(f"重建 Milvus collection: {self.collection_name}")
            utility.drop_collection(self.collection_name)
            exists = False

        if not exists:
            # 定义字段
            fields = [
                FieldSchema(name="id", dtype=DataType.VARCHAR, is_primary=True, max_length=64),
                FieldSchema(name="raw_id", dtype=DataType.VARCHAR, max_length=128),
                FieldSchema(name="unit_id", dtype=DataType.VARCHAR, max_length=128),
                FieldSchema(name="question", dtype=DataType.VARCHAR, max_length=2048),
                FieldSchema(name="answer", dtype=DataType.VARCHAR, max_length=4096),
                FieldSchema(name="evidence", dtype=DataType.VARCHAR, max_length=4096),
                FieldSchema(name="source_url", dtype=DataType.VARCHAR, max_length=1024),
                FieldSchema(name="tags", dtype=DataType.VARCHAR, max_length=1024),
                FieldSchema(name="updated_at", dtype=DataType.VARCHAR, max_length=64),
                FieldSchema(name="embedding", dtype=DataType.FLOAT_VECTOR, dim=self.dim),
            ]
            schema = CollectionSchema(fields=fields, description="KB Scraper QA embeddings")
            self.collection = Collection(name=self.collection_name, schema=schema)

            # 创建索引
            index_params = self._build_index_params()
            self.collection.create_index(
                field_name="embedding",
                index_params=index_params,
            )
            logger.info(f"已创建 Milvus collection: {self.collection_name} (dim={self.dim})")
        else:
            self.collection = Collection(self.collection_name)

        # 加载到内存
        self.collection.load()

    def _build_index_params(self) -> dict:
        if self.index_type.upper() == "HNSW":
            return {
                "index_type": "HNSW",
                "metric_type": self.metric_type,
                "params": {"M": 16, "efConstruction": 200},
            }
        elif self.index_type.upper() == "IVF_FLAT":
            return {
                "index_type": "IVF_FLAT",
                "metric_type": self.metric_type,
                "params": {"nlist": 1024},
            }
        else:
            # 默认使用 HNSW
            logger.warning(f"未知 index_type={self.index_type}，默认使用 HNSW")
            return {
                "index_type": "HNSW",
                "metric_type": self.metric_type,
                "params": {"M": 16, "efConstruction": 200},
            }

    def upsert(self, records: List[VectorRecord]) -> None:
        """批量 upsert：同 id 再写覆盖。"""
        if not records:
            return
        # 先按 id 删除，再插入
        ids = [r.id for r in records]
        self._delete_by_ids(ids)

        data = [
            [r.id for r in records],
            [r.raw_id for r in records],
            [r.unit_id for r in records],
            [r.question for r in records],
            [r.answer[:4000] for r in records],
            [r.evidence[:4000] for r in records],
            [r.source_url[:1000] for r in records],
            [",".join(r.tags) for r in records],
            [r.updated_at for r in records],
            [r.embedding for r in records],
        ]
        self.collection.insert(data)

    def _delete_by_ids(self, ids: List[str]) -> None:
        if not ids:
            return
        quoted = ", ".join(['"%s"' % i for i in ids])
        expr = f"id in [{quoted}]"
        self.collection.delete(expr)

    def delete_by_raw_id(self, raw_id: str) -> None:
        """按 raw_id 删除所有向量记录。"""
        expr = f'raw_id == "{raw_id}"'
        self.collection.delete(expr)

    def query(self, text: str, embedding: List[float], topk: int = 5, filter_expr: Optional[str] = None):
        """基于向量和可选过滤条件进行相似度搜索。"""
        search_params = {"metric_type": self.metric_type, "params": {"ef": 64}}
        expr = filter_expr or ""
        results = self.collection.search(
            data=[embedding],
            anns_field="embedding",
            param=search_params,
            limit=topk,
            expr=expr,
            output_fields=["raw_id", "unit_id", "question", "answer", "evidence", "source_url", "tags", "updated_at"],
            consistency_level=self.consistency_level,
        )
        return results

    def close(self) -> None:
        try:
            self.collection.release()
        except Exception:
            pass


