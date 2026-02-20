"""钉钉文档连接器"""
import logging
import time
import hashlib
from typing import Iterator, Dict, Any, Optional
from datetime import datetime
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .base import Connector
from ..models import RawItem
from ..utils.retry import exponential_backoff_retry
from ..utils.text_cleaner import TextCleaner

logger = logging.getLogger(__name__)


class DingTalkConnector(Connector):
    """钉钉文档连接器：从钉钉文档 API 获取数据"""
    
    def __init__(
        self,
        base_url: str,
        token: str,
        space_id: Optional[str] = None,
        max_retries: int = 3,
        timeout: int = 30,
        page_size: int = 50
    ):
        """
        初始化钉钉文档连接器
        
        Args:
            base_url: API 基础 URL（如 https://oapi.dingtalk.com）
            token: 访问令牌
            space_id: 知识库空间 ID（可选）
            max_retries: 最大重试次数
            timeout: 请求超时时间（秒）
            page_size: 每页大小
        """
        self.base_url = base_url.rstrip('/')
        self.token = token
        self.space_id = space_id
        self.timeout = timeout
        self.page_size = page_size
        
        # 配置 requests session 和重试策略
        self.session = requests.Session()
        retry_strategy = Retry(
            total=max_retries,
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET", "POST"]
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)
        
        # 设置默认 headers
        self.session.headers.update({
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json'
        })
    
    def _make_request(
        self,
        method: str,
        endpoint: str,
        params: Optional[Dict] = None,
        data: Optional[Dict] = None
    ) -> Dict[str, Any]:
        """
        发送 HTTP 请求（带重试）
        
        Args:
            method: HTTP 方法
            endpoint: API 端点
            params: URL 参数
            data: 请求体
            
        Returns:
            JSON 响应
        """
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        
        @exponential_backoff_retry(
            max_retries=3,
            initial_delay=1.0,
            max_delay=60.0,
            retryable_exceptions=(requests.RequestException,)
        )
        def _request():
            response = self.session.request(
                method=method,
                url=url,
                params=params,
                json=data,
                timeout=self.timeout
            )
            response.raise_for_status()
            return response.json()
        
        return _request()
    
    def _list_documents(self, page_token: Optional[str] = None) -> Dict[str, Any]:
        """
        列出文档（分页）
        
        Args:
            page_token: 分页令牌
            
        Returns:
            文档列表响应
        """
        params = {
            'page_size': self.page_size
        }
        if page_token:
            params['page_token'] = page_token
        if self.space_id:
            params['space_id'] = self.space_id
        
        # 钉钉文档 API 端点（示例，根据实际 API 调整）
        endpoint = '/v1/documents'
        return self._make_request('GET', endpoint, params=params)
    
    def _get_document_content(self, document_id: str) -> Dict[str, Any]:
        """
        获取文档内容
        
        Args:
            document_id: 文档 ID
            
        Returns:
            文档内容响应
        """
        endpoint = f'/v1/documents/{document_id}/content'
        return self._make_request('GET', endpoint)
    
    def _parse_document(self, doc_data: Dict[str, Any]) -> RawItem:
        """
        解析文档数据为 RawItem
        
        Args:
            doc_data: 文档数据
            
        Returns:
            RawItem 对象
        """
        # 提取文档信息（根据实际 API 响应结构调整）
        doc_id = doc_data.get('id') or doc_data.get('document_id') or doc_data.get('doc_id', '')
        title = doc_data.get('title', '未命名文档')
        url = doc_data.get('url', '') or doc_data.get('link', '')
        
        # 更新时间
        updated_at_str = doc_data.get('updated_at') or doc_data.get('update_time') or doc_data.get('gmt_modified', '')
        if updated_at_str:
            try:
                # 尝试解析 ISO 格式时间
                if 'T' in updated_at_str:
                    updated_at = datetime.fromisoformat(updated_at_str.replace('Z', '+00:00'))
                else:
                    updated_at = datetime.fromtimestamp(int(updated_at_str) / 1000)
            except:
                updated_at = datetime.now()
        else:
            updated_at = datetime.now()
        
        # 获取文档内容
        content_data = doc_data.get('content', '')
        if not content_data and doc_id:
            try:
                content_response = self._get_document_content(doc_id)
                content_data = content_response.get('content', '') or content_response.get('body', '')
            except Exception as e:
                logger.warning(f"获取文档 {doc_id} 内容失败: {e}")
                content_data = ''
        
        # 清洗内容
        content_format = doc_data.get('format', 'markdown')
        cleaned_content = TextCleaner.clean(content_data, format_type=content_format)
        
        # 生成唯一 ID（如果 API 没有提供）
        if not doc_id:
            doc_id = hashlib.md5(f"{title}_{url}".encode()).hexdigest()
        
        # 构建 metadata
        metadata = {
            'source': 'dingtalk',
            'document_id': doc_id,
            'format': content_format,
            'space_id': self.space_id,
            'original_length': len(content_data),
            'cleaned_length': len(cleaned_content)
        }
        
        return RawItem(
            id=doc_id,
            title=title,
            url=url or f"dingtalk://document/{doc_id}",
            updated_at=updated_at,
            content=cleaned_content,
            metadata=metadata
        )
    
    def fetch(self, limit: Optional[int] = None) -> Iterator[RawItem]:
        """
        获取文档列表并转换为 RawItem
        
        Args:
            limit: 限制获取数量
            
        Yields:
            RawItem: 原始数据项
        """
        count = 0
        page_token = None
        
        while True:
            if limit and count >= limit:
                break
            
            try:
                # 获取文档列表
                response = self._list_documents(page_token=page_token)
                
                # 解析响应（根据实际 API 结构调整）
                documents = response.get('items', []) or response.get('data', []) or response.get('documents', [])
                
                if not documents:
                    logger.info("没有更多文档")
                    break
                
                # 处理每个文档
                for doc_data in documents:
                    if limit and count >= limit:
                        break
                    
                    try:
                        item = self._parse_document(doc_data)
                        yield item
                        count += 1
                        logger.debug(f"获取文档: {item.title} ({item.id})")
                    except Exception as e:
                        logger.error(f"解析文档失败: {e}")
                        continue
                
                # 检查是否有下一页
                page_token = response.get('next_page_token') or response.get('page_token')
                if not page_token:
                    break
                
                # 限流：避免请求过快
                time.sleep(0.5)
                
            except Exception as e:
                logger.error(f"获取文档列表失败: {e}")
                break
        
        logger.info(f"共获取 {count} 个文档")






























