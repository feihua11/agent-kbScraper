"""
知识库文件处理模块（上传 + 入库任务 + 后台处理）

处理上传的文件：RawItem -> Chunk/Unit -> 向量库/BM25
"""

import asyncio
import logging
import os
import uuid
from pathlib import Path
from typing import Any, Dict, Optional
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from fastapi import status as http_status

try:
    from .models import get_db_instance
    from .auth import get_current_user
except ImportError:  # pragma: no cover - 直接运行模块时的兼容导入
    from models import get_db_instance  # type: ignore
    from auth import get_current_user  # type: ignore

from kb_scraper.config import load_config
from kb_scraper.store.database import DatabaseStore
from kb_scraper.models import RawItem, Chunk as ChunkModel, KnowledgeUnit


logger = logging.getLogger(__name__)

# FastAPI 路由
router = APIRouter(prefix="/api/kb", tags=["kb"])

# 后台任务执行器
_executor = ThreadPoolExecutor(max_workers=2)


def _ensure_upload_dir() -> Path:
    """确保 uploads 目录存在并返回路径。"""
    project_root = Path(__file__).parent.parent
    upload_dir = project_root / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    return upload_dir


def _safe_filename(name: str) -> str:
    """简单清理文件名，避免路径穿越等问题。"""
    name = name or "uploaded.txt"
    return name.replace("\\", "_").replace("/", "_")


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


# ========== 上传接口：保存 RawItem + 创建 ingest_job ==========


@router.post("/upload")
async def upload_knowledge_file(
    file: UploadFile = File(...),
    source_type: str = "user_upload",
    tags: Optional[str] = None,
    background_tasks: BackgroundTasks = BackgroundTasks(),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    上传知识库文件：
    - 当前支持 txt/md（后续可扩展 pdf/word）
    - 将文件内容保存为 RawItem
    - 在 ingest_jobs 中创建一条 pending 任务
    """
    user_id = current_user["user_id"]

    if not file.filename:
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail="文件名不能为空",
        )

    filename = _safe_filename(file.filename)
    suffix = (Path(filename).suffix or "").lower()
    if suffix not in [".txt", ".md"]:
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail="当前仅支持 txt/md 文本文件上传，其他格式后续逐步支持",
        )

    # 读取文件内容
    try:
        raw_bytes = await file.read()
    except Exception as e:
        logger.error(f"[KBUpload] 读取文件失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail="读取上传文件失败",
        )

    if not raw_bytes:
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail="上传文件内容为空",
        )

    # 文本解码
    try:
        content = raw_bytes.decode("utf-8", errors="ignore")
    except Exception as e:
        logger.error(f"[KBUpload] 解码文件失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail="无法将文件内容解码为 UTF-8 文本",
        )

    # 保存到 uploads 目录（便于溯源）
    upload_dir = _ensure_upload_dir()
    raw_id = f"raw_{uuid.uuid4().hex[:16]}"
    saved_path = upload_dir / f"{raw_id}_{filename}"
    try:
        with open(saved_path, "wb") as f:
            f.write(raw_bytes)
    except Exception as e:
        logger.error(f"[KBUpload] 保存文件到磁盘失败: {e}")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="服务器保存上传文件失败",
        )

    # 解析 tags（JSON 字符串，可选）
    parsed_tags: Any = None
    if tags:
        import json

        try:
            parsed_tags = json.loads(tags)
        except Exception:
            logger.warning(f"[KBUpload] 解析 tags 失败，将忽略: {tags!r}")
            parsed_tags = None

    # 构造 RawItem
    now = datetime.utcnow()
    metadata: Dict[str, Any] = {
        "source_type": source_type,
        "uploader": user_id,
    }
    if parsed_tags is not None:
        metadata["tags"] = parsed_tags

    raw_item = RawItem(
        id=raw_id,
        title=filename,
        url=f"file://{saved_path}",
        updated_at=now,
        content=content,
        metadata=metadata,
        source_type=source_type,
    )

    # 保存 RawItem 到 kb_scraper.db
    try:
        config = load_config()
        db_path = config.get("store", {}).get("db_path", "kb_scraper.db")
        db_store = DatabaseStore(db_path=db_path)
        ok = db_store.save_raw_item(raw_item)
        if not ok:
            raise RuntimeError("save_raw_item 返回 False")
    except Exception as e:
        logger.error(f"[KBUpload] 保存 RawItem 失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="保存原始文档到知识库失败",
        )

    # 在 ingest_jobs 表中创建 pending 任务
    job_id = f"job_{uuid.uuid4().hex[:16]}"
    try:
        db = get_db_instance()
        created = db.create_ingest_job(
            job_id=job_id,
            user_id=user_id,
            raw_id=raw_id,
            file_name=filename,
            source_type=source_type,
            status="pending",
        )
        if not created:
            raise RuntimeError("create_ingest_job 返回 False")
    except Exception as e:
        logger.error(f"[KBUpload] 创建 ingest_job 失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="创建入库任务失败",
        )

    logger.info(f"[KBUpload] 文件上传成功 raw_id={raw_id}, job_id={job_id}, user_id={user_id}")

    # 在线程池中执行 worker，避免阻塞事件循环（否则前端 fetchJobs 会等很久）
    background_tasks.add_task(_run_ingest_worker_once_in_thread)

    return {
        "job_id": job_id,
        "raw_id": raw_id,
        "status": "pending",
    }


# ========== 任务状态查询接口 ==========


@router.get("/jobs")
async def list_ingest_jobs_api(
    limit: int = 50,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    获取当前用户的入库任务列表（按创建时间倒序）。
    """
    user_id = current_user["user_id"]
    db = get_db_instance()
    items = db.list_ingest_jobs(user_id=user_id, limit=limit)
    return {"items": items}


@router.get("/jobs/{job_id}")
async def get_ingest_job_api(
    job_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    获取单个入库任务详情。
    仅允许任务所属用户或管理员访问。
    """
    db = get_db_instance()
    job = db.get_ingest_job(job_id)
    if not job:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="任务不存在",
        )

    user_id = current_user["user_id"]
    role = current_user.get("role", "user")
    if job.get("user_id") != user_id and role != "admin":
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail="无权访问该任务",
        )

    # 可选：附带该 raw_id 下已生成的知识单元数量
    units_count = 0
    try:
        config = load_config()
        db_path = config.get("store", {}).get("db_path", "kb_scraper.db")
        kb_store = DatabaseStore(db_path=db_path)
        units = kb_store.list_units_by_raw_id(job["raw_id"])
        units_count = len(units)
    except Exception as e:
        logger.warning(f"[KBJobs] 统计知识单元数量失败 job_id={job_id}: {e}")

    job["units_count"] = units_count
    return job


@router.get("/raw/{raw_id}/units")
async def list_units_by_raw_id_api(
    raw_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    查看某个 raw_id 生成的知识单元列表（仅返回精简字段）。
    """
    # 权限目前简单处理：登录用户即可访问；如后续需要，可在 metadata 中加 ACL 做更细粒度控制。
    _ = current_user  # 占位，避免未使用告警

    try:
        config = load_config()
        db_path = config.get("store", {}).get("db_path", "kb_scraper.db")
        kb_store = DatabaseStore(db_path=db_path)
        units = kb_store.list_units_by_raw_id(raw_id)
    except Exception as e:
        logger.error(f"[KBUnits] 获取 raw_id={raw_id} 的知识单元失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="获取知识单元失败",
        )

    items = [
        {
            "unit_id": u.unit_id,
            "title": u.title,
            "question": u.question,
            "answer": u.answer,
            "source_url": u.source_url,
            "updated_at": u.updated_at,
        }
        for u in units
    ]
    return {"items": items}


# ========== 单文件处理：RawItem -> Chunk -> KnowledgeUnit -> 向量库/BM25/图谱 ==========


def process_single_raw_item(raw_id: str, config: Dict[str, Any]) -> None:
    """
    处理单个 RawItem：
    1) 从 DatabaseStore 取 raw_item
    2) 使用 Chunker 分块并写入 chunks 表
    3) 使用 Pipeline（Extractor+LLM）生成 KnowledgeUnit 并写入 knowledge_units
    4) 同步到 Milvus 向量库
    5) 同步到 BM25
    6) 同步到 Neo4j 图谱（如启用）
    """
    import time
    from kb_scraper.pipeline.chunker import Chunker
    from kb_scraper.pipeline.extractor import Extractor
    from kb_scraper.pipeline.pipeline import Pipeline
    from kb_scraper.llm.client import DummyLLMClient

    t0 = time.perf_counter()
    db_path = config.get("store", {}).get("db_path", "kb_scraper.db")
    db_store = DatabaseStore(db_path=db_path)

    raw_item = db_store.get_raw_item(raw_id)
    if not raw_item:
        raise ValueError(f"RawItem not found: {raw_id}")

    logger.info(f"[Ingest] 开始处理 RawItem {raw_id} - {raw_item.title}")

    pipeline_cfg = config.get("pipeline", {}) or {}
    chunk_size = int(pipeline_cfg.get("chunk_size", 1000))
    chunk_overlap = int(pipeline_cfg.get("chunk_overlap", 200))

    # 1) 分块
    t_chunk = time.perf_counter()
    chunker = Chunker(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    chunk_texts = chunker.chunk(raw_item)
    chunks: list[ChunkModel] = []
    for idx, text in enumerate(chunk_texts):
        chunk_id = f"{raw_item.id}_chunk_{idx}"
        chunks.append(
            ChunkModel(
                chunk_id=chunk_id,
                raw_id=raw_item.id,
                source_type=raw_item.source_type or (raw_item.metadata or {}).get("source", "upload"),
                section_path=None,
                text=text,
                index=idx,
            )
        )
    saved_chunks = db_store.upsert_chunks(chunks) if chunks else 0
    logger.info(
        f"[Ingest] RawItem {raw_id} 分块完成: {len(chunk_texts)} 块, 写入 chunks={saved_chunks}, elapsed={int((time.perf_counter()-t_chunk)*1000)}ms"
    )

    # 2) 抽取 KnowledgeUnit
    t_units = time.perf_counter()
    llm_client = DummyLLMClient()  # 后续可通过 config 切换为真实 LLM
    extractor = Extractor(llm_client=llm_client)
    pl = Pipeline(chunker=chunker, extractor=extractor)
    units: list[KnowledgeUnit] = pl.process(raw_item)
    saved_units = db_store.upsert_knowledge_units(units) if units else 0
    logger.info(
        f"[Ingest] RawItem {raw_id} 抽取知识单元完成: units={len(units)}, 写入={saved_units}, elapsed={int((time.perf_counter()-t_units)*1000)}ms"
    )

    # 3) 同步向量库（Milvus）
    t_vec = time.perf_counter()
    try:
        sync_to_milvus(units, config.get("milvus", {}) or {}, config.get("embedding", {}) or {})
        logger.info(
            f"[Ingest] RawItem {raw_id} 向量库同步完成, elapsed={int((time.perf_counter()-t_vec)*1000)}ms"
        )
    except Exception as e:
        logger.error(f"[Ingest] 向量库同步失败 raw_id={raw_id}: {e}", exc_info=True)
        # 不抛出，让 BM25/Neo4j 仍有机会执行

    # 4) 同步 BM25
    t_bm25 = time.perf_counter()
    try:
        sync_to_bm25(units, config.get("bm25", {}) or {})
        logger.info(
            f"[Ingest] RawItem {raw_id} BM25 同步完成, elapsed={int((time.perf_counter()-t_bm25)*1000)}ms"
        )
    except Exception as e:
        logger.error(f"[Ingest] BM25 同步失败 raw_id={raw_id}: {e}", exc_info=True)

    # 5) 同步 Neo4j 图谱（可选）
    t_neo = time.perf_counter()
    try:
        sync_to_neo4j(units, config.get("neo4j", {}) or {}, db_store=db_store)
        logger.info(
            f"[Ingest] RawItem {raw_id} Neo4j 图谱同步完成, elapsed={int((time.perf_counter()-t_neo)*1000)}ms"
        )
    except Exception as e:
        logger.error(f"[Ingest] Neo4j 同步失败 raw_id={raw_id}: {e}", exc_info=True)

    logger.info(
        f"[Ingest] RawItem {raw_id} 全流程完成，总耗时={int((time.perf_counter()-t0)*1000)}ms"
    )


def sync_to_milvus(
    units: list[KnowledgeUnit],
    milvus_cfg: Dict[str, Any],
    embed_cfg: Dict[str, Any],
) -> None:
    """将知识单元同步到 Milvus 向量库。"""
    if not units:
        return
    if not milvus_cfg.get("enabled", True):
        logger.info("[Ingest] milvus.enabled=false，跳过向量库同步")
        return

    from kb_scraper.store.milvus_store import MilvusVectorStore
    from kb_scraper.llm.embeddings import EmbeddingClient
    from kb_scraper.vector_models import VectorRecord

    dim = int(milvus_cfg.get("dim", 1024))
    api_key = embed_cfg.get("api_key", "") or os.getenv("EMBEDDING_API_KEY", "")
    if not api_key:
        logger.warning("[Ingest] Embedding API Key 未配置，跳过向量化")
        return

    vec_store = MilvusVectorStore(milvus_cfg)
    emb_client = EmbeddingClient(
        base_url=embed_cfg.get("base_url", "https://api.openai.com"),
        api_key=api_key,
        model=embed_cfg.get("model", "text-embedding-3-large"),
        timeout=int(embed_cfg.get("timeout", 30)),
        dim=dim,
        max_retries=int(embed_cfg.get("max_retries", 4) if isinstance(embed_cfg, dict) else 4),
    )

    batch_size = 10
    total = len(units)
    for i in range(0, total, batch_size):
        batch = units[i : i + batch_size]
        questions = [u.question or (u.answer or "")[:100] for u in batch]
        embeddings = emb_client.embed_texts(questions)

        records: list[VectorRecord] = []
        for unit, embedding in zip(batch, embeddings):
            records.append(
                VectorRecord(
                    id=unit.unit_id or unit.id or f"vec_{unit.raw_id}",
                    raw_id=unit.raw_id or unit.raw_item_id or "",
                    unit_id=unit.unit_id or unit.id or "",
                    question=unit.question or "",
                    answer=unit.answer or "",
                    evidence=unit.evidence or "",
                    source_url=unit.source_url or "",
                    tags=unit.tags or [],
                    updated_at=unit.updated_at or unit.created_at or "",
                    embedding=embedding,
                )
            )

        if records:
            vec_store.upsert(records)
            logger.info(
                f"[Ingest] Milvus 同步进度: {min(i+batch_size, total)}/{total}"
            )


def sync_to_bm25(units: list[KnowledgeUnit], bm25_cfg: Dict[str, Any]) -> None:
    """将知识单元同步到 BM25 索引。"""
    if not units:
        return
    if not bm25_cfg.get("enabled", True):
        logger.info("[Ingest] bm25.enabled=false，跳过 BM25 同步")
        return

    from kb_scraper.store.bm25_store import Bm25Store, Bm25Doc

    bm25_store = Bm25Store(bm25_cfg)
    if not getattr(bm25_store, "available", True):
        logger.warning("[Ingest] BM25 服务不可用，跳过同步")
        return

    bm25_store.ensure_index()

    docs: list[Bm25Doc] = []
    for unit in units:
        docs.append(
            Bm25Doc(
                id=Bm25Doc.build_id(
                    raw_id=unit.raw_id or unit.raw_item_id or "",
                    unit_id=unit.unit_id or unit.id or "",
                    question=unit.question or "",
                ),
                raw_id=unit.raw_id or unit.raw_item_id or "",
                unit_id=unit.unit_id or unit.id or "",
                source_type=unit.source_type or "upload",
                q_text=unit.question or (unit.answer or "")[:200],
                title=unit.title,
                section_path=unit.section_path,
                tags=unit.tags or [],
                entities=unit.entities or [],
                updated_at=unit.updated_at or unit.created_at or "",
                source_url=unit.source_url or "",
                answer_summary=(unit.answer or "")[:200],
            )
        )

    if docs:
        result = bm25_store.bulk_upsert(docs)
        logger.info(f"[Ingest] BM25 bulk_upsert 完成: {result}")


def sync_to_neo4j(
    units: list[KnowledgeUnit],
    neo4j_cfg: Dict[str, Any],
    db_store: DatabaseStore,
) -> None:
    """将知识单元同步到 Neo4j 图谱（可选）。"""
    if not units:
        return
    if not neo4j_cfg.get("enabled", True):
        logger.info("[Ingest] neo4j.enabled=false，跳过图谱同步")
        return

    from kb_scraper.graph.neo4j_writer import GraphWriter

    writer = GraphWriter(cfg=neo4j_cfg, db_store=db_store)
    try:
        nodes, rels = writer.sync_from_knowledge_units(units)
        logger.info(f"[Ingest] Neo4j 图谱同步完成 nodes={nodes}, relations={rels}")
    finally:
        writer.close()


# ========== Ingest Worker：轮询 ingest_jobs 表并处理 ==========


def _run_ingest_worker_once_safe() -> None:
    """在后台任务中调用，捕获异常避免影响 API 进程。"""
    try:
        run_ingest_worker_once()
    except Exception as e:
        logger.exception(f"[IngestWorker] 后台执行失败: {e}")


async def _run_ingest_worker_once_in_thread() -> None:
    """在线程池中执行 worker，不阻塞事件循环，保证上传接口返回后 /jobs 等请求能立即处理。"""
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(_executor, _run_ingest_worker_once_safe)


def run_ingest_worker_once() -> None:
    """
    运行一次入库任务 worker：
    - 从 ingest_jobs 中取一个 pending 任务
    - 更新状态为 running
    - 调用 process_single_raw_item
    - 根据结果更新为 succeeded/failed
    """
    from backend.models import get_db_instance as _get_db_instance  # 避免循环导入

    config = load_config()
    db_jobs = _get_db_instance()

    job = db_jobs.get_one_pending_ingest_job()
    if not job:
        logger.info("[IngestWorker] 当前无 pending 任务")
        return

    job_id = job["job_id"]
    raw_id = job["raw_id"]
    logger.info(f"[IngestWorker] 开始处理 job_id={job_id}, raw_id={raw_id}")

    try:
        db_jobs.update_ingest_job_status(job_id, "running", None)
        process_single_raw_item(raw_id, config)
        db_jobs.update_ingest_job_status(job_id, "succeeded", None)
        logger.info(f"[IngestWorker] 任务完成 job_id={job_id}")
    except Exception as e:
        logger.error(f"[IngestWorker] 任务失败 job_id={job_id}, raw_id={raw_id}: {e}", exc_info=True)
        db_jobs.update_ingest_job_status(job_id, "failed", error_message=str(e))


if __name__ == "__main__":
    # 允许通过 `python -m backend.kb_processor` 或直接执行文件的方式，手动运行一次 worker
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    run_ingest_worker_once()
