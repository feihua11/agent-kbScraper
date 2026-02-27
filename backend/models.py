"""
会话管理相关的数据库模型
"""
import sqlite3
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any
import json

logger = logging.getLogger(__name__)

# 全局数据库实例（单例）
_db_instance = None

def get_db_instance(db_path: str = None):
    """获取全局数据库实例（单例模式）"""
    global _db_instance
    if _db_instance is None:
        _db_instance = ConversationDB(db_path)
    return _db_instance


class ConversationDB:
    """会话管理数据库操作"""
    _initialized = {}  # 类变量，记录已初始化的数据库路径
    
    def __init__(self, db_path: str = None):
        # 如果没有指定路径，使用项目根目录的数据库
        if db_path is None:
            import os
            from pathlib import Path
            project_root = Path(__file__).parent.parent.parent
            db_path = str(project_root / "kb_scraper.db")
        self.db_path = db_path
        
        # 只初始化一次
        if db_path not in ConversationDB._initialized:
            self._init_tables()
            ConversationDB._initialized[db_path] = True
    
    def _init_tables(self):
        """初始化会话相关表"""
        try:
            logger.info(f"初始化数据库表，路径: {self.db_path}")
            conn = sqlite3.connect(self.db_path, timeout=5.0)  # 添加超时
            cursor = conn.cursor()
            
            # 1. users 表
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    dept TEXT,
                    role TEXT DEFAULT 'user',
                    created_at TEXT NOT NULL,
                    last_login_at TEXT
                )
            """)
            
            # 2. sessions 表
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    summary TEXT,
                    message_count INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    deleted INTEGER DEFAULT 0,
                    FOREIGN KEY (user_id) REFERENCES users(user_id)
                )
            """)
            
            # 创建索引
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_sessions_updated_at ON sessions(updated_at)")
            
            # 3. messages 表
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    msg_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    meta_json TEXT,
                    token_estimate INTEGER,
                    FOREIGN KEY (session_id) REFERENCES sessions(session_id),
                    FOREIGN KEY (user_id) REFERENCES users(user_id)
                )
            """)
            
            # 创建索引
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_messages_session_id ON messages(session_id)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_messages_user_id ON messages(user_id)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_messages_created_at ON messages(created_at)")
            
            # 4. user_memory 表
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS user_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(user_id),
                    UNIQUE(user_id, key)
                )
            """)
            
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_user_memory_user_id ON user_memory(user_id)")

            # 5. hitl_requests 表（人工干预请求）
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS hitl_requests (
                    hitl_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    query TEXT NOT NULL,
                    reason_code TEXT NOT NULL,
                    status TEXT NOT NULL,
                    context_json TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(session_id),
                    FOREIGN KEY (user_id) REFERENCES users(user_id)
                )
            """)
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_hitl_session_id ON hitl_requests(session_id)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_hitl_user_id ON hitl_requests(user_id)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_hitl_status ON hitl_requests(status)")

            # 6. hitl_comments 表（用户/人工补充信息）
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS hitl_comments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    hitl_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    role TEXT NOT NULL, -- user / staff
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (hitl_id) REFERENCES hitl_requests(hitl_id),
                    FOREIGN KEY (user_id) REFERENCES users(user_id)
                )
            """)
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_hitl_comments_hitl_id ON hitl_comments(hitl_id)")

            # 7. ingest_jobs 表（知识库上传/入库任务）
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS ingest_jobs (
                    job_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    raw_id TEXT NOT NULL,
                    file_name TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(user_id)
                )
            """)
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_ingest_jobs_user_id ON ingest_jobs(user_id)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_ingest_jobs_status ON ingest_jobs(status)")

            # 8. ragas_metrics 表（RAG 质量评估结果）
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS ragas_metrics (
                    eval_id TEXT PRIMARY KEY,
                    request_id TEXT,
                    session_id TEXT,
                    msg_id TEXT,
                    user_id TEXT,
                    kb_id TEXT,
                    model_version TEXT,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    contexts_json TEXT,
                    context_recall REAL,
                    context_precision REAL,
                    faithfulness REAL,
                    answer_relevance REAL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(session_id),
                    FOREIGN KEY (user_id) REFERENCES users(user_id)
                )
            """)
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_ragas_created_at ON ragas_metrics(created_at)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_ragas_kb_id ON ragas_metrics(kb_id)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_ragas_model_version ON ragas_metrics(model_version)")
            
            conn.commit()
            conn.close()
            logger.info("会话管理表初始化完成")
        except Exception as e:
            logger.error(f"数据库初始化失败: {e}", exc_info=True)
            raise
    
    # ========== Users 操作 ==========
    
    def create_user(self, user_id: str, username: str, password_hash: str, 
                   dept: Optional[str] = None, role: str = "user") -> bool:
        """创建用户"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        try:
            cursor.execute("""
                INSERT INTO users (user_id, username, password_hash, dept, role, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (user_id, username, password_hash, dept, role, datetime.now().isoformat()))
            conn.commit()
            return True
        except sqlite3.IntegrityError as e:
            logger.error(f"创建用户失败: {e}")
            return False
        finally:
            conn.close()
    
    def get_user_by_username(self, username: str) -> Optional[Dict[str, Any]]:
        """根据用户名获取用户"""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM users WHERE username = ?", (username,))
        row = cursor.fetchone()
        conn.close()
        if row:
            return dict(row)
        return None
    
    def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        """根据用户ID获取用户"""
        try:
            conn = sqlite3.connect(self.db_path, timeout=5.0)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
            row = cursor.fetchone()
            conn.close()
            if row:
                return dict(row)
            return None
        except Exception as e:
            logger.error(f"查询用户失败: {e}", exc_info=True)
            raise
    
    def update_user_login(self, user_id: str):
        """更新用户最后登录时间"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE users SET last_login_at = ? WHERE user_id = ?
        """, (datetime.now().isoformat(), user_id))
        conn.commit()
        conn.close()
    
    # ========== Sessions 操作 ==========
    
    def create_session(self, session_id: str, user_id: str, title: str) -> bool:
        """创建会话"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        now = datetime.now().isoformat()
        try:
            cursor.execute("""
                INSERT INTO sessions (session_id, user_id, title, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
            """, (session_id, user_id, title, now, now))
            conn.commit()
            return True
        except Exception as e:
            logger.error(f"创建会话失败: {e}")
            return False
        finally:
            conn.close()
    
    def get_session(self, session_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        """获取会话（必须属于该用户）"""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM sessions 
            WHERE session_id = ? AND user_id = ? AND deleted = 0
        """, (session_id, user_id))
        row = cursor.fetchone()
        conn.close()
        if row:
            return dict(row)
        return None
    
    def list_sessions(self, user_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        """获取用户的会话列表（按更新时间倒序）"""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("""
            SELECT session_id, title, summary, message_count, created_at, updated_at
            FROM sessions
            WHERE user_id = ? AND deleted = 0
            ORDER BY updated_at DESC
            LIMIT ?
        """, (user_id, limit))
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]
    
    def update_session_title(self, session_id: str, user_id: str, title: str) -> bool:
        """更新会话标题"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE sessions 
            SET title = ?, updated_at = ?
            WHERE session_id = ? AND user_id = ? AND deleted = 0
        """, (title, datetime.now().isoformat(), session_id, user_id))
        conn.commit()
        updated = cursor.rowcount > 0
        conn.close()
        return updated
    
    def update_session_summary(self, session_id: str, user_id: str, summary: str) -> bool:
        """更新会话摘要"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE sessions 
            SET summary = ?, updated_at = ?
            WHERE session_id = ? AND user_id = ? AND deleted = 0
        """, (summary, datetime.now().isoformat(), session_id, user_id))
        conn.commit()
        updated = cursor.rowcount > 0
        conn.close()
        return updated
    
    def delete_session(self, session_id: str, user_id: str) -> bool:
        """软删除会话"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE sessions 
            SET deleted = 1, updated_at = ?
            WHERE session_id = ? AND user_id = ? AND deleted = 0
        """, (datetime.now().isoformat(), session_id, user_id))
        conn.commit()
        deleted = cursor.rowcount > 0
        conn.close()
        return deleted
    
    def clear_session(self, session_id: str, user_id: str) -> bool:
        """清空会话消息"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        try:
            # 删除消息
            cursor.execute("""
                DELETE FROM messages 
                WHERE session_id = ? AND user_id = ?
            """, (session_id, user_id))
            
            # 重置会话
            cursor.execute("""
                UPDATE sessions 
                SET message_count = 0, summary = NULL, updated_at = ?
                WHERE session_id = ? AND user_id = ? AND deleted = 0
            """, (datetime.now().isoformat(), session_id, user_id))
            
            conn.commit()
            return True
        except Exception as e:
            logger.error(f"清空会话失败: {e}")
            conn.rollback()
            return False
        finally:
            conn.close()
    
    def increment_message_count(self, session_id: str, user_id: str):
        """增加会话消息计数"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE sessions 
            SET message_count = message_count + 1, updated_at = ?
            WHERE session_id = ? AND user_id = ? AND deleted = 0
        """, (datetime.now().isoformat(), session_id, user_id))
        conn.commit()
        conn.close()
    
    # ========== Messages 操作 ==========
    
    def create_message(self, msg_id: str, session_id: str, user_id: str, 
                      role: str, content: str, meta_json: Optional[str] = None,
                      token_estimate: Optional[int] = None) -> bool:
        """创建消息"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        try:
            cursor.execute("""
                INSERT INTO messages (msg_id, session_id, user_id, role, content, created_at, meta_json, token_estimate)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (msg_id, session_id, user_id, role, content, 
                  datetime.now().isoformat(), meta_json, token_estimate))
            conn.commit()
            return True
        except Exception as e:
            logger.error(f"创建消息失败: {e}")
            return False
        finally:
            conn.close()
    
    def get_recent_messages(self, session_id: str, user_id: str, limit: int = 16) -> List[Dict[str, Any]]:
        """获取会话最近的消息（按时间升序）"""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("""
            SELECT msg_id, role, content, created_at, meta_json
            FROM messages
            WHERE session_id = ? AND user_id = ?
            ORDER BY created_at DESC
            LIMIT ?
        """, (session_id, user_id, limit))
        rows = cursor.fetchall()
        conn.close()
        # 反转顺序，使其按时间升序
        messages = [dict(row) for row in reversed(rows)]
        return messages
    
    def list_messages(self, session_id: str, user_id: str, limit: int = 50, 
                     before: Optional[str] = None) -> List[Dict[str, Any]]:
        """获取会话消息列表"""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        if before:
            cursor.execute("""
                SELECT msg_id, role, content, created_at, meta_json
                FROM messages
                WHERE session_id = ? AND user_id = ? AND created_at < ?
                ORDER BY created_at ASC
                LIMIT ?
            """, (session_id, user_id, before, limit))
        else:
            cursor.execute("""
                SELECT msg_id, role, content, created_at, meta_json
                FROM messages
                WHERE session_id = ? AND user_id = ?
                ORDER BY created_at ASC
                LIMIT ?
            """, (session_id, user_id, limit))
        
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]
    
    def get_message_count(self, session_id: str, user_id: str) -> int:
        """获取会话消息数量"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("""
            SELECT COUNT(*) FROM messages
            WHERE session_id = ? AND user_id = ?
        """, (session_id, user_id))
        count = cursor.fetchone()[0]
        conn.close()
        return count
    
    # ========== User Memory 操作 ==========
    
    def get_user_memory(self, user_id: str) -> Dict[str, str]:
        """获取用户记忆"""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("""
            SELECT key, value FROM user_memory
            WHERE user_id = ?
        """, (user_id,))
        rows = cursor.fetchall()
        conn.close()
        return {row['key']: row['value'] for row in rows}
    
    def set_user_memory(self, user_id: str, key: str, value: str) -> bool:
        """设置用户记忆"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        now = datetime.now().isoformat()
        try:
            cursor.execute("""
                INSERT INTO user_memory (user_id, key, value, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id, key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
            """, (user_id, key, value, now))
            conn.commit()
            return True
        except Exception as e:
            logger.error(f"设置用户记忆失败: {e}")
            return False
        finally:
            conn.close()

    # ========== HITL 操作 ==========

    def create_hitl_request(
        self,
        hitl_id: str,
        session_id: str,
        user_id: str,
        query: str,
        reason_code: str,
        status: str = "open",
        context_json: Optional[str] = None,
    ) -> bool:
        """创建 HITL 请求"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        now = datetime.now().isoformat()
        try:
            cursor.execute(
                """
                INSERT INTO hitl_requests
                    (hitl_id, session_id, user_id, query, reason_code, status, context_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (hitl_id, session_id, user_id, query, reason_code, status, context_json or "{}", now, now),
            )
            conn.commit()
            return True
        except Exception as e:
            logger.error(f"创建 HITL 请求失败: {e}")
            return False
        finally:
            conn.close()

    def get_hitl_request(self, hitl_id: str) -> Optional[Dict[str, Any]]:
        """获取 HITL 请求详情"""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM hitl_requests WHERE hitl_id = ?", (hitl_id,))
        row = cursor.fetchone()
        conn.close()
        if row:
            return dict(row)
        return None

    def add_hitl_comment(self, hitl_id: str, user_id: str, role: str, content: str) -> bool:
        """为 HITL 请求添加评论/补充信息"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        now = datetime.now().isoformat()
        try:
            cursor.execute(
                """
                INSERT INTO hitl_comments (hitl_id, user_id, role, content, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (hitl_id, user_id, role, content, now),
            )
            conn.commit()
            return True
        except Exception as e:
            logger.error(f"添加 HITL 评论失败: {e}")
            return False
        finally:
            conn.close()

    def list_hitl_comments(self, hitl_id: str) -> List[Dict[str, Any]]:
        """列出 HITL 评论"""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, hitl_id, user_id, role, content, created_at
            FROM hitl_comments
            WHERE hitl_id = ?
            ORDER BY created_at ASC
            """,
            (hitl_id,),
        )
        rows = cursor.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def resolve_hitl_request(
        self,
        hitl_id: str,
        resolver_user_id: str,
        answer: str,
        evidence_source: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """将 HITL 请求标记为已解决，并记录人工答案快照"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        now = datetime.now().isoformat()
        try:
            # 更新 hitl_requests 状态
            snapshot = {
                "resolved_by": resolver_user_id,
                "answer": answer,
                "evidence_source": evidence_source,
                "extra": extra or {},
            }
            cursor.execute(
                """
                UPDATE hitl_requests
                SET status = ?, context_json = ?, updated_at = ?
                WHERE hitl_id = ?
                """,
                ("resolved", json.dumps(snapshot, ensure_ascii=False), now, hitl_id),
            )
            conn.commit()
            return cursor.rowcount > 0
        except Exception as e:
            logger.error(f"解析 HITL 请求失败: {e}")
            return False
        finally:
            conn.close()

    # ========== Ingest Jobs 操作 ==========

    def create_ingest_job(
        self,
        job_id: str,
        user_id: str,
        raw_id: str,
        file_name: str,
        source_type: str,
        status: str = "pending",
    ) -> bool:
        """创建知识库入库任务记录"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        now = datetime.now().isoformat()
        try:
            cursor.execute(
                """
                INSERT INTO ingest_jobs (
                    job_id, user_id, raw_id, file_name, source_type, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (job_id, user_id, raw_id, file_name, source_type, status, now, now),
            )
            conn.commit()
            return True
        except Exception as e:
            logger.error(f"创建 ingest_job 失败: {e}")
            return False
        finally:
            conn.close()

    def update_ingest_job_status(
        self,
        job_id: str,
        status: str,
        error_message: Optional[str] = None,
    ) -> bool:
        """更新知识库入库任务状态"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        now = datetime.now().isoformat()
        try:
            cursor.execute(
                """
                UPDATE ingest_jobs
                SET status = ?, error_message = ?, updated_at = ?
                WHERE job_id = ?
                """,
                (status, error_message, now, job_id),
            )
            conn.commit()
            return cursor.rowcount > 0
        except Exception as e:
            logger.error(f"更新 ingest_job 状态失败: {e}")
            return False
        finally:
            conn.close()

    def list_ingest_jobs(
        self,
        user_id: str,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """列出用户的知识库入库任务（按创建时间倒序）"""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        try:
            cursor.execute(
                """
                SELECT job_id, user_id, raw_id, file_name, source_type,
                       status, error_message, created_at, updated_at
                FROM ingest_jobs
                WHERE user_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (user_id, limit),
            )
            rows = cursor.fetchall()
            return [dict(r) for r in rows]
        except Exception as e:
            logger.error(f"列出 ingest_jobs 失败: {e}")
            return []
        finally:
            conn.close()

    def get_ingest_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        """获取单个知识库入库任务详情"""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        try:
            cursor.execute(
                "SELECT * FROM ingest_jobs WHERE job_id = ?",
                (job_id,),
            )
            row = cursor.fetchone()
            if row:
                return dict(row)
            return None
        except Exception as e:
            logger.error(f"获取 ingest_job 失败: {e}")
            return None
        finally:
            conn.close()

    def get_one_pending_ingest_job(self) -> Optional[Dict[str, Any]]:
        """获取一个待处理的知识库入库任务（按创建时间升序）"""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        try:
            cursor.execute(
                """
                SELECT * FROM ingest_jobs
                WHERE status = 'pending'
                ORDER BY created_at ASC
                LIMIT 1
                """
            )
            row = cursor.fetchone()
            if row:
                return dict(row)
            return None
        except Exception as e:
            logger.error(f"获取 pending ingest_job 失败: {e}")
            return None
        finally:
            conn.close()

    # ========== RAGAS 指标存储与查询 ==========

    def insert_ragas_metric(
        self,
        eval_id: str,
        request_id: Optional[str],
        session_id: Optional[str],
        msg_id: Optional[str],
        user_id: Optional[str],
        kb_id: Optional[str],
        model_version: Optional[str],
        question: str,
        answer: str,
        contexts_json: Optional[str],
        context_recall: Optional[float],
        context_precision: Optional[float],
        faithfulness: Optional[float],
        answer_relevance: Optional[float],
        created_at: Optional[str] = None,
    ) -> bool:
        """写入一条 RAGAS 评估结果。"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        now = created_at or datetime.now().isoformat()
        try:
            cursor.execute(
                """
                INSERT INTO ragas_metrics (
                    eval_id, request_id, session_id, msg_id, user_id,
                    kb_id, model_version, question, answer, contexts_json,
                    context_recall, context_precision, faithfulness, answer_relevance,
                    created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    eval_id,
                    request_id,
                    session_id,
                    msg_id,
                    user_id,
                    kb_id,
                    model_version,
                    question,
                    answer,
                    contexts_json,
                    context_recall,
                    context_precision,
                    faithfulness,
                    answer_relevance,
                    now,
                ),
            )
            conn.commit()
            return True
        except Exception as e:
            logger.error(f"写入 ragas_metrics 失败: {e}", exc_info=True)
            return False
        finally:
            conn.close()

    def get_ragas_overview(
        self,
        from_ts: Optional[str] = None,
        to_ts: Optional[str] = None,
        kb_id: Optional[str] = None,
        model_version: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        聚合 RAGAS 指标概览：
        - 返回整体平均值
        - 并按时间桶（天）聚合，用于前端折线图。
        """
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        conditions = []
        params: list[Any] = []
        if from_ts:
            conditions.append("created_at >= ?")
            params.append(from_ts)
        if to_ts:
            conditions.append("created_at <= ?")
            params.append(to_ts)
        if kb_id:
            conditions.append("kb_id = ?")
            params.append(kb_id)
        if model_version:
            conditions.append("model_version = ?")
            params.append(model_version)
        where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""

        # 概览平均值
        cursor.execute(
            f"""
            SELECT
                COUNT(*) AS sample_count,
                AVG(context_recall) AS avg_context_recall,
                AVG(context_precision) AS avg_context_precision,
                AVG(faithfulness) AS avg_faithfulness,
                AVG(answer_relevance) AS avg_answer_relevance
            FROM ragas_metrics
            {where_clause}
            """,
            params,
        )
        overview_row = cursor.fetchone() or {}

        # 按天聚合时序
        cursor.execute(
            f"""
            SELECT
                substr(created_at, 1, 10) AS day,
                COUNT(*) AS sample_count,
                AVG(context_recall) AS avg_context_recall,
                AVG(context_precision) AS avg_context_precision,
                AVG(faithfulness) AS avg_faithfulness,
                AVG(answer_relevance) AS avg_answer_relevance
            FROM ragas_metrics
            {where_clause}
            GROUP BY day
            ORDER BY day ASC
            """,
            params,
        )
        time_series = [dict(r) for r in cursor.fetchall()]

        # 按知识库聚合
        cursor.execute(
            f"""
            SELECT
                kb_id,
                COUNT(*) AS sample_count,
                AVG(context_recall) AS avg_context_recall,
                AVG(context_precision) AS avg_context_precision,
                AVG(faithfulness) AS avg_faithfulness,
                AVG(answer_relevance) AS avg_answer_relevance
            FROM ragas_metrics
            {where_clause}
            GROUP BY kb_id
            ORDER BY sample_count DESC
            LIMIT 50
            """,
            params,
        )
        by_kb = [dict(r) for r in cursor.fetchall()]

        # 按模型版本聚合
        cursor.execute(
            f"""
            SELECT
                model_version,
                COUNT(*) AS sample_count,
                AVG(context_recall) AS avg_context_recall,
                AVG(context_precision) AS avg_context_precision,
                AVG(faithfulness) AS avg_faithfulness,
                AVG(answer_relevance) AS avg_answer_relevance
            FROM ragas_metrics
            {where_clause}
            GROUP BY model_version
            ORDER BY sample_count DESC
            LIMIT 50
            """,
            params,
        )
        by_model = [dict(r) for r in cursor.fetchall()]

        conn.close()
        return {
            "overview": dict(overview_row) if isinstance(overview_row, sqlite3.Row) else overview_row,
            "time_series": time_series,
            "by_kb": by_kb,
            "by_model": by_model,
        }

    def list_ragas_samples(
        self,
        kb_id: Optional[str] = None,
        model_version: Optional[str] = None,
        metric: str = "faithfulness",
        order: str = "asc",
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """
        返回若干条样本，用于前端下钻：
        - metric: 用哪一个指标排序（例如 faithfulness / context_recall）
        - order: asc | desc
        """
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        if metric not in {"faithfulness", "context_recall", "context_precision", "answer_relevance"}:
            metric = "faithfulness"
        order_sql = "ASC" if order.lower() == "asc" else "DESC"

        conditions = []
        params: list[Any] = []
        if kb_id:
            conditions.append("kb_id = ?")
            params.append(kb_id)
        if model_version:
            conditions.append("model_version = ?")
            params.append(model_version)
        where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""

        cursor.execute(
            f"""
            SELECT
                eval_id, request_id, session_id, msg_id, user_id,
                kb_id, model_version, question, answer, contexts_json,
                context_recall, context_precision, faithfulness, answer_relevance,
                created_at
            FROM ragas_metrics
            {where_clause}
            ORDER BY {metric} {order_sql}
            LIMIT ?
            """,
            (*params, limit),
        )
        rows = cursor.fetchall()
        conn.close()
        return [dict(r) for r in rows]

