"""清理功能：清理过期的运行报告和日志"""
import logging
from pathlib import Path
from datetime import datetime, timedelta
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)


class CleanupManager:
    """
    清理管理器
    
    功能：
    - 清理过期的运行报告目录
    - 清理过期的日志文件
    - 支持自定义保留天数
    """

    def __init__(self, report_dir: str = "outputs", keep_reports_days: int = 30, keep_logs_days: int = 14):
        """
        初始化清理管理器

        Args:
            report_dir: 报告目录
            keep_reports_days: 保留报告的天数
            keep_logs_days: 保留日志的天数
        """
        self.report_dir = Path(report_dir)
        self.keep_reports_days = keep_reports_days
        self.keep_logs_days = keep_logs_days

    def cleanup(self, days: Optional[int] = None) -> Dict[str, Any]:
        """
        执行清理

        Args:
            days: 保留天数（覆盖配置）

        Returns:
            清理结果统计
        """
        keep_reports_days = days or self.keep_reports_days
        keep_logs_days = days or self.keep_logs_days

        cutoff_reports = datetime.utcnow() - timedelta(days=keep_reports_days)
        cutoff_logs = datetime.utcnow() - timedelta(days=keep_logs_days)

        stats = {
            "reports_deleted": 0,
            "logs_deleted": 0,
            "total_size_freed": 0,
        }

        # 清理运行报告目录
        if self.report_dir.exists():
            for run_dir in self.report_dir.iterdir():
                if run_dir.is_dir() and run_dir.name.startswith("run_"):
                    try:
                        # 从目录名提取时间戳（run_YYYYMMDD_HHMMSS_xxxxx）
                        parts = run_dir.name.split("_")
                        if len(parts) >= 3:
                            date_str = f"{parts[1]}_{parts[2]}"
                            dir_time = datetime.strptime(date_str, "%Y%m%d_%H%M%S")
                            
                            if dir_time < cutoff_reports:
                                # 计算目录大小
                                dir_size = sum(f.stat().st_size for f in run_dir.rglob("*") if f.is_file())
                                # 删除目录
                                import shutil
                                shutil.rmtree(run_dir)
                                stats["reports_deleted"] += 1
                                stats["total_size_freed"] += dir_size
                                logger.info(f"已删除过期报告目录: {run_dir.name} (大小: {dir_size / 1024 / 1024:.2f} MB)")
                    except Exception as e:
                        logger.warning(f"清理报告目录失败 {run_dir.name}: {e}")

        # 清理告警日志（简化实现，只清理 outputs/alerts.log 的旧备份）
        alert_log = self.report_dir / "alerts.log"
        if alert_log.exists():
            try:
                mtime = datetime.fromtimestamp(alert_log.stat().st_mtime)
                if mtime < cutoff_logs:
                    # 这里可以选择删除或归档日志
                    # 为了安全，我们只记录，不实际删除
                    logger.info(f"告警日志已过期: {alert_log} (修改时间: {mtime.isoformat()})")
            except Exception as e:
                logger.warning(f"检查告警日志失败: {e}")

        logger.info(
            f"清理完成: 删除 {stats['reports_deleted']} 个报告目录, "
            f"释放 {stats['total_size_freed'] / 1024 / 1024:.2f} MB"
        )
        return stats

