"""
Router 节点：意图分类和路由决策

Router 是 Agent 工作流的第一个节点，负责：
1. 意图分类：识别用户查询的意图类型（definition/cause/boundary/compare/troubleshoot/other）
2. 路由决策：根据查询内容和实体信息，决定使用哪种检索策略
   - graph_rag：图增强检索（适用于包含明确实体的查询）
   - hybrid_rag：混合检索（BM25 + 向量检索，默认策略）
   - fallback：回退策略（适用于信息不足的查询）

路由规则：
- 如果查询信息明显不足（短且无实体），使用 fallback
- 如果包含实体（metric/system/table/field）且 Graph-RAG 启用，使用 graph_rag
- 否则使用 hybrid_rag（默认）
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict

from kb_scraper.pipeline.rewrite import IntentClassifier, EntityCandidateProvider
from kb_scraper.store.database import DatabaseStore

logger = logging.getLogger(__name__)


def make_router_node(config: Dict[str, Any], db_store: DatabaseStore):
    """
    构造 Router 节点函数
    
    该节点是工作流的入口点，负责意图分类和路由决策。
    
    Args:
        config: 配置字典（包含 rewrite、graph_rag 等配置）
        db_store: 数据库存储对象（用于实体识别）
        
    Returns:
        node 函数：接收 AgentState，返回更新后的 AgentState
    """
    # ========== 初始化组件 ==========
    # 意图分类器：基于规则的轻量级分类（definition/cause/boundary/compare/troubleshoot/other）
    intent_cls = IntentClassifier()
    
    # 实体候选提供器：从数据库或术语字典中识别实体（metric/system/table/field 等）
    rewrite_cfg = config.get("rewrite", {}) or {}
    term_dict_cfg = (rewrite_cfg.get("term_dict") or {}) if isinstance(rewrite_cfg, dict) else {}
    ent_provider = EntityCandidateProvider(term_dict_cfg, db_store=db_store)
    
    # Graph-RAG 是否启用（用于路由决策）
    graph_rag_enabled = bool(config.get("graph_rag", {}).get("enabled", True))

    def _simple_intent(query: str) -> str:
        """
        简单意图分类
        
        使用 IntentClassifier 对查询进行意图分类，返回第一个匹配的意图。
        如果无匹配，返回 "other"。
        
        支持的意图类型：
        - definition：定义类（"是什么"、"什么意思"、"口径"等）
        - cause：原因类（"为什么"、"原因"、"怎么回事"等）
        - boundary：边界类（"算不算"、"包含吗"、"是否包含"等）
        - compare：对比类（"vs"、"区别"、"对比"等）
        - troubleshoot：排查类（"报错"、"失败"、"怎么解决"等）
        - other：其他
        
        Args:
            query: 用户查询
            
        Returns:
            意图类型字符串
        """
        intents = intent_cls.classify(query)
        if intents:
            return intents[0]  # 返回第一个匹配的意图
        return "other"

    def _route(query: str, entities: list[dict]) -> str:
        """
        路由决策
        
        根据查询内容和实体信息，决定使用哪种检索策略：
        - fallback：信息不足，需要用户补充
        - graph_rag：包含明确实体，使用图增强检索
        - hybrid_rag：默认策略，使用混合检索（BM25 + 向量检索）
        
        路由规则：
        1. 如果查询信息明显不足（短且无实体），使用 fallback
        2. 如果包含实体（metric/system/table/field）且 Graph-RAG 启用，使用 graph_rag
        3. 否则使用 hybrid_rag（默认）
        
        Args:
            query: 用户查询
            entities: 实体列表（来自 EntityCandidateProvider）
            
        Returns:
            路由字符串：graph_rag / hybrid_rag / fallback
        """
        q = (query or "").strip()
        
        # 检查是否包含关键实体类型（metric/system/table/field）
        # 这些实体类型适合使用 Graph-RAG 进行图增强检索
        has_entity = any((e.get("type") in ("metric", "system", "table", "field")) for e in entities)

        # ========== 规则 1: 信息不足检测 ==========
        # 明显缺信息的空洞表达（无实体+泛指+很短）
        # 例如："这个不对"、"那边有问题"、"这里" 等
        low_info = (
            (len(q) <= 8) and  # 查询很短（<= 8 字符）
            any(x in q for x in ["这个", "那边", "这里", "不对", "有问题"]) and  # 包含泛指词汇
            not has_entity  # 没有明确实体
        )
        if low_info:
            return "fallback"  # 信息不足，需要用户补充

        # ========== 规则 2: Graph-RAG 路由 ==========
        # 如果包含实体且 Graph-RAG 启用，使用图增强检索
        if has_entity and graph_rag_enabled:
            return "graph_rag"
        
        # ========== 规则 3: 默认路由 ==========
        # 其他情况使用混合检索（BM25 + 向量检索）
        return "hybrid_rag"

    def node(state: Dict[str, Any]) -> Dict[str, Any]:
        """
        Router 节点主函数
        
        执行意图分类和路由决策，更新 AgentState。
        
        工作流程：
        1. 提取用户查询
        2. 如果查询为空，直接返回 fallback
        3. 轻量实体识别（仅用于路由决策）
        4. 意图分类
        5. 路由决策
        6. 更新 state 和 metrics
        7. 记录日志
        
        Args:
            state: AgentState 字典（包含 user_query 等字段）
            
        Returns:
            更新后的 AgentState 字典（包含 intent、route、metrics 等字段）
        """
        # 如果前置节点已经给出了最终回答/澄清（例如 InputSafetyGate / ClinicalClarify），直接透传
        if state.get("status") in ("answered", "clarified") and state.get("final_answer"):
            return state

        # ========== 提取用户查询 ==========
        user_query: str = (state.get("user_query") or "").strip()
        
        # ========== 空查询处理 ==========
        if not user_query:
            state["intent"] = "other"
            state["route"] = "fallback"
            return state

        # ========== 轻量实体识别 ==========
        # 仅用于判断是否适合 Graph-RAG 路由
        # 注意：Router 只关心 type/name，不写入 state.entities
        # 完整的实体识别会在后续的 Rewrite/GraphRAG 节点中完成
        ents = ent_provider.find_candidates(user_query, topk=6)

        # ========== 意图分类 ==========
        intent = _simple_intent(user_query)
        
        # ========== 路由决策 ==========
        route = _route(user_query, ents)

        # ========== 更新状态 ==========
        state["intent"] = intent
        state["route"] = route

        # ========== 记录指标 ==========
        # 用于可观测性和性能分析
        metrics = state.get("metrics") or {}
        metrics.setdefault("router", {})
        metrics["router"]["entity_hit_count"] = len(ents)  # 实体命中数量
        metrics["router"]["route"] = route  # 路由决策
        metrics["router"]["intent"] = intent  # 意图类型
        state["metrics"] = metrics

        # ========== 记录日志 ==========
        logger.info(f"[Router] intent={intent}, route={route}, entities={len(ents)}")
        return state

    return node








