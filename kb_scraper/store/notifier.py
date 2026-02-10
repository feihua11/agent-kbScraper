"""告警通知模块"""
import logging
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Dict, Any
from datetime import datetime

logger = logging.getLogger(__name__)


class Notifier(ABC):
    """告警通知器基类"""

    @abstractmethod
    def notify(self, message: str, level: str = "info", data: Dict[str, Any] = None):
        """
        发送通知

        Args:
            message: 消息内容
            level: 级别（info/warning/error）
            data: 附加数据
        """
        pass


class ConsoleNotifier(Notifier):
    """控制台通知器（打印到终端）"""

    def notify(self, message: str, level: str = "info", data: Dict[str, Any] = None):
        """打印到控制台"""
        prefix = {
            "info": "[INFO]",
            "warning": "[WARNING]",
            "error": "[ERROR]",
        }.get(level, "[INFO]")

        print(f"{prefix} {message}")
        if data:
            import json
            print(f"  数据: {json.dumps(data, ensure_ascii=False, indent=2)}")


class FileNotifier(Notifier):
    """文件通知器（写入日志文件）"""

    def __init__(self, log_path: str = "outputs/alerts.log"):
        """
        初始化文件通知器

        Args:
            log_path: 日志文件路径
        """
        self.log_path = Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def notify(self, message: str, level: str = "info", data: Dict[str, Any] = None):
        """写入日志文件"""
        timestamp = datetime.utcnow().isoformat()
        log_entry = f"[{timestamp}] [{level.upper()}] {message}"
        if data:
            import json
            log_entry += f" | {json.dumps(data, ensure_ascii=False)}"

        try:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(log_entry + "\n")
        except Exception as e:
            logger.error(f"写入告警日志失败: {e}")


class QualityAlertManager:
    """质检告警管理器（增强版）"""

    def __init__(
        self,
        notifiers: list[Notifier],
        alert_on_low_quality_ratio: float = 0.2,
        alert_on_fail_count: int = 50,
    ):
        """
        初始化告警管理器

        Args:
            notifiers: 通知器列表
            alert_on_low_quality_ratio: 低质量率告警阈值
            alert_on_fail_count: 失败数量告警阈值
        """
        self.notifiers = notifiers
        self.alert_on_low_quality_ratio = alert_on_low_quality_ratio
        self.alert_on_fail_count = alert_on_fail_count

    def check_and_alert(self, metrics: Dict[str, Any], report_path: Optional[str] = None):
        """
        检查指标并触发告警（增强版）

        Args:
            metrics: 运行指标
            report_path: 报告路径（可选）
        """
        run_id = metrics.get("run_id", "unknown")
        alerts = []

        # 检查运行状态
        run_status = metrics.get("status", "unknown")
        if run_status == "failed":
            alerts.append({
                "type": "run_failed",
                "message": f"运行失败: {run_id}",
                "level": "error",
            })

        # 检查低质量率
        low_quality_ratio = metrics.get("low_quality_ratio", 0.0)
        if low_quality_ratio >= self.alert_on_low_quality_ratio:
            alerts.append({
                "type": "low_quality_ratio",
                "message": f"低质量率过高: {low_quality_ratio:.2%} (阈值: {self.alert_on_low_quality_ratio:.2%})",
                "level": "warning",
            })

        # 检查失败数量
        fail_count = metrics.get("raw_items_failed", 0)
        if fail_count >= self.alert_on_fail_count:
            alerts.append({
                "type": "fail_count",
                "message": f"失败数量过多: {fail_count} (阈值: {self.alert_on_fail_count})",
                "level": "error",
            })

        # 检查平均质量分
        avg_score = metrics.get("avg_quality_score", 100.0)
        if avg_score < 60:
            alerts.append({
                "type": "low_avg_score",
                "message": f"平均质量分过低: {avg_score:.2f}",
                "level": "warning",
            })

        # 检查向量同步失败
        vector_sync_failed = metrics.get("vector_sync_failed", 0)
        if vector_sync_failed > 0:
            alerts.append({
                "type": "vector_sync_failed",
                "message": f"向量同步失败: {vector_sync_failed} 条",
                "level": "error",
            })

        # 发送告警
        if alerts:
            summary = {
                "run_id": run_id,
                "run_status": run_status,
                "low_quality_ratio": low_quality_ratio,
                "fail_count": fail_count,
                "avg_quality_score": avg_score,
                "vector_sync_failed": vector_sync_failed,
                "top_flags": metrics.get("top_flags", {}),
                "report_path": report_path,
            }

            for alert in alerts:
                for notifier in self.notifiers:
                    notifier.notify(
                        message=f"[质检告警] {alert['message']}",
                        level=alert["level"],
                        data=summary,
                    )

            logger.warning(f"质检告警已触发: {len(alerts)} 条告警")


# TODO: 后续可扩展为 DingTalkBotNotifier
# class DingTalkBotNotifier(Notifier):
#     """钉钉机器人通知器"""
#     def notify(self, message: str, level: str = "info", data: Dict[str, Any] = None):
#         # 实现钉钉机器人推送
#         pass

