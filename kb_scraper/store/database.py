"""数据库存储实现"""
import sqlite3
import json
import logging
from pathlib import Path
from typing import List, Optional
from datetime import datetime

from ..models import RawItem, KnowledgeUnit

logger = logging.getLogger(__name__)


class DatabaseStore:
    """SQLite 数据库存储"""

    def __init__(self, db_path: str = "kb_scraper.db"):
        self.db_path = db_path
        self._init_db()

    def _init_db(self):
        """初始化数据库表"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()

        # 创建 raw_items 表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS raw_items (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                content TEXT NOT NULL,
                metadata TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 创建 knowledge_units 表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS knowledge_units (
                id TEXT PRIMARY KEY,
                raw_item_id TEXT NOT NULL,
                chunk_index INTEGER NOT NULL,
                content TEXT NOT NULL,
                extracted_data TEXT NOT NULL,
                metadata TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (raw_item_id) REFERENCES raw_items(id)
            )
        """)

        # 创建索引
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_raw_items_updated_at ON raw_items(updated_at)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_knowledge_units_raw_item_id ON knowledge_units(raw_item_id)")

        conn.commit()
        conn.close()
        logger.info(f"数据库初始化完成: {self.db_path}")

    def save_raw_item(self, item: RawItem) -> bool:
        """保存原始数据项"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            data = item.to_dict()
            cursor.execute("""
                INSERT OR REPLACE INTO raw_items (id, title, url, updated_at, content, metadata)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                data['id'],
                data['title'],
                data['url'],
                data['updated_at'],
                data['content'],
                data['metadata']
            ))
            conn.commit()
            conn.close()
            logger.debug(f"保存 RawItem: {item.id}")
            return True
        except Exception as e:
            logger.error(f"保存 RawItem 失败: {e}")
            return False

    def get_raw_items(self, limit: Optional[int] = None, incremental: bool = False) -> List[RawItem]:
        """获取原始数据项列表"""
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()

            if incremental:
                # 增量处理：只获取未处理的项
                processed_ids = self.get_processed_raw_item_ids()
                if processed_ids:
                    placeholders = ','.join(['?'] * len(processed_ids))
                    query = f"SELECT * FROM raw_items WHERE id NOT IN ({placeholders})"
                    params = list(processed_ids)
                else:
                    query = "SELECT * FROM raw_items"
                    params = []
                logger.info(f"增量模式：已处理 {len(processed_ids)} 项，将获取未处理项")
            else:
                query = "SELECT * FROM raw_items"
                params = []

            query += " ORDER BY updated_at DESC"
            if limit:
                query += " LIMIT ?"
                params.append(limit)

            cursor.execute(query, params)
            rows = cursor.fetchall()
            conn.close()

            items = [RawItem.from_dict(dict(row)) for row in rows]
            logger.info(f"获取到 {len(items)} 个 RawItem")
            return items
        except Exception as e:
            logger.error(f"获取 RawItem 失败: {e}")
            return []

    def save_knowledge_unit(self, unit: KnowledgeUnit) -> bool:
        """保存知识单元"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            data = unit.to_dict()
            cursor.execute("""
                INSERT OR REPLACE INTO knowledge_units 
                (id, raw_item_id, chunk_index, content, extracted_data, metadata)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                data['id'],
                data['raw_item_id'],
                data['chunk_index'],
                data['content'],
                json.dumps(data['extracted_data'], ensure_ascii=False),
                json.dumps(data['metadata'], ensure_ascii=False)
            ))
            conn.commit()
            conn.close()
            logger.debug(f"保存 KnowledgeUnit: {unit.id}")
            return True
        except Exception as e:
            logger.error(f"保存 KnowledgeUnit 失败: {e}")
            return False

    def get_processed_raw_item_ids(self) -> set:
        """获取已处理的 raw_item_id 集合（用于增量处理）"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute("SELECT DISTINCT raw_item_id FROM knowledge_units")
            ids = {row[0] for row in cursor.fetchall()}
            conn.close()
            return ids
        except Exception as e:
            logger.error(f"获取已处理项失败: {e}")
            return set()

