"""数据库迁移脚本：从旧表结构迁移到新表结构"""
import sqlite3
import logging
import shutil
from pathlib import Path
from datetime import datetime

logger = logging.getLogger(__name__)


def migrate_database(db_path: str, backup: bool = True) -> bool:
    """
    迁移数据库到新表结构
    
    Args:
        db_path: 数据库文件路径
        backup: 是否创建备份
        
    Returns:
        是否迁移成功
    """
    db_file = Path(db_path)
    if not db_file.exists():
        logger.warning(f"数据库文件不存在: {db_path}，无需迁移")
        return True
    
    # 创建备份
    if backup:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = db_path.replace('.db', f'_backup_{timestamp}.db')
        shutil.copy2(db_path, backup_path)
        logger.info(f"已创建备份: {backup_path}")
    
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        # 检查是否需要迁移 raw_items 表
        cursor.execute("PRAGMA table_info(raw_items)")
        raw_items_columns = {row[1] for row in cursor.fetchall()}
        
        if 'raw_id' not in raw_items_columns and 'id' in raw_items_columns:
            logger.info("开始迁移 raw_items 表...")
            # 创建新表
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS raw_items_new (
                    raw_id TEXT PRIMARY KEY,
                    source_type TEXT,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    content TEXT NOT NULL,
                    content_hash TEXT,
                    metadata TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            # 迁移数据
            cursor.execute("""
                INSERT INTO raw_items_new (raw_id, source_type, title, url, updated_at, content, content_hash, metadata, created_at)
                SELECT id, NULL, title, url, updated_at, content, NULL, metadata, COALESCE(created_at, CURRENT_TIMESTAMP)
                FROM raw_items
            """)
            # 删除旧表并重命名
            cursor.execute("DROP TABLE raw_items")
            cursor.execute("ALTER TABLE raw_items_new RENAME TO raw_items")
            logger.info("raw_items 表迁移完成")
        
        # 检查是否需要迁移 knowledge_units 表
        cursor.execute("PRAGMA table_info(knowledge_units)")
        ku_columns = {row[1] for row in cursor.fetchall()}
        
        if 'unit_id' not in ku_columns:
            logger.info("开始迁移 knowledge_units 表...")
            # 创建新表
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS knowledge_units_new (
                    unit_id TEXT PRIMARY KEY,
                    raw_id TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    title TEXT,
                    section_path TEXT,
                    chunk_id TEXT,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    evidence TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    tags TEXT,
                    entities TEXT,
                    acl TEXT,
                    updated_at TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    content_hash TEXT,
                    extractor_version TEXT,
                    metadata TEXT,
                    -- 向后兼容字段
                    id TEXT,
                    raw_item_id TEXT,
                    chunk_index INTEGER,
                    content TEXT,
                    confidence REAL,
                    unit_hash TEXT,
                    quality_score REAL,
                    quality_flags TEXT,
                    quality_level TEXT,
                    quality_checked_at TEXT
                )
            """)
            # 迁移数据（使用 id 作为 unit_id，raw_item_id 作为 raw_id）
            cursor.execute("""
                INSERT INTO knowledge_units_new 
                (unit_id, raw_id, source_type, title, section_path, chunk_id, question, answer, evidence, source_url,
                 tags, entities, acl, updated_at, created_at, content_hash, extractor_version, metadata,
                 id, raw_item_id, chunk_index, content, confidence, unit_hash,
                 quality_score, quality_flags, quality_level, quality_checked_at)
                SELECT 
                    id, raw_item_id, COALESCE(source_type, ''), NULL, NULL, NULL,
                    question, answer, evidence, source_url,
                    tags, NULL, NULL, COALESCE(updated_at, created_at, CURRENT_TIMESTAMP), created_at,
                    NULL, 'extract_v1', metadata,
                    id, raw_item_id, chunk_index, content, confidence, unit_hash,
                    quality_score, quality_flags, quality_level, quality_checked_at
                FROM knowledge_units
            """)
            # 删除旧表并重命名
            cursor.execute("DROP TABLE knowledge_units")
            cursor.execute("ALTER TABLE knowledge_units_new RENAME TO knowledge_units")
            logger.info("knowledge_units 表迁移完成")
        
        # 创建 chunks 表（如果不存在）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS chunks (
                chunk_id TEXT PRIMARY KEY,
                raw_id TEXT NOT NULL,
                source_type TEXT NOT NULL,
                section_path TEXT,
                text TEXT NOT NULL,
                index INTEGER,
                start INTEGER,
                end INTEGER,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (raw_id) REFERENCES raw_items(raw_id)
            )
        """)
        
        # 创建索引
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_raw_items_updated_at ON raw_items(updated_at)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_raw_items_source_type ON raw_items(source_type)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_chunks_raw_id ON chunks(raw_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_chunks_source_type ON chunks(source_type)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_ku_raw_id ON knowledge_units(raw_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_ku_source_type ON knowledge_units(source_type)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_ku_updated_at ON knowledge_units(updated_at)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_ku_chunk_id ON knowledge_units(chunk_id)")
        
        conn.commit()
        conn.close()
        logger.info("数据库迁移完成")
        return True
    except Exception as e:
        logger.error(f"数据库迁移失败: {e}", exc_info=True)
        return False


if __name__ == '__main__':
    import sys
    logging.basicConfig(level=logging.INFO)
    
    if len(sys.argv) < 2:
        print("用法: python -m kb_scraper.store.migrate <db_path> [--no-backup]")
        sys.exit(1)
    
    db_path = sys.argv[1]
    backup = '--no-backup' not in sys.argv
    
    success = migrate_database(db_path, backup=backup)
    sys.exit(0 if success else 1)






























