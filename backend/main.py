"""
后端主程序：FastAPI 应用入口
"""
import sys
import os
import logging
from pathlib import Path

# 配置日志（在导入其他模块之前）
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
    force=True  # 强制重新配置，覆盖之前的配置
)

# 设置根日志级别为 INFO，确保所有模块的日志都能显示
logging.getLogger().setLevel(logging.INFO)

# 设置 uvicorn 相关日志级别
logging.getLogger("uvicorn").setLevel(logging.INFO)
logging.getLogger("uvicorn.access").setLevel(logging.INFO)

# 设置项目根目录到 Python 路径
# 获取当前文件的目录（backend/）
backend_dir = Path(__file__).parent.absolute()
# 获取项目根目录（backend/ 的父目录）
project_root = backend_dir.parent.absolute()
# 将项目根目录添加到 Python 路径
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))
# 切换到项目根目录（这样相对路径可以正常工作）
os.chdir(project_root)

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# 将 backend 目录添加到路径，以便直接导入 backend 内的模块
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

# 导入路由（直接导入，因为 backend 目录已经在路径中）
from ask import router as ask_router
from sessions import router as sessions_router
from auth import router as auth_router

# 创建 FastAPI 应用
app = FastAPI(
    title="企业智能助手 API",
    description="企业内部智能查询助手后端 API",
    version="1.0.0"
)

# 配置 CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 生产环境应该限制为具体域名
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 注册路由
app.include_router(ask_router)
app.include_router(sessions_router)
app.include_router(auth_router)


@app.get("/")
async def root():
    """根路径"""
    return {
        "message": "企业智能助手 API",
        "version": "1.0.0",
        "docs": "/docs",
        "status": "running"
    }


@app.get("/health")
async def health():
    """健康检查"""
    return {"status": "ok"}


if __name__ == "__main__":
    # 启动服务器
    import uvicorn
    
    uvicorn.run(
        app,  # 直接传递 app 对象，避免模块路径问题
        host="0.0.0.0",
        port=8000,
        reload=False,  # 暂时禁用 reload，避免路径问题
        log_level="info"
    )
