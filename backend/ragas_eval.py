"""
RAGAS 评估服务：
- 将单条问答样本转换为 RAGAS 数据集
- 计算 Context Recall / Precision / Faithfulness 等指标
- 将结果写入 SQLite（ragas_metrics 表）

注意：
- 依赖第三方库 ragas 和 datasets，需要在运行环境中安装：
  pip install "ragas>=0.1.5" "datasets>=2.16.0"
"""

import asyncio
import json
import logging
import os
import uuid
from typing import Any, Dict, List, Optional
from pathlib import Path

# 兼容包内导入和直接运行（与 ask.py 等保持一致）
try:
    from .models import get_db_instance
except ImportError:  # 直接运行 backend/main.py 时走这里
    from models import get_db_instance  # type: ignore

logger = logging.getLogger(__name__)


def _load_env_for_ragas() -> None:
    """
    为 RAGAS/openai SDK 准备环境变量：
    - 优先从项目根目录的 config.yaml 读取 llm.openai_compat.api_key/base_url
    - 其次读取 .env（如果存在）
    - 兼容本项目的命名：LLM_API_KEY/LLM_BASE_URL -> OPENAI_API_KEY/OPENAI_BASE_URL
    """
    project_root = Path(__file__).parent.parent

    # 1) 优先从 config.yaml 读取 llm.openai_compat 配置
    try:
        import yaml  # type: ignore

        cfg_path = project_root / "config.yaml"
        if cfg_path.exists():
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
            llm_cfg = (cfg.get("llm") or {}).get("openai_compat") or {}
            api_key = llm_cfg.get("api_key") or ""
            base_url = llm_cfg.get("base_url") or ""
            if api_key and not os.getenv("OPENAI_API_KEY"):
                os.environ["OPENAI_API_KEY"] = api_key
            if base_url and not os.getenv("OPENAI_BASE_URL"):
                os.environ["OPENAI_BASE_URL"] = base_url
    except Exception:
        # config.yaml 解析失败不影响主流程，继续尝试其它来源
        pass

    # 2) 读取 .env（如果你后续想改为从 .env 管理，可用）
    try:
        from dotenv import load_dotenv  # type: ignore

        load_dotenv(project_root / ".env", override=False)
    except Exception:
        # 没装 python-dotenv 或 .env 不存在都没关系，继续走环境变量
        pass

    # 3) 兼容现有命名：LLM_API_KEY/LLM_BASE_URL -> OPENAI_API_KEY/OPENAI_BASE_URL
    if not os.getenv("OPENAI_API_KEY") and os.getenv("LLM_API_KEY"):
        os.environ["OPENAI_API_KEY"] = os.getenv("LLM_API_KEY", "")
    if not os.getenv("OPENAI_BASE_URL") and os.getenv("LLM_BASE_URL"):
        os.environ["OPENAI_BASE_URL"] = os.getenv("LLM_BASE_URL", "")


def _safe_import_ragas():
    """
    惰性导入 ragas 及其依赖，避免在未安装时直接崩溃。

    注意：这里只加载“无参考”的指标（不依赖 reference 列），
    以便在没有人工标注数据集的情况下也能跑自动评估。
    """
    _load_env_for_ragas()
    try:
        from ragas import evaluate  # type: ignore
        from ragas.metrics import faithfulness  # type: ignore
        from datasets import Dataset  # type: ignore
    except Exception as e:  # pragma: no cover - 运行时环境相关
        logger.warning(
            "RAGAS 或 datasets 模块导入失败，将跳过自动评估。"
            "请在运行环境中安装依赖：pip install 'ragas>=0.1.5' 'datasets>=2.16.0'. "
            f"错误详情: {e}"
        )
        return None, None, None
    # 仅返回 faithfulness（当前环境下其它指标都要求 reference 列）
    return evaluate, (faithfulness,), Dataset


def _run_ragas_eval_sync(
    question: str,
    answer: str,
    contexts: Optional[List[str]],
) -> Dict[str, Optional[float]]:
    """
    同步执行 RAGAS 评估，返回各指标分数。

    contexts:
      - 为提高鲁棒性，这里允许 None 或空列表，此时指标返回 None。
    """
    evaluate, metrics, Dataset = _safe_import_ragas()
    if evaluate is None:
        return {
            "context_recall": None,
            "context_precision": None,
            "faithfulness": None,
            "answer_relevance": None,
        }

    if not contexts:
        logger.info("RAGAS 评估: contexts 为空，跳过评估。")
        return {
            "context_recall": None,
            "context_precision": None,
            "faithfulness": None,
            "answer_relevance": None,
        }

    try:
        ds = Dataset.from_dict(
            {
                # 在当前 ragas 版本下，faithfulness 只需要 question/answer/contexts
                "question": [question],
                "answer": [answer],
                # RAGAS 要求 contexts 为 List[List[str]] 形式
                "contexts": [contexts],
            }
        )
        scored = evaluate(ds, metrics=list(metrics))
        df = scored.to_pandas()
        row = df.iloc[0]
        return {
            "context_recall": None,  # 当前不计算，需要 reference 支持
            "context_precision": None,  # 当前不计算，需要 reference 支持
            "faithfulness": float(row.get("faithfulness")) if "faithfulness" in df.columns else None,
            "answer_relevance": None,  # 暂不启用，避免版本兼容问题
        }
    except Exception as e:
        logger.error(f"RAGAS 评估执行失败，将跳过本次样本: {e}", exc_info=True)
        return {
            "context_recall": None,
            "context_precision": None,
            "faithfulness": None,
            "answer_relevance": None,
        }


def _extract_contexts_from_citations(citations: Optional[List[Dict[str, Any]]]) -> List[str]:
    """
    从 citations 结构中尽量提取上下文文本。

    约定（与现有 RAG 流程保持松耦合）：
    - citation 可能包含字段：
      - evidence / content / text：片段内容
      - title / section_path：可作为补充
    """
    contexts: List[str] = []
    if not citations:
        return contexts
    for c in citations:
        if not isinstance(c, dict):
            continue
        text = c.get("evidence") or c.get("content") or c.get("text")
        if text:
            contexts.append(str(text))
    return contexts


async def evaluate_interaction(
    *,
    request_id: Optional[str],
    session_id: Optional[str],
    msg_id: Optional[str],
    user_id: Optional[str],
    question: str,
    answer: str,
    citations: Optional[List[Dict[str, Any]]] = None,
    kb_id: Optional[str] = None,
    model_version: Optional[str] = None,
) -> None:
    """
    对单条问答执行 RAGAS 评估，并将结果写入 ragas_metrics。

    - 为避免阻塞主请求，建议由上层通过 asyncio.create_task 调用本函数。
    """
    try:
        # 1) 从 citations 中提取上下文文本
        contexts = _extract_contexts_from_citations(citations)

        # 2) 在线程池中同步执行 RAGAS，以免阻塞事件循环
        loop = asyncio.get_running_loop()
        scores = await loop.run_in_executor(
            None,
            _run_ragas_eval_sync,
            question,
            answer,
            contexts,
        )

        # 3) 将评估结果落库
        db = get_db_instance()
        eval_id = f"eval_{uuid.uuid4().hex[:16]}"
        contexts_json = json.dumps(contexts, ensure_ascii=False) if contexts else None

        ok = db.insert_ragas_metric(
            eval_id=eval_id,
            request_id=request_id,
            session_id=session_id,
            msg_id=msg_id,
            user_id=user_id,
            kb_id=kb_id,
            model_version=model_version,
            question=question,
            answer=answer,
            contexts_json=contexts_json,
            context_recall=scores.get("context_recall"),
            context_precision=scores.get("context_precision"),
            faithfulness=scores.get("faithfulness"),
            answer_relevance=scores.get("answer_relevance"),
        )
        if not ok:
            logger.error("RAGAS 评估结果写入数据库失败（insert_ragas_metric 返回 False）")
        else:
            logger.info(
                "RAGAS 评估完成: eval_id=%s, recall=%.4f, precision=%.4f, faithfulness=%.4f",
                eval_id,
                scores.get("context_recall") or -1.0,
                scores.get("context_precision") or -1.0,
                scores.get("faithfulness") or -1.0,
            )
    except Exception as e:  # pragma: no cover - 容错路径
        logger.error(f"evaluate_interaction 执行失败: {e}", exc_info=True)

