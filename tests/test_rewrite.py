import pytest

from kb_scraper.pipeline.rewrite import (
    RewriteGuard,
    RewriteCandidate,
    QueryRewriteService,
    RewriteRequest,
)


def test_guard_dedup_similarity():
    guard = RewriteGuard(
        {
            "max_chars": 80,
            "banned_patterns": [],
            "similarity_threshold": 0.9,
            "keep_original": True,
        }
    )
    original = "支付买家数是什么意思"
    cands = [
        RewriteCandidate(text="支付买家数 是什么意思", type="intent_explicit"),
        RewriteCandidate(text="支付买家数是什么意思", type="intent_explicit"),
        RewriteCandidate(text="支付买家数含义/口径", type="intent_explicit"),
    ]
    final, dropped = guard.filter_and_rank(
        original=original,
        candidates=cands,
        min_rewrites=2,
        max_rewrites=5,
        require_entity_explicit=False,
    )
    texts = [c.text for c in final]
    # 至少保留 original + 一个不同的改写
    assert original in texts
    assert len(set(texts)) == len(texts)
    assert any("DUP" in d.get("reason", "") for d in dropped)


def test_guard_banned_patterns():
    guard = RewriteGuard(
        {
            "max_chars": 80,
            "banned_patterns": ["帮我写", "小说"],
            "similarity_threshold": 0.92,
            "keep_original": True,
        }
    )
    original = "额度显示不对怎么办"
    cands = [
        RewriteCandidate(text="帮我写一段代码", type="general"),
        RewriteCandidate(text="额度显示不对 怎么排查", type="intent_explicit"),
    ]
    final, dropped = guard.filter_and_rank(
        original=original,
        candidates=cands,
        min_rewrites=2,
        max_rewrites=5,
        require_entity_explicit=False,
    )
    assert any(d.get("reason", "").startswith("BANNED_PATTERN") for d in dropped)
    assert all("帮我写" not in c.text for c in final)


def test_type_coverage_entity_explicit_required():
    guard = RewriteGuard(
        {
            "max_chars": 80,
            "banned_patterns": [],
            "similarity_threshold": 0.92,
            "keep_original": True,
        }
    )
    original = "pay_buyer_cnt 是啥"
    cands = [
        RewriteCandidate(text="支付买家数(pay_buyer_cnt) 指标定义/口径", type="term_expand"),
        RewriteCandidate(text="pay_buyer_cnt 指标定义/口径/含义", type="intent_explicit"),
        RewriteCandidate(text="pay_buyer_cnt 实体：支付买家数", type="entity_explicit"),
    ]
    final, _ = guard.filter_and_rank(
        original=original,
        candidates=cands,
        min_rewrites=2,
        max_rewrites=5,
        require_entity_explicit=True,
    )
    types = {c.type for c in final}
    assert "entity_explicit" in types
    assert "term_expand" in types or "intent_explicit" in types


def test_fallback_to_rule_when_llm_fails():
    # 用无 api_key 强制 LLM 失败，service 应回退到 rule 仍输出 2~5 条
    cfg = {
        "enabled": True,
        "min_rewrites": 2,
        "max_rewrites": 5,
        "mode": "llm",
        "guardrails": {
            "max_chars": 80,
            "banned_patterns": [],
            "similarity_threshold": 0.92,
            "keep_original": True,
        },
        "entity_linking": {"enabled": False},
        "term_dict": {"enabled": False},
        "logging": {"save_audit": False},
    }
    llm_cfg = {"openai_compat": {"api_key": ""}}
    service = QueryRewriteService(cfg=cfg, db_store=None, llm_cfg=llm_cfg)
    res = service.rewrite(RewriteRequest(query="退款算不算支付买家数"))
    assert 2 <= len(res.rewrites) <= 5
    assert res.original in res.rewrites































