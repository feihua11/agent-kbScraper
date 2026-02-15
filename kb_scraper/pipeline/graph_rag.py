"""Graph-RAG（图谱增强检索）服务

提供基于 Neo4j 知识图谱的检索增强能力：
- EntityLinkingService: 实体识别与链接
- GraphHintService: 图谱范围查询（根据实体查找相关文档）
- GraphRagService: Graph-RAG 主服务
- ExplanationBuilder: 图谱路径解释构建器
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..store.database import DatabaseStore

logger = logging.getLogger(__name__)


@dataclass
class GraphHint:
    """图谱范围提示（用于缩小检索范围）"""
    entities: List[Dict[str, Any]] = field(default_factory=list)
    doc_scope_raw_ids: List[str] = field(default_factory=list)  # 相关文档的 raw_id 列表
    paths: List[Dict[str, Any]] = field(default_factory=list)  # 图谱路径
    related_tables: List[str] = field(default_factory=list)  # 相关表名
    debug: Dict[str, Any] = field(default_factory=dict)


class EntityLinkingService:
    """实体识别与链接服务（从知识库中识别实体）"""

    def __init__(self, cfg: Dict[str, Any], db_store: DatabaseStore):
        self.cfg = cfg or {}
        self.db_store = db_store
        self.enabled = bool(self.cfg.get("enabled", True))
        self.max_entities = int(self.cfg.get("max_entities", 5))
        self.prefer_metric = bool(self.cfg.get("prefer_metric", True))

    def link(self, query: str) -> List[Dict[str, Any]]:
        """从查询中识别实体"""
        if not self.enabled:
            return []

        # 从知识库中查找实体（从 KnowledgeUnit 的 entities 字段）
        # 这里简化实现，实际可以从数据库查询
        entities = []
        try:
            # 查询知识库中的实体信息
            # 这里需要根据实际数据库结构实现
            # 暂时返回空列表，表示未识别到实体
            pass
        except Exception as e:
            logger.warning(f"实体识别失败: {e}")

        return entities[:self.max_entities]


class GraphHintService:
    """图谱范围查询服务（根据实体查找相关文档范围）"""

    def __init__(
        self,
        neo4j_cfg: Dict[str, Any],
        db_store: DatabaseStore,
        driver=None
    ):
        self.neo4j_cfg = neo4j_cfg or {}
        self.db_store = db_store
        self.driver = driver
        self.enabled = bool(self.neo4j_cfg.get("enabled", True))
        self._session = None

    def _get_driver(self):
        """获取或创建 Neo4j 驱动"""
        if self.driver:
            return self.driver
        
        if not self.enabled:
            return None

        try:
            from neo4j import GraphDatabase
            uri = self.neo4j_cfg.get("uri", "bolt://localhost:7687")
            username = self.neo4j_cfg.get("username", "neo4j")
            password = self.neo4j_cfg.get("password", "")
            
            if not password:
                logger.warning("Neo4j 密码未配置，跳过图谱查询")
                return None

            return GraphDatabase.driver(uri, auth=(username, password))
        except ImportError:
            logger.warning("neo4j 库未安装，跳过图谱查询")
            return None
        except Exception as e:
            logger.error(f"创建 Neo4j 驱动失败: {e}")
            return None

    def query_scope(
        self,
        entities: List[Dict[str, Any]],
        hop: int = 2,
        max_docs: int = 50
    ) -> GraphHint:
        """根据实体查询相关文档范围"""
        if not self.enabled or not entities:
            return GraphHint(entities=entities)

        driver = self._get_driver()
        if not driver:
            return GraphHint(entities=entities)

        doc_scope_raw_ids = []
        paths = []
        related_tables = []

        try:
            with driver.session() as session:
                for entity in entities:
                    entity_type = entity.get("type", "")
                    entity_name = entity.get("name", "")
                    entity_aliases = entity.get("aliases", [])

                    if entity_type == "metric":
                        # 查询 Metric -> DEFINED_IN -> Doc
                        cypher = """
                        MATCH (m:Metric)-[:DEFINED_IN]->(d:Doc)
                        WHERE m.name = $name OR $name IN m.aliases
                        RETURN d.doc_id AS raw_id, d.title AS title, d.url AS url
                        LIMIT $limit
                        """
                        result = session.run(
                            cypher,
                            name=entity_name,
                            aliases=entity_aliases,
                            limit=max_docs
                        )
                        for record in result:
                            raw_id = record.get("raw_id")
                            if raw_id and raw_id not in doc_scope_raw_ids:
                                doc_scope_raw_ids.append(raw_id)
                                paths.append({
                                    "path_type": "Metric->DEFINED_IN->Doc",
                                    "nodes": [
                                        {"label": "Metric", "name": entity_name},
                                        {"label": "Doc", "title": record.get("title"), "url": record.get("url")}
                                    ],
                                    "edge": "DEFINED_IN"
                                })

                        # 查询 Metric -> DERIVED_FROM -> Table
                        cypher2 = """
                        MATCH (m:Metric)-[:DERIVED_FROM]->(t:Table)
                        WHERE m.name = $name OR $name IN m.aliases
                        RETURN t.full_name AS full_name
                        LIMIT 200
                        """
                        result2 = session.run(cypher2, name=entity_name, aliases=entity_aliases)
                        for record in result2:
                            table_name = record.get("full_name")
                            if table_name and table_name not in related_tables:
                                related_tables.append(table_name)

        except Exception as e:
            logger.error(f"图谱查询失败: {e}")

        return GraphHint(
            entities=entities,
            doc_scope_raw_ids=doc_scope_raw_ids[:max_docs],
            paths=paths,
            related_tables=related_tables,
            debug={
                "center_entity": entities[0] if entities else None,
                "doc_scope_size": len(doc_scope_raw_ids)
            }
        )

    def close(self):
        """关闭 Neo4j 连接"""
        if self.driver and hasattr(self.driver, 'close'):
            try:
                self.driver.close()
            except Exception as e:
                logger.warning(f"关闭 Neo4j 驱动失败: {e}")


class ExplanationBuilder:
    """图谱路径解释构建器"""

    def __init__(self, cfg: Dict[str, Any]):
        self.cfg = cfg or {}
        exp_cfg = self.cfg.get("explanation", {}) or {}
        self.enabled = bool(exp_cfg.get("enabled", True))
        self.max_paths = int(exp_cfg.get("max_paths", 3))
        self.style = exp_cfg.get("style", "bullets")  # bullets | inline

    def build(self, hint: GraphHint) -> str:
        """构建解释文本"""
        if not self.enabled or not hint.paths:
            return ""

        paths = hint.paths[:self.max_paths]
        if self.style == "bullets":
            lines = []
            for path in paths:
                path_type = path.get("path_type", "")
                nodes = path.get("nodes", [])
                if nodes:
                    lines.append(f"- {path_type}: {nodes[0].get('name', '')} -> {nodes[-1].get('title', '')}")
            return "\n".join(lines)
        else:
            # inline style
            return "; ".join([p.get("path_type", "") for p in paths])


class GraphRagService:
    """Graph-RAG 主服务"""

    def __init__(
        self,
        cfg: Dict[str, Any],
        neo4j_cfg: Dict[str, Any],
        db_store: DatabaseStore,
        hybrid: Any,  # HybridRecallService
        reranker: Optional[Any] = None,
        neo4j_driver=None
    ):
        self.cfg = cfg or {}
        self.neo4j_cfg = neo4j_cfg or {}
        self.db_store = db_store
        self.hybrid = hybrid
        self.reranker = reranker
        self.neo4j_driver = neo4j_driver

        self.enabled = bool(self.cfg.get("enabled", True))
        self.fallback_to_hybrid = bool(self.cfg.get("fallback_to_hybrid", True))

        # 初始化子服务
        entity_cfg = self.cfg.get("entity_linking", {}) or {}
        self.entity_linking = EntityLinkingService(cfg=entity_cfg, db_store=db_store)
        self.graph_hint = GraphHintService(
            neo4j_cfg=self.neo4j_cfg,
            db_store=db_store,
            driver=neo4j_driver
        )
        self.explanation_builder = ExplanationBuilder(cfg=self.cfg)

    def graph_rag(
        self,
        query: str,
        rewrites: Optional[List[str]] = None,
        filters: Optional[Any] = None,
        topn: int = 10
    ) -> Any:
        """执行 Graph-RAG 检索"""
        if not self.enabled:
            # 回退到普通 hybrid recall
            return self.hybrid.hybrid_recall(query, rewrites=rewrites, filters=filters)

        # 1. 实体识别
        entities = self.entity_linking.link(query)
        if not entities:
            logger.debug("未识别到实体，回退到 hybrid recall")
            if self.fallback_to_hybrid:
                return self.hybrid.hybrid_recall(query, rewrites=rewrites, filters=filters)
            return type('Result', (), {'candidates': [], 'explanation': ''})()

        # 2. 图谱范围查询
        hop = int(self.cfg.get("hop", 2))
        max_docs = int(self.cfg.get("max_docs", 50))
        hint = self.graph_hint.query_scope(entities=entities, hop=hop, max_docs=max_docs)

        # 3. 使用图谱范围过滤进行检索
        if hint.doc_scope_raw_ids:
            # 更新 filters，添加 raw_id 范围限制
            if filters is None:
                from .hybrid_recall import RetrievalFilters
                filters = RetrievalFilters()
            filters.raw_ids = hint.doc_scope_raw_ids

        # 4. Hybrid Recall
        candidates = self.hybrid.hybrid_recall(query, rewrites=rewrites, filters=filters)

        # 5. Rerank（如果启用）
        if self.reranker and candidates:
            candidates = self.reranker.rerank(query, candidates, topn=topn)

        # 6. 构建解释
        explanation = self.explanation_builder.build(hint)

        # 返回结果
        result = type('Result', (), {
            'candidates': candidates,
            'explanation': explanation,
            'hint': hint
        })()

        return result


