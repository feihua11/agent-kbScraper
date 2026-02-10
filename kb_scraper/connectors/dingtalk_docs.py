"""钉钉文档连接器（OAuth2 版本）：从钉钉文档 API 获取文档并转换为 RawItem"""
import logging
import time
import hashlib
from typing import Iterator, Dict, Any, Optional
from datetime import datetime
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .base import Connector
from .dingtalk_auth import DingTalkAuth
from ..models import RawItem
from ..utils.retry import exponential_backoff_retry
from ..utils.text_cleaner import TextCleaner

logger = logging.getLogger(__name__)


class DingTalkDocsConnector(Connector):
    """
    钉钉文档连接器（OAuth2 版本）
    
    支持两种列表模式：
    - my_docs: 获取我的文档知识库信息
    - workspace_tree: 查询知识库目录结构
    """

    def __init__(
        self,
        corp_id: str,
        client_id: str,
        client_secret: str,
        base_url: str = "https://oapi.dingtalk.com",
        mode: str = "my_docs",
        union_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        max_retries: int = 3,
        timeout: int = 30,
        page_size: int = 50,
    ):
        """
        初始化钉钉文档连接器

        Args:
            corp_id: 企业 ID
            client_id: 应用 Client ID
            client_secret: 应用 Client Secret
            base_url: API 基础 URL
            mode: 列表模式（my_docs 或 workspace_tree）
            union_id: 用户 Union ID（my_docs 模式需要）
            workspace_id: 知识库 ID（workspace_tree 模式需要）
            max_retries: 最大重试次数
            timeout: 请求超时时间（秒）
            page_size: 每页大小
        """
        self.corp_id = corp_id
        self.base_url = base_url.rstrip("/")
        self.mode = mode
        self.union_id = union_id
        self.workspace_id = workspace_id
        self.timeout = timeout
        self.page_size = page_size

        # 初始化认证管理器
        self.auth = DingTalkAuth(
            corp_id=corp_id,
            client_id=client_id,
            client_secret=client_secret,
            base_url=base_url,
        )

        # 配置 requests session 和重试策略
        self.session = requests.Session()
        retry_strategy = Retry(
            total=max_retries,
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET", "POST"],
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)

    def _get_headers(self) -> Dict[str, str]:
        """获取请求头（包含 accessToken）"""
        token = self.auth.get_access_token()
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    def _make_request(
        self,
        method: str,
        endpoint: str,
        params: Optional[Dict] = None,
        data: Optional[Dict] = None,
        retry_count: int = 0,
    ) -> Dict[str, Any]:
        """
        发送 HTTP 请求（带重试和 token 刷新）

        Args:
            method: HTTP 方法
            endpoint: API 端点
            params: URL 参数
            data: 请求体
            retry_count: 当前重试次数

        Returns:
            JSON 响应
        """
        url = f"{self.base_url}/{endpoint.lstrip('/')}"

        @exponential_backoff_retry(
            max_retries=3,
            initial_delay=1.0,
            max_delay=60.0,
            retryable_exceptions=(requests.RequestException,),
        )
        def _request():
            try:
                response = self.session.request(
                    method=method,
                    url=url,
                    params=params,
                    json=data,
                    headers=self._get_headers(),
                    timeout=self.timeout,
                )

                # 检查 HTTP 状态码
                if response.status_code == 401:
                    # Token 可能过期，尝试刷新
                    logger.warning("收到 401 响应，尝试刷新 accessToken")
                    self.auth.get_access_token(force_refresh=True)
                    # 重试一次
                    response = self.session.request(
                        method=method,
                        url=url,
                        params=params,
                        json=data,
                        headers=self._get_headers(),
                        timeout=self.timeout,
                    )

                response.raise_for_status()
                result = response.json()

                # 检查钉钉错误码
                errcode = result.get("errcode") or result.get("code")
                if errcode and errcode != 0:
                    errmsg = result.get("errmsg") or result.get("message", "未知错误")
                    raise ValueError(f"钉钉 API 错误: errcode={errcode}, errmsg={errmsg}")

                return result
            except requests.HTTPError as e:
                status_code = e.response.status_code if e.response else None
                # 记录 HTTP 状态码和错误信息，但不输出敏感信息
                logger.error(f"HTTP 请求失败: {type(e).__name__}, 状态码: {status_code}")
                if e.response:
                    try:
                        error_body = e.response.text[:200]  # 只取前200字符
                        logger.debug(f"错误响应: {error_body}")
                    except Exception:
                        pass
                raise
            except Exception as e:
                logger.error(f"请求失败: {type(e).__name__}: {str(e)}")
                raise

        return _request()

    def _list_my_docs(self, page_token: Optional[str] = None) -> Dict[str, Any]:
        """
        获取我的文档知识库信息（my_docs 模式）

        Args:
            page_token: 分页令牌

        Returns:
            文档列表响应
        """
        if not self.union_id:
            raise ValueError("my_docs 模式需要 union_id")

        endpoint = "/v1.0/doc/workbench/spaces/myDocs"
        params = {
            "unionId": self.union_id,
            "pageSize": self.page_size,
        }
        if page_token:
            params["nextToken"] = page_token

        return self._make_request("GET", endpoint, params=params)

    def _list_workspace_tree(self, node_id: Optional[str] = None) -> Dict[str, Any]:
        """
        查询知识库目录结构（workspace_tree 模式）

        Args:
            node_id: 节点 ID（根节点为 None）

        Returns:
            目录结构响应
        """
        if not self.workspace_id:
            raise ValueError("workspace_tree 模式需要 workspace_id")

        endpoint = "/v1.0/doc/workspaces/{workspace_id}/nodes".format(
            workspace_id=self.workspace_id
        )
        params = {}
        if node_id:
            params["nodeId"] = node_id

        return self._make_request("GET", endpoint, params=params)

    def _export_document_markdown(self, doc_id: str) -> str:
        """
        导出文档为 Markdown

        Args:
            doc_id: 文档 ID

        Returns:
            Markdown 内容

        Note:
            v0 版本：如果无法实现事件订阅回调，返回 stub 内容
            但接口和数据结构已搭好，便于后续补齐
        """
        # TODO: 实现导出 Markdown 流程
        # 钉钉文档导出可能需要：
        # 1. 创建导出任务
        # 2. 轮询任务状态
        # 3. 下载导出结果
        # 或者使用事件订阅回调

        # v0 stub 实现
        logger.warning(f"文档 {doc_id} 导出功能未实现，返回 stub 内容")
        return "TODO: export not implemented"

    def _parse_document(self, doc_data: Dict[str, Any]) -> RawItem:
        """
        解析文档数据为 RawItem

        Args:
            doc_data: 文档数据

        Returns:
            RawItem 对象
        """
        # 提取文档信息（根据实际 API 响应结构调整）
        doc_id = (
            doc_data.get("id")
            or doc_data.get("documentId")
            or doc_data.get("docId")
            or doc_data.get("nodeId", "")
        )
        title = doc_data.get("title") or doc_data.get("name", "未命名文档")
        url = doc_data.get("url") or doc_data.get("link") or doc_data.get("href", "")

        # 更新时间
        updated_at_str = (
            doc_data.get("updatedTime")
            or doc_data.get("updateTime")
            or doc_data.get("gmtModified")
            or doc_data.get("modifiedTime")
        )
        if updated_at_str:
            try:
                # 尝试解析时间戳（毫秒）或 ISO 格式
                if isinstance(updated_at_str, (int, float)):
                    updated_at = datetime.fromtimestamp(updated_at_str / 1000)
                elif "T" in str(updated_at_str):
                    updated_at = datetime.fromisoformat(
                        str(updated_at_str).replace("Z", "+00:00")
                    )
                else:
                    updated_at = datetime.fromtimestamp(int(updated_at_str) / 1000)
            except Exception as e:
                logger.warning(f"解析更新时间失败: {e}, 使用当前时间")
                updated_at = datetime.utcnow()
        else:
            updated_at = datetime.utcnow()

        # 获取文档内容（Markdown）
        content = doc_data.get("content", "")
        if not content and doc_id:
            try:
                content = self._export_document_markdown(doc_id)
            except Exception as e:
                logger.warning(f"获取文档 {doc_id} 内容失败: {e}")
                content = ""

        # 清洗内容
        cleaned_content = TextCleaner.clean(content, format_type="markdown")

        # 生成唯一 ID（如果 API 没有提供）
        if not doc_id:
            doc_id = hashlib.sha256(f"{title}_{url}".encode()).hexdigest()

        # 构建 metadata
        metadata = {
            "source": "dingtalk_docs",
            "document_id": doc_id,
            "format": "markdown",
            "workspace_id": self.workspace_id,
            "mode": self.mode,
            "original_length": len(content),
            "cleaned_length": len(cleaned_content),
        }

        return RawItem(
            id=doc_id,
            title=title,
            url=url or f"dingtalk://document/{doc_id}",
            updated_at=updated_at,
            content=cleaned_content,
            metadata=metadata,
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

        logger.info(f"开始获取钉钉文档（模式: {self.mode}）")

        while True:
            if limit and count >= limit:
                break

            try:
                # 根据模式获取文档列表
                if self.mode == "my_docs":
                    response = self._list_my_docs(page_token=page_token)
                    # 解析响应（根据实际 API 结构调整）
                    documents = (
                        response.get("items", [])
                        or response.get("data", [])
                        or response.get("documents", [])
                        or response.get("spaces", [])
                    )
                    page_token = (
                        response.get("nextToken")
                        or response.get("nextPageToken")
                        or response.get("pageToken")
                    )
                elif self.mode == "workspace_tree":
                    response = self._list_workspace_tree()
                    # 解析响应（递归获取所有文档节点）
                    documents = self._extract_documents_from_tree(response)
                    page_token = None  # workspace_tree 模式通常不分页
                else:
                    raise ValueError(f"不支持的列表模式: {self.mode}")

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
                        logger.error(f"解析文档失败: {e}", exc_info=True)
                        continue

                # 检查是否有下一页
                if not page_token:
                    break

                # 限流：避免请求过快
                time.sleep(0.5)

            except Exception as e:
                logger.error(f"获取文档列表失败: {e}", exc_info=True)
                break

        logger.info(f"共获取 {count} 个文档")

    def _extract_documents_from_tree(self, tree_data: Dict[str, Any]) -> list[Dict[str, Any]]:
        """
        从目录树结构中提取所有文档节点

        Args:
            tree_data: 目录树响应数据

        Returns:
            文档节点列表
        """
        documents = []
        nodes = tree_data.get("nodes", []) or tree_data.get("children", []) or []

        def traverse(nodes_list):
            for node in nodes_list:
                # 检查是否为文档节点（根据实际 API 结构调整）
                node_type = node.get("type") or node.get("nodeType")
                if node_type in ["doc", "document", "file"]:
                    documents.append(node)
                # 递归处理子节点
                children = node.get("children", []) or node.get("nodes", [])
                if children:
                    traverse(children)

        traverse(nodes)
        return documents

