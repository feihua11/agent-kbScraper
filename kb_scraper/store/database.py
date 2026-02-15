"""数据库存储实现"""
import sqlite3
import json
import logging
from pathlib import Path
from typing import List, Optional
from datetime import datetime

from ..models import RawItem, KnowledgeUnit, Chunk
from typing import Dict, Any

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
        # 创建 raw_items 表（新结构）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS raw_items (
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
        
        # 兼容旧表结构：如果存在 id 列，尝试迁移
        try:
            cursor.execute("SELECT id FROM raw_items LIMIT 1")
            # 如果成功，说明是旧表，需要迁移
            logger.info("检测到旧表结构，开始迁移 raw_items 表")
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
            cursor.execute("""
                INSERT INTO raw_items_new (raw_id, source_type, title, url, updated_at, content, content_hash, metadata, created_at)
                SELECT id, NULL, title, url, updated_at, content, NULL, metadata, COALESCE(created_at, CURRENT_TIMESTAMP)
                FROM raw_items
            """)
            cursor.execute("DROP TABLE raw_items")
            cursor.execute("ALTER TABLE raw_items_new RENAME TO raw_items")
            logger.info("raw_items 表迁移完成")
        except sqlite3.OperationalError:
            # 新表结构，无需迁移
            pass
        
        # 尝试添加新字段（兼容性）
        for col, col_def in [
            ("raw_id", "TEXT"),
            ("source_type", "TEXT"),
            ("content_hash", "TEXT"),
        ]:
            try:
                cursor.execute(f"ALTER TABLE raw_items ADD COLUMN {col} {col_def}")
            except sqlite3.OperationalError:
                pass

        # 创建 chunks 表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS chunks (
                chunk_id TEXT PRIMARY KEY,
                raw_id TEXT NOT NULL,
                source_type TEXT NOT NULL,
                section_path TEXT,
                text TEXT NOT NULL,
                chunk_index INTEGER,
                start INTEGER,
                end INTEGER,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (raw_id) REFERENCES raw_items(raw_id)
            )
        """)
        
        # 创建 knowledge_units 表（新结构）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS knowledge_units (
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
                FOREIGN KEY (raw_id) REFERENCES raw_items(raw_id),
                FOREIGN KEY (chunk_id) REFERENCES chunks(chunk_id)
            )
        """)

        # 尝试为已有表添加缺失列（兼容旧版本数据库）
        for col, col_def in [
            # 新字段
            ("unit_id", "TEXT"),
            ("raw_id", "TEXT"),
            ("source_type", "TEXT"),
            ("title", "TEXT"),
            ("section_path", "TEXT"),
            ("chunk_id", "TEXT"),
            ("entities", "TEXT"),
            ("acl", "TEXT"),
            ("updated_at", "TEXT"),
            ("content_hash", "TEXT"),
            ("extractor_version", "TEXT"),
            # 旧字段（向后兼容）
            ("id", "TEXT"),
            ("raw_item_id", "TEXT"),
            ("chunk_index", "INTEGER"),
            ("content", "TEXT"),
            ("question", "TEXT"),
            ("answer", "TEXT"),
            ("evidence", "TEXT"),
            ("source_url", "TEXT"),
            ("tags", "TEXT"),
            ("confidence", "REAL"),
            ("unit_hash", "TEXT"),
            # 质检字段
            ("quality_score", "REAL"),
            ("quality_flags", "TEXT"),
            ("quality_level", "TEXT"),
            ("quality_checked_at", "TEXT"),
        ]:
            try:
                cursor.execute(f"ALTER TABLE knowledge_units ADD COLUMN {col} {col_def}")
            except sqlite3.OperationalError:
                # 列已存在则忽略
                pass

        # 创建索引
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_raw_items_updated_at ON raw_items(updated_at)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_raw_items_source_type ON raw_items(source_type)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_chunks_raw_id ON chunks(raw_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_chunks_source_type ON chunks(source_type)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_ku_raw_id ON knowledge_units(raw_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_ku_source_type ON knowledge_units(source_type)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_ku_updated_at ON knowledge_units(updated_at)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_ku_chunk_id ON knowledge_units(chunk_id)")
        # unit_hash 唯一索引（用于去重，向后兼容）
        try:
            cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_knowledge_units_unit_hash ON knowledge_units(unit_hash)")
        except sqlite3.OperationalError:
            # 如果已有重复数据，先清理再创建索引
            logger.warning("创建 unit_hash 唯一索引失败，可能存在重复数据")

        # 创建 knowledge_questions 表（问题泛化）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS knowledge_questions (
                unit_id TEXT NOT NULL,
                question TEXT NOT NULL,
                q_hash TEXT PRIMARY KEY,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (unit_id) REFERENCES knowledge_units(id)
            )
        """)

        # 为旧库兼容添加 q_hash 列（如果有旧结构）
        try:
            cursor.execute("ALTER TABLE knowledge_questions ADD COLUMN q_hash TEXT")
        except sqlite3.OperationalError:
            pass

        # 为 knowledge_questions 创建索引
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_knowledge_questions_unit_id ON knowledge_questions(unit_id)")

        # 创建 run_metrics 表（运行指标）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS run_metrics (
                run_id TEXT PRIMARY KEY,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                source TEXT,
                mode TEXT,
                raw_items_total INTEGER,
                raw_items_processed INTEGER,
                raw_items_skipped INTEGER,
                raw_items_failed INTEGER,
                chunks_total INTEGER,
                units_total INTEGER,
                schema_fail_count INTEGER,
                extraction_fail_count INTEGER,
                generalize_enabled INTEGER,
                vector_sync_enabled INTEGER,
                low_quality_count INTEGER,
                low_quality_ratio REAL,
                duplicate_unit_count INTEGER,
                duplicate_unit_ratio REAL,
                avg_quality_score REAL,
                p50_quality_score REAL,
                p10_quality_score REAL,
                error_top TEXT,
                config_snapshot TEXT
            )
        """)

        # 创建 unit_quality_events 表（质量事件追踪）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS unit_quality_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT,
                unit_id TEXT,
                raw_id TEXT,
                event_type TEXT,
                detail TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Query Rewrite 审计表（可解释/可审计）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS query_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                query TEXT NOT NULL,
                rewrites TEXT NOT NULL,      -- json list[str]
                intents TEXT,                -- json list[str]
                entities TEXT,               -- json list[dict]
                dropped TEXT,                -- json list[dict] (candidate + reason)
                run_id TEXT,
                user_id TEXT,
                dept TEXT
            )
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_query_audit_ts ON query_audit(ts)")

        # Hybrid Retrieval Trace（多路召回 trace）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS retrieval_trace (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                query TEXT NOT NULL,
                rewrites TEXT,                 -- json list[str]
                filters TEXT,                  -- json dict
                bm25_hits INTEGER,
                vec_hits INTEGER,
                merged_hits INTEGER,
                deduped_hits INTEGER,
                candidates_returned INTEGER,
                hit_source_distribution TEXT,  -- json {"bm25_only":x,"vec_only":y,"both":z}
                top_candidates TEXT,           -- json list (前5个候选摘要)
                elapsed_ms INTEGER,
                run_id TEXT,
                user_id TEXT,
                dept TEXT
            )
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_retrieval_trace_ts ON retrieval_trace(ts)")

        # Rerank Trace（重排可观测）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS rerank_trace (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                query TEXT NOT NULL,
                input_topk INTEGER,
                topn INTEGER,
                provider TEXT,
                elapsed_ms INTEGER,
                dropped_count INTEGER,
                score_stats TEXT,      -- json {min,max,avg}
                top_before TEXT,       -- json list 前5: {unit_id,fusion_score,question}
                top_after TEXT,        -- json list 前5: {unit_id,final_score,rerank_score,question}
                delta_top1 TEXT,       -- json {before,after,changed}
                run_id TEXT,
                user_id TEXT,
                dept TEXT
            )
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_rerank_trace_ts ON rerank_trace(ts)")

        # Graph Sync 日志（Neo4j 图谱同步）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS graph_sync_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                raw_id TEXT NOT NULL,
                status TEXT NOT NULL,       -- success | failed
                error TEXT
            )
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_graph_sync_log_ts ON graph_sync_log(ts)")

        # Graph-RAG Trace
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS graph_rag_trace (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                query TEXT NOT NULL,
                entities TEXT,                  -- json list[dict]
                hop INTEGER,
                doc_scope_size INTEGER,
                doc_scope_raw_ids_sample TEXT,  -- json list[str]
                hybrid_bm25_hits INTEGER,
                hybrid_vec_hits INTEGER,
                final_candidates INTEGER,
                top_unit_ids TEXT,              -- json list[str]
                elapsed_ms INTEGER,
                fallback_used INTEGER,
                explanation TEXT
            )
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_graph_rag_trace_ts ON graph_rag_trace(ts)")

        # Agent Audit Log（LangGraph 工作流全链路审计）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS agent_audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id TEXT NOT NULL,
                ts TEXT NOT NULL,
                user_query TEXT NOT NULL,
                intent TEXT,
                route TEXT,
                rewrites TEXT,                 -- json list[str]
                entities TEXT,                 -- json list[dict]
                graph_hint TEXT,               -- json dict | null
                top_candidates TEXT,           -- json list[dict] 摘要
                citations TEXT,                -- json list[dict]
                final_answer TEXT,
                verification TEXT,             -- json dict
                metrics TEXT,                  -- json dict
                elapsed_ms INTEGER,
                status TEXT,                   -- answered|clarified|failed
                error TEXT                     -- json dict | null
            )
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_agent_audit_log_ts ON agent_audit_log(ts)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_agent_audit_log_request_id ON agent_audit_log(request_id)")

        # 为表创建索引
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_unit_quality_events_run_id ON unit_quality_events(run_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_unit_quality_events_unit_id ON unit_quality_events(unit_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_knowledge_units_quality_level ON knowledge_units(quality_level)")

        conn.commit()
        conn.close()
        logger.info(f"数据库初始化完成: {self.db_path}")

    def _get_conn(self):
        """内部：获取 sqlite 连接（供 rewrite/terms 汇总等使用）。"""
        return sqlite3.connect(self.db_path)

    def save_query_audit(
        self,
        ts: str,
        query: str,
        rewrites: List[str],
        intents: Optional[List[str]] = None,
        entities: Optional[List[Dict[str, Any]]] = None,
        dropped: Optional[List[Dict[str, Any]]] = None,
        run_id: Optional[str] = None,
        user_id: Optional[str] = None,
        dept: Optional[str] = None,
    ) -> bool:
        """写入 query_audit（避免泄露敏感信息，内容仅为 query/rewrites/debug）。"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO query_audit
                    (ts, query, rewrites, intents, entities, dropped, run_id, user_id, dept)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    query,
                    json.dumps(rewrites, ensure_ascii=False),
                    json.dumps(intents or [], ensure_ascii=False),
                    json.dumps(entities or [], ensure_ascii=False),
                    json.dumps(dropped or [], ensure_ascii=False),
                    run_id,
                    user_id,
                    dept,
                ),
            )
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            logger.warning(f"写入 query_audit 失败: {e}")
            return False

    def save_retrieval_trace(
        self,
        ts: str,
        query: str,
        rewrites: List[str],
        filters: Dict[str, Any],
        bm25_hits: int,
        vec_hits: int,
        merged_hits: int,
        deduped_hits: int,
        candidates_returned: int,
        hit_source_distribution: Dict[str, int],
        top_candidates: List[Dict[str, Any]],
        elapsed_ms: int,
        run_id: Optional[str] = None,
        user_id: Optional[str] = None,
        dept: Optional[str] = None,
    ) -> bool:
        """写入 retrieval_trace（用于 Hybrid Recall 可观测与排查）"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO retrieval_trace
                    (ts, query, rewrites, filters, bm25_hits, vec_hits, merged_hits, deduped_hits,
                     candidates_returned, hit_source_distribution, top_candidates, elapsed_ms,
                     run_id, user_id, dept)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    query,
                    json.dumps(rewrites or [], ensure_ascii=False),
                    json.dumps(filters or {}, ensure_ascii=False),
                    bm25_hits,
                    vec_hits,
                    merged_hits,
                    deduped_hits,
                    candidates_returned,
                    json.dumps(hit_source_distribution or {}, ensure_ascii=False),
                    json.dumps(top_candidates or [], ensure_ascii=False),
                    elapsed_ms,
                    run_id,
                    user_id,
                    dept,
                ),
            )
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            logger.warning(f"写入 retrieval_trace 失败: {e}")
            return False

    def save_rerank_trace(
        self,
        ts: str,
        query: str,
        input_topk: int,
        topn: int,
        provider: str,
        elapsed_ms: int,
        dropped_count: int,
        score_stats: Dict[str, float],
        top_before: List[Dict[str, Any]],
        top_after: List[Dict[str, Any]],
        delta_top1: Dict[str, Any],
        run_id: Optional[str] = None,
        user_id: Optional[str] = None,
        dept: Optional[str] = None,
    ) -> bool:
        """写入 rerank_trace（用于 Reranker 效果分析与排查）"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO rerank_trace
                    (ts, query, input_topk, topn, provider, elapsed_ms, dropped_count,
                     score_stats, top_before, top_after, delta_top1,
                     run_id, user_id, dept)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    query,
                    input_topk,
                    topn,
                    provider,
                    elapsed_ms,
                    dropped_count,
                    json.dumps(score_stats or {}, ensure_ascii=False),
                    json.dumps(top_before or [], ensure_ascii=False),
                    json.dumps(top_after or [], ensure_ascii=False),
                    json.dumps(delta_top1 or {}, ensure_ascii=False),
                    run_id,
                    user_id,
                    dept,
                ),
            )
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            logger.warning(f"写入 rerank_trace 失败: {e}")
            return False

    def save_graph_sync_log(
        self,
        raw_id: str,
        status: str,
        error: Optional[str] = None,
    ) -> bool:
        """写入图谱同步日志（graph_sync_log）。"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO graph_sync_log (ts, raw_id, status, error)
                VALUES (?, ?, ?, ?)
                """,
                (datetime.utcnow().isoformat(), raw_id, status, error or ""),
            )
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            logger.warning(f"写入 graph_sync_log 失败: {e}")
            return False

    def save_graph_rag_trace(
        self,
        ts: str,
        query: str,
        entities: List[Dict[str, Any]],
        hop: int,
        doc_scope_size: int,
        doc_scope_raw_ids_sample: List[str],
        hybrid_bm25_hits: int,
        hybrid_vec_hits: int,
        final_candidates: int,
        top_unit_ids: List[str],
        elapsed_ms: int,
        fallback_used: bool,
        explanation: str,
    ) -> bool:
        """写入 Graph-RAG trace，用于调试与效果分析。"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO graph_rag_trace
                    (ts, query, entities, hop, doc_scope_size, doc_scope_raw_ids_sample,
                     hybrid_bm25_hits, hybrid_vec_hits, final_candidates,
                     top_unit_ids, elapsed_ms, fallback_used, explanation)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    query,
                    json.dumps(entities or [], ensure_ascii=False),
                    hop,
                    doc_scope_size,
                    json.dumps(doc_scope_raw_ids_sample or [], ensure_ascii=False),
                    hybrid_bm25_hits,
                    hybrid_vec_hits,
                    final_candidates,
                    json.dumps(top_unit_ids or [], ensure_ascii=False),
                    elapsed_ms,
                    1 if fallback_used else 0,
                    explanation or "",
                ),
            )
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            logger.warning(f"写入 graph_rag_trace 失败: {e}")
            return False

    def save_agent_audit_log(
        self,
        request_id: str,
        ts: str,
        user_query: str,
        intent: Optional[str],
        route: Optional[str],
        rewrites: List[str],
        entities: List[Dict[str, Any]],
        graph_hint: Optional[Dict[str, Any]],
        top_candidates: List[Dict[str, Any]],
        citations: List[Dict[str, Any]],
        final_answer: str,
        verification: Optional[Dict[str, Any]],
        metrics: Dict[str, Any],
        elapsed_ms: int,
        status: str,
        error: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """写入 agent_audit_log（企业级可审计）。"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO agent_audit_log
                    (request_id, ts, user_query, intent, route,
                     rewrites, entities, graph_hint,
                     top_candidates, citations,
                     final_answer, verification,
                     metrics, elapsed_ms, status, error)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    request_id,
                    ts,
                    user_query,
                    intent,
                    route,
                    json.dumps(rewrites or [], ensure_ascii=False),
                    json.dumps(entities or [], ensure_ascii=False),
                    json.dumps(graph_hint, ensure_ascii=False) if graph_hint is not None else None,
                    json.dumps(top_candidates or [], ensure_ascii=False),
                    json.dumps(citations or [], ensure_ascii=False),
                    final_answer or "",
                    json.dumps(verification or {}, ensure_ascii=False) if verification is not None else None,
                    json.dumps(metrics or {}, ensure_ascii=False),
                    int(elapsed_ms or 0),
                    status,
                    json.dumps(error, ensure_ascii=False) if error is not None else None,
                ),
            )
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            logger.warning(f"写入 agent_audit_log 失败: {e}")
            return False

    def get_raw_item(self, raw_id: str) -> Optional[RawItem]:
        """根据 raw_id 获取 RawItem，用于 Doc/Ticket 节点补全。"""
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM raw_items WHERE raw_id = ?", (raw_id,))
            row = cursor.fetchone()
            conn.close()
            if row:
                return RawItem.from_dict(dict(row))
            return None
        except Exception as e:
            logger.error(f"获取 RawItem 失败: {e}")
            return None

    def save_raw_item(self, item: RawItem) -> bool:
        """保存原始数据项（幂等 upsert）"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            data = item.to_dict()
            cursor.execute("""
                INSERT OR REPLACE INTO raw_items 
                (raw_id, source_type, title, url, updated_at, content, content_hash, metadata, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                data.get('raw_id') or data.get('id', item.id),
                data.get('source_type', ''),
                data.get('title', ''),
                data.get('url', ''),
                data.get('updated_at', ''),
                data.get('content', ''),
                data.get('content_hash', ''),
                data.get('metadata', '{}'),
                data.get('created_at', datetime.utcnow().isoformat())
            ))
            conn.commit()
            conn.close()
            logger.debug(f"保存 RawItem: {item.id}")
            return True
        except Exception as e:
            logger.error(f"保存 RawItem 失败: {e}")
            return False
    
    def upsert_raw_items(self, items: List[RawItem]) -> int:
        """
        批量保存原始数据项（幂等 upsert）
        
        Args:
            items: RawItem 列表
            
        Returns:
            成功保存的数量
        """
        success_count = 0
        for item in items:
            if self.save_raw_item(item):
                success_count += 1
        return success_count

    def get_raw_items(self, limit: Optional[int] = None, incremental: bool = False) -> List[RawItem]:
        """
        获取原始数据项列表

        注意：incremental 标志已不在此处生效，增量逻辑由上层通过 process_state 实现。
        """
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()

            query = "SELECT * FROM raw_items ORDER BY updated_at DESC"
            params: list = []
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

    def delete_raw_item(self, raw_id: str) -> bool:
        """删除指定的 raw_item"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute("DELETE FROM raw_items WHERE raw_id = ?", (raw_id,))
            deleted = cursor.rowcount > 0
            conn.commit()
            conn.close()
            logger.info(f"删除 raw_item: {raw_id}, 成功: {deleted}")
            return deleted
        except Exception as e:
            logger.error(f"删除 raw_item 失败: {e}")
            return False

    def delete_knowledge_units_by_raw_id(self, raw_item_id: str) -> int:
        """删除指定 raw_item_id 的所有 knowledge_units"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute("DELETE FROM knowledge_units WHERE raw_item_id = ?", (raw_item_id,))
            deleted_count = cursor.rowcount
            conn.commit()
            conn.close()
            logger.debug(f"删除 raw_item_id={raw_item_id} 的 {deleted_count} 个 KnowledgeUnit")
            return deleted_count
        except Exception as e:
            logger.error(f"删除 KnowledgeUnit 失败: {e}")
            return 0

    def save_knowledge_unit(
        self,
        unit: KnowledgeUnit,
        quality_score: Optional[float] = None,
        quality_flags: Optional[List[str]] = None,
        quality_level: Optional[str] = None,
    ) -> bool:
        """
        保存知识单元（使用 unit_id 作为主键，幂等 upsert）

        Args:
            unit: 知识单元
            quality_score: 质量分数（0-100）
            quality_flags: 质量标志列表
            quality_level: 质量等级（pass/warn/fail）
        """
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            data = unit.to_dict()
            unit_id = data.get("unit_id") or data.get("id", "")
            unit_hash = data.get("unit_hash") or unit.compute_unit_hash()

            # 准备质量字段
            quality_checked_at = datetime.utcnow().isoformat() if quality_score is not None else None
            quality_flags_str = json.dumps(quality_flags or [], ensure_ascii=False) if quality_flags else None

            try:
                # 优先使用新结构（包含所有新字段）
                cursor.execute(
                    """
                    INSERT OR REPLACE INTO knowledge_units 
                    (unit_id, raw_id, source_type, title, section_path, chunk_id, question, answer, evidence, source_url, 
                     tags, entities, acl, updated_at, created_at, content_hash, extractor_version, metadata,
                     id, raw_item_id, chunk_index, content, confidence, unit_hash,
                     quality_score, quality_flags, quality_level, quality_checked_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        unit_id,
                        data.get("raw_id", ""),
                        data.get("source_type", ""),
                        data.get("title", ""),
                        data.get("section_path", ""),
                        data.get("chunk_id", ""),
                        data.get("question", ""),
                        data.get("answer", ""),
                        data.get("evidence", ""),
                        data.get("source_url", ""),
                        data.get("tags", ""),
                        data.get("entities", ""),
                        data.get("acl", ""),
                        data.get("updated_at", datetime.utcnow().isoformat()),
                        data.get("created_at", datetime.utcnow().isoformat()),
                        data.get("content_hash", ""),
                        data.get("extractor_version", "extract_v1"),
                        data.get("metadata", ""),
                        # 向后兼容字段
                        unit_id,
                        data.get("raw_item_id") or data.get("raw_id", ""),
                        data.get("chunk_index"),
                        data.get("content", ""),
                        float(data.get("confidence", 0.0)),
                        unit_hash,
                        quality_score,
                        quality_flags_str,
                        quality_level,
                        quality_checked_at,
                    ),
                )
            except sqlite3.IntegrityError as e:
                # 如果是 unit_hash 唯一约束冲突，尝试更新现有记录
                if "unit_hash" in str(e):
                    cursor.execute(
                        """
                        UPDATE knowledge_units SET
                            id=?, raw_item_id=?, chunk_index=?, content=?,
                            question=?, answer=?, evidence=?, source_url=?,
                            tags=?, confidence=?, metadata=?,
                            quality_score=?, quality_flags=?, quality_level=?, quality_checked_at=?
                        WHERE unit_hash=?
                        """,
                        (
                            data["id"],
                            data["raw_item_id"],
                            data["chunk_index"],
                            data["content"],
                            data["question"],
                            data["answer"],
                            data["evidence"],
                            data["source_url"],
                            json.dumps(data["tags"], ensure_ascii=False),
                            float(data["confidence"]),
                            json.dumps(data["metadata"], ensure_ascii=False),
                            quality_score,
                            quality_flags_str,
                            quality_level,
                            quality_checked_at,
                            unit_hash,
                        ),
                    )
                # 兼容旧表结构（存在 NOT NULL 的 extracted_data 列）
                elif "extracted_data" in str(e):
                    fallback_payload = json.dumps(data, ensure_ascii=False)
                    cursor.execute(
                        """
                        INSERT OR REPLACE INTO knowledge_units 
                        (id, raw_item_id, chunk_index, content, question, answer, evidence, source_url, tags, confidence, metadata, extracted_data, unit_hash)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            data["id"],
                            data["raw_item_id"],
                            data["chunk_index"],
                            data["content"],
                            data["question"],
                            data["answer"],
                            data["evidence"],
                            data["source_url"],
                            json.dumps(data["tags"], ensure_ascii=False),
                            float(data["confidence"]),
                            json.dumps(data["metadata"], ensure_ascii=False),
                            fallback_payload,
                            unit_hash,
                        ),
                    )
                else:
                    raise

            conn.commit()
            conn.close()
            logger.debug(f"保存 KnowledgeUnit: {unit.id} (unit_hash: {unit_hash[:8]}...)")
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

    def save_question(self, unit_id: str, question: str) -> bool:
        """保存泛化后的 question 到 knowledge_questions 表（按 q_hash 去重）"""
        import hashlib

        try:
            q = question.strip()
            if not q:
                return False

            q_hash = hashlib.sha256(f"{unit_id}|{q}".encode("utf-8")).hexdigest()

            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT OR IGNORE INTO knowledge_questions (unit_id, question, q_hash)
                VALUES (?, ?, ?)
                """,
                (unit_id, q, q_hash),
            )
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            logger.error(f"保存 Question 失败: {e}")
            return False

    def save_run_metrics(self, metrics: Dict[str, Any]) -> bool:
        """保存运行指标到 run_metrics 表"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT OR REPLACE INTO run_metrics 
                (run_id, started_at, finished_at, source, mode,
                 raw_items_total, raw_items_processed, raw_items_skipped, raw_items_failed,
                 chunks_total, units_total, schema_fail_count, extraction_fail_count,
                 generalize_enabled, vector_sync_enabled,
                 low_quality_count, low_quality_ratio, duplicate_unit_count, duplicate_unit_ratio,
                 avg_quality_score, p50_quality_score, p10_quality_score,
                 error_top, config_snapshot)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    metrics.get("run_id"),
                    metrics.get("started_at"),
                    metrics.get("finished_at"),
                    metrics.get("source"),
                    metrics.get("mode"),
                    metrics.get("raw_items_total", 0),
                    metrics.get("raw_items_processed", 0),
                    metrics.get("raw_items_skipped", 0),
                    metrics.get("raw_items_failed", 0),
                    metrics.get("chunks_total", 0),
                    metrics.get("units_total", 0),
                    metrics.get("schema_fail_count", 0),
                    metrics.get("extraction_fail_count", 0),
                    metrics.get("generalize_enabled", 0),
                    metrics.get("vector_sync_enabled", 0),
                    metrics.get("low_quality_count", 0),
                    metrics.get("low_quality_ratio", 0.0),
                    metrics.get("duplicate_unit_count", 0),
                    metrics.get("duplicate_unit_ratio", 0.0),
                    metrics.get("avg_quality_score"),
                    metrics.get("p50_quality_score"),
                    metrics.get("p10_quality_score"),
                    json.dumps(metrics.get("error_top", {}), ensure_ascii=False) if metrics.get("error_top") else None,
                    json.dumps(metrics.get("config_snapshot", {}), ensure_ascii=False) if metrics.get("config_snapshot") else None,
                ),
            )
            conn.commit()
            conn.close()
            logger.debug(f"保存运行指标: {metrics.get('run_id')}")
            return True
        except Exception as e:
            logger.error(f"保存运行指标失败: {e}")
            return False

    def save_quality_event(
        self,
        run_id: str,
        unit_id: str,
        raw_id: str,
        event_type: str,
        detail: Dict[str, Any],
    ) -> bool:
        """保存质量事件到 unit_quality_events 表"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO unit_quality_events (run_id, unit_id, raw_id, event_type, detail)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    unit_id,
                    raw_id,
                    event_type,
                    json.dumps(detail, ensure_ascii=False),
                ),
            )
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            logger.error(f"保存质量事件失败: {e}")
            return False

    def get_low_quality_units(
        self,
        since_hours: Optional[int] = None,
        limit: Optional[int] = None,
        quality_level: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        获取低质量的知识单元（用于抽样审查）

        Args:
            since_hours: 最近 N 小时
            limit: 限制数量
            quality_level: 质量等级过滤（pass/warn/fail）

        Returns:
            知识单元列表
        """
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()

            query = """
                SELECT 
                    ku.id, ku.raw_item_id, ku.question, ku.answer, ku.evidence,
                    ku.source_url, ku.quality_score, ku.quality_flags, ku.quality_level,
                    ku.created_at
                FROM knowledge_units ku
                WHERE 1=1
            """
            params = []

            if quality_level:
                query += " AND ku.quality_level = ?"
                params.append(quality_level)
            else:
                # 默认只返回 warn 和 fail
                query += " AND ku.quality_level IN ('warn', 'fail')"
                params.append("warn")
                params.append("fail")

            if since_hours:
                from datetime import datetime, timedelta
                cutoff = datetime.utcnow() - timedelta(hours=since_hours)
                cutoff_str = cutoff.isoformat()
                query += " AND ku.created_at >= ?"
                params.append(cutoff_str)

            query += " ORDER BY ku.quality_score ASC, ku.created_at DESC"

            if limit:
                query += " LIMIT ?"
                params.append(limit)

            cursor.execute(query, params)
            rows = cursor.fetchall()
            conn.close()

            results = []
            for row in rows:
                flags = json.loads(row["quality_flags"]) if row["quality_flags"] else []
                results.append({
                    "id": row["id"],
                    "raw_id": row["raw_item_id"],
                    "question": row["question"],
                    "answer": row["answer"],
                    "evidence": row["evidence"],
                    "source_url": row["source_url"],
                    "quality_score": row["quality_score"],
                    "quality_flags": flags,
                    "quality_level": row["quality_level"],
                    "created_at": row["created_at"],
                })
            return results
        except Exception as e:
            logger.error(f"获取低质量单元失败: {e}")
            return []

    def get_run_metrics(self, run_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """
        获取运行指标

        Args:
            run_id: 运行 ID，如果为 None 则返回最新的

        Returns:
            运行指标字典，或 None
        """
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()

            if run_id:
                cursor.execute("SELECT * FROM run_metrics WHERE run_id = ?", (run_id,))
            else:
                cursor.execute("SELECT * FROM run_metrics ORDER BY started_at DESC LIMIT 1")

            row = cursor.fetchone()
            conn.close()

            if not row:
                return None

            result = dict(row)
            # 解析 JSON 字段
            if result.get("error_top"):
                try:
                    result["error_top"] = json.loads(result["error_top"])
                except Exception:
                    result["error_top"] = {}
            if result.get("config_snapshot"):
                try:
                    result["config_snapshot"] = json.loads(result["config_snapshot"])
                except Exception:
                    result["config_snapshot"] = {}
            return result
        except Exception as e:
            logger.error(f"获取运行指标失败: {e}")
            return None
    
    def upsert_chunks(self, chunks: List[Chunk]) -> int:
        """
        批量保存文本分块（幂等 upsert）
        
        Args:
            chunks: Chunk 列表
            
        Returns:
            成功保存的数量
        """
        success_count = 0
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            for chunk in chunks:
                data = chunk.to_dict()
                cursor.execute("""
                    INSERT OR REPLACE INTO chunks 
                    (chunk_id, raw_id, source_type, section_path, text, chunk_index, start, end, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    data['chunk_id'],
                    data['raw_id'],
                    data['source_type'],
                    data.get('section_path', ''),
                    data['text'],
                    data.get('index'),
                    data.get('start'),
                    data.get('end'),
                    data.get('created_at', datetime.utcnow().isoformat())
                ))
                success_count += 1
            conn.commit()
            conn.close()
            logger.debug(f"批量保存 {success_count} 个 Chunk")
        except Exception as e:
            logger.error(f"批量保存 Chunk 失败: {e}")
        return success_count
    
    def upsert_knowledge_units(self, units: List[KnowledgeUnit]) -> int:
        """
        批量保存知识单元（幂等 upsert）
        
        Args:
            units: KnowledgeUnit 列表
            
        Returns:
            成功保存的数量
        """
        success_count = 0
        for unit in units:
            if self.save_knowledge_unit(unit):
                success_count += 1
        return success_count
    
    def delete_units_by_raw_id(self, raw_id: str) -> int:
        """
        删除指定 raw_id 的所有知识单元
        
        Args:
            raw_id: 原始数据项 ID
            
        Returns:
            删除的数量
        """
        return self.delete_knowledge_units_by_raw_id(raw_id)
    
    def get_unit(self, unit_id: str) -> Optional[KnowledgeUnit]:
        """
        根据 unit_id 获取知识单元
        
        Args:
            unit_id: 知识单元 ID
            
        Returns:
            KnowledgeUnit 对象，或 None
        """
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            
            # 尝试新字段名和旧字段名
            cursor.execute("""
                SELECT * FROM knowledge_units 
                WHERE unit_id = ? OR id = ?
                LIMIT 1
            """, (unit_id, unit_id))
            
            row = cursor.fetchone()
            conn.close()
            
            if row:
                return KnowledgeUnit.from_dict(dict(row))
            return None
        except Exception as e:
            logger.error(f"获取 KnowledgeUnit 失败: {e}")
            return None
    
    def list_units_by_raw_id(self, raw_id: str) -> List[KnowledgeUnit]:
        """
        获取指定 raw_id 的所有知识单元
        
        Args:
            raw_id: 原始数据项 ID
            
        Returns:
            KnowledgeUnit 列表
        """
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            
            # 尝试新字段名和旧字段名
            cursor.execute("""
                SELECT * FROM knowledge_units 
                WHERE raw_id = ? OR raw_item_id = ?
                ORDER BY created_at DESC
            """, (raw_id, raw_id))
            
            rows = cursor.fetchall()
            conn.close()
            
            units = [KnowledgeUnit.from_dict(dict(row)) for row in rows]
            logger.debug(f"获取 raw_id={raw_id} 的 {len(units)} 个 KnowledgeUnit")
            return units
        except Exception as e:
            logger.error(f"获取 KnowledgeUnit 列表失败: {e}")
            return []

