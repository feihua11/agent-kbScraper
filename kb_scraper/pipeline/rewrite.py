"""Query Rewrite（查询改写）

目标：
- 输入用户原始 query（口语/含糊/缺术语）
- 输出 2~5 条改写 queries，用于后续 Hybrid Recall（BM25 + Milvus）
- 可控：条数限制、去重、过滤跑偏、可解释、可审计

验收建议（CLI）：
1) python -m kb_scraper.cli rewrite-test --q "pay_buyer_cnt 是啥" --top 5 --show-debug
2) python -m kb_scraper.cli rewrite-test --q "退款的算不算支付买家数" --top 5
3) python -m kb_scraper.cli rewrite-test --q "额度显示不对怎么办" --top 5
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

from ..utils.retry import exponential_backoff_retry

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    # UTC ISO8601
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _normalize_query(s: str) -> str:
    s = (s or "").strip()
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _tokenize_simple(s: str) -> List[str]:
    """轻量 tokenizer：保留英文/数字/下划线 token，同时对中文做单字切分用于 overlap 估计。"""
    s = _normalize_query(s)
    if not s:
        return []
    tokens: List[str] = []
    # 英文/数字/下划线连续 token
    for m in re.finditer(r"[A-Za-z0-9_\.]+", s):
        tokens.append(m.group(0).lower())
    # 中文/其它字符：按字符拆分（只取非空白）
    for ch in s:
        if ch.isspace():
            continue
        # 跳过已经属于英文数字下划线点的字符（避免重复）
        if re.match(r"[A-Za-z0-9_\.]", ch):
            continue
        tokens.append(ch)
    return [t for t in tokens if t]


def _char_trigram_set(s: str) -> set[str]:
    s = _normalize_query(s)
    s = s.replace(" ", "")
    if len(s) <= 3:
        return {s} if s else set()
    return {s[i : i + 3] for i in range(0, len(s) - 2)}


def similarity_jaccard_trigram(a: str, b: str) -> float:
    """用字符 trigram 的 Jaccard 相似度做 rewrite 去重。"""
    sa = _char_trigram_set(a)
    sb = _char_trigram_set(b)
    if not sa and not sb:
        return 1.0
    if not sa or not sb:
        return 0.0
    inter = len(sa & sb)
    union = len(sa | sb)
    return inter / union if union else 0.0


def shared_keyword_ratio(a: str, b: str) -> float:
    """偏题过滤启发式：两句共享 token 比例。"""
    ta = set(_tokenize_simple(a))
    tb = set(_tokenize_simple(b))
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    denom = max(1, min(len(ta), len(tb)))
    return inter / denom


@dataclass
class RewriteRequest:
    query: str
    user_id: Optional[str] = None
    dept: Optional[str] = None
    context: Optional[Dict[str, Any]] = None
    top_k_entities: Optional[int] = None


@dataclass
class RewriteCandidate:
    text: str
    type: str  # term_expand|intent_explicit|entity_explicit|general
    risk: str = "low"  # low|med|high
    source: str = "rule"  # rule|llm


@dataclass
class RewriteResult:
    original: str
    rewrites: List[str]
    entities: List[Dict[str, Any]] = field(default_factory=list)
    intents: List[str] = field(default_factory=list)
    debug: Dict[str, Any] = field(default_factory=dict)


class IntentClassifier:
    """轻量意图分类（规则）。"""

    def classify(self, query: str) -> List[str]:
        q = _normalize_query(query)
        intents: List[str] = []
        if not q:
            return intents
        if any(k in q for k in ["是什么", "什么意思", "含义", "口径", "定义"]):
            intents.append("definition")
        if any(k in q for k in ["为什么", "原因", "怎么回事", "为何"]):
            intents.append("cause")
        if any(k in q for k in ["算不算", "包含吗", "是否包含", "是否算", "边界"]):
            intents.append("boundary")
        if any(k in q.lower() for k in [" vs ", "vs", "区别", "对比", "比较"]):
            intents.append("compare")
        if any(k in q for k in ["报错", "失败", "无法", "错误", "异常", "排查", "怎么解决"]):
            intents.append("troubleshoot")
        # 去重保持顺序
        seen = set()
        out: List[str] = []
        for it in intents:
            if it not in seen:
                seen.add(it)
                out.append(it)
        return out


class EntityCandidateProvider:
    """最小实体候选提供器：sqlite 汇总 or resources/terms.json。"""

    def __init__(self, cfg: Dict[str, Any], db_store: Any = None) -> None:
        self.cfg = cfg
        self.db_store = db_store
        self._cache_terms: Optional[List[Dict[str, Any]]] = None
        self._cache_ts: float = 0.0
        self._cache_ttl_sec: float = 600.0  # 10 min

    def _load_terms_from_file(self, file_path: str) -> List[Dict[str, Any]]:
        p = Path(file_path)
        if not p.exists():
            return []
        try:
            return json.loads(p.read_text(encoding="utf-8")) or []
        except Exception as e:
            logger.warning(f"加载 terms.json 失败: {e}")
            return []

    def _load_terms_from_sqlite(self) -> List[Dict[str, Any]]:
        """从 knowledge_units.entities/tags 汇总（轻量实现：取最新 N 条去重）。"""
        if not self.db_store:
            return []
        try:
            # 取最近一些 unit 的 entities/tags，避免全表扫描
            conn = self.db_store._get_conn()  # type: ignore[attr-defined]
            conn.row_factory = None
            cur = conn.cursor()
            cur.execute(
                """
                SELECT entities, tags
                FROM knowledge_units
                WHERE (entities IS NOT NULL AND entities != '')
                   OR (tags IS NOT NULL AND tags != '')
                ORDER BY updated_at DESC, created_at DESC
                LIMIT 2000
                """
            )
            rows = cur.fetchall()
            conn.close()
        except Exception as e:
            logger.warning(f"从 sqlite 汇总术语失败: {e}")
            return []

        terms: Dict[str, Dict[str, Any]] = {}

        def _add_term(t: Dict[str, Any]):
            name = (t.get("name") or "").strip()
            if not name:
                return
            key = f"{t.get('type','') }::{name}".lower()
            if key not in terms:
                terms[key] = {
                    "type": t.get("type", "unknown"),
                    "name": name,
                    "aliases": t.get("aliases", []) or [],
                    "id": t.get("id"),
                }
            else:
                # 合并 aliases
                existing = terms[key]
                aliases = set(existing.get("aliases", []) or [])
                for a in (t.get("aliases", []) or []):
                    if a:
                        aliases.add(a)
                existing["aliases"] = list(aliases)

        for entities_str, tags_str in rows:
            # entities
            if entities_str:
                try:
                    ents = json.loads(entities_str) if isinstance(entities_str, str) else []
                    if isinstance(ents, list):
                        for e in ents:
                            if isinstance(e, dict):
                                _add_term(e)
                except Exception:
                    pass
            # tags -> 作为 type=tag 的 term
            if tags_str:
                try:
                    tags = json.loads(tags_str) if isinstance(tags_str, str) else []
                    if isinstance(tags, list):
                        for t in tags:
                            if isinstance(t, str) and t.strip():
                                _add_term({"type": "tag", "name": t.strip(), "aliases": []})
                except Exception:
                    pass

        return list(terms.values())

    def _get_terms(self) -> List[Dict[str, Any]]:
        enabled = bool(self.cfg.get("enabled", True))
        if not enabled:
            return []

        now = time.time()
        if self._cache_terms is not None and (now - self._cache_ts) < self._cache_ttl_sec:
            return self._cache_terms

        source = (self.cfg.get("source") or "sqlite").lower()
        file_path = self.cfg.get("file_path", "resources/terms.json")
        if source == "file":
            terms = self._load_terms_from_file(file_path)
        else:
            terms = self._load_terms_from_sqlite()
            if not terms:
                # sqlite 为空则 fallback file（如果存在）
                terms = self._load_terms_from_file(file_path)

        self._cache_terms = terms
        self._cache_ts = now
        return terms

    def find_candidates(self, query: str, topk: int = 8) -> List[Dict[str, Any]]:
        q = _normalize_query(query)
        if not q:
            return []

        terms = self._get_terms()
        if not terms:
            return []

        candidates: List[Dict[str, Any]] = []
        q_lower = q.lower()

        for t in terms:
            name = (t.get("name") or "").strip()
            aliases = t.get("aliases", []) or []
            if not name:
                continue

            hit = False
            hit_text = ""
            if name and name.lower() in q_lower:
                hit = True
                hit_text = name
            else:
                for a in aliases:
                    if not a:
                        continue
                    if str(a).lower() in q_lower:
                        hit = True
                        hit_text = str(a)
                        break

            if not hit:
                continue

            score = min(1.0, 0.6 + (len(hit_text) / max(5, len(q))) * 0.8)
            candidates.append(
                {
                    "type": t.get("type", "unknown"),
                    "name": name,
                    "aliases": aliases,
                    "id": t.get("id"),
                    "score": score,
                }
            )

        candidates.sort(key=lambda x: x.get("score", 0.0), reverse=True)
        return candidates[: max(1, topk)]


class RuleRewriter:
    """规则改写（fallback/补全覆盖类型）。"""

    def __init__(self, guard_cfg: Dict[str, Any], entity_link_cfg: Dict[str, Any]) -> None:
        self.guard_cfg = guard_cfg
        self.entity_link_cfg = entity_link_cfg

    def _inject_entities(self, base: str, entities: List[Dict[str, Any]]) -> str:
        if not entities:
            return base
        topn = int(self.entity_link_cfg.get("top_entities", 8))
        style = self.entity_link_cfg.get("inject_style", "append")
        names = []
        for e in entities[:topn]:
            n = (e.get("name") or "").strip()
            if n:
                names.append(n)
        if not names:
            return base
        if style == "parentheses":
            return f"{base}（实体：{'、'.join(names)}）"
        return f"{base} 实体：{'、'.join(names)}"

    def generate(self, query: str, intents: List[str], entities: List[Dict[str, Any]]) -> List[RewriteCandidate]:
        q = _normalize_query(query)
        out: List[RewriteCandidate] = []
        if not q:
            return out

        # intent 显式化
        if "definition" in intents:
            out.append(RewriteCandidate(text=f"{q} 指标定义/口径/含义", type="intent_explicit"))
        if "boundary" in intents:
            out.append(RewriteCandidate(text=f"{q} 是否包含/算不算/边界条件", type="intent_explicit"))
        if "cause" in intents:
            out.append(RewriteCandidate(text=f"{q} 为什么/可能原因/怎么回事", type="intent_explicit"))
        if "compare" in intents:
            out.append(RewriteCandidate(text=f"{q} 区别/对比", type="intent_explicit"))
        if "troubleshoot" in intents:
            out.append(RewriteCandidate(text=f"{q} 报错排查/可能原因/解决方案", type="intent_explicit"))

        # entity 显式化（若有实体）
        if entities:
            out.append(
                RewriteCandidate(
                    text=self._inject_entities(q, entities),
                    type="entity_explicit",
                )
            )

        # term 增强：若命中了 alias，则注入 name(alias)
        for e in entities[: min(5, len(entities))]:
            aliases = e.get("aliases") or []
            name = (e.get("name") or "").strip()
            if not name:
                continue
            # 找一个 alias 作为括号补充（优先最短）
            alias = ""
            if isinstance(aliases, list) and aliases:
                alias = sorted([str(a) for a in aliases if a], key=len)[0] if aliases else ""
            if alias and alias.lower() in q.lower() and name.lower() not in q.lower():
                out.append(
                    RewriteCandidate(
                        text=f"{name}({alias}) {q} 定义/口径",
                        type="term_expand",
                    )
                )
            elif name.lower() in q.lower() and alias and alias.lower() not in q.lower():
                out.append(
                    RewriteCandidate(
                        text=f"{name}({alias}) {q}",
                        type="term_expand",
                    )
                )

        # general：保底增强检索关键词
        out.append(RewriteCandidate(text=f"{q} 关键词/口径/说明", type="general"))
        return out


class LLMRewriter:
    """LLM 改写：输出候选，交给 Guard 做过滤。"""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout: int = 20,
        max_retries: int = 2,
        temperature: float = 0.2,
        system_prompt: str = "",
        user_prompt_tpl: str = "",
    ) -> None:
        # 确保 base_url 不以 /v1 结尾（代码会自动添加）
        base_url = base_url.rstrip("/")
        if base_url.endswith("/v1"):
            base_url = base_url[:-3]
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.max_retries = max_retries
        self.temperature = temperature
        self.system_prompt = system_prompt
        self.user_prompt_tpl = user_prompt_tpl
        self.session = requests.Session()

    def _chat(self, messages: List[Dict[str, str]]) -> str:
        url = f"{self.base_url}/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
        }

        @exponential_backoff_retry(
            max_retries=self.max_retries,
            initial_delay=1.0,
            max_delay=10.0,
            backoff_factor=2.0,
            retryable_exceptions=(requests.RequestException,),
        )
        def _do() -> str:
            resp = self.session.post(url, headers=headers, json=payload, timeout=self.timeout)
            if resp.status_code in (429, 500, 502, 503, 504):
                resp.raise_for_status()
            resp.raise_for_status()
            data = resp.json()
            return (
                data.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
            )

        return _do()

    @staticmethod
    def _extract_json_obj(text: str) -> Optional[Dict[str, Any]]:
        if not text:
            return None
        s = text.strip()
        if s.startswith("```"):
            s = s.strip("`")
            s = s.lstrip("json").strip()
        try:
            obj = json.loads(s)
            return obj if isinstance(obj, dict) else None
        except Exception:
            pass
        start = s.find("{")
        end = s.rfind("}")
        if start != -1 and end != -1 and end > start:
            cand = s[start : end + 1]
            try:
                obj = json.loads(cand)
                return obj if isinstance(obj, dict) else None
            except Exception:
                return None
        return None

    def rewrite(self, query: str, entities: List[Dict[str, Any]], intents: List[str], max_chars: int = 80) -> List[RewriteCandidate]:
        q = _normalize_query(query)
        if not q:
            return []

        ent_names = []
        for e in entities[:8]:
            n = (e.get("name") or "").strip()
            if n:
                ent_names.append(n)
        payload = {
            "query": q,
            "entities": ent_names,
            "intents": intents,
            "max_chars": max_chars,
        }

        user_prompt = (self.user_prompt_tpl or "{query}").format(
            query=q,
            entities="、".join(ent_names) if ent_names else "",
            intents="、".join(intents) if intents else "",
            max_chars=max_chars,
        )

        messages = []
        if self.system_prompt:
            messages.append({"role": "system", "content": self.system_prompt})
        messages.append({"role": "user", "content": user_prompt})

        txt = self._chat(messages)
        obj = self._extract_json_obj(txt)
        if not obj or "rewrites" not in obj:
            # 再尝试一次“修复输出”
            repair_user = (
                "请只输出严格 JSON（不要 code fence），结构为："
                '{"rewrites":[{"text":"...","type":"term_expand|intent_explicit|entity_explicit|general","risk":"low|med|high"}]}\n'
                f"原输出如下：\n{txt}"
            )
            txt2 = self._chat([{"role": "system", "content": self.system_prompt or "You are a helpful assistant."},
                               {"role": "user", "content": repair_user}])
            obj = self._extract_json_obj(txt2)
            if not obj or "rewrites" not in obj:
                raise ValueError("LLM rewrite 输出解析失败")

        cands: List[RewriteCandidate] = []
        for item in obj.get("rewrites", [])[:12]:
            if not isinstance(item, dict):
                continue
            text = (item.get("text") or "").strip()
            if not text:
                continue
            typ = (item.get("type") or "general").strip()
            risk = (item.get("risk") or "low").strip()
            # 额外保证 max_chars
            if len(text) > max_chars:
                text = text[:max_chars]
            cands.append(RewriteCandidate(text=text, type=typ, risk=risk, source="llm"))
        return cands


class RewriteGuard:
    """去重/过滤/防跑偏 + 覆盖类型。"""

    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.max_chars = int(cfg.get("max_chars", 80))
        self.banned_patterns = cfg.get("banned_patterns", []) or []
        self.sim_thresh = float(cfg.get("similarity_threshold", 0.92))
        self.keep_original = bool(cfg.get("keep_original", True))

    def _is_banned(self, s: str) -> Optional[str]:
        for p in self.banned_patterns:
            if p and p in s:
                return f"BANNED_PATTERN:{p}"
        return None

    def filter_and_rank(
        self,
        original: str,
        candidates: List[RewriteCandidate],
        min_rewrites: int,
        max_rewrites: int,
        require_entity_explicit: bool,
    ) -> Tuple[List[RewriteCandidate], List[Dict[str, Any]]]:
        """返回保留候选 + dropped 记录。"""
        orig = _normalize_query(original)
        dropped: List[Dict[str, Any]] = []
        kept: List[RewriteCandidate] = []

        def drop(c: RewriteCandidate, reason: str):
            dropped.append({"text": c.text, "type": c.type, "source": c.source, "reason": reason})

        # 预处理：长度、黑名单、偏题
        for c in candidates:
            t = _normalize_query(c.text)
            if not t:
                drop(c, "EMPTY")
                continue
            if len(t) > self.max_chars:
                # 截断后再判断
                t = t[: self.max_chars]
            banned = self._is_banned(t)
            if banned:
                drop(c, banned)
                continue
            if shared_keyword_ratio(orig, t) < 0.20:
                drop(c, "OFF_TOPIC_LOW_SHARED_KEYWORDS")
                continue
            c.text = t
            kept.append(c)

        # 去重（完全重复 + trigram 高相似）
        deduped: List[RewriteCandidate] = []
        for c in kept:
            if not deduped:
                deduped.append(c)
                continue
            is_dup = False
            for k in deduped:
                if c.text == k.text:
                    is_dup = True
                    drop(c, "DUP_EXACT")
                    break
                sim = similarity_jaccard_trigram(c.text, k.text)
                if sim >= self.sim_thresh:
                    is_dup = True
                    drop(c, f"DUP_SIM:{sim:.2f}")
                    break
            if not is_dup:
                deduped.append(c)

        # 轻量排序：优先 term_expand/intent/entity，再 general；LLM > rule（同类型）
        type_score = {"term_expand": 30, "intent_explicit": 20, "entity_explicit": 15, "general": 5}
        src_score = {"llm": 2, "rule": 1}
        deduped.sort(key=lambda x: (type_score.get(x.type, 0), src_score.get(x.source, 0)), reverse=True)

        # 选取并保证覆盖类型
        final: List[RewriteCandidate] = []
        have_types = set()

        def add_if_ok(c: RewriteCandidate):
            if len(final) >= max_rewrites:
                return
            final.append(c)
            have_types.add(c.type)

        # keep original（作为 general）
        if self.keep_original and orig:
            add_if_ok(RewriteCandidate(text=orig, type="general", source="original"))

        # 先保证 term_expand/intent_explicit/entity_explicit（若需要）
        for must_type in ["term_expand", "intent_explicit"]:
            if must_type in have_types:
                continue
            for c in deduped:
                if c.type == must_type:
                    add_if_ok(c)
                    break

        if require_entity_explicit and "entity_explicit" not in have_types:
            for c in deduped:
                if c.type == "entity_explicit":
                    add_if_ok(c)
                    break

        # 再填充剩余
        for c in deduped:
            if len(final) >= max_rewrites:
                break
            if any(c.text == f.text for f in final):
                continue
            add_if_ok(c)

        # 数量不足：用 original 的轻量 intent 补齐
        while len(final) < max(min_rewrites, 1) and orig:
            filler = RewriteCandidate(text=f"{orig} 定义/口径/原因/边界", type="intent_explicit", source="guard")
            if not any(similarity_jaccard_trigram(filler.text, f.text) >= self.sim_thresh for f in final):
                final.append(filler)
                have_types.add(filler.type)
            else:
                break

        # 最终裁剪到 [min,max]
        if len(final) > max_rewrites:
            final = final[:max_rewrites]
        if len(final) < min_rewrites and orig:
            # 再补一个 general
            extra = RewriteCandidate(text=f"{orig} 口径/说明", type="general", source="guard")
            if len(final) < min_rewrites:
                final.append(extra)

        return final, dropped


class QueryRewriteService:
    """核心服务：规则/LLM/hybrid，产出可审计结果。"""

    def __init__(
        self,
        cfg: Dict[str, Any],
        db_store: Any = None,
        llm_cfg: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.cfg = cfg
        self.db_store = db_store
        self.llm_cfg = llm_cfg or {}

        self.enabled = bool(cfg.get("enabled", True))
        self.min_rewrites = int(cfg.get("min_rewrites", 2))
        self.max_rewrites = int(cfg.get("max_rewrites", 5))
        self.mode = (cfg.get("mode") or "llm").lower()
        self.timeout = int(cfg.get("timeout", 20))
        self.max_retries = int(cfg.get("max_retries", 2))
        self.temperature = float(cfg.get("temperature", 0.2))

        self.guard_cfg = cfg.get("guardrails", {}) or {}
        self.entity_link_cfg = cfg.get("entity_linking", {}) or {}
        self.term_dict_cfg = cfg.get("term_dict", {}) or {}
        self.logging_cfg = cfg.get("logging", {}) or {}

        self.intent_classifier = IntentClassifier()
        self.entity_provider = EntityCandidateProvider(self.term_dict_cfg, db_store=db_store)
        self.rule_rewriter = RuleRewriter(self.guard_cfg, self.entity_link_cfg)
        self.guard = RewriteGuard(self.guard_cfg)

        self._llm_rewriter: Optional[LLMRewriter] = None

    def _load_prompt_files(self) -> Tuple[str, str]:
        sys_path = Path("prompts/rewrite_system.txt")
        user_path = Path("prompts/rewrite_user.txt")
        system_prompt = sys_path.read_text(encoding="utf-8") if sys_path.exists() else ""
        user_prompt = user_path.read_text(encoding="utf-8") if user_path.exists() else ""
        return system_prompt, user_prompt

    def _get_llm_rewriter(self) -> LLMRewriter:
        if self._llm_rewriter:
            return self._llm_rewriter
        system_prompt, user_prompt = self._load_prompt_files()

        ocfg = (self.llm_cfg.get("openai_compat") or {}) if self.llm_cfg else {}
        base_url = ocfg.get("base_url", "https://api.openai.com")
        api_key = ocfg.get("api_key", "")
        model = ocfg.get("model", "gpt-4o-mini")
        timeout = int(ocfg.get("timeout", self.timeout))
        if not api_key:
            raise ValueError("未配置 llm.openai_compat.api_key，无法使用 LLM 改写（请改用 mode=rule 或提供 api_key）")

        self._llm_rewriter = LLMRewriter(
            base_url=base_url,
            api_key=api_key,
            model=model,
            timeout=timeout,
            max_retries=self.max_retries,
            temperature=self.temperature,
            system_prompt=system_prompt,
            user_prompt_tpl=user_prompt,
        )
        return self._llm_rewriter

    def rewrite(self, req: RewriteRequest, run_id: Optional[str] = None) -> RewriteResult:
        original = _normalize_query(req.query)
        debug: Dict[str, Any] = {"ts": _now_iso(), "mode": self.mode, "candidates": [], "dropped": []}

        if not self.enabled or not original:
            return RewriteResult(original=original, rewrites=[original] if original else [], debug=debug)

        # 1) intents/entities
        intents = self.intent_classifier.classify(original)
        topk_ent = int(req.top_k_entities or self.entity_link_cfg.get("top_entities", 8))
        entities = []
        if bool(self.entity_link_cfg.get("enabled", True)):
            entities = self.entity_provider.find_candidates(original, topk=topk_ent)

        require_entity_explicit = bool(entities)

        # 2) 候选生成：rule + llm（按 mode）
        candidates: List[RewriteCandidate] = []
        if self.mode in ("rule", "hybrid"):
            candidates.extend(self.rule_rewriter.generate(original, intents, entities))

        if self.mode in ("llm", "hybrid"):
            try:
                llm = self._get_llm_rewriter()
                llm_cands = llm.rewrite(original, entities=entities, intents=intents, max_chars=int(self.guard_cfg.get("max_chars", 80)))
                candidates.extend(llm_cands)
            except Exception as e:
                debug["llm_error"] = f"{type(e).__name__}: {str(e)}"
                # fallback to rule if pure llm fails
                if self.mode == "llm":
                    candidates.extend(self.rule_rewriter.generate(original, intents, entities))

        debug["candidates"] = [{"text": c.text, "type": c.type, "risk": c.risk, "source": c.source} for c in candidates]

        # 3) guard 过滤、去重、覆盖类型、数量控制
        final_cands, dropped = self.guard.filter_and_rank(
            original=original,
            candidates=candidates,
            min_rewrites=self.min_rewrites,
            max_rewrites=self.max_rewrites,
            require_entity_explicit=require_entity_explicit,
        )
        debug["dropped"] = dropped
        debug["final"] = [{"text": c.text, "type": c.type, "source": c.source} for c in final_cands]

        rewrites = [c.text for c in final_cands]

        result = RewriteResult(
            original=original,
            rewrites=rewrites,
            entities=entities,
            intents=intents,
            debug=debug,
        )

        # 4) 审计落库（可选）
        if self.db_store and bool(self.logging_cfg.get("save_audit", True)):
            try:
                self.db_store.save_query_audit(  # type: ignore[attr-defined]
                    ts=_now_iso(),
                    query=original,
                    rewrites=rewrites,
                    intents=intents,
                    entities=entities,
                    dropped=dropped,
                    run_id=run_id,
                    user_id=req.user_id,
                    dept=req.dept,
                )
            except Exception as e:
                logger.warning(f"写入 query_audit 失败: {e}")

        return result









