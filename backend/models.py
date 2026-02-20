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

