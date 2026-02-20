from __future__ import annotations

from typing import Any, Dict, Iterable, List, Tuple


def _choose_gold(expected: Dict[str, Any]) -> Tuple[List[str], str]:
    unit_ids = [str(x) for x in expected.get("unit_ids") or [] if x]
    if unit_ids:
        return unit_ids, "unit_id"
    raw_ids = [str(x) for x in expected.get("raw_ids") or [] if x]
    if raw_ids:
        return raw_ids, "raw_id"
    urls = [str(x) for x in expected.get("source_urls") or [] if x]
    if urls:
        return urls, "source_url"
    return [], ""


def recall_at_k_per_sample(
    gold_ids: List[str],
    pred_ids: List[str],
    ks: Iterable[int],
) -> Dict[int, int]:
    """返回每个 K 的 hit (0/1)。"""
    gold_set = set(gold_ids or [])
    out: Dict[int, int] = {}
    for k in ks:
        topk = set(pred_ids[:k])
        out[int(k)] = int(bool(gold_set and (gold_set & topk)))
    return out


def aggregate_recall_at_k(samples: List[Dict[str, Any]], ks: Iterable[int]) -> Dict[int, float]:
    ks = list(sorted(set(int(k) for k in ks)))
    if not samples:
        return {k: 0.0 for k in ks}
    sums = {k: 0 for k in ks}
    for s in samples:
        for k in ks:
            sums[k] += int(bool(s.get("recall_hits", {}).get(k)))
    return {k: sums[k] / float(len(samples)) for k in ks}


def top1_hit(gold_ids: List[str], pred_ids: List[str]) -> int:
    return int(bool(gold_ids and pred_ids and pred_ids[0] in set(gold_ids)))


def weak_term_hit(must_terms: List[str], text: str) -> bool:
    text_l = (text or "").lower()
    for t in must_terms or []:
        if str(t).strip().lower() not in text_l:
            return False
    return bool(must_terms)




























