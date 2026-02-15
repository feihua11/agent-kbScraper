"""SQLite 增量处理状态管理"""
import hashlib
import json
import logging
import sqlite3
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)


class SQLiteProcessState:
    """
    处理状态表：process_state

    表结构：
      - raw_id TEXT PRIMARY KEY
      - content_hash TEXT
      - last_processed_at TEXT (ISO 格式)
      - status TEXT            (success / failed / 其它状态)
      - error TEXT             (最近一次错误信息)
    """

    def __init__(self, db_path: str = "kb_scraper.db") -> None:
        self.db_path = db_path
        self._init_table()

    @staticmethod
    def compute_hash(content: str) -> str:
        """计算内容哈希（sha256），用于判断内容是否发生变化。"""
        if content is None:
            content = ""
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

    def _init_table(self) -> None:
        """初始化 process_state 表。"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS process_state (
                raw_id TEXT PRIMARY KEY,
                source TEXT,
                updated_at TEXT,
                content_hash TEXT,
                last_processed_at TEXT,
                last_run_id TEXT,
                status TEXT,
                error TEXT
            )
            """
        )
        # 为旧表添加新字段（兼容性）
        for col, col_def in [
            ("source", "TEXT"),
            ("updated_at", "TEXT"),
            ("last_run_id", "TEXT"),
        ]:
            try:
                cursor.execute(f"ALTER TABLE process_state ADD COLUMN {col} {col_def}")
            except sqlite3.OperationalError:
                pass  # 列已存在则忽略
        conn.commit()
        conn.close()
        logger.debug("process_state 表初始化完成")

    def should_process(self, raw_id: str, content_hash: str) -> bool:
        """
        判断是否需要处理：
        - 当 process_state 中不存在记录时返回 True
        - 当 content_hash 变化时返回 True
        - 否则返回 False
        """
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute(
                "SELECT raw_id, content_hash, status FROM process_state WHERE raw_id = ?",
                (raw_id,),
            )
            row = cursor.fetchone()
            conn.close()

            if row is None:
                # 从未处理过
                logger.debug(f"raw_id={raw_id} 尚无处理状态，需处理")
                return True

            old_hash = row["content_hash"]
            if not old_hash or old_hash != content_hash:
                logger.debug(
                    "raw_id=%s 内容发生变化，旧哈希=%s，新哈希=%s，需要重新处理",
                    raw_id,
                    old_hash,
                    content_hash,
                )
                return True

            # 内容未变化且已有状态，直接跳过
            logger.debug("raw_id=%s 内容未变化，跳过处理（增量模式）", raw_id)
            return False
        except Exception as e:
            logger.error("检查增量状态失败 raw_id=%s: %s，出于安全考虑选择处理", raw_id, e)
            return True

    def update_state(
        self,
        raw_id: str,
        content_hash: str,
        status: str,
        source: Optional[str] = None,
        updated_at: Optional[str] = None,
        last_run_id: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        """更新处理状态（成功或失败）。"""
        ts = datetime.utcnow().isoformat()
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO process_state (
                    raw_id, source, updated_at, content_hash, 
                    last_processed_at, last_run_id, status, error
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(raw_id) DO UPDATE SET
                    source=excluded.source,
                    updated_at=excluded.updated_at,
                    content_hash=excluded.content_hash,
                    last_processed_at=excluded.last_processed_at,
                    last_run_id=excluded.last_run_id,
                    status=excluded.status,
                    error=excluded.error
                """,
                (raw_id, source or "", updated_at or "", content_hash, ts, last_run_id or "", status, error or ""),
            )
            conn.commit()
            conn.close()
            logger.debug("更新 process_state 成功 raw_id=%s, status=%s", raw_id, status)
        except Exception as e:
            logger.error("更新 process_state 失败 raw_id=%s: %s", raw_id, e)

    # 向量同步所需数据读取
    def list_questions_for_vector_sync(
        self,
        since_hours: Optional[int] = None,
        limit: Optional[int] = None,
        raw_ids: Optional[list[str]] = None,
    ) -> list[dict]:
        """
        从 SQLite 读取待同步到向量库的问句数据。

        返回字段：
            raw_id, unit_id, question, answer, evidence, source_url, tags, updated_at

        数据来源优先级：
        1. knowledge_questions JOIN knowledge_units
        2. （预留）knowledge_units.questions_json 展开（当前项目未使用）
        """
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()

            # 检查 knowledge_questions 是否存在
            cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_questions'"
            )
            has_kq = cursor.fetchone() is not None

            rows = []
            params: list = []

            if has_kq:
                base_sql = """
                    SELECT 
                        ku.raw_item_id AS raw_id,
                        kq.unit_id AS unit_id,
                        kq.question AS question,
                        ku.answer AS answer,
                        ku.evidence AS evidence,
                        ku.source_url AS source_url,
                        ku.tags AS tags,
                        COALESCE(ku.created_at, '') AS updated_at
                    FROM knowledge_questions kq
                    JOIN knowledge_units ku ON ku.id = kq.unit_id
                """
                conditions = []

                if since_hours is not None and since_hours > 0:
                    from datetime import datetime, timedelta

                    cutoff = datetime.utcnow() - timedelta(hours=since_hours)
                    cutoff_str = cutoff.isoformat()
                    conditions.append("ku.created_at >= ?")
                    params.append(cutoff_str)

                if raw_ids:
                    placeholders = ",".join(["?"] * len(raw_ids))
                    conditions.append(f"ku.raw_item_id IN ({placeholders})")
                    params.extend(list(raw_ids))

                if conditions:
                    base_sql += " WHERE " + " AND ".join(conditions)

                base_sql += " ORDER BY ku.created_at DESC"
                if limit:
                    base_sql += " LIMIT ?"
                    params.append(limit)

                cursor.execute(base_sql, params)
                rows = cursor.fetchall()
            else:
                # 预留：如果未来使用 knowledge_units.questions_json，可在此实现备用逻辑
                logger.warning("knowledge_questions 表不存在，无法进行向量同步数据读取")
                rows = []

            conn.close()
            return [dict(r) for r in rows]
        except Exception as e:
            logger.error(f"读取向量同步数据失败: {e}")
            return []
    
    def list_docs_for_bm25_sync(
        self,
        since_hours: Optional[int] = None,
        limit: Optional[int] = None,
        raw_ids: Optional[list[str]] = None,
    ) -> list[dict]:
        """
        从 SQLite 读取待同步到 BM25 索引的问句数据
        
        返回字段：
            raw_id, unit_id, source_type, title, section_path, question, tags, entities, 
            updated_at, source_url, acl, answer
        
        数据来源：
        - question 来自 knowledge_questions 表（如有）或 knowledge_units.questions_json 展开
        - answer_summary = answer[:200]（可在调用方处理）
        - 同一 raw_id/unit_id 下的多个 question 变体都会返回
        """
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            
            # 检查 knowledge_questions 是否存在
            cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_questions'"
            )
            has_kq = cursor.fetchone() is not None
            
            rows = []
            params: list = []
            
            if has_kq:
                # 从 knowledge_questions JOIN knowledge_units 获取
                base_sql = """
                    SELECT 
                        COALESCE(ku.raw_id, ku.raw_item_id) AS raw_id,
                        kq.unit_id AS unit_id,
                        COALESCE(ku.source_type, '') AS source_type,
                        ku.title AS title,
                        ku.section_path AS section_path,
                        kq.question AS question,
                        ku.tags AS tags,
                        ku.entities AS entities,
                        COALESCE(ku.updated_at, ku.created_at, '') AS updated_at,
                        ku.source_url AS source_url,
                        ku.acl AS acl,
                        ku.answer AS answer
                    FROM knowledge_questions kq
                    JOIN knowledge_units ku ON (ku.unit_id = kq.unit_id OR ku.id = kq.unit_id)
                """
                conditions = []
                
                if since_hours is not None and since_hours > 0:
                    from datetime import datetime, timedelta
                    cutoff = datetime.utcnow() - timedelta(hours=since_hours)
                    cutoff_str = cutoff.isoformat()
                    conditions.append("(ku.updated_at >= ? OR ku.created_at >= ?)")
                    params.extend([cutoff_str, cutoff_str])
                
                if raw_ids:
                    placeholders = ",".join(["?"] * len(raw_ids))
                    conditions.append(f"(ku.raw_id IN ({placeholders}) OR ku.raw_item_id IN ({placeholders}))")
                    params.extend(list(raw_ids))
                    params.extend(list(raw_ids))
                
                if conditions:
                    base_sql += " WHERE " + " AND ".join(conditions)
                
                base_sql += " ORDER BY ku.updated_at DESC, ku.created_at DESC"
                if limit:
                    base_sql += " LIMIT ?"
                    params.append(limit)
                
                cursor.execute(base_sql, params)
                rows = cursor.fetchall()
            else:
                # 如果没有 knowledge_questions 表，从 knowledge_units 直接获取
                # 使用 question 字段作为 q_text
                base_sql = """
                    SELECT 
                        COALESCE(raw_id, raw_item_id) AS raw_id,
                        COALESCE(unit_id, id) AS unit_id,
                        COALESCE(source_type, '') AS source_type,
                        title AS title,
                        section_path AS section_path,
                        question AS question,
                        tags AS tags,
                        entities AS entities,
                        COALESCE(updated_at, created_at, '') AS updated_at,
                        source_url AS source_url,
                        acl AS acl,
                        answer AS answer
                    FROM knowledge_units
                """
                conditions = []
                
                if since_hours is not None and since_hours > 0:
                    from datetime import datetime, timedelta
                    cutoff = datetime.utcnow() - timedelta(hours=since_hours)
                    cutoff_str = cutoff.isoformat()
                    conditions.append("(updated_at >= ? OR created_at >= ?)")
                    params.extend([cutoff_str, cutoff_str])
                
                if raw_ids:
                    placeholders = ",".join(["?"] * len(raw_ids))
                    conditions.append(f"(raw_id IN ({placeholders}) OR raw_item_id IN ({placeholders}))")
                    params.extend(list(raw_ids))
                    params.extend(list(raw_ids))
                
                if conditions:
                    base_sql += " WHERE " + " AND ".join(conditions)
                
                base_sql += " ORDER BY updated_at DESC, created_at DESC"
                if limit:
                    base_sql += " LIMIT ?"
                    params.append(limit)
                
                cursor.execute(base_sql, params)
                rows = cursor.fetchall()
            
            conn.close()
            
            # 解析 JSON 字段
            results = []
            for row in rows:
                row_dict = dict(row)
                # 解析 tags
                tags = row_dict.get("tags", [])
                if isinstance(tags, str):
                    try:
                        tags = json.loads(tags) if tags else []
                    except Exception:
                        tags = [tags] if tags else []
                row_dict["tags"] = tags
                
                # 解析 entities
                entities = row_dict.get("entities", [])
                if isinstance(entities, str):
                    try:
                        entities = json.loads(entities) if entities else []
                    except Exception:
                        entities = []
                row_dict["entities"] = entities
                
                # 解析 acl
                acl = row_dict.get("acl")
                if isinstance(acl, str):
                    try:
                        acl = json.loads(acl) if acl else None
                    except Exception:
                        acl = None
                row_dict["acl"] = acl
                
                results.append(row_dict)
            
            return results
        except Exception as e:
            logger.error(f"读取 BM25 同步数据失败: {e}")
            return []

    def get_state(self, raw_id: str) -> Optional[dict]:
        """获取指定 raw_id 的处理状态"""
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM process_state WHERE raw_id = ?",
                (raw_id,)
            )
            row = cursor.fetchone()
            conn.close()
            
            if row is None:
                return None
            
            return dict(row)
        except Exception as e:
            logger.error(f"获取处理状态失败 raw_id={raw_id}: {e}")
            return None
    
    def delete_state(self, raw_id: str) -> bool:
        """删除指定 raw_id 的处理状态"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute("DELETE FROM process_state WHERE raw_id = ?", (raw_id,))
            conn.commit()
            deleted = cursor.rowcount > 0
            conn.close()
            return deleted
        except Exception as e:
            logger.error(f"删除处理状态失败 raw_id={raw_id}: {e}")
            return False


