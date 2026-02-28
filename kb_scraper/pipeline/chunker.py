"""文本分块器：支持固定长度重叠分块与递归语义切分"""
import logging
import re
from typing import Any, List, Optional

from ..models import RawItem

logger = logging.getLogger(__name__)

# 递归语义切分时的默认分隔符（从大语义单元到小，最后为空串表示按字符）
DEFAULT_SEMANTIC_SEPARATORS = [
    "\n\n\n",   # 大段落
    "\n\n",     # 段落
    "\n",       # 行
    "。", "！", "？", "；",  # 中文句子
    ". ", "! ", "? ", "; ", # 英文句子（带空格）
    " ",        # 词
    "",         # 字符（最后兜底）
]


class Chunker:
    """固定长度 + 重叠的文本分块器（保留向后兼容）"""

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
        将原始数据项的内容分块（固定长度 + 重叠）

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

            start = end - self.chunk_overlap
            if start >= content_length:
                break

        logger.debug(f"RawItem {item.id} 分块为 {len(chunks)} 块（固定长度）")
        return chunks


class RecursiveSemanticChunker:
    """
    递归语义切分器：按语义边界（段落 → 句 → 词 → 字符）递归切分，
    尽量在自然边界处断块，控制单块不超过 chunk_size，并在块间保留 chunk_overlap 重叠。
    """

    def __init__(
        self,
        chunk_size: int = 1000,
        chunk_overlap: int = 200,
        separators: Optional[List[str]] = None,
        min_chunk_size: Optional[int] = None,
    ):
        """
        Args:
            chunk_size: 单块最大字符数
            chunk_overlap: 相邻块之间的重叠字符数
            separators: 分隔符列表，按优先级从高到低；默认使用中英文友好的语义分隔符
            min_chunk_size: 最小块长，过短块会与下一块合并；为 None 则不合并
        """
        self.chunk_size = chunk_size
        self.chunk_overlap = max(0, min(chunk_overlap, chunk_size - 1))
        self.separators = separators if separators is not None else DEFAULT_SEMANTIC_SEPARATORS.copy()
        self.min_chunk_size = min_chunk_size or 0

    def chunk(self, item: RawItem) -> List[str]:
        """
        将原始数据项的内容按递归语义切分。

        Args:
            item: 原始数据项

        Returns:
            文本块列表
        """
        content = item.content
        if not content:
            logger.warning(f"RawItem {item.id} 内容为空")
            return []

        text = self._normalize(content)
        raw_chunks = self._split_recursive(text, self.separators)
        chunks = self._merge_and_apply_overlap(raw_chunks)
        if self.min_chunk_size > 0:
            chunks = self._merge_small_chunks(chunks)

        logger.debug(f"RawItem {item.id} 递归语义切分为 {len(chunks)} 块")
        return chunks

    @staticmethod
    def _normalize(text: str) -> str:
        """规范化：统一换行、压缩多余空行"""
        if not text:
            return ""
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    def _split_recursive(self, text: str, separators: List[str]) -> List[str]:
        if not text:
            return []
        if len(text) <= self.chunk_size:
            return [text]

        if not separators:
            return self._split_by_char_with_overlap(text)

        sep = separators[0]
        if sep == "":
            return self._split_by_char_with_overlap(text)

        parts = text.split(sep)
        if len(parts) == 1:
            return self._split_recursive(text, separators[1:])

        result: List[str] = []
        for i, part in enumerate(parts):
            part_text = (part + sep) if i < len(parts) - 1 else part
            part_text = part_text.strip()
            if not part_text:
                continue
            if len(part_text) <= self.chunk_size:
                result.append(part_text)
            else:
                result.extend(self._split_recursive(part_text, separators[1:]))
        return result

    def _split_by_char_with_overlap(self, text: str) -> List[str]:
        """按字符滑动窗口切分，带重叠"""
        chunks = []
        start = 0
        n = len(text)
        while start < n:
            end = min(start + self.chunk_size, n)
            chunks.append(text[start:end])
            start = end - self.chunk_overlap
            if start >= n:
                break
        return chunks

    def _merge_and_apply_overlap(self, raw_chunks: List[str]) -> List[str]:
        """在相邻块之间加入重叠：后一块开头带上前一块末尾的 overlap 字符"""
        if not raw_chunks or self.chunk_overlap <= 0:
            return raw_chunks
        out: List[str] = []
        for i, c in enumerate(raw_chunks):
            if i == 0:
                out.append(c)
                continue
            prev = out[-1]
            if len(prev) <= self.chunk_overlap:
                overlap_text = prev
            else:
                overlap_text = prev[-self.chunk_overlap:]
            out.append(overlap_text + c)
            if len(prev) > self.chunk_overlap:
                out[-2] = prev[: -self.chunk_overlap]
        return out

    def _merge_small_chunks(self, chunks: List[str]) -> List[str]:
        """合并过短块与下一块"""
        if not chunks or self.min_chunk_size <= 0:
            return chunks
        result: List[str] = []
        buffer = ""
        for c in chunks:
            if buffer and len(buffer) < self.min_chunk_size:
                buffer = buffer + "\n" + c
            elif buffer:
                result.append(buffer)
                buffer = c
            else:
                buffer = c
        if buffer:
            result.append(buffer)
        return result


def create_chunker_from_config(config: Any) -> "Chunker | RecursiveSemanticChunker":
    """
    根据 config["pipeline"] 创建分块器。
    chunk_mode 为 "recursive_semantic" 时使用 RecursiveSemanticChunker，否则使用 Chunker。
    """
    pipeline_cfg = config.get("pipeline", {}) or {}
    chunk_size = int(pipeline_cfg.get("chunk_size", 1000))
    chunk_overlap = int(pipeline_cfg.get("chunk_overlap", 200))
    chunk_mode = (pipeline_cfg.get("chunk_mode") or "fixed").strip().lower()

    if chunk_mode == "recursive_semantic":
        separators = pipeline_cfg.get("separators")
        min_chunk_size = pipeline_cfg.get("min_chunk_size")
        if min_chunk_size is not None:
            min_chunk_size = int(min_chunk_size)
        return RecursiveSemanticChunker(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            separators=separators,
            min_chunk_size=min_chunk_size,
        )
    return Chunker(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
