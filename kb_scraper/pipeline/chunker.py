"""文本分块器"""
import logging
from typing import List

from ..models import RawItem

logger = logging.getLogger(__name__)


class Chunker:
    """文本分块器"""

    def __init__(self, chunk_size: int = 1000, chunk_overlap: int = 200):
        """
        初始化分块器
        
        Args:
            chunk_size: 每块的大小（字符数）
            chunk_overlap: 块之间的重叠大小（字符数）
        """
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    def chunk(self, item: RawItem) -> List[str]:
        """
        将原始数据项的内容分块
        
        Args:
            item: 原始数据项
            
        Returns:
            文本块列表
        """
        content = item.content
        if not content:
            logger.warning(f"RawItem {item.id} 内容为空")
            return []

        chunks = []
        start = 0
        content_length = len(content)

        while start < content_length:
            end = start + self.chunk_size
            chunk = content[start:end]
            chunks.append(chunk)
            
            # 移动到下一个块的起始位置（考虑重叠）
            start = end - self.chunk_overlap
            if start >= content_length:
                break

        logger.debug(f"RawItem {item.id} 分块为 {len(chunks)} 块")
        return chunks

