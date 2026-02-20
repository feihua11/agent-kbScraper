"""Run 生命周期管理器"""
import logging
import uuid
from datetime import datetime
from typing import Dict, Any, Optional
from pathlib import Path

logger = logging.getLogger(__name__)


class RunManager:
    """
    Run 生命周期管理器
    
    功能：
    - 生成唯一 run_id（时间戳 + 随机后缀）
    - 管理 run 状态（success / partial_success / failed）
    - 创建和管理 run 输出目录
    - 记录 run 元数据
    """

    def __init__(self, run_name: str = "default", report_dir: str = "outputs"):
        """
        初始化 Run 管理器

        Args:
            run_name: 运行名称（用于标识不同的运行任务）
            report_dir: 报告输出目录
        """
        self.run_name = run_name
        self.report_dir = Path(report_dir)
        self.report_dir.mkdir(parents=True, exist_ok=True)
        
        # 生成 run_id（格式：时间戳_随机后缀）
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        random_suffix = str(uuid.uuid4())[:8]
        self.run_id = f"{timestamp}_{random_suffix}"
        
        self.started_at = datetime.utcnow().isoformat()
        self.finished_at: Optional[str] = None
        self.status: str = "running"  # running / success / partial_success / failed
        self.error_summary: Optional[str] = None
        
        # 创建 run 输出目录
        self.run_dir = self.report_dir / f"run_{self.run_id}"
        self.run_dir.mkdir(parents=True, exist_ok=True)
        
        logger.info(f"Run 已启动: {self.run_id} (name: {self.run_name})")
        logger.info(f"Run 输出目录: {self.run_dir}")

    def finish(self, status: str, error_summary: Optional[str] = None):
        """
        完成 Run

        Args:
            status: 运行状态（success / partial_success / failed）
            error_summary: 错误摘要（如有）
        """
        self.finished_at = datetime.utcnow().isoformat()
        self.status = status
        self.error_summary = error_summary
        
        logger.info(f"Run 已完成: {self.run_id}, 状态: {status}")
        if error_summary:
            logger.warning(f"Run 错误摘要: {error_summary}")

    def get_run_metadata(self) -> Dict[str, Any]:
        """获取 Run 元数据"""
        return {
            "run_id": self.run_id,
            "run_name": self.run_name,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "status": self.status,
            "error_summary": self.error_summary,
            "run_dir": str(self.run_dir),
        }






























