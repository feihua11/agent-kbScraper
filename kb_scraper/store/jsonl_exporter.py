"""JSONL 导出器"""
import json
import logging
from pathlib import Path
from typing import List

from ..models import KnowledgeUnit

logger = logging.getLogger(__name__)


class JSONLExporter:
    """JSONL 文件导出器"""

    def __init__(self, output_path: str = "knowledge_units.jsonl"):
        self.output_path = Path(output_path)

    def export(self, units: List[KnowledgeUnit], append: bool = False):
        """导出知识单元到 JSONL 文件"""
        try:
            mode = 'a' if append else 'w'
            with open(self.output_path, mode, encoding='utf-8') as f:
                for unit in units:
                    json.dump(unit.to_dict(), f, ensure_ascii=False)
                    f.write('\n')
            logger.info(f"导出 {len(units)} 个知识单元到 {self.output_path}")
        except Exception as e:
            logger.error(f"导出 JSONL 失败: {e}")
            raise

