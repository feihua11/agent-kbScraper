"""
Agent 工作流图构建和执行模块

本模块使用 LangGraph 构建一个多节点的智能问答工作流，包括：
1. Router（路由）：识别用户意图，决定使用哪种检索策略
2. Rewrite（查询重写）：将用户查询扩展为多个相关查询
3. GraphHint（图谱提示）：从知识图谱中获取相关实体和文档范围
4. HybridRecall（混合检索）：结合 BM25 和向量检索获取候选知识
5. Rerank（重排序）：对候选结果进行精排
6. Verifier（验证）：验证答案质量和相关性
7. Answer（答案生成）：生成最终答案和引用
8. Audit（审计）：记录请求日志和指标
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Dict

from kb_scraper.config import load_config
from kb_scraper.store.database import DatabaseStore
from obs.tracer import Tracer
from kb_scraper.store.database import DatabaseStore
from kb_scraper.pipeline.hybrid_recall import HybridRecallService
from kb_scraper.pipeline.rerank import RerankerService
from kb_scraper.store.bm25_store import Bm25Store
from kb_scraper.store.milvus_store import MilvusVectorStore
from kb_scraper.llm.embeddings import EmbeddingClient

from .state import AgentState
from .nodes.input_safety_gate import make_input_safety_gate_node
from .nodes.clinical_clarify import make_clinical_clarify_node
from .nodes.router import make_router_node
from .nodes.rewrite import make_rewrite_node
from .nodes.graph_hint import make_graph_hint_node
from .nodes.hybrid_recall import make_hybrid_recall_node
from .nodes.rerank import make_rerank_node
from .nodes.medical_verifier import make_medical_verifier_node
from .nodes.medical_answer import make_medical_answer_node
from .nodes.hitl_escalation import make_hitl_escalation_node
from .nodes.audit import make_audit_node

logger = logging.getLogger(__name__)


def build_agent_graph(config: Dict[str, Any], db_store: DatabaseStore):
    """
    构建 LangGraph 工作流图
    
    工作流程：
    router -> rewrite -> graph_hint -> hybrid_recall -> rerank -> verifier -> answer -> audit -> END
    
    Args:
        config: 配置字典，包含各个服务的配置（hybrid, bm25, milvus, embedding, reranker 等）
        db_store: 数据库存储对象，用于访问知识库
        
    Returns:
        编译后的 LangGraph 图对象
    """
    # 延迟导入 langgraph，以便在未安装依赖的环境下仍可导入模块（但构建图会失败）
    # 这样即使没有安装 langgraph，其他模块也能正常导入，只有在实际使用时才会报错
    try:
        from langgraph.graph import END, StateGraph  # type: ignore
    except Exception as e:  # pragma: no cover - 仅在缺失依赖时触发
        raise RuntimeError("需要安装 langgraph 才能使用 agent-ask 工作流：pip install langgraph") from e
    
    # ========== 初始化底层服务 ==========
    # 从配置中提取各服务的配置项，如果不存在则使用空字典
    hybrid_cfg = config.get("hybrid", {}) or {}
    bm25_cfg = config.get("bm25", {}) or {}
    milvus_cfg = config.get("milvus", {}) or {}
    embed_cfg = config.get("embedding", {}) or {}
    rerank_cfg = config.get("reranker", {}) or {}

    # 检查 embedding 配置
    if not embed_cfg or not isinstance(embed_cfg, dict):
        logger.warning("embedding 配置为空或格式错误，使用默认配置")
        embed_cfg = {}
    
    # 检查 api_key
    api_key = embed_cfg.get("api_key", "") or ""
    if not api_key:
        # 尝试从环境变量获取
        import os
        api_key = os.getenv("EMBEDDING_API_KEY", "")
        if api_key:
            logger.info("从环境变量 EMBEDDING_API_KEY 获取 API Key")
            embed_cfg["api_key"] = api_key
        else:
            logger.error(f"Embedding API Key 未配置！")
            logger.error(f"  - config 类型: {type(config)}")
            logger.error(f"  - config.keys(): {list(config.keys()) if isinstance(config, dict) else 'N/A'}")
            logger.error(f"  - embed_cfg: {embed_cfg}")
            logger.error(f"  - embed_cfg.get('api_key'): {embed_cfg.get('api_key')}")
            logger.error(f"  - 环境变量 EMBEDDING_API_KEY: {os.getenv('EMBEDDING_API_KEY', '未设置')}")
            raise ValueError(
                "Embedding API Key 未配置。请在 config.yaml 中设置 embedding.api_key，"
                "或通过环境变量 EMBEDDING_API_KEY 设置。"
            )
    else:
        logger.debug(f"Embedding API Key 已配置，长度: {len(api_key)}")

    # BM25 检索服务（基于关键词匹配的全文检索）
    bm25_store = Bm25Store(bm25_cfg)
    # 向量检索服务（基于语义相似度的检索）
    vec_store = MilvusVectorStore(milvus_cfg)
    # 向量维度（用于 Embedding 模型）
    dim = int(milvus_cfg.get("dim", 1024))
    # Embedding 客户端（用于将文本转换为向量）
    emb_client = EmbeddingClient(
        base_url=embed_cfg.get("base_url", "https://api.openai.com"),
        api_key=api_key,
        model=embed_cfg.get("model", "text-embedding-3-large"),
        timeout=int(embed_cfg.get("timeout", 30)),
        dim=dim,
        max_retries=int(embed_cfg.get("max_retries", 4) if isinstance(embed_cfg, dict) else 4),
    )
    # 混合检索服务（结合 BM25 和向量检索）
    hybrid_service = HybridRecallService(
        hybrid_cfg=hybrid_cfg,
        bm25_cfg=bm25_cfg,
        milvus_cfg=milvus_cfg,
        embedding_cfg=embed_cfg,
        db_store=db_store,
        bm25_store=bm25_store,
        vec_store=vec_store,
        emb_client=emb_client,
    )

    # 重排序服务（对检索结果进行精排，可选）
    reranker = RerankerService(cfg=rerank_cfg, db_store=db_store) if rerank_cfg.get("enabled", True) else None

    # ========== 创建 LangGraph 节点函数 ==========
    # 每个节点函数接收并返回 AgentState（以 dict 形式传递）
    safety_node = make_input_safety_gate_node(config=config)  # 输入安全与红旗筛查
    clinical_node = make_clinical_clarify_node()  # 结构化问诊槽位采集
    router_node = make_router_node(config=config, db_store=db_store)  # 路由节点：识别意图
    rewrite_node = make_rewrite_node(config=config, db_store=db_store)  # 查询重写节点：扩展查询
    graph_hint_node = make_graph_hint_node(config=config, db_store=db_store, neo4j_driver=None)  # 图谱提示节点：获取相关实体
    recall_node = make_hybrid_recall_node(hybrid_service=hybrid_service)  # 混合检索节点：检索候选知识
    rerank_node = make_rerank_node(reranker=reranker)  # 重排序节点：精排结果
    verifier_node = make_medical_verifier_node(config=config)  # 医疗验证节点：证据与安全校验
    hitl_node = make_hitl_escalation_node()  # HITL 升级节点
    answer_node = make_medical_answer_node(config=config, db_store=db_store)  # 医疗答案生成节点
    audit_node = make_audit_node(db_store=db_store)  # 审计节点：记录日志

    def _wrap(fn):
        """
        节点函数包装器
        
        作用：
        1. 将 dict 格式的 state 转换为 AgentState 对象（Pydantic 验证）
        2. 调用节点函数
        3. 将返回结果再次转换为 dict 格式
        
        好处：
        - 确保 state 字段类型正确（Pydantic 自动验证）
        - 自动处理缺失字段（使用默认值）
        - 提供更好的错误提示
        """
        def _inner(state: Dict[str, Any]) -> Dict[str, Any]:
            # 用 Pydantic 做一层验证，保证字段齐全
            st = AgentState.model_validate(state)
            out = fn(st.model_dump())
            return AgentState.model_validate(out).model_dump()

        return _inner

    # ========== 构建工作流图 ==========
    builder = StateGraph(dict)  # 创建状态图，使用 dict 作为状态类型
    
    # 添加所有节点
    builder.add_node("input_safety_gate", _wrap(safety_node))
    builder.add_node("clinical_clarify", _wrap(clinical_node))
    builder.add_node("router", _wrap(router_node))
    builder.add_node("rewrite", _wrap(rewrite_node))
    builder.add_node("graph_hint", _wrap(graph_hint_node))
    builder.add_node("hybrid_recall", _wrap(recall_node))
    builder.add_node("rerank", _wrap(rerank_node))
    builder.add_node("verifier", _wrap(verifier_node))
    builder.add_node("hitl_escalation", _wrap(hitl_node))
    builder.add_node("answer", _wrap(answer_node))
    builder.add_node("audit", _wrap(audit_node))

    # 设置入口点（工作流从这里开始）
    builder.set_entry_point("input_safety_gate")
    
    # 添加边（定义节点之间的执行顺序）
    builder.add_edge("input_safety_gate", "clinical_clarify")  # 输入安全 -> 结构化问诊
    builder.add_edge("clinical_clarify", "router")  # 结构化问诊 -> 路由
    builder.add_edge("router", "rewrite")  # 路由 -> 查询重写
    builder.add_edge("rewrite", "graph_hint")  # 查询重写 -> 图谱提示
    builder.add_edge("graph_hint", "hybrid_recall")  # 图谱提示 -> 混合检索
    builder.add_edge("hybrid_recall", "rerank")  # 混合检索 -> 重排序
    builder.add_edge("rerank", "verifier")  # 重排序 -> 验证
    builder.add_edge("verifier", "hitl_escalation")  # 验证 -> HITL 升级
    builder.add_edge("hitl_escalation", "answer")  # HITL 升级 -> 答案生成
    builder.add_edge("answer", "audit")  # 答案生成 -> 审计
    builder.add_edge("audit", END)  # 审计 -> 结束

    # 编译图（生成可执行的工作流）
    graph = builder.compile()
    return graph


def run_agent_once(
    query: str,
    user_id: str | None = None,
    dept: str | None = None,
    debug: bool = False,
    context: Dict[str, Any] | None = None,
    slots: Dict[str, Any] | None = None,
    **kwargs,
) -> AgentState:
    """
    执行一次完整的 Agent 问答流程
    
    工作流程：
    1. 加载配置和初始化服务
    2. 构建工作流图
    3. 创建初始状态
    4. 启动追踪（用于可观测性）
    5. 执行工作流图
    6. 记录指标和日志
    7. 返回最终状态
    
    Args:
        query: 用户查询问题
        user_id: 用户 ID（可选，用于审计和权限控制）
        dept: 部门（可选，用于审计和权限控制）
        debug: 是否输出调试信息
        
    Returns:
        AgentState: 包含最终答案、引用、指标等信息的完整状态对象
    """
    # ========== 初始化 ==========
    config = load_config()  # 加载配置文件（config.yaml）
    
    # 验证 embedding 配置
    embed_cfg = config.get("embedding", {}) or {}
    if not embed_cfg.get("api_key"):
        import os
        env_key = os.getenv("EMBEDDING_API_KEY")
        if env_key:
            logger.info("从环境变量获取 EMBEDDING_API_KEY")
            if "embedding" not in config:
                config["embedding"] = {}
            config["embedding"]["api_key"] = env_key
        else:
            logger.error(f"Embedding API Key 未配置。config.embedding: {embed_cfg}")
            raise ValueError(
                "Embedding API Key 未配置。请在 config.yaml 中设置 embedding.api_key，"
                "或通过环境变量 EMBEDDING_API_KEY 设置。"
            )
    
    db_path = config.get("store", {}).get("db_path", "kb_scraper.db")
    db_store = DatabaseStore(db_path=db_path)  # 创建数据库存储对象
    graph = build_agent_graph(config=config, db_store=db_store)  # 构建工作流图

    # ========== 创建初始状态 ==========
    req_id = uuid.uuid4().hex[:8]  # 生成请求 ID（8 位十六进制）
    
    base_state = AgentState(
        request_id=req_id,
        user_query=query,
        user_id=user_id,
        dept=dept,
        context=context,  # 上下文信息（可用于多轮对话）
        slots=slots or {},
    )

    # ========== 可观测性追踪 ==========
    # 用于记录请求的完整执行链路，便于调试和性能分析
    obs_cfg = config.get("observability", {}) or {}
    tracer = Tracer(db_path=db_path, cfg=obs_cfg)
    trace_ctx = tracer.start_trace(request_id=req_id, query=query, user_id=user_id, dept=dept)

    # ========== 执行工作流 ==========
    t0 = time.perf_counter()  # 记录开始时间
    final_state_dict = graph.invoke(base_state.model_dump())  # 执行图，传入初始状态
    elapsed_ms = int((time.perf_counter() - t0) * 1000)  # 计算总耗时（毫秒）

    # ========== 处理结果 ==========
    final_state = AgentState.model_validate(final_state_dict)  # 验证并转换最终状态
    
    # 记录总耗时到 metrics（用于性能监控）
    metrics = final_state.metrics or {}
    metrics["elapsed_ms"] = elapsed_ms
    final_state.metrics = metrics

    # ========== 保存追踪信息 ==========
    # 构建并保存 RequestTrace（包含完整的执行链路信息）
    try:
        req_trace = tracer.finalize_trace(trace_ctx, final_state.model_dump())
        if req_trace is not None:
            tracer.save(req_trace)
    except Exception as e:
        logger.warning(f"保存 RequestTrace 失败: {e}")  # 追踪失败不影响主流程

    # ========== 调试信息 ==========
    if debug:
        logger.info(
            f"[AgentDebug] intent={final_state.intent}, route={final_state.route}, "
            f"rewrites={len(final_state.rewrites)}, "
            f"candidates={len(final_state.candidates)}, reranked={len(final_state.reranked)}, "
            f"status={ (final_state.verification or {}).get('status') }, "
            f"elapsed_ms={elapsed_ms}"
        )

    return final_state


