"""Demo 连接器 - 从本地文件读取"""
import logging
from pathlib import Path
from typing import Iterator
from datetime import datetime
import hashlib

from .base import Connector
from ..models import RawItem

logger = logging.getLogger(__name__)

# 可选依赖：用于解析 docx 和 pdf
try:
    from docx import Document as DocxDocument
    DOCX_AVAILABLE = True
except ImportError:
    DOCX_AVAILABLE = False
    logger.warning("python-docx 未安装，无法读取 .docx 文件")

try:
    import pdfplumber
    PDF_AVAILABLE = True
except ImportError:
    PDF_AVAILABLE = False
    logger.warning("pdfplumber 未安装，无法读取 .pdf 文件")


class DemoConnector(Connector):
    """Demo 连接器：从本地 samples/sample_docs 目录读取文件"""

    def __init__(self, base_path: str = "samples/sample_docs"):
        self.base_path = Path(base_path)
        if not self.base_path.exists():
            logger.warning(f"目录不存在，将创建: {self.base_path}")
            self.base_path.mkdir(parents=True, exist_ok=True)

    def _read_text_file(self, file_path: Path) -> str:
        """读取文本文件（.md, .txt）"""
        return file_path.read_text(encoding='utf-8')

    def _read_docx_file(self, file_path: Path) -> str:
        """读取 Word 文档（.docx）"""
        if not DOCX_AVAILABLE:
            raise ImportError("python-docx 未安装，请运行: pip install python-docx")
        
        doc = DocxDocument(file_path)
        paragraphs = []
        for para in doc.paragraphs:
            if para.text.strip():
                paragraphs.append(para.text)
        return '\n\n'.join(paragraphs)

    def _read_pdf_file(self, file_path: Path) -> str:
        """读取 PDF 文件"""
        if not PDF_AVAILABLE:
            raise ImportError("pdfplumber 未安装，请运行: pip install pdfplumber")
        
        text_parts = []
        with pdfplumber.open(file_path) as pdf:
            for page in pdf.pages:
                page_text = page.extract_text()
                if page_text:
                    text_parts.append(page_text)
        return '\n\n'.join(text_parts)

    def _read_file_content(self, file_path: Path) -> str:
        """根据文件类型读取内容"""
        suffix = file_path.suffix.lower()
        
        if suffix in {'.md', '.txt'}:
            return self._read_text_file(file_path)
        elif suffix == '.docx':
            return self._read_docx_file(file_path)
        elif suffix == '.pdf':
            return self._read_pdf_file(file_path)
        else:
            raise ValueError(f"不支持的文件类型: {suffix}")

    def fetch(self, limit: int = None) -> Iterator[RawItem]:
        """从本地文件读取数据"""
        # 支持的扩展名
        extensions = {'.md', '.txt'}
        if DOCX_AVAILABLE:
            extensions.add('.docx')
        if PDF_AVAILABLE:
            extensions.add('.pdf')
        
        # 递归查找所有支持的文件（包括子目录）
        files = []
        for ext in extensions:
            files.extend(self.base_path.rglob(f"*{ext}"))

        # 去重并转换为绝对路径集合
        files = list(set(files))

        if not files:
            logger.warning(f"在 {self.base_path} 中未找到支持的文件（支持: {', '.join(extensions)}）")
            return

        count = 0
        for file_path in sorted(files):
            if limit and count >= limit:
                break

            try:
                # 根据文件类型读取内容
                content = self._read_file_content(file_path)
                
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
                logger.debug(f"读取文件: {file_path} ({file_path.suffix})")
            except ImportError as e:
                logger.error(f"缺少依赖库: {e}")
                continue
            except Exception as e:
                logger.error(f"读取文件失败 {file_path}: {e}")
                continue

        logger.info(f"共读取 {count} 个文件")







