"""
企业智能助手 - 后端 API 服务器

FastAPI 构建的后端 API 服务器，对接 Agent 工作流和知识库管理
"""
import os
import sys
import logging
import uuid
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional, List
import sqlite3

# 设置项目根目录为工作目录，并添加到 Python 路径
project_root = Path(__file__).parent.parent
os.chdir(project_root)
# 将项目根目录添加到 sys.path，确保可以导入项目模块
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from fastapi import FastAPI, HTTPException, UploadFile, File, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# 导入 Agent 相关模块
from agent.graph import run_agent_once
from agent.state import AgentState
from kb_scraper.config import load_config
from kb_scraper.store.database import DatabaseStore
from kb_scraper.models import RawItem
from kb_scraper.store.sqlite import SQLiteProcessState
from backend.kb_processor import submit_file_processing

# 创建 FastAPI 应用
app = FastAPI(title="企业智能助手 API", version="1.0.0")

# 配置 CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 生产环境应限制为具体域名
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ========== 请求/响应模型 ==========

class AskRequest(BaseModel):
    query: str
    session_id: Optional[str] = None
    user_id: Optional[str] = None
    dept: Optional[str] = None
    mode: str = "auto"
    debug: bool = False


class AskResponse(BaseModel):
    request_id: str
    session_id: str
    status: str
    route: Optional[str] = None
    intent: Optional[str] = None
    answer: Optional[str] = None
    citations: List[dict] = []
    graph: Optional[dict] = None
    debug: Optional[dict] = None


class FeedbackRequest(BaseModel):
    request_id: str
    session_id: Optional[str] = None
    vote: str  # "up" | "down"
    reason: Optional[str] = None
    comment: Optional[str] = None


class FileItemResponse(BaseModel):
    file_id: str
    file_name: str
    file_type: str
    size: int
    upload_time: str
    status: str  # "processed" | "processing" | "failed"
    progress_stage: Optional[str] = None  # "uploading" | "extracting" | "generalizing" | "embedding" | "indexing" | "done"
    progress_percent: Optional[int] = None  # 0-100
    error_message: Optional[str] = None


class FileListResponse(BaseModel):
    total: int
    items: List[FileItemResponse]


class UploadResponse(BaseModel):
    file_id: str
    file_name: str
    status: str


# ========== 辅助函数 ==========

def _get_db_store() -> DatabaseStore:
    """获取数据库存储对象"""
    config = load_config()
    db_path = config.get("store", {}).get("db_path", "kb_scraper.db")
    return DatabaseStore(db_path=db_path)


# ========== 聊天 API ==========

@app.post("/api/ask", response_model=AskResponse)
async def ask(request: AskRequest):
    """
    同步问答接口
    """
    try:
        final_state = run_agent_once(
            query=request.query,
            user_id=request.user_id,
            dept=request.dept,
            debug=request.debug
        )
        
        # 构建响应
        response = AskResponse(
            request_id=final_state.request_id,
            session_id=request.session_id or final_state.request_id,
            status="answered" if final_state.final_answer else "failed",
            route=final_state.route,
            intent=final_state.intent,
            answer=final_state.final_answer,
            citations=final_state.citations or [],
            graph=final_state.graph_hint,
            debug=final_state.model_dump() if request.debug else None
        )
        
        return response
        
    except Exception as e:
        logger.error(f"问答失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"问答时出错: {str(e)}")


@app.get("/api/ask/stream")
async def ask_stream(
    query: str = Query(..., description="用户问题"),
    session_id: Optional[str] = Query(None, description="会话 ID"),
    user_id: Optional[str] = Query(None, description="用户 ID"),
    dept: Optional[str] = Query(None, description="部门"),
    mode: str = Query("auto", description="模式"),
    debug: bool = Query(False, description="调试模式")
):
    """
    流式问答接口 (SSE)
    """
    async def generate():
        try:
            final_state = run_agent_once(
                query=query,
                user_id=user_id,
                dept=dept,
                debug=debug
            )
            
            # 发送元数据
            yield f"event: meta\n"
            yield f"data: {final_state.request_id}\n\n"
            
            # 发送答案（逐字符流式输出）
            if final_state.final_answer:
                for char in final_state.final_answer:
                    yield f"event: delta\n"
                    yield f"data: {char}\n\n"
            
            # 发送引用
            if final_state.citations:
                yield f"event: citations\n"
                yield f"data: {final_state.citations}\n\n"
            
            # 发送图谱
            if final_state.graph_hint:
                yield f"event: graph\n"
                yield f"data: {final_state.graph_hint}\n\n"
            
            # 发送调试信息
            if debug:
                yield f"event: debug\n"
                yield f"data: {final_state.model_dump()}\n\n"
            
            # 发送完成事件
            yield f"event: done\n"
            yield f"data: {{\"request_id\": \"{final_state.request_id}\"}}\n\n"
            
        except Exception as e:
            logger.error(f"流式问答失败: {e}", exc_info=True)
            yield f"event: error\n"
            yield f"data: {{\"error\": \"{str(e)}\"}}\n\n"
    
    return StreamingResponse(generate(), media_type="text/event-stream")


@app.post("/api/feedback")
async def feedback(request: FeedbackRequest):
    """
    反馈接口
    """
    try:
        # TODO: 实现反馈保存逻辑
        logger.info(f"收到反馈: request_id={request.request_id}, vote={request.vote}")
        return {"status": "ok", "message": "反馈已记录"}
    except Exception as e:
        logger.error(f"保存反馈失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"保存反馈时出错: {str(e)}")


@app.get("/api/source/open")
async def open_source(raw_id: str = Query(..., description="原始文档 ID")):
    """
    打开来源链接（代理 file:// 链接）
    """
    try:
        db_store = _get_db_store()
        raw_item = db_store.get_raw_item(raw_id)
        
        if not raw_item:
            raise HTTPException(status_code=404, detail="文档不存在")
        
        # TODO: 实现文件打开逻辑
        return {"status": "ok", "message": "文件已打开"}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"打开来源失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"打开来源时出错: {str(e)}")


# ========== 知识库管理 API ==========

@app.post("/api/kb/upload", response_model=UploadResponse)
async def upload_file(file: UploadFile = File(...)):
    """
    上传文件到知识库
    
    支持格式: docx, pdf, csv, json, md, txt
    最大文件大小: 1GB
    """
    try:
        # 验证文件类型
        allowed_extensions = {'.docx', '.pdf', '.csv', '.json', '.md', '.txt'}
        file_ext = Path(file.filename).suffix.lower()
        if file_ext not in allowed_extensions:
            raise HTTPException(
                status_code=400,
                detail=f"不支持的文件类型: {file_ext}。支持的类型: {', '.join(allowed_extensions)}"
            )
        
        # 验证文件大小 (1GB = 1024 * 1024 * 1024 bytes)
        max_size = 1024 * 1024 * 1024
        content = await file.read()
        if len(content) > max_size:
            raise HTTPException(status_code=400, detail="文件大小超过 1GB 限制")
        
        # 保存文件
        uploads_dir = project_root / "uploads"
        uploads_dir.mkdir(exist_ok=True)
        
        file_id = uuid.uuid4().hex
        file_path = uploads_dir / f"{file_id}{file_ext}"
        
        with open(file_path, "wb") as f:
            f.write(content)
        
        # 保存到数据库
        db_store = _get_db_store()
        raw_item = RawItem(
            id=file_id,
            title=file.filename,
            content=content.decode('utf-8', errors='ignore') if file_ext in {'.txt', '.md', '.json', '.csv'} else "",
            source_type="upload",
            source_url=str(file_path),
            metadata={
                "file_path": str(file_path),
                "file_type": file_ext,
                "file_size": len(content),
                "original_filename": file.filename
            }
        )
        db_store.save_raw_item(raw_item)
        
        # 启动后台处理任务（chunk -> extract -> sync to BM25/Vector DB）
        try:
            submit_file_processing(file_id, project_root)
        except Exception as e:
            logger.warning(f"启动后台处理任务失败: {e}，文件已上传但未处理")
        
        return UploadResponse(
            file_id=file_id,
            file_name=file.filename,
            status="processing"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"上传文件失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"上传文件时出错: {str(e)}")


@app.get("/api/kb/files", response_model=FileListResponse)
async def get_files(
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(10, ge=1, le=100, description="每页数量"),
    status: Optional[str] = Query(None, description="状态筛选: processed, processing, failed")
):
    """
    获取文件列表（分页）
    """
    try:
        db_store = _get_db_store()
        process_state = SQLiteProcessState(db_path=db_store.db_path)
        
        # 获取所有 raw_items
        all_items = db_store.list_raw_items()
        
        # 状态筛选
        if status:
            filtered_items = []
            for item in all_items:
                state = process_state.get_state(item.id)
                item_status = "processed"
                if state:
                    if state.get("status") == "failed":
                        item_status = "failed"
                    elif state.get("status") in ["processing", None]:
                        item_status = "processing"
                else:
                    # 检查知识单元数量
                    import sqlite3
                    conn = sqlite3.connect(db_store.db_path)
                    cursor = conn.cursor()
                    cursor.execute("SELECT COUNT(*) FROM knowledge_units WHERE raw_item_id = ?", (item.id,))
                    unit_count = cursor.fetchone()[0]
                    conn.close()
                    if unit_count == 0:
                        item_status = "processing"
                
                if item_status == status:
                    filtered_items.append(item)
            all_items = filtered_items
        
        # 分页
        total = len(all_items)
        start = (page - 1) * page_size
        end = start + page_size
        page_items = all_items[start:end]
        
        # 转换为响应格式
        items = []
        import sqlite3
        conn = sqlite3.connect(db_store.db_path)
        cursor = conn.cursor()
        
        for item in page_items:
            # 获取处理状态
            state = process_state.get_state(item.id)
            
            if state:
                item_status = "failed" if state.get("status") == "failed" else "processing"
                progress_stage = state.get("status", "processing")
                progress_percent = 50  # 默认进度
                error_message = state.get("error")
            else:
                # 检查知识单元数量来判断状态
                cursor.execute("SELECT COUNT(*) FROM knowledge_units WHERE raw_item_id = ?", (item.id,))
                unit_count = cursor.fetchone()[0]
                
                if unit_count > 0:
                    item_status = "processed"
                    progress_stage = "done"
                    progress_percent = 100
                else:
                    # 检查是否在处理中
                    upload_time = item.updated_at if isinstance(item.updated_at, datetime) else datetime.fromisoformat(item.updated_at) if isinstance(item.updated_at, str) else datetime.now()
                    if datetime.now() - upload_time < timedelta(hours=1):
                        item_status = "processing"
                        progress_stage = "extracting"
                        progress_percent = 50
                    else:
                        item_status = "processed"
                        progress_stage = "done"
                        progress_percent = 100
                error_message = None
            
            # 获取文件大小
            file_size = item.metadata.get("file_size", 0) if isinstance(item.metadata, dict) else 0
            
            items.append(FileItemResponse(
                file_id=item.id,
                file_name=item.title,
                file_type=item.metadata.get("file_type", ".txt") if isinstance(item.metadata, dict) else ".txt",
                size=file_size,
                upload_time=item.updated_at.isoformat() if isinstance(item.updated_at, datetime) else item.updated_at,
                status=item_status,
                progress_stage=progress_stage,
                progress_percent=progress_percent,
                error_message=error_message
            ))
        
        conn.close()
        
        return FileListResponse(total=total, items=items)
        
    except Exception as e:
        logger.error(f"获取文件列表失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"获取文件列表时出错: {str(e)}")


@app.get("/api/kb/files/{file_id}", response_model=FileItemResponse)
async def get_file_detail(file_id: str):
    """
    获取文件详情，包括知识单元统计
    """
    try:
        db_store = _get_db_store()
        process_state = SQLiteProcessState(db_path=db_store.db_path)
        
        raw_item = db_store.get_raw_item(file_id)
        
        if not raw_item:
            raise HTTPException(status_code=404, detail="文件不存在")
        
        # 获取处理状态
        state = process_state.get_state(file_id)
        
        if state:
            status = "failed" if state.get("status") == "failed" else "processing"
            progress_stage = state.get("status", "processing")
            progress_percent = 50
            error_message = state.get("error")
        else:
            # 获取知识单元数量
            import sqlite3
            conn = sqlite3.connect(db_store.db_path)
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM knowledge_units WHERE raw_item_id = ?", (file_id,))
            unit_count = cursor.fetchone()[0]
            conn.close()
            
            if unit_count > 0:
                status = "processed"
                progress_stage = "done"
                progress_percent = 100
            else:
                upload_time = raw_item.updated_at if isinstance(raw_item.updated_at, datetime) else datetime.fromisoformat(raw_item.updated_at) if isinstance(raw_item.updated_at, str) else datetime.now()
                if datetime.now() - upload_time < timedelta(hours=1):
                    status = "processing"
                    progress_stage = "extracting"
                    progress_percent = 50
                else:
                    status = "processed"
                    progress_stage = "done"
                    progress_percent = 100
            error_message = None
        
        file_size = raw_item.metadata.get("file_size", 0) if isinstance(raw_item.metadata, dict) else 0
        
        response = FileItemResponse(
            file_id=raw_item.id,
            file_name=raw_item.title,
            file_type=raw_item.metadata.get("file_type", ".txt") if isinstance(raw_item.metadata, dict) else ".txt",
            size=file_size,
            upload_time=raw_item.updated_at.isoformat() if isinstance(raw_item.updated_at, datetime) else raw_item.updated_at,
            status=status,
            progress_stage=progress_stage,
            progress_percent=progress_percent,
            error_message=error_message
        )
        
        return response
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取文件详情失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"获取文件详情时出错: {str(e)}")


@app.delete("/api/kb/files/{file_id}")
async def delete_file(file_id: str):
    """
    删除文件及其所有相关数据
    
    包括：
    - 删除文件本身
    - 删除数据库中的 raw_item
    - 删除相关的 knowledge_units
    - 删除 Milvus 中的向量
    - 删除 BM25 中的文档
    """
    try:
        db_store = _get_db_store()
        process_state = SQLiteProcessState(db_path=db_store.db_path)
        
        raw_item = db_store.get_raw_item(file_id)
        
        if not raw_item:
            raise HTTPException(status_code=404, detail="文件不存在")
        
        deleted_info = {
            "file_deleted": False,
            "units_deleted": 0,
            "vectors_deleted": False,
            "bm25_deleted": 0,
        }
        
        # 1. 删除文件
        if isinstance(raw_item.metadata, dict):
            file_path = raw_item.metadata.get("file_path")
            if file_path and Path(file_path).exists():
                try:
                    Path(file_path).unlink()
                    deleted_info["file_deleted"] = True
                    logger.info(f"已删除文件: {file_path}")
                except Exception as e:
                    logger.warning(f"删除文件失败: {e}")
        
        # 2. 删除知识单元（会返回删除数量）
        deleted_info["units_deleted"] = db_store.delete_knowledge_units_by_raw_id(file_id)
        logger.info(f"已删除 {deleted_info['units_deleted']} 个知识单元")
        
        # 3. 删除 Milvus 中的向量
        config = load_config()
        milvus_cfg = config.get('milvus', {}) or {}
        if milvus_cfg.get('enabled', True):
            try:
                from kb_scraper.store.milvus_store import MilvusVectorStore
                vec_store = MilvusVectorStore(milvus_cfg)
                vec_store.delete_by_raw_id(file_id)
                deleted_info["vectors_deleted"] = True
                logger.info(f"已删除 Milvus 向量: {file_id}")
            except Exception as e:
                logger.warning(f"删除 Milvus 向量失败: {e}")
        
        # 4. 删除 BM25 中的文档
        bm25_cfg = config.get('bm25', {}) or {}
        if bm25_cfg.get('enabled', True):
            try:
                from kb_scraper.store.bm25_store import Bm25Store
                bm25_store = Bm25Store(bm25_cfg)
                if bm25_store.available:
                    deleted_info["bm25_deleted"] = bm25_store.delete_by_raw_id(file_id)
                    logger.info(f"已删除 BM25 文档: {deleted_info['bm25_deleted']} 个")
            except Exception as e:
                logger.warning(f"删除 BM25 文档失败: {e}")
        
        # 5. 删除处理状态
        process_state.delete_state(file_id)
        
        # 6. 删除 raw_item 记录
        db_store.delete_raw_item(file_id)
        logger.info(f"已删除 raw_item 记录: {file_id}")
        
        return {
            "status": "ok",
            "message": "文件已删除",
            "details": deleted_info
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"删除文件失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"删除文件时出错: {str(e)}")


@app.post("/api/kb/files/{file_id}/retry")
async def retry_file(file_id: str):
    """
    重新处理失败的文件
    
    会先删除已有的知识单元和向量，然后重新处理
    """
    try:
        db_store = _get_db_store()
        process_state = SQLiteProcessState(db_path=db_store.db_path)
        
        raw_item = db_store.get_raw_item(file_id)
        
        if not raw_item:
            raise HTTPException(status_code=404, detail="文件不存在")
        
        # 先删除已有的知识单元和向量
        db_store.delete_knowledge_units_by_raw_id(file_id)
        
        config = load_config()
        milvus_cfg = config.get('milvus', {}) or {}
        if milvus_cfg.get('enabled', True):
            try:
                from kb_scraper.store.milvus_store import MilvusVectorStore
                vec_store = MilvusVectorStore(milvus_cfg)
                vec_store.delete_by_raw_id(file_id)
            except Exception as e:
                logger.warning(f"删除 Milvus 向量失败: {e}")
        
        bm25_cfg = config.get('bm25', {}) or {}
        if bm25_cfg.get('enabled', True):
            try:
                from kb_scraper.store.bm25_store import Bm25Store
                bm25_store = Bm25Store(bm25_cfg)
                if bm25_store.available:
                    bm25_store.delete_by_raw_id(file_id)
            except Exception as e:
                logger.warning(f"删除 BM25 文档失败: {e}")
        
        # 删除处理状态
        process_state.delete_state(file_id)
        
        # 重新启动处理任务
        try:
            submit_file_processing(file_id, project_root)
        except Exception as e:
            logger.warning(f"启动后台处理任务失败: {e}")
        
        return {
            "status": "ok",
            "message": "文件已加入处理队列"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"重试处理失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"重试处理时出错: {str(e)}")


# ========== 启动配置 ==========

if __name__ == "__main__":
    import uvicorn
    
    # 验证配置
    try:
        config = load_config()
        embed_cfg = config.get("embedding", {}) or {}
        if not embed_cfg.get("api_key") and not os.getenv("EMBEDDING_API_KEY"):
            logger.warning("Embedding API Key 未配置，部分功能可能无法使用")
        else:
            logger.info("配置验证通过")
    except Exception as e:
        logger.warning(f"配置验证失败: {e}")
    
    uvicorn.run(app, host="0.0.0.0", port=8000)
