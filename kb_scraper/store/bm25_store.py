"""BM25 稀疏索引存储（OpenSearch/Elasticsearch）"""
import hashlib
import json
import logging
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any
from datetime import datetime

import requests
from requests.auth import HTTPBasicAuth

logger = logging.getLogger(__name__)


@dataclass
class Bm25Doc:
    """BM25 索引文档"""
    id: str  # 稳定唯一：sha256(raw_id + unit_id + question)
    raw_id: str
    unit_id: str
    source_type: str
    q_text: str  # question 变体（BM25 主检索字段）
    title: Optional[str] = None
    section_path: Optional[str] = None
    tags: List[str] = field(default_factory=list)
    entities: List[Dict[str, Any]] = field(default_factory=list)
    updated_at: str = ""  # ISO 时间
    source_url: str = ""
    answer_summary: str = ""  # answer 前 N 字，用于展示
    acl: Optional[Dict[str, Any]] = None
    metadata: Optional[Dict[str, Any]] = None

    @classmethod
    def build_id(cls, raw_id: str, unit_id: str, question: str) -> str:
        """生成稳定的文档 ID"""
        content = f"{raw_id}|{unit_id}|{question}"
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

    def to_es_doc(self) -> Dict[str, Any]:
        """转换为 ES/OS 文档格式"""
        # 展平 entities 为文本
        entities_text = ""
        if self.entities:
            entity_names = []
            for entity in self.entities:
                if isinstance(entity, dict):
                    name = entity.get("name", "")
                    aliases = entity.get("aliases", [])
                    if name:
                        entity_names.append(name)
                    if aliases:
                        entity_names.extend(aliases)
            entities_text = " ".join(entity_names)

        # 展开 ACL
        acl_depts = []
        acl_users = []
        if self.acl:
            acl_depts = self.acl.get("dept", []) or []
            acl_users = self.acl.get("users", []) or []

        doc = {
            "id": self.id,
            "raw_id": self.raw_id,
            "unit_id": self.unit_id,
            "source_type": self.source_type,
            "q_text": self.q_text,
            "updated_at": self.updated_at,
            "source_url": self.source_url,
        }

        if self.title:
            doc["title"] = self.title
        if self.section_path:
            doc["section_path"] = self.section_path
        if self.tags:
            doc["tags"] = self.tags
        if entities_text:
            doc["entities_text"] = entities_text
        if self.answer_summary:
            doc["answer_summary"] = self.answer_summary
        if acl_depts:
            doc["acl_depts"] = acl_depts
        if acl_users:
            doc["acl_users"] = acl_users
        if self.metadata:
            doc["metadata"] = json.dumps(self.metadata, ensure_ascii=False)

        return doc


class Bm25Store:
    """BM25 稀疏索引存储（OpenSearch/Elasticsearch）"""

    def __init__(self, cfg: Dict[str, Any]):
        """
        初始化 BM25 存储

        Args:
            cfg: 配置字典（来自 config.bm25）
        """
        self.engine = cfg.get("engine", "opensearch")
        self.base_url = cfg.get("base_url", "http://127.0.0.1:9200").rstrip("/")
        self.username = cfg.get("username", "")
        self.password = cfg.get("password", "")
        self.index = cfg.get("index", "kb_scraper_bm25")
        self.timeout = cfg.get("timeout", 30)
        self.verify_ssl = cfg.get("verify_ssl", True)
        self.shards = cfg.get("shards", 1)
        self.replicas = cfg.get("replicas", 0)
        self.analyzer = cfg.get("analyzer", "ik_smart")
        self.recreate_index = cfg.get("recreate_index", False)
        self.batch_size = cfg.get("batch_size", 500)

        # 准备认证
        self.auth = None
        if self.username and self.password:
            self.auth = HTTPBasicAuth(self.username, self.password)

        # 测试连接（失败时不抛出异常，只标记为不可用）
        self.available = self.ping()
        if not self.available:
            logger.warning(
                f"无法连接到 {self.engine} at {self.base_url}，"
                f"BM25 检索功能将不可用。请确保服务已启动或检查配置。"
            )

    def _make_request(
        self, method: str, endpoint: str, data: Optional[Dict] = None, params: Optional[Dict] = None
    ) -> Dict[str, Any]:
        """
        发送 HTTP 请求

        Args:
            method: HTTP 方法
            endpoint: API 端点
            data: 请求体
            params: URL 参数

        Returns:
            JSON 响应
        """
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        headers = {"Content-Type": "application/json"}

        try:
            response = requests.request(
                method=method,
                url=url,
                json=data,
                params=params,
                headers=headers,
                auth=self.auth,
                timeout=self.timeout,
                verify=self.verify_ssl,
            )
            response.raise_for_status()
            # HEAD 请求没有响应体，直接返回空字典
            if method.upper() == "HEAD":
                return {}
            # 尝试解析 JSON，如果失败返回空字典
            try:
                return response.json() if response.text else {}
            except (ValueError, json.JSONDecodeError):
                return {}
        except requests.HTTPError as e:
            status_code = e.response.status_code if e.response else None
            error_body = ""
            if e.response:
                try:
                    error_body = e.response.text[:200]
                except Exception:
                    pass
            logger.error(f"HTTP 请求失败: {method} {url}, 状态码: {status_code}, 错误: {error_body}")
            raise
        except Exception as e:
            logger.error(f"请求失败: {method} {url}, 错误: {type(e).__name__}: {str(e)}")
            raise

    def ping(self) -> bool:
        """测试连接"""
        try:
            self._make_request("GET", "/")
            return True
        except Exception as e:
            logger.warning(f"ping 失败: {e}")
            return False

    def ensure_index(self, force_recreate: bool = False) -> bool:
        """
        确保索引存在且 mapping 正确

        Args:
            force_recreate: 是否强制重建索引

        Returns:
            是否成功
        """
        # 检查索引是否存在
        try:
            self._make_request("HEAD", f"/{self.index}")
            exists = True
        except requests.HTTPError as e:
            if e.response and e.response.status_code == 404:
                exists = False
            else:
                raise

        # 删除并重建
        if exists and (force_recreate or self.recreate_index):
            logger.info(f"删除现有索引: {self.index}")
            try:
                self._make_request("DELETE", f"/{self.index}")
                exists = False
            except Exception as e:
                logger.warning(f"删除索引失败: {e}")

        # 创建索引
        if not exists:
            analyzer_to_use = self.analyzer
            settings = {
                "number_of_shards": self.shards,
                "number_of_replicas": self.replicas,
                "analysis": {
                    "analyzer": {
                        "default": {
                            "type": analyzer_to_use if analyzer_to_use != "standard" else "standard",
                        }
                    }
                },
            }

            # 如果使用 IK 分词，添加 IK 配置
            if analyzer_to_use.startswith("ik_"):
                settings["analysis"]["analyzer"]["ik_smart"] = {
                    "type": "ik_smart",
                }
                settings["analysis"]["analyzer"]["ik_max_word"] = {
                    "type": "ik_max_word",
                }

            mapping = {
                "properties": {
                    "id": {"type": "keyword"},
                    "raw_id": {"type": "keyword"},
                    "unit_id": {"type": "keyword"},
                    "source_type": {"type": "keyword"},
                    "q_text": {
                        "type": "text",
                        "analyzer": analyzer_to_use,
                        "search_analyzer": analyzer_to_use,
                        "fields": {"keyword": {"type": "keyword"}},
                    },
                    "title": {
                        "type": "text",
                        "analyzer": analyzer_to_use,
                        "fields": {"keyword": {"type": "keyword"}},
                    },
                    "section_path": {"type": "keyword"},
                    "tags": {"type": "keyword"},
                    "entities_text": {
                        "type": "text",
                        "analyzer": analyzer_to_use,
                    },
                    "updated_at": {"type": "keyword"},  # 使用 keyword 避免日期格式问题
                    "source_url": {"type": "keyword"},
                    "answer_summary": {"type": "text", "analyzer": analyzer_to_use},
                    "acl_depts": {"type": "keyword"},
                    "acl_users": {"type": "keyword"},
                    "metadata": {"type": "text"},
                }
            }

            try:
                self._make_request(
                    "PUT",
                    f"/{self.index}",
                    data={"settings": settings, "mappings": mapping},
                )
                logger.info(f"成功创建索引: {self.index} (analyzer={analyzer_to_use})")
                return True
            except Exception as e:
                # 如果 IK 分词失败，降级为 standard
                if analyzer_to_use.startswith("ik_"):
                    logger.warning(f"创建索引失败（可能没有 IK 分词插件）: {e}")
                    logger.warning("未检测到 IK 分词插件，已降级为 standard；中文召回效果可能下降")
                    analyzer_to_use = "standard"
                    # 更新 settings 和 mapping
                    settings["analysis"]["analyzer"]["default"]["type"] = "standard"
                    mapping["properties"]["q_text"]["analyzer"] = "standard"
                    mapping["properties"]["q_text"]["search_analyzer"] = "standard"
                    mapping["properties"]["title"]["analyzer"] = "standard"
                    mapping["properties"]["entities_text"]["analyzer"] = "standard"
                    mapping["properties"]["answer_summary"]["analyzer"] = "standard"
                    # 重试
                    try:
                        self._make_request(
                            "PUT",
                            f"/{self.index}",
                            data={"settings": settings, "mappings": mapping},
                        )
                        logger.info(f"成功创建索引: {self.index} (analyzer=standard)")
                        return True
                    except Exception as e2:
                        logger.error(f"降级后创建索引仍失败: {e2}")
                        return False
                else:
                    logger.error(f"创建索引失败: {e}")
                    return False

        return True

    def bulk_upsert(self, docs: List[Bm25Doc]) -> Dict[str, int]:
        """
        批量写入文档（幂等 upsert）

        Args:
            docs: Bm25Doc 列表

        Returns:
            统计信息：{"success": count, "failed": count}
        """
        if not docs:
            return {"success": 0, "failed": 0}

        success_count = 0
        failed_count = 0

        # 分批处理
        for i in range(0, len(docs), self.batch_size):
            batch = docs[i : i + self.batch_size]
            bulk_body = []

            for doc in batch:
                es_doc = doc.to_es_doc()
                # 使用 index action（幂等：同 id 会覆盖）
                bulk_body.append(json.dumps({"index": {"_index": self.index, "_id": doc.id}}))
                bulk_body.append(json.dumps(es_doc, ensure_ascii=False))

            bulk_payload = "\n".join(bulk_body) + "\n"

            try:
                # Bulk API 需要发送 NDJSON 格式（每行一个 JSON）
                url = f"{self.base_url}/_bulk"
                headers = {"Content-Type": "application/x-ndjson"}
                response = requests.post(
                    url,
                    data=bulk_payload.encode("utf-8"),
                    headers=headers,
                    auth=self.auth,
                    timeout=self.timeout,
                    verify=self.verify_ssl,
                )
                response.raise_for_status()
                response = response.json()
                # 检查响应中的错误
                if response.get("errors"):
                    for item in response.get("items", []):
                        if "index" in item:
                            index_result = item["index"]
                            if "error" in index_result:
                                failed_count += 1
                                logger.warning(f"文档写入失败: {index_result.get('_id')}, 错误: {index_result.get('error')}")
                            else:
                                success_count += 1
                else:
                    success_count += len(batch)
            except Exception as e:
                logger.error(f"批量写入失败: {e}")
                failed_count += len(batch)

        logger.info(f"批量写入完成: 成功={success_count}, 失败={failed_count}")
        return {"success": success_count, "failed": failed_count}

    def delete_by_raw_id(self, raw_id: str) -> int:
        """
        按 raw_id 删除文档

        Args:
            raw_id: 原始数据项 ID

        Returns:
            删除的文档数
        """
        try:
            query = {"query": {"term": {"raw_id": raw_id}}}
            response = self._make_request("POST", f"/{self.index}/_delete_by_query", data=query)
            deleted = response.get("deleted", 0)
            logger.info(f"删除 raw_id={raw_id} 的 {deleted} 个文档")
            return deleted
        except Exception as e:
            logger.error(f"删除文档失败: {e}")
            return 0

    def search(
        self,
        query: str,
        topk: int = 10,
        filters: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        搜索文档

        Args:
            query: 查询文本
            topk: 返回数量
            filters: 过滤条件（tags, source_type, updated_at_range, user_dept, user_id）

        Returns:
            搜索结果列表
        """
        # 如果服务不可用，返回空列表
        if not self.available:
            logger.debug(f"BM25 服务不可用，跳过搜索: {query}")
            return []
        
        # 确保索引存在（如果不存在则创建）
        try:
            if not self.ensure_index():
                logger.warning("索引创建失败，但继续尝试搜索")
        except Exception as e:
            logger.warning(f"确保索引存在失败: {e}，继续尝试搜索")
        
        # 构建查询
        must_clauses = []
        should_clauses = []

        # 主查询：BM25 在 q_text 字段
        must_clauses.append(
            {
                "match": {
                    "q_text": {
                        "query": query,
                        "boost": 2.0,  # q_text 权重更高
                    }
                }
            }
        )

        # 在 title 和 entities_text 中也搜索（权重较低）
        should_clauses.append({"match": {"title": {"query": query, "boost": 1.5}}})
        should_clauses.append({"match": {"entities_text": {"query": query, "boost": 1.0}}})

        # 应用过滤条件
        filter_clauses = []
        if filters:
            if "tags" in filters:
                filter_clauses.append({"terms": {"tags": filters["tags"]}})
            if "raw_ids" in filters:
                filter_clauses.append({"terms": {"raw_id": filters["raw_ids"]}})
            if "source_type" in filters:
                filter_clauses.append({"term": {"source_type": filters["source_type"]}})
            if "updated_at_range" in filters:
                range_filter = filters["updated_at_range"]
                filter_clauses.append(
                    {
                        "range": {
                            "updated_at": {
                                "gte": range_filter.get("gte"),
                                "lte": range_filter.get("lte"),
                            }
                        }
                    }
                )
            # ACL 过滤
            if "user_dept" in filters:
                filter_clauses.append({"term": {"acl_depts": filters["user_dept"]}})
            if "user_id" in filters:
                filter_clauses.append({"term": {"acl_users": filters["user_id"]}})

        # 构建完整查询
        es_query = {
            "query": {
                "bool": {
                    "must": must_clauses,
                    "should": should_clauses,
                    "minimum_should_match": 0,
                }
            },
            "size": topk,
        }

        if filter_clauses:
            es_query["query"]["bool"]["filter"] = filter_clauses

        try:
            response = self._make_request("POST", f"/{self.index}/_search", data=es_query)
            hits = response.get("hits", {}).get("hits", [])

            results = []
            for hit in hits:
                source = hit.get("_source", {})
                results.append(
                    {
                        "score": hit.get("_score", 0.0),
                        "id": source.get("id"),
                        "q_text": source.get("q_text", ""),
                        "title": source.get("title"),
                        "unit_id": source.get("unit_id"),
                        "raw_id": source.get("raw_id"),
                        "source_url": source.get("source_url"),
                        "tags": source.get("tags", []),
                        "answer_summary": source.get("answer_summary", ""),
                    }
                )

            return results
        except Exception as e:
            logger.error(f"搜索失败: {e}")
            return []

    def refresh(self):
        """刷新索引（使写入立即可搜索）"""
        try:
            self._make_request("POST", f"/{self.index}/_refresh")
            logger.debug(f"已刷新索引: {self.index}")
        except Exception as e:
            logger.warning(f"刷新索引失败: {e}")

