"""知识单元构建器：从 LLM 输出构建 KnowledgeUnit 对象"""
import logging
from typing import Dict, Any, Optional
from datetime import datetime

from ..models import KnowledgeUnit, build_unit_id, normalize_text

logger = logging.getLogger(__name__)


def build_knowledge_unit(
    extracted: Dict[str, Any],
    raw_id: str,
    source_type: str,
    title: Optional[str],
    source_url: str,
    updated_at: str,
    content_hash: Optional[str],
    chunk_id: Optional[str] = None,
    chunk_text: Optional[str] = None,
    section_path: Optional[str] = None,
    extractor_version: str = "extract_v1",
    acl: Optional[Dict[str, Any]] = None,
) -> Optional[KnowledgeUnit]:
    """
    从 LLM 提取结果构建 KnowledgeUnit 对象
    
    Args:
        extracted: LLM 提取的结构化数据
        raw_id: 原始数据项 ID
        source_type: 来源类型
        title: 来源标题
        source_url: 原始链接
        updated_at: 更新时间（ISO 格式）
        content_hash: 内容 hash
        chunk_id: 分块 ID
        chunk_text: 分块文本（用于验证 evidence）
        section_path: 章节路径
        extractor_version: 提取器版本
        acl: 权限字段
        
    Returns:
        KnowledgeUnit 对象，或 None（验证失败）
    """
    # 提取字段
    question = extracted.get("question", "").strip()
    answer = extracted.get("answer", "").strip()
    evidence = extracted.get("evidence", "").strip()
    tags = extracted.get("tags", [])
    entities = extracted.get("entities", [])
    confidence = extracted.get("confidence", 0.0)
    
    # 最小校验
    if not question or len(question) < 6:
        logger.warning(f"question 为空或过短（<6字）: {question[:50]}")
        return None
    
    if not answer or len(answer) < 20:
        logger.warning(f"answer 为空或过短（<20字）: {answer[:50]}")
        return None
    
    # evidence 验证：必须是原文子串
    evidence_valid = False
    evidence_fallback = False
    if not evidence or len(evidence) < 30:
        logger.warning(f"evidence 为空或过短（<30字），使用降级方案")
        evidence_fallback = True
    elif chunk_text:
        # 检查 evidence 是否是 chunk_text 的子串
        normalized_evidence = normalize_text(evidence)
        normalized_chunk = normalize_text(chunk_text)
        if normalized_evidence in normalized_chunk:
            evidence_valid = True
        else:
            logger.warning(f"evidence 不在 chunk 中，使用降级方案")
            evidence_fallback = True
    
    if evidence_fallback:
        # 降级：截取 chunk 前 200 字作为 evidence
        if chunk_text:
            evidence = chunk_text[:200].strip()
            evidence_valid = True
        else:
            evidence = answer[:200].strip()  # 最后降级：使用 answer 前 200 字
            evidence_valid = False
    
    if not source_url:
        logger.warning(f"source_url 为空，无法保存")
        return None
    
    # 截断超长字段
    if len(answer) > 4000:
        answer = answer[:4000]
        logger.warning(f"answer 超长，已截断至 4000 字符")
    
    if len(evidence) > 2000:
        evidence = evidence[:2000]
        logger.warning(f"evidence 超长，已截断至 2000 字符")
    
    # 构建 unit_id
    unit_id = build_unit_id(raw_id, source_type, question, answer, source_url)
    
    # 构建 metadata（标记降级情况）
    metadata = {
        "evidence_valid": evidence_valid,
        "evidence_fallback": evidence_fallback,
        "confidence": confidence,
    }
    
    # 构建 KnowledgeUnit
    unit = KnowledgeUnit(
        unit_id=unit_id,
        raw_id=raw_id,
        source_type=source_type,
        title=title,
        section_path=section_path,
        chunk_id=chunk_id,
        question=question,
        answer=answer,
        evidence=evidence,
        source_url=source_url,
        tags=tags,
        entities=entities,
        updated_at=updated_at,
        created_at=datetime.utcnow().isoformat(),
        content_hash=content_hash,
        extractor_version=extractor_version,
        acl=acl,
        metadata=metadata,
        # 向后兼容字段
        id=unit_id,
        raw_item_id=raw_id,
        content=chunk_text or "",
        confidence=confidence,
    )
    
    return unit






























