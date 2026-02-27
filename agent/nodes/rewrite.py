"""
Rewrite 节点：查询重写

Rewrite 节点是 Agent 工作流的第二个节点（在 Router 之后），负责：
1. 查询重写：将用户原始查询扩展为多个语义等价的查询变体
2. 实体识别：识别查询中的实体（metric/system/table/field 等）
3. 意图增强：根据意图类型生成更明确的查询表达

重写目的：
- 提高检索召回率：通过多个查询变体覆盖不同的表达方式
- 术语补全：将口语化表达转换为标准术语
- 意图显式化：将隐含意图转换为明确表达

重写方式：
- rule：基于规则的改写（快速、可控）
- llm：基于 LLM 的改写（更智能、更灵活）
- hybrid：规则 + LLM 混合模式（推荐）

输出：
- rewrites：重写后的查询列表（2-5 条）
- entities：识别到的实体列表
"""

from __future__ import annotations

import logging
import time
from dataclasses import asdict
from typing import Any, Dict

from kb_scraper.pipeline.rewrite import QueryRewriteService, RewriteRequest
from kb_scraper.store.database import DatabaseStore

logger = logging.getLogger(__name__)


def make_rewrite_node(config: Dict[str, Any], db_store: DatabaseStore):
    """
    构造 Rewrite 节点函数
    
    该节点使用 QueryRewriteService 对用户查询进行重写，
    生成多个查询变体用于后续的混合检索。
    
    Args:
        config: 配置字典（包含 rewrite、llm 等配置）
        db_store: 数据库存储对象（用于实体识别）
        
    Returns:
        node 函数：接收 AgentState，返回更新后的 AgentState
    """
    # ========== 初始化 QueryRewriteService ==========
    # 从配置中提取 rewrite 和 llm 配置
    rewrite_cfg = config.get("rewrite", {}) or {}
    llm_cfg = config.get("llm", {}) or {}
    
    # 创建查询重写服务
    # QueryRewriteService 支持三种模式：
    # - rule：基于规则的改写
    # - llm：基于 LLM 的改写
    # - hybrid：规则 + LLM 混合模式
    service = QueryRewriteService(cfg=rewrite_cfg, db_store=db_store, llm_cfg=llm_cfg)

    def node(state: Dict[str, Any]) -> Dict[str, Any]:
        """
        Rewrite 节点主函数
        
        执行查询重写，生成多个查询变体和实体列表，更新 AgentState。
        
        工作流程：
        1. 提取用户查询
        2. 调用 QueryRewriteService 进行重写
        3. 处理异常情况（fallback 到原始查询）
        4. 更新 state（rewrites、entities）
        5. 记录指标和日志
        
        Args:
            state: AgentState 字典（包含 user_query、user_id、dept 等字段）
            
        Returns:
            更新后的 AgentState 字典（包含 rewrites、entities、metrics 等字段）
        """
        # 如果前置节点已经给出了最终回答/澄清，直接透传
        if state.get("status") in ("answered", "clarified") and state.get("final_answer"):
            return state

        # ========== 提取用户查询 ==========
        q = (state.get("user_query") or "").strip()
        
        # ========== 记录开始时间 ==========
        t0 = time.perf_counter()
        
        # ========== 构造重写请求 ==========
        # RewriteRequest 包含：
        # - query: 用户查询
        # - user_id: 用户 ID（可选，用于权限过滤）
        # - dept: 部门（可选，用于权限过滤）
        req = RewriteRequest(query=q, user_id=state.get("user_id"), dept=state.get("dept"))
        
        # ========== 执行查询重写 ==========
        try:
            # 调用 QueryRewriteService 进行重写
            # 返回 RewriteResult，包含：
            # - rewrites: 重写后的查询列表（2-5 条）
            # - entities: 识别到的实体列表
            # - debug: 调试信息
            res = service.rewrite(req=req, run_id=state.get("request_id"))
        except Exception as e:
            # ========== 异常处理 ==========
            # 如果重写失败，fallback 到原始查询
            # 确保工作流可以继续执行
            logger.warning(f"[Rewrite] failed, fallback to original query: {e}")
            # 创建一个最小化的 fallback 结果对象
            # 只包含原始查询，不包含实体
            res = type("X", (), {"rewrites": [q] if q else [], "entities": []})()  # minimal fallback

        # ========== 更新状态 ==========
        # 将重写结果写入 state
        state["rewrites"] = list(res.rewrites or [])  # 重写后的查询列表
        state["entities"] = list(res.entities or [])  # 识别到的实体列表

        # ========== 计算耗时 ==========
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        
        # ========== 记录指标 ==========
        # 用于可观测性和性能分析
        metrics = state.get("metrics") or {}
        metrics.setdefault("rewrite", {})
        metrics["rewrite"]["rewrite_count"] = len(state["rewrites"])  # 重写查询数量
        metrics["rewrite"]["elapsed_ms"] = elapsed_ms  # 重写耗时（毫秒）
        state["metrics"] = metrics

        # ========== 记录日志 ==========
        logger.info(f"[Rewrite] rewrites={len(state['rewrites'])}, elapsed_ms={elapsed_ms}")
        return state

    return node








