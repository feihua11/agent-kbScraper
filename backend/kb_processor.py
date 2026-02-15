"""
知识库文件处理模块

处理上传的文件：chunk -> extract -> sync to BM25/Vector DB
"""
import logging
import os
from pathlib import Path
from typing import Dict, Any
from concurrent.futures import ThreadPoolExecutor

logger = logging.getLogger(__name__)

# 后台任务执行器
_executor = ThreadPoolExecutor(max_workers=2)


def process_file_background(file_id: str, project_root: Path):
    """
    后台处理文件：chunk -> extract -> sync to BM25/Vector DB
    
    这个函数在后台线程中执行，不会阻塞 API 响应
    """
    try:
        logger.info(f"[后台任务] 开始处理文件: {file_id}")
        from kb_scraper.config import load_config
        from kb_scraper.store.database import DatabaseStore
        from kb_scraper.store.sqlite import SQLiteProcessState
        
        config = load_config()
        db_path = config.get("store", {}).get("db_path", "kb_scraper.db")
        db_store = DatabaseStore(db_path=db_path)
        process_state = SQLiteProcessState(db_path=db_path)
        
        # 获取 RawItem
        raw_item = db_store.get_raw_item(file_id)
        if not raw_item:
            logger.error(f"[后台任务] 文件不存在: {file_id}")
            return
        
        # 更新状态：开始处理
        content_hash = SQLiteProcessState.compute_hash(raw_item.content or "")
        process_state.update_state(
            raw_id=file_id,
            content_hash=content_hash,
            status="processing",
            source="upload",
            updated_at=raw_item.updated_at.isoformat() if hasattr(raw_item.updated_at, 'isoformat') else str(raw_item.updated_at)
        )
        
        # 1. Chunk + Extract (生成知识单元)
        from kb_scraper.pipeline.pipeline import Pipeline
        from kb_scraper.pipeline.chunker import Chunker
        from kb_scraper.pipeline.extractor import Extractor
        from kb_scraper.llm.client import DummyLLMClient
        
        llm_client = DummyLLMClient()  # TODO: 可以替换为真实 LLM
        chunker = Chunker(
            chunk_size=config.get('pipeline', {}).get('chunk_size', 1000),
            chunk_overlap=config.get('pipeline', {}).get('chunk_overlap', 200)
        )
        extractor = Extractor(llm_client=llm_client)
        pipeline = Pipeline(chunker=chunker, extractor=extractor)
        
        logger.info(f"[后台任务] 开始分块和提取: {file_id}")
        # 更新状态：提取中
        process_state.update_state(
            raw_id=file_id,
            content_hash=content_hash,
            status="extracting",
            source="upload",
            updated_at=raw_item.updated_at.isoformat() if hasattr(raw_item.updated_at, 'isoformat') else str(raw_item.updated_at)
        )
        
        units = pipeline.process(raw_item)
        
        # 保存知识单元
        saved_count = 0
        for unit in units:
            if db_store.save_knowledge_unit(unit):
                saved_count += 1
        
        logger.info(f"[后台任务] 已保存 {saved_count} 个知识单元: {file_id}")
        
        # 2. Sync to BM25 and Vector DB
        if saved_count > 0:
            logger.info(f"[后台任务] 开始同步到 BM25 和向量库: {file_id}")
            
            # 更新状态：向量化中
            process_state.update_state(
                raw_id=file_id,
                content_hash=content_hash,
                status="embedding",
                source="upload",
                updated_at=raw_item.updated_at.isoformat() if hasattr(raw_item.updated_at, 'isoformat') else str(raw_item.updated_at)
            )
            
            # 获取刚保存的知识单元
            import sqlite3
            conn = sqlite3.connect(db_store.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM knowledge_units WHERE raw_item_id = ?", (file_id,))
            rows = cursor.fetchall()
            conn.close()
            
            from kb_scraper.models import KnowledgeUnit
            units_to_sync = [KnowledgeUnit.from_dict(dict(row)) for row in rows]
            
            # 同步到 Milvus
            milvus_cfg = config.get('milvus', {}) or {}
            embed_cfg = config.get('embedding', {}) or {}
            
            if milvus_cfg.get('enabled', True):
                try:
                    from kb_scraper.store.milvus_store import MilvusVectorStore
                    from kb_scraper.llm.embeddings import EmbeddingClient
                    from kb_scraper.vector_models import VectorRecord
                    
                    vec_store = MilvusVectorStore(milvus_cfg)
                    dim = int(milvus_cfg.get('dim', 1024))
                    api_key = embed_cfg.get('api_key', '') or os.getenv('EMBEDDING_API_KEY', '')
                    if not api_key:
                        logger.warning(f"[后台任务] Embedding API Key 未配置，跳过向量化: {file_id}")
                    else:
                        emb_client = EmbeddingClient(
                            base_url=embed_cfg.get('base_url', 'https://api.openai.com'),
                            api_key=api_key,
                            model=embed_cfg.get('model', 'text-embedding-3-large'),
                            timeout=int(embed_cfg.get('timeout', 30)),
                            dim=dim,
                            max_retries=int(embed_cfg.get('max_retries', 4))
                        )
                        
                        # 批量处理
                        batch_size = 10
                        for i in range(0, len(units_to_sync), batch_size):
                            batch = units_to_sync[i:i+batch_size]
                            questions = [u.question or u.answer[:100] for u in batch]
                            embeddings = emb_client.embed_texts(questions)
                            
                            records = []
                            for unit, embedding in zip(batch, embeddings):
                                record = VectorRecord(
                                    id=unit.unit_id or unit.id or f"vec_{unit.raw_id}",
                                    raw_id=unit.raw_id or unit.raw_item_id or "",
                                    unit_id=unit.unit_id or unit.id or "",
                                    question=unit.question or "",
                                    answer=unit.answer or "",
                                    evidence=unit.evidence or "",
                                    source_url=unit.source_url or "",
                                    tags=unit.tags or [],
                                    updated_at=unit.updated_at or unit.created_at or "",
                                    embedding=embedding
                                )
                                records.append(record)
                            
                            vec_store.upsert(records)
                            logger.info(f"[后台任务] 已同步 {min(i+batch_size, len(units_to_sync))}/{len(units_to_sync)} 个知识单元到 Milvus")
                        
                        logger.info(f"[后台任务] Milvus 同步完成: {file_id}")
                except Exception as e:
                    logger.error(f"[后台任务] Milvus 同步失败: {e}", exc_info=True)
                    # 更新状态：失败
                    process_state.update_state(
                        raw_id=file_id,
                        content_hash=content_hash,
                        status="failed",
                        source="upload",
                        updated_at=raw_item.updated_at.isoformat() if hasattr(raw_item.updated_at, 'isoformat') else str(raw_item.updated_at),
                        error=str(e)
                    )
                    return
            
            # 更新状态：索引中
            process_state.update_state(
                raw_id=file_id,
                content_hash=content_hash,
                status="indexing",
                source="upload",
                updated_at=raw_item.updated_at.isoformat() if hasattr(raw_item.updated_at, 'isoformat') else str(raw_item.updated_at)
            )
            
            # 同步到 BM25
            bm25_cfg = config.get('bm25', {}) or {}
            if bm25_cfg.get('enabled', True):
                try:
                    from kb_scraper.store.bm25_store import Bm25Store, Bm25Doc
                    
                    bm25_store = Bm25Store(bm25_cfg)
                    if bm25_store.available:
                        bm25_store.ensure_index()
                        
                        docs = []
                        for unit in units_to_sync:
                            doc = Bm25Doc(
                                id=Bm25Doc.build_id(
                                    raw_id=unit.raw_id or unit.raw_item_id or "",
                                    unit_id=unit.unit_id or unit.id or "",
                                    question=unit.question or ""
                                ),
                                raw_id=unit.raw_id or unit.raw_item_id or "",
                                unit_id=unit.unit_id or unit.id or "",
                                source_type=unit.source_type or "upload",
                                q_text=unit.question or unit.answer[:200] or "",
                                title=unit.title,
                                section_path=unit.section_path,
                                tags=unit.tags or [],
                                entities=unit.entities or [],
                                updated_at=unit.updated_at or unit.created_at or "",
                                source_url=unit.source_url or "",
                                answer_summary=unit.answer[:200] if unit.answer else ""
                            )
                            docs.append(doc)
                        
                        result = bm25_store.bulk_upsert(docs)
                        logger.info(f"[后台任务] BM25 同步完成: {result}, file_id={file_id}")
                    else:
                        logger.warning(f"[后台任务] BM25 服务不可用，跳过同步: {file_id}")
                except Exception as e:
                    logger.error(f"[后台任务] BM25 同步失败: {e}", exc_info=True)
                    # 更新状态：失败
                    process_state.update_state(
                        raw_id=file_id,
                        content_hash=content_hash,
                        status="failed",
                        source="upload",
                        updated_at=raw_item.updated_at.isoformat() if hasattr(raw_item.updated_at, 'isoformat') else str(raw_item.updated_at),
                        error=str(e)
                    )
                    return
            
            # 更新状态：完成
            process_state.update_state(
                raw_id=file_id,
                content_hash=content_hash,
                status="success",
                source="upload",
                updated_at=raw_item.updated_at.isoformat() if hasattr(raw_item.updated_at, 'isoformat') else str(raw_item.updated_at)
            )
        
        logger.info(f"[后台任务] 文件处理完成: {file_id}")
        
    except Exception as e:
        logger.error(f"[后台任务] 文件处理失败: {e}", exc_info=True)
        # 更新状态：失败
        try:
            from kb_scraper.config import load_config
            from kb_scraper.store.sqlite import SQLiteProcessState
            config = load_config()
            db_path = config.get("store", {}).get("db_path", "kb_scraper.db")
            process_state = SQLiteProcessState(db_path=db_path)
            process_state.update_state(
                raw_id=file_id,
                content_hash="",
                status="failed",
                source="upload",
                error=str(e)
            )
        except:
            pass


def submit_file_processing(file_id: str, project_root: Path):
    """提交文件处理任务到后台执行器"""
    _executor.submit(process_file_background, file_id, project_root)
