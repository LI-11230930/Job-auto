"""User-defined rule scoring & global custom screening evaluation engine."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from .config import CustomFilterRule, UserConfig
from .db import normalize_job_type_filter

REFERENCE_FILTER_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "ref_city",
        "name": "目标城市匹配",
        "field": "city",
        "match_mode": "multi_any",
        "values": ["北京", "上海", "深圳", "杭州"],
        "action": "add",
        "score": 25,
        "hint": "填写个人意向城市；命中任一城市即加 25 分（可改为单选具体某城）。",
    },
    {
        "id": "ref_core_role",
        "name": "核心岗位/专业关键词",
        "field": "title",
        "match_mode": "multi_any",
        "values": ["数据分析", "产品", "运营", "管培生", "项目管理"],
        "action": "add",
        "score": 30,
        "hint": "岗位名称命中自己目标专业或方向关键词加 30 分（按个人方向自由替换）。",
    },
    {
        "id": "ref_skills",
        "name": "能力要求/加分技能",
        "field": "any_text",
        "match_mode": "multi_any",
        "values": ["Excel", "Python", "SQL", "数据分析", "Tableau"],
        "action": "add",
        "score": 15,
        "hint": "JD 或详情命中自身熟练技能关键词加 15 分。",
    },
    {
        "id": "ref_channel",
        "name": "高响应投递渠道",
        "field": "apply_channel",
        "match_mode": "multi_any",
        "values": ["company_portal", "email"],
        "action": "add",
        "score": 15,
        "hint": "偏好官网网申或邮箱直投（company_portal / email / third_party），命中加 15 分。",
    },
    {
        "id": "ref_growth",
        "name": "平台前景/企业属性",
        "field": "any_text",
        "match_mode": "multi_any",
        "values": ["管培生", "国企", "央企", "上市公司", "可转正"],
        "action": "add",
        "score": 15,
        "hint": "倾向国央企、上市公司或可转正实习等成长特征，命中加 15 分。",
    },
    {
        "id": "ref_hard_req",
        "name": "届别/批次硬门槛",
        "field": "job_type",
        "match_mode": "single",
        "values": ["校招"],
        "action": "require",
        "score": 0,
        "hint": "单选硬门槛示例：未命中直接淘汰，适合严格只看校招或只看实习时使用。",
    },
    {
        "id": "ref_exclude",
        "name": "高危避坑排除词",
        "field": "title",
        "match_mode": "multi_any",
        "values": ["销售", "电销", "催收", "兼职"],
        "action": "exclude",
        "score": 0,
        "hint": "一票排除示例：职位标题包含任意排除词直接淘汰，不占用配额。",
    },
]


def _source_matches(raw_source: str, allowed_sources: list[str]) -> bool:
    if not allowed_sources:
        return True
    low = (raw_source or "").strip().lower()
    allowed_low = {s.strip().lower() for s in allowed_sources if str(s).strip()}
    if not allowed_low:
        return True
    if low in allowed_low:
        return True
    return "campus_site" in allowed_low and (low.startswith("campus_site") or low == "manual")


def _cities_list(item: dict[str, Any]) -> list[str]:
    cities = item.get("cities")
    if isinstance(cities, list):
        return [str(c).strip() for c in cities if str(c).strip()]
    raw = item.get("cities_json")
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(c).strip() for c in parsed if str(c).strip()]
        except json.JSONDecodeError:
            pass
    return []


def resolve_filter_city_tokens(cfg: UserConfig) -> list[str]:
    cf = cfg.preferences.custom_filter
    scope = cf.city_scope
    base_primary = [
        c.strip() for c in (cf.custom_cities or cfg.preferences.primary_cities) if str(c).strip()
    ]
    base_secondary = [c.strip() for c in cfg.preferences.secondary_cities if str(c).strip()]
    if scope == "primary_only":
        return list(dict.fromkeys(base_primary))
    if scope in {"primary_and_secondary", "allow_nationwide"}:
        return list(dict.fromkeys([*base_primary, *base_secondary]))
    return list(dict.fromkeys([c.strip() for c in cf.custom_cities if str(c).strip()]))


def _extract_field_tokens(item: dict[str, Any], field: str) -> tuple[str, list[str]]:
    cities = _cities_list(item)
    city_blob = " ".join(cities)
    title = str(item.get("title") or "").strip()
    company = str(item.get("company") or "").strip()
    jd = str(item.get("jd_text") or "").strip()
    job_type = str(item.get("job_type") or "").strip()
    channel = str(item.get("apply_channel") or "").strip()
    source = str(item.get("source") or "").strip()
    factcheck = str(item.get("factcheck_status") or "pass").strip()

    if field == "title":
        return title.lower(), [title.lower()] if title else []
    if field == "company":
        return company.lower(), [company.lower()] if company else []
    if field == "city":
        if cities:
            return city_blob.lower(), [c.lower() for c in cities]
        # Fallback to title when scraper left cities_json empty (common on aggregate campus portals)
        return title.lower(), [title.lower()] if title else []
    if field == "job_type":
        norm = normalize_job_type_filter(job_type)
        toks = [t for t in {job_type.lower(), norm.lower()} if t and t != "all"]
        return " ".join(toks), toks
    if field == "apply_channel":
        return channel.lower(), [channel.lower()] if channel else []
    if field == "source":
        toks = [source.lower()] if source else []
        if source.lower().startswith("campus_site") or source.lower() == "manual":
            toks.append("campus_site")
        return " ".join(toks), toks
    if field == "factcheck_status":
        return factcheck.lower(), [factcheck.lower()] if factcheck else []

    joined = f"{company} {title} {city_blob} {job_type} {channel} {source} {jd}".lower()
    return joined, [joined]


def _rule_matches(item: dict[str, Any], rule: CustomFilterRule) -> tuple[bool, list[str]]:
    values = [str(v).strip() for v in rule.values if str(v).strip()]
    if not values:
        return False, []
    text_blob, exact_tokens = _extract_field_tokens(item, rule.field)
    if rule.match_mode == "single":
        matched = [
            v
            for v in values
            if v.lower() in exact_tokens
            or (rule.field == "city" and any(v.lower() in tok for tok in exact_tokens))
            or (rule.field == "any_text" and v.lower() in text_blob)
        ]
        return len(matched) > 0, matched
    if rule.match_mode == "multi_all":
        matched = [v for v in values if v.lower() in text_blob]
        return len(matched) == len(values), matched
    # default: multi_any
    matched = [v for v in values if v.lower() in text_blob]
    return len(matched) > 0, matched


@dataclass(frozen=True)
class _CompiledRule:
    label: str
    field: str
    match_mode: str
    action: str
    score: int
    val_pairs: tuple[tuple[str, str], ...]


class CompiledCustomFilter:
    """Pre-compiled custom screening evaluator for fast batch scoring over thousands of jobs."""

    def __init__(self, cfg: UserConfig) -> None:
        cf = cfg.preferences.custom_filter
        self.enabled: bool = bool(cf.enabled)
        self.mode: str = cf.mode
        self.base_score: int = int(cf.base_score or 0)
        self.min_display_score: int = int(cf.min_display_score or 0)

        compiled_rules: list[_CompiledRule] = []
        for idx, rule in enumerate(cf.rules):
            if not rule.enabled:
                continue
            pairs = tuple((str(v).strip(), str(v).strip().lower()) for v in rule.values if str(v).strip())
            if not pairs:
                continue
            compiled_rules.append(
                _CompiledRule(
                    label=(rule.name or "").strip() or f"规则{idx + 1}",
                    field=rule.field,
                    match_mode=rule.match_mode,
                    action=rule.action,
                    score=int(rule.score or 0),
                    val_pairs=pairs,
                )
            )
        self.active_rules: tuple[_CompiledRule, ...] = tuple(compiled_rules)
        self.skip_legacy_kw: bool = (self.mode == "override") and bool(self.active_rules)

        allowed_types = {normalize_job_type_filter(t) for t in cf.job_types if str(t).strip()}
        allowed_types.discard("all")
        self.allowed_types: frozenset[str] = frozenset(allowed_types)
        self.allowed_channels: frozenset[str] = frozenset(
            str(c).strip().lower() for c in cf.apply_channels if str(c).strip()
        )
        self.allowed_factcheck: frozenset[str] = frozenset(
            str(s).strip().lower() for s in cf.factcheck_statuses if str(s).strip()
        )
        allowed_sources = {str(s).strip().lower() for s in cf.sources if str(s).strip()}
        self.allowed_sources: frozenset[str] = frozenset(allowed_sources)
        self.allow_campus_site: bool = "campus_site" in allowed_sources

        self.city_scope: str = cf.city_scope
        self.city_tokens: tuple[str, ...] = (
            tuple(resolve_filter_city_tokens(cfg)) if self.city_scope != "all" else ()
        )

        if self.skip_legacy_kw:
            self.excluded_keywords: tuple[str, ...] = ()
            self.include_keywords: tuple[str, ...] = ()
        else:
            self.excluded_keywords = tuple(
                dict.fromkeys(str(k).strip().lower() for k in cf.excluded_keywords if str(k).strip())
            )
            self.include_keywords = tuple(
                str(k).strip().lower() for k in cf.include_keywords if str(k).strip()
            )

        self.needs_jd_text: bool = self.enabled and (
            any(r.field == "any_text" for r in self.active_rules)
            or bool(self.include_keywords)
        )

    def evaluate(self, item: dict[str, Any]) -> dict[str, Any]:
        """Evaluate one job/package against compiled rules with identical semantics to evaluate_custom_rules."""
        has_base_score = "score" in item and item.get("score") is not None
        raw_item_score = int(item.get("score") or 0) if has_base_score else None

        if not self.enabled:
            return {
                "passed": True,
                "custom_score": raw_item_score or 0,
                "effective_score": raw_item_score or 0,
                "hits": [],
                "reject_reason": "",
            }

        if self.allowed_types and (
            normalize_job_type_filter(str(item.get("job_type") or "")) not in self.allowed_types
        ):
            return {
                "passed": False,
                "custom_score": 0,
                "effective_score": 0,
                "hits": [],
                "reject_reason": f"job_type_excluded:{item.get('job_type', '')}",
            }

        if self.allowed_channels and (
            str(item.get("apply_channel") or "").strip().lower() not in self.allowed_channels
        ):
            return {
                "passed": False,
                "custom_score": 0,
                "effective_score": 0,
                "hits": [],
                "reject_reason": f"channel_excluded:{item.get('apply_channel', '')}",
            }

        if (
            self.allowed_factcheck
            and "factcheck_status" in item
            and str(item.get("factcheck_status") or "pass").strip().lower() not in self.allowed_factcheck
        ):
            return {
                "passed": False,
                "custom_score": 0,
                "effective_score": 0,
                "hits": [],
                "reject_reason": f"factcheck_excluded:{item.get('factcheck_status', '')}",
            }

        if self.allowed_sources:
            src_low = str(item.get("source") or "").strip().lower()
            if src_low not in self.allowed_sources and not (
                self.allow_campus_site and (src_low.startswith("campus_site") or src_low == "manual")
            ):
                return {
                    "passed": False,
                    "custom_score": 0,
                    "effective_score": 0,
                    "hits": [],
                    "reject_reason": f"source_excluded:{item.get('source', '')}",
                }

        cities_cache: list[str] | None = None
        if self.city_scope != "all" and self.city_tokens:
            cities_cache = _cities_list(item)
            city_blob = " ".join(cities_cache)
            if not any(tok in city_blob for tok in self.city_tokens) and not (
                self.city_scope == "allow_nationwide"
                and (not cities_cache or "全国" in city_blob or "不限" in city_blob)
            ):
                return {
                    "passed": False,
                    "custom_score": 0,
                    "effective_score": 0,
                    "hits": [],
                    "reject_reason": f"city_out_of_scope:{city_blob[:30]}",
                }

        if not self.skip_legacy_kw:
            title_low = str(item.get("title") or "").lower()
            if self.excluded_keywords and any(kw in title_low for kw in self.excluded_keywords):
                return {
                    "passed": False,
                    "custom_score": 0,
                    "effective_score": 0,
                    "hits": [],
                    "reject_reason": "excluded_keyword",
                }
            if self.include_keywords:
                joined_low = f"{item.get('company') or ''} {title_low} {item.get('jd_text') or ''}".lower()
                if not any(kw in joined_low for kw in self.include_keywords):
                    return {
                        "passed": False,
                        "custom_score": 0,
                        "effective_score": 0,
                        "hits": [],
                        "reject_reason": "missing_include_keyword",
                    }

        field_cache: dict[str, tuple[str, list[str]]] = {}

        def _get_field(field: str) -> tuple[str, list[str]]:
            nonlocal cities_cache
            cached = field_cache.get(field)
            if cached is not None:
                return cached
            if field == "title":
                t = str(item.get("title") or "").strip().lower()
                res = (t, [t] if t else [])
            elif field == "company":
                c = str(item.get("company") or "").strip().lower()
                res = (c, [c] if c else [])
            elif field == "city":
                if cities_cache is None:
                    cities_cache = _cities_list(item)
                if cities_cache:
                    res = (" ".join(cities_cache).lower(), [c.lower() for c in cities_cache])
                else:
                    t = str(item.get("title") or "").strip().lower()
                    res = (t, [t] if t else [])
            elif field == "job_type":
                jt = str(item.get("job_type") or "").strip()
                norm = normalize_job_type_filter(jt)
                toks = [t for t in {jt.lower(), norm.lower()} if t and t != "all"]
                res = (" ".join(toks), toks)
            elif field == "apply_channel":
                ch = str(item.get("apply_channel") or "").strip().lower()
                res = (ch, [ch] if ch else [])
            elif field == "source":
                src = str(item.get("source") or "").strip().lower()
                toks = [src] if src else []
                if src.startswith("campus_site") or src == "manual":
                    toks.append("campus_site")
                res = (" ".join(toks), toks)
            elif field == "factcheck_status":
                fc = str(item.get("factcheck_status") or "pass").strip().lower()
                res = (fc, [fc] if fc else [])
            else:
                if cities_cache is None:
                    cities_cache = _cities_list(item)
                joined = (
                    f"{str(item.get('company') or '').strip()} "
                    f"{str(item.get('title') or '').strip()} "
                    f"{' '.join(cities_cache)} "
                    f"{str(item.get('job_type') or '').strip()} "
                    f"{str(item.get('apply_channel') or '').strip()} "
                    f"{str(item.get('source') or '').strip()} "
                    f"{str(item.get('jd_text') or '').strip()}"
                ).lower()
                res = (joined, [joined])
            field_cache[field] = res
            return res

        score_delta = 0
        hits: list[dict[str, Any]] = []
        for rule in self.active_rules:
            text_blob, exact_tokens = _get_field(rule.field)
            if rule.match_mode == "single":
                matched_vals = [
                    orig
                    for orig, low in rule.val_pairs
                    if low in exact_tokens
                    or (rule.field == "city" and any(low in tok for tok in exact_tokens))
                    or (rule.field == "any_text" and low in text_blob)
                ]
                matched = len(matched_vals) > 0
            elif rule.match_mode == "multi_all":
                matched_vals = [orig for orig, low in rule.val_pairs if low in text_blob]
                matched = len(matched_vals) == len(rule.val_pairs)
            else:
                matched_vals = [orig for orig, low in rule.val_pairs if low in text_blob]
                matched = len(matched_vals) > 0

            if rule.action == "exclude":
                if matched:
                    return {
                        "passed": False,
                        "custom_score": 0,
                        "effective_score": 0,
                        "hits": [{"name": rule.label, "action": "exclude", "score_delta": 0, "matched": matched_vals}],
                        "reject_reason": f"excluded_rule:{rule.label}",
                    }
            elif rule.action == "require":
                if not matched:
                    return {
                        "passed": False,
                        "custom_score": 0,
                        "effective_score": 0,
                        "hits": [],
                        "reject_reason": f"missing_required_rule:{rule.label}",
                    }
                hits.append({"name": rule.label, "action": "require", "score_delta": 0, "matched": matched_vals})
            elif rule.action == "deduct":
                if matched:
                    delta = -rule.score
                    score_delta += delta
                    hits.append({"name": rule.label, "action": "deduct", "score_delta": delta, "matched": matched_vals})
            else:
                if matched:
                    delta = rule.score
                    score_delta += delta
                    hits.append({"name": rule.label, "action": "add", "score_delta": delta, "matched": matched_vals})

        custom_score = max(0, self.base_score + score_delta)
        if self.active_rules:
            if self.mode == "blend" and raw_item_score is not None:
                effective_score = max(0, raw_item_score + score_delta)
            else:
                effective_score = custom_score
        else:
            effective_score = raw_item_score if raw_item_score is not None else custom_score

        if effective_score < self.min_display_score:
            if not self.active_rules and raw_item_score is None:
                return {
                    "passed": True,
                    "custom_score": custom_score,
                    "effective_score": custom_score,
                    "hits": hits,
                    "reject_reason": "",
                }
            return {
                "passed": False,
                "custom_score": custom_score,
                "effective_score": effective_score,
                "hits": hits,
                "reject_reason": f"below_min_score:{effective_score}<{self.min_display_score}",
            }

        return {
            "passed": True,
            "custom_score": custom_score,
            "effective_score": effective_score,
            "hits": hits,
            "reject_reason": "",
        }


def compile_custom_filter(cfg: UserConfig) -> CompiledCustomFilter:
    """Compile UserConfig custom filter settings once for batch evaluation."""
    return CompiledCustomFilter(cfg)


def evaluate_custom_rules(item: dict[str, Any], cfg: UserConfig) -> dict[str, Any]:
    """Evaluate user-defined rules & global filter bounds cleanly for any job/package."""
    return CompiledCustomFilter(cfg).evaluate(item)


def matches_custom_filter(item: dict[str, Any], cfg: UserConfig) -> bool:
    """Return True if a review package or job record satisfies active global custom filters."""
    return bool(evaluate_custom_rules(item, cfg)["passed"])


def describe_custom_filter(cfg: UserConfig) -> str:
    """Return a concise human-readable summary of active global custom filters."""
    cf = cfg.preferences.custom_filter
    if not cf.enabled:
        return ""
    parts: list[str] = []
    active_rules = [r for r in cf.rules if r.enabled and [v for v in r.values if str(v).strip()]]
    if active_rules:
        mode_lbl = "接管算分" if cf.mode == "override" else "叠加微调"
        parts.append(f"{len(active_rules)}条自定义规则({mode_lbl})")
    if cf.min_display_score > 0:
        parts.append(f"≥{cf.min_display_score}分")
    if cf.job_types:
        parts.append("/".join(cf.job_types))
    scope_labels = {
        "primary_only": "仅首选城市",
        "primary_and_secondary": "首选+备选城市",
        "allow_nationwide": "含全国不限",
    }
    if cf.city_scope != "all":
        cities = resolve_filter_city_tokens(cfg)
        lbl = scope_labels.get(cf.city_scope, cf.city_scope)
        parts.append(f"{lbl}({','.join(cities[:3])}{'…' if len(cities) > 3 else ''})" if cities else lbl)
    if cf.apply_channels:
        ch_map = {"company_portal": "官网", "third_party": "直聊", "email": "邮箱"}
        parts.append("+".join(ch_map.get(c, c) for c in cf.apply_channels))
    if cf.sources:
        parts.append("来源:" + ",".join(cf.sources[:3]) + ("…" if len(cf.sources) > 3 else ""))
    if cf.include_keywords and not (cf.mode == "override" and active_rules):
        parts.append("必含:" + ",".join(cf.include_keywords[:2]))
    return " · ".join(parts) if parts else "全局自定义规则已开启"
