"""Neo4j Graph Writer（轻量企业知识图谱写入）。

只建当前业务必需的实体与关系，保证：
- 所有节点可回溯（raw_id / source_url）。
- 唯一键稳定（metric_id/system_id/...）。
- 写入幂等（MERGE）。
"""

from __future__ import annotations

import hashlib
import logging
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ..models import KnowledgeUnit
from ..store.database import DatabaseStore
from .schema import (
    MetricNode,
    SystemNode,
    TableNode,
    FieldNode,
    DocNode,
    TicketNode,
    as_props,
)

logger = logging.getLogger(__name__)


def _stable_id(prefix: str, text: str) -> str:
    """基于文本生成稳定 id（sha256，带前缀）。"""
    base = (text or "").strip()
    if not base:
        return f"{prefix}_unknown"
    h = hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]
    return f"{prefix}_{h}"


class GraphWriter:
    """负责将 KnowledgeUnit 投影到 Neo4j 图谱中。"""

    def __init__(self, cfg: Dict[str, Any], db_store: DatabaseStore, driver: Optional[Any] = None) -> None:
        self.cfg = cfg or {}
        self.db_store = db_store

        self.enabled = bool(self.cfg.get("enabled", True))
        self.uri = self.cfg.get("uri", "bolt://localhost:7687")
        self.username = self.cfg.get("username", "neo4j")
        self.password = self.cfg.get("password", "password")
        self.database = self.cfg.get("database", "neo4j")
        self.batch_size = int(self.cfg.get("batch_size", 100))
        self.recreate = bool(self.cfg.get("recreate", False))
        self.logging_cfg = self.cfg.get("logging", {}) or {}

        if driver is not None:
            self._driver = driver
        else:
            try:
                from neo4j import GraphDatabase
            except Exception as e:  # pragma: no cover - 运行时环境缺少 neo4j 包
                raise RuntimeError(
                    "未安装 neo4j 驱动，请先 `pip install neo4j`，或在 config.yaml 中设置 neo4j.enabled=false"
                ) from e
            self._driver = GraphDatabase.driver(self.uri, auth=(self.username, self.password))

    # --- 基础 Neo4j 操作 ---

    def close(self) -> None:
        try:
            self._driver.close()
        except Exception:
            pass

    def ensure_constraints(self) -> None:
        """为各类节点创建唯一约束（幂等）。"""
        cyphers = [
            "CREATE CONSTRAINT IF NOT EXISTS FOR (m:Metric) REQUIRE m.metric_id IS UNIQUE",
            "CREATE CONSTRAINT IF NOT EXISTS FOR (s:System) REQUIRE s.system_id IS UNIQUE",
            "CREATE CONSTRAINT IF NOT EXISTS FOR (t:Table) REQUIRE t.table_id IS UNIQUE",
            "CREATE CONSTRAINT IF NOT EXISTS FOR (f:Field) REQUIRE f.field_id IS UNIQUE",
            "CREATE CONSTRAINT IF NOT EXISTS FOR (d:Doc) REQUIRE d.doc_id IS UNIQUE",
            "CREATE CONSTRAINT IF NOT EXISTS FOR (t:Ticket) REQUIRE t.ticket_id IS UNIQUE",
        ]
        with self._driver.session(database=self.database) as session:
            for c in cyphers:
                session.run(c)

    def recreate_all(self) -> None:
        """删除所有节点与关系（开发用）。"""
        with self._driver.session(database=self.database) as session:
            session.run("MATCH (n) DETACH DELETE n")
        self.ensure_constraints()

    # --- 批量写入节点与关系 ---

    def _upsert_metrics(self, metrics: Dict[str, MetricNode]) -> int:
        if not metrics:
            return 0
        rows = [{"metric_id": mid, "props": as_props(node)} for mid, node in metrics.items()]
        cypher = """
        UNWIND $rows AS row
        MERGE (m:Metric {metric_id: row.metric_id})
        SET m += row.props
        """
        with self._driver.session(database=self.database) as session:
            session.run(cypher, rows=rows)
        return len(rows)

    def _upsert_systems(self, systems: Dict[str, SystemNode]) -> int:
        if not systems:
            return 0
        rows = [{"system_id": sid, "props": as_props(node)} for sid, node in systems.items()]
        cypher = """
        UNWIND $rows AS row
        MERGE (s:System {system_id: row.system_id})
        SET s += row.props
        """
        with self._driver.session(database=self.database) as session:
            session.run(cypher, rows=rows)
        return len(rows)

    def _upsert_tables(self, tables: Dict[str, TableNode]) -> int:
        if not tables:
            return 0
        rows = [{"table_id": tid, "props": as_props(node)} for tid, node in tables.items()]
        cypher = """
        UNWIND $rows AS row
        MERGE (t:Table {table_id: row.table_id})
        SET t += row.props
        """
        with self._driver.session(database=self.database) as session:
            session.run(cypher, rows=rows)
        return len(rows)

    def _upsert_fields(self, fields: Dict[str, FieldNode]) -> int:
        if not fields:
            return 0
        rows = [{"field_id": fid, "props": as_props(node)} for fid, node in fields.items()]
        cypher = """
        UNWIND $rows AS row
        MERGE (f:Field {field_id: row.field_id})
        SET f += row.props
        """
        with self._driver.session(database=self.database) as session:
            session.run(cypher, rows=rows)
        return len(rows)

    def _upsert_docs(self, docs: Dict[str, DocNode]) -> int:
        if not docs:
            return 0
        rows = [{"doc_id": did, "props": as_props(node)} for did, node in docs.items()]
        cypher = """
        UNWIND $rows AS row
        MERGE (d:Doc {doc_id: row.doc_id})
        SET d += row.props
        """
        with self._driver.session(database=self.database) as session:
            session.run(cypher, rows=rows)
        return len(rows)

    def _upsert_tickets(self, tickets: Dict[str, TicketNode]) -> int:
        if not tickets:
            return 0
        rows = [{"ticket_id": tid, "props": as_props(node)} for tid, node in tickets.items()]
        cypher = """
        UNWIND $rows AS row
        MERGE (t:Ticket {ticket_id: row.ticket_id})
        SET t += row.props
        """
        with self._driver.session(database=self.database) as session:
            session.run(cypher, rows=rows)
        return len(rows)

    def _upsert_defined_in(self, rows: List[Dict[str, Any]]) -> int:
        if not rows:
            return 0
        cypher = """
        UNWIND $rows AS row
        MATCH (m:Metric {metric_id: row.metric_id})
        MATCH (d:Doc {doc_id: row.doc_id})
        MERGE (m)-[r:DEFINED_IN]->(d)
        SET r.confidence = row.confidence,
            r.extractor_version = row.extractor_version
        """
        with self._driver.session(database=self.database) as session:
            session.run(cypher, rows=rows)
        return len(rows)

    def _upsert_derived_from(self, rows: List[Dict[str, Any]]) -> int:
        if not rows:
            return 0
        cypher = """
        UNWIND $rows AS row
        MATCH (m:Metric {metric_id: row.metric_id})
        MATCH (t:Table {table_id: row.table_id})
        MERGE (m)-[r:DERIVED_FROM]->(t)
        SET r.role = row.role
        """
        with self._driver.session(database=self.database) as session:
            session.run(cypher, rows=rows)
        return len(rows)

    def _upsert_has_field(self, rows: List[Dict[str, Any]]) -> int:
        if not rows:
            return 0
        cypher = """
        UNWIND $rows AS row
        MATCH (t:Table {table_id: row.table_id})
        MATCH (f:Field {field_id: row.field_id})
        MERGE (t)-[:HAS_FIELD]->(f)
        """
        with self._driver.session(database=self.database) as session:
            session.run(cypher, rows=rows)
        return len(rows)

    def _upsert_ticket_about_system(self, rows: List[Dict[str, Any]]) -> int:
        if not rows:
            return 0
        cypher = """
        UNWIND $rows AS row
        MATCH (t:Ticket {ticket_id: row.ticket_id})
        MATCH (s:System {system_id: row.system_id})
        MERGE (t)-[:ABOUT]->(s)
        """
        with self._driver.session(database=self.database) as session:
            session.run(cypher, rows=rows)
        return len(rows)

    def _upsert_ticket_about_metric(self, rows: List[Dict[str, Any]]) -> int:
        if not rows:
            return 0
        cypher = """
        UNWIND $rows AS row
        MATCH (t:Ticket {ticket_id: row.ticket_id})
        MATCH (m:Metric {metric_id: row.metric_id})
        MERGE (t)-[:ABOUT]->(m)
        """
        with self._driver.session(database=self.database) as session:
            session.run(cypher, rows=rows)
        return len(rows)

    # --- 从 KnowledgeUnit 抽取节点与关系 ---

    def sync_from_knowledge_units(self, units: List[KnowledgeUnit]) -> Tuple[int, int]:
        """从一批 KnowledgeUnit 同步图谱节点与关系。

        Returns:
            (nodes_written, relationships_written)
        """
        if not units:
            return 0, 0

        metrics: Dict[str, MetricNode] = {}
        systems: Dict[str, SystemNode] = {}
        tables: Dict[str, TableNode] = {}
        fields: Dict[str, FieldNode] = {}
        docs: Dict[str, DocNode] = {}
        tickets: Dict[str, TicketNode] = {}

        rel_defined_in: List[Dict[str, Any]] = []
        rel_derived_from: List[Dict[str, Any]] = []
        rel_has_field: List[Dict[str, Any]] = []
        rel_ticket_about_system: List[Dict[str, Any]] = []
        rel_ticket_about_metric: List[Dict[str, Any]] = []

        # 假定同一批 units 来自同一 raw_id
        raw_id = units[0].raw_id
        source_type = units[0].source_type
        raw_item = self.db_store.get_raw_item(raw_id)

        # Doc / Ticket 节点
        if source_type == "ticket":
            tickets[raw_id] = TicketNode(
                ticket_id=raw_id,
                title=(raw_item.title if raw_item else units[0].title) or "",
                status=(raw_item.metadata.get("status") if raw_item and isinstance(raw_item.metadata, dict) else None),
                url=raw_item.url if raw_item else units[0].source_url,
                created_at=raw_item.metadata.get("created_at") if raw_item and isinstance(raw_item.metadata, dict) else None,
                updated_at=(raw_item.updated_at.isoformat() if raw_item else units[0].updated_at),
            )
        else:
            docs[raw_id] = DocNode(
                doc_id=raw_id,
                title=(raw_item.title if raw_item else units[0].title) or "",
                url=raw_item.url if raw_item else units[0].source_url,
                source_type=source_type,
                updated_at=(raw_item.updated_at.isoformat() if raw_item else units[0].updated_at),
            )

        # 遍历 KnowledgeUnit 抽取实体与关系
        for unit in units:
            ents = unit.entities or []
            last_table_id_for_fields: Optional[str] = None

            for ent in ents:
                etype = str(ent.get("type", "")).lower()
                name = ent.get("name") or ""

                if etype == "metric" and name:
                    metric_id = _stable_id("metric", name)
                    aliases = ent.get("aliases") or []
                    if isinstance(aliases, str):
                        aliases = [aliases]
                    node = metrics.get(metric_id) or MetricNode(
                        metric_id=metric_id,
                        name=name,
                        aliases=list(aliases),
                        description=ent.get("description"),
                        source_type="doc",
                        raw_id=unit.raw_id,
                        source_url=unit.source_url,
                        updated_at=unit.updated_at,
                    )
                    # 合并别名
                    for a in aliases:
                        if a not in node.aliases:
                            node.aliases.append(a)
                    metrics[metric_id] = node

                    # Metric-DEFINED_IN-Doc（仅非 ticket）
                    if source_type != "ticket":
                        rel_defined_in.append(
                            {
                                "metric_id": metric_id,
                                "doc_id": raw_id,
                                "confidence": float(ent.get("confidence", 1.0)),
                                "extractor_version": unit.extractor_version,
                            }
                        )

                elif etype == "system" and name:
                    system_id = _stable_id("system", name)
                    aliases = ent.get("aliases") or []
                    if isinstance(aliases, str):
                        aliases = [aliases]
                    node = systems.get(system_id) or SystemNode(
                        system_id=system_id,
                        name=name,
                        aliases=list(aliases),
                        owner=ent.get("owner"),
                        source_url=unit.source_url,
                    )
                    for a in aliases:
                        if a not in node.aliases:
                            node.aliases.append(a)
                    systems[system_id] = node

                    # Ticket-ABOUT-System
                    if source_type == "ticket":
                        rel_ticket_about_system.append(
                            {
                                "ticket_id": raw_id,
                                "system_id": system_id,
                            }
                        )

                elif etype == "table":
                    db = ent.get("db")
                    tname = ent.get("name") or ent.get("table") or name
                    full_name = ent.get("full_name") or (f"{db}.{tname}" if db and tname else tname)
                    table_id = full_name or _stable_id("table", tname or name)
                    tables[table_id] = TableNode(
                        table_id=table_id,
                        db=db,
                        name=tname,
                        full_name=full_name,
                        owner=ent.get("owner"),
                        source_url=unit.source_url,
                    )
                    last_table_id_for_fields = table_id

                    # Metric-DERIVED_FROM-Table（同一 KU 内同时有 metric + table 的情况）
                    for m in metrics.values():
                        if m.raw_id == unit.raw_id:
                            rel_derived_from.append(
                                {
                                    "metric_id": m.metric_id,
                                    "table_id": table_id,
                                    "role": ent.get("role"),
                                }
                            )

                elif etype == "field":
                    fname = ent.get("name") or ent.get("field") or name
                    if not fname or not last_table_id_for_fields:
                        # 无法确定归属表则跳过（不猜测）
                        continue
                    field_id = f"{last_table_id_for_fields}.{fname}"
                    fields[field_id] = FieldNode(
                        field_id=field_id,
                        name=fname,
                        type=ent.get("type"),
                        description=ent.get("description"),
                    )
                    rel_has_field.append(
                        {
                            "table_id": last_table_id_for_fields,
                            "field_id": field_id,
                        }
                    )

                # Ticket-ABOUT-Metric（ticket + metric 实体）
                if etype == "metric" and source_type == "ticket" and name:
                    metric_id = _stable_id("metric", name)
                    # 确保 metric 节点存在
                    if metric_id not in metrics:
                        metrics[metric_id] = MetricNode(
                            metric_id=metric_id,
                            name=name,
                            raw_id=unit.raw_id,
                            source_url=unit.source_url,
                            updated_at=unit.updated_at,
                        )
                    rel_ticket_about_metric.append(
                        {
                            "ticket_id": raw_id,
                            "metric_id": metric_id,
                        }
                    )

        # 去重关系（按 dict 再转 set of tuples）
        def _dedup(rows: List[Dict[str, Any]], keys: List[str]) -> List[Dict[str, Any]]:
            seen = set()
            out = []
            for r in rows:
                tup = tuple(r.get(k) for k in keys)
                if tup in seen:
                    continue
                seen.add(tup)
                out.append(r)
            return out

        rel_defined_in = _dedup(rel_defined_in, ["metric_id", "doc_id"])
        rel_derived_from = _dedup(rel_derived_from, ["metric_id", "table_id"])
        rel_has_field = _dedup(rel_has_field, ["table_id", "field_id"])
        rel_ticket_about_system = _dedup(rel_ticket_about_system, ["ticket_id", "system_id"])
        rel_ticket_about_metric = _dedup(rel_ticket_about_metric, ["ticket_id", "metric_id"])

        nodes_written = (
            self._upsert_metrics(metrics)
            + self._upsert_systems(systems)
            + self._upsert_tables(tables)
            + self._upsert_fields(fields)
            + self._upsert_docs(docs)
            + self._upsert_tickets(tickets)
        )
        rels_written = (
            self._upsert_defined_in(rel_defined_in)
            + self._upsert_derived_from(rel_derived_from)
            + self._upsert_has_field(rel_has_field)
            + self._upsert_ticket_about_system(rel_ticket_about_system)
            + self._upsert_ticket_about_metric(rel_ticket_about_metric)
        )

        logger.info(
            f"Graph sync for raw_id={raw_id}: nodes={nodes_written}, rels={rels_written}, "
            f"metrics={len(metrics)}, tables={len(tables)}, fields={len(fields)}, systems={len(systems)}"
        )

        return nodes_written, rels_written































