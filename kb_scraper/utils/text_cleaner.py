"""富文本/Markdown 清洗工具"""
import re
import logging
from typing import Optional

logger = logging.getLogger(__name__)


class TextCleaner:
    """文本清洗器：去除多余空白，保留标题层级"""
    
    @staticmethod
    def clean_markdown(text: str) -> str:
        """
        清洗 Markdown 文本
        
        Args:
            text: 原始文本
            
        Returns:
            清洗后的文本
        """
        if not text:
            return ""
        
        # 1. 统一换行符
        text = text.replace('\r\n', '\n').replace('\r', '\n')
        
        # 2. 保留标题层级（# 开头）
        # 确保标题前后有空行
        text = re.sub(r'\n(#{1,6}\s+.+?)\n', r'\n\n\1\n\n', text)
        
        # 3. 去除多余空行（保留最多两个连续换行）
        text = re.sub(r'\n{3,}', '\n\n', text)
        
        # 4. 去除行尾空白
        lines = []
        for line in text.split('\n'):
            lines.append(line.rstrip())
        text = '\n'.join(lines)
        
        # 5. 去除行首空白（但保留缩进，至少保留一个空格用于列表）
        # 这里只去除完全空白的行首
        text = re.sub(r'^\s+$', '', text, flags=re.MULTILINE)
        
        # 6. 去除 HTML 标签（如果存在）
        text = re.sub(r'<[^>]+>', '', text)
        
        # 7. 去除特殊字符（保留中文、英文、数字、标点、换行）
        # 保留常见标点：. , ; : ! ? - _ ( ) [ ] { } / \ | " ' ` ~ @ # $ % ^ & * + = < > 
        text = re.sub(r'[^\w\s\u4e00-\u9fff.,;:!?\-_()[\]{}/\\|"\'`~@#$%^&*+=<>]', '', text)
        
        # 8. 去除多余空格（保留单个空格，但去除行首行尾空格）
        text = re.sub(r' +', ' ', text)
        text = re.sub(r'^ +| +$', '', text, flags=re.MULTILINE)
        
        # 9. 最终清理：去除开头和结尾的空白
        text = text.strip()
        
        return text
    
    @staticmethod
    def clean_richtext(text: str) -> str:
        """
        清洗富文本（HTML/RTF 等）
        
        Args:
            text: 原始文本
            
        Returns:
            清洗后的 Markdown 格式文本
        """
        if not text:
            return ""
        
        # 1. 去除 HTML 标签
        text = re.sub(r'<[^>]+>', '', text)
        
        # 2. 转换 HTML 实体
        text = text.replace('&nbsp;', ' ')
        text = text.replace('&lt;', '<')
        text = text.replace('&gt;', '>')
        text = text.replace('&amp;', '&')
        text = text.replace('&quot;', '"')
        text = text.replace('&#39;', "'")
        
        # 3. 统一换行符
        text = text.replace('\r\n', '\n').replace('\r', '\n')
        
        # 4. 去除多余空行
        text = re.sub(r'\n{3,}', '\n\n', text)
        
        # 5. 去除行尾空白
        lines = [line.rstrip() for line in text.split('\n')]
        text = '\n'.join(lines)
        
        # 6. 去除多余空格
        text = re.sub(r' +', ' ', text)
        text = re.sub(r'^ +| +$', '', text, flags=re.MULTILINE)
        
        # 7. 最终清理
        text = text.strip()
        
        return text
    
    @staticmethod
    def clean(text: str, format_type: Optional[str] = None) -> str:
        """
        自动检测并清洗文本
        
        Args:
            text: 原始文本
            format_type: 格式类型 ('markdown', 'richtext', None=自动检测)
            
        Returns:
            清洗后的文本
        """
        if not text:
            return ""
        
        if format_type == 'markdown':
            return TextCleaner.clean_markdown(text)
        elif format_type == 'richtext':
            return TextCleaner.clean_richtext(text)
        else:
            # 自动检测：如果包含 Markdown 语法，使用 markdown 清洗
            if re.search(r'^#{1,6}\s+', text, re.MULTILINE):
                return TextCleaner.clean_markdown(text)
            else:
                return TextCleaner.clean_richtext(text)






























