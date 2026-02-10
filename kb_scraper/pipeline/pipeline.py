"""Pipeline 主流程"""
import logging
import uuid
from typing import List

from ..models import RawItem, KnowledgeUnit
from .chunker import Chunker
from .extractor import Extractor

logger = logging.getLogger(__name__)


class Pipeline:
    """处理 Pipeline：chunk → extract"""

    def __init__(self, chunker: Chunker, extractor: Extractor):
        """
        初始化 Pipeline
        
        Args:
            chunker: 分块器
            extractor: 提取器
        """
        self.chunker = chunker
        self.extractor = extractor

    def process(self, item: RawItem) -> List[KnowledgeUnit]:
        """
        处理单个 RawItem，生成 KnowledgeUnit 列表
        
        Args:
            item: 原始数据项
            
        Returns:
            知识单元列表
        """
        logger.info(f"开始处理 RawItem: {item.id} - {item.title}")
        
        # 1. 分块
        chunks = self.chunker.chunk(item)
        if not chunks:
            logger.warning(f"RawItem {item.id} 分块结果为空")
            return []

        # 2. 提取
        knowledge_units = []
        for idx, chunk in enumerate(chunks):
            try:
                # 提取结构化信息
                extracted = self.extractor.extract(
                    chunk,
                    context={'raw_item_id': item.id, 'title': item.title}
                )

                if not extracted:
                    logger.error(f"RawItem {item.id} chunk {idx} 提取失败或不符合 schema，已跳过")
                    continue

                # 创建知识单元（从提取结果中取字段）
                unit_id = f"{item.id}_chunk_{idx}"
                unit = KnowledgeUnit(
                    id=unit_id,
                    raw_item_id=item.id,
                    chunk_index=idx,
                    content=chunk,
                    question=extracted.get('question', ''),
                    answer=extracted.get('answer', ''),
                    evidence=extracted.get('evidence', ''),
                    source_url=extracted.get('source_url', ''),
                    tags=extracted.get('tags', []),
                    confidence=float(extracted.get('confidence', 0.0)),
                    metadata={
                        'source': item.metadata,
                        'chunk_size': len(chunk),
                        'total_chunks': len(chunks)
                    }
                )
                knowledge_units.append(unit)
                logger.debug(f"生成 KnowledgeUnit: {unit_id}")
            except Exception as e:
                logger.error(f"处理 chunk {idx} 失败: {e}")
                continue

        logger.info(f"RawItem {item.id} 处理完成，生成 {len(knowledge_units)} 个知识单元")
        return knowledge_units

