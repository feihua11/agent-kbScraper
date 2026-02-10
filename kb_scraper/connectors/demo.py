"""Demo 连接器 - 从本地文件读取"""
import logging
from pathlib import Path
from typing import Iterator
from datetime import datetime
import hashlib

from .base import Connector
from ..models import RawItem

logger = logging.getLogger(__name__)


class DemoConnector(Connector):
    """Demo 连接器：从本地 samples/sample_docs 目录读取文件"""

    def __init__(self, base_path: str = "samples/sample_docs"):
        self.base_path = Path(base_path)
        if not self.base_path.exists():
            logger.warning(f"目录不存在，将创建: {self.base_path}")
            self.base_path.mkdir(parents=True, exist_ok=True)

    def fetch(self, limit: int = None) -> Iterator[RawItem]:
        """从本地文件读取数据"""
        # 支持的扩展名
        extensions = {'.md', '.txt'}
        files = []
        for ext in extensions:
            files.extend(self.base_path.glob(f"*{ext}"))

        if not files:
            logger.warning(f"在 {self.base_path} 中未找到文件")
            return

        count = 0
        for file_path in sorted(files):
            if limit and count >= limit:
                break

            try:
                content = file_path.read_text(encoding='utf-8')
                # 生成唯一 ID
                item_id = hashlib.md5(str(file_path).encode()).hexdigest()
                
                # 从文件名提取标题
                title = file_path.stem
                
                # 使用文件修改时间作为 updated_at
                mtime = file_path.stat().st_mtime
                updated_at = datetime.fromtimestamp(mtime)

                item = RawItem(
                    id=item_id,
                    title=title,
                    url=f"file://{file_path.absolute()}",
                    updated_at=updated_at,
                    content=content,
                    metadata={
                        'source': 'demo',
                        'file_path': str(file_path),
                        'file_size': len(content),
                        'file_type': file_path.suffix
                    }
                )
                yield item
                count += 1
                logger.debug(f"读取文件: {file_path}")
            except Exception as e:
                logger.error(f"读取文件失败 {file_path}: {e}")
                continue

        logger.info(f"共读取 {count} 个文件")





