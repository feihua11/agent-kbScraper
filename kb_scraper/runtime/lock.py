"""运行锁机制：防止并发运行导致数据污染"""
import json
import logging
import os
import time
from pathlib import Path
from typing import Optional
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)


class RunLock:
    """
    运行锁管理器
    
    功能：
    - 通过文件锁防止并发运行
    - 记录运行开始时间，支持超时检测
    - 支持强制运行（忽略锁）
    - 异常退出时自动清理锁
    """

    def __init__(self, lock_file: str = ".kb_scraper.lock", max_runtime_minutes: int = 50):
        """
        初始化运行锁

        Args:
            lock_file: 锁文件路径
            max_runtime_minutes: 最大运行时间（分钟），超过此时间认为锁已过期
        """
        self.lock_file = Path(lock_file)
        self.max_runtime_minutes = max_runtime_minutes
        self.lock_acquired = False

    def acquire(self, run_id: str, force: bool = False) -> bool:
        """
        获取运行锁

        Args:
            run_id: 运行 ID
            force: 是否强制运行（忽略已有锁）

        Returns:
            True 表示成功获取锁，False 表示锁已被占用
        """
        if force:
            logger.warning("强制运行模式：忽略已有锁")
            self._create_lock(run_id)
            self.lock_acquired = True
            return True

        if self.lock_file.exists():
            # 检查锁是否过期
            try:
                with open(self.lock_file, "r", encoding="utf-8") as f:
                    lock_data = json.load(f)
                    start_time = datetime.fromisoformat(lock_data.get("started_at", ""))
                    elapsed = datetime.utcnow() - start_time
                    
                    if elapsed > timedelta(minutes=self.max_runtime_minutes):
                        logger.warning(f"检测到过期锁（已运行 {elapsed}），将清理并重新获取")
                        self._create_lock(run_id)
                        self.lock_acquired = True
                        return True
                    else:
                        logger.error(
                            f"运行锁已被占用（run_id: {lock_data.get('run_id')}, "
                            f"开始时间: {start_time.isoformat()}, 已运行: {elapsed}）"
                        )
                        return False
            except Exception as e:
                logger.warning(f"读取锁文件失败: {e}，将清理并重新获取")
                self._create_lock(run_id)
                self.lock_acquired = True
                return True
        else:
            self._create_lock(run_id)
            self.lock_acquired = True
            return True

    def _create_lock(self, run_id: str):
        """创建锁文件"""
        lock_data = {
            "run_id": run_id,
            "started_at": datetime.utcnow().isoformat(),
            "pid": os.getpid(),
        }
        try:
            with open(self.lock_file, "w", encoding="utf-8") as f:
                json.dump(lock_data, f, ensure_ascii=False, indent=2)
            logger.info(f"运行锁已创建: {self.lock_file} (run_id: {run_id})")
        except Exception as e:
            logger.error(f"创建运行锁失败: {e}")
            raise

    def release(self):
        """释放运行锁"""
        if self.lock_acquired and self.lock_file.exists():
            try:
                self.lock_file.unlink()
                logger.info(f"运行锁已释放: {self.lock_file}")
            except Exception as e:
                logger.warning(f"释放运行锁失败: {e}")
            finally:
                self.lock_acquired = False

    def __enter__(self):
        """上下文管理器入口"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """上下文管理器出口（自动清理锁）"""
        self.release()
        return False  # 不抑制异常






























