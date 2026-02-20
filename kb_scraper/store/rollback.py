"""回滚功能：支持回滚指定 run_id 的向量写入"""
import logging
from typing import List, Dict, Any, Optional
from datetime import datetime

logger = logging.getLogger(__name__)


class RollbackManager:
    """
    回滚管理器
    
    功能：
    - 回滚指定 run_id 期间写入 Milvus 的向量
    - 记录回滚事件到日志
    - 不删除 SQLite 历史数据（保留用于排查）
    """

    def __init__(self, db_store, milvus_store):
        """
        初始化回滚管理器

        Args:
            db_store: 数据库存储实例
            milvus_store: Milvus 向量存储实例
        """
        self.db_store = db_store
        self.milvus_store = milvus_store

    def rollback_run(self, run_id: str) -> Dict[str, Any]:
        """
        回滚指定 run_id 的向量写入

        Args:
            run_id: 运行 ID

        Returns:
            回滚结果统计
        """
        logger.info(f"开始回滚 run_id: {run_id}")

        # 从 run_metrics 获取该 run 的信息
        metrics = self.db_store.get_run_metrics(run_id=run_id)
        if not metrics:
            logger.warning(f"未找到 run_id={run_id} 的运行指标")
            return {
                "success": False,
                "message": f"未找到 run_id={run_id} 的运行指标",
                "deleted_count": 0,
            }

        # 从 process_state 获取该 run 处理的 raw_id 列表
        raw_ids = self._get_raw_ids_by_run_id(run_id)
        if not raw_ids:
            logger.warning(f"run_id={run_id} 没有关联的 raw_id")
            return {
                "success": False,
                "message": f"run_id={run_id} 没有关联的 raw_id",
                "deleted_count": 0,
            }

        # 从 Milvus 删除这些 raw_id 的向量
        total_deleted = 0
        for raw_id in raw_ids:
            try:
                deleted_count = self.milvus_store.delete_by_raw_id(raw_id)
                total_deleted += deleted_count
                logger.info(f"从 Milvus 删除 raw_id={raw_id} 的 {deleted_count} 条向量")
            except Exception as e:
                logger.error(f"删除 raw_id={raw_id} 的向量失败: {e}")

        # 记录回滚事件
        rollback_event = {
            "run_id": run_id,
            "deleted_count": total_deleted,
            "raw_ids": raw_ids,
            "rolled_back_at": datetime.utcnow().isoformat(),
        }
        logger.info(f"回滚完成: run_id={run_id}, 删除 {total_deleted} 条向量")

        return {
            "success": True,
            "run_id": run_id,
            "deleted_count": total_deleted,
            "raw_ids_count": len(raw_ids),
            "rolled_back_at": rollback_event["rolled_back_at"],
        }

    def _get_raw_ids_by_run_id(self, run_id: str) -> List[str]:
        """
        从 process_state 获取指定 run_id 处理的 raw_id 列表

        Args:
            run_id: 运行 ID

        Returns:
            raw_id 列表
        """
        try:
            import sqlite3
            db_path = self.db_store.db_path
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()

            cursor.execute(
                "SELECT DISTINCT raw_id FROM process_state WHERE last_run_id = ?",
                (run_id,)
            )
            rows = cursor.fetchall()
            conn.close()

            raw_ids = [row["raw_id"] for row in rows]
            logger.debug(f"run_id={run_id} 关联的 raw_id: {len(raw_ids)} 个")
            return raw_ids
        except Exception as e:
            logger.error(f"获取 raw_id 列表失败: {e}")
            return []






























