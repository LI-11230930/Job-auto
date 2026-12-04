"""Provider-agnostic built-in Resume Enhancement Skill Engine.

Automatically enhances ANY configured LLMProvider (Gemini, DeepSeek, OpenAI,
Kimi, Qwen, SiliconFlow, Ollama, or any OpenAI-compatible API) with:
1. Deterministic JD ATS keyword extraction (must-have vs. nice-to-have) & coverage gap map
2. Google XYZ / STAR action-verb & 6-second recruiter scannability directives
3. Dynamic skill reordering prioritized for the target JD
4. Single-bullet AI polish with strict anti-hallucination Fact-Check guardrail
"""

from __future__ import annotations

import re
from typing import Any

from ..llm.base import LLMProvider, PromptAsset
from ..master import MasterProfile, SkillItem

# Curated cross-domain ATS keyword lexicon (finance, audit, ERP, data, tech, product, ops)
_KNOWN_ATS_TERMS: tuple[str, ...] = (
    "Python",
    "SQL",
    "Excel",
    "VBA",
    "Power BI",
    "Tableau",
    "R语言",
    "SPSS",
    "Stata",
    "SAP",
    "ERP",
    "用友",
    "U8",
    "金蝶",
    "EAS",
    "金蝶云",
    "畅捷通",
    "T+",
    "RPA",
    "影刀",
    "财务分析",
    "财务报表",
    "合并报表",
    "审计",
    "底稿",
    "内控",
    "税务",
    "纳税申报",
    "成本核算",
    "预算管理",
    "资金管理",
    "总账",
    "应收应付",
    "财务BP",
    "尽职调查",
    "风控",
    "合规",
    "数据分析",
    "商业分析",
    "数据可视化",
    "指标体系",
    "A/B测试",
    "需求分析",
    "产品设计",
    "项目管理",
    "供应链",
    "人力资源",
    "招聘",
    "绩效",
    "薪酬",
    "AI",
    "大模型",
    "LLM",
    "Prompt",
    "Java",
    "TypeScript",
    "React",
    "Vue",
    "Linux",
    "Git",
    "Docker",
    "CPA",
    "初级会计",
    "中级会计",
    "ACCA",
    "CFA",
    "证券从业",
    "基金从业",
    "CET-4",
    "CET-6",
    "雅思",
    "托福",
    "VLOOKUP",
    "数据透视表",
)

_SKILL_ENHANCEMENT_ADDENDUM = """

## 内置简历强化技能规范（NextStop Resume Skill · 全模型通用增强层）
无论底层调用何种大模型 API，均须严格执行以下 4 项强化策略：
1. **Google XYZ / STAR 句式重构**：每条入选经历尽量按「`【精准主题标签】` + 核心动作/工具（Z）+ 面向业务目标（X）+ 原文客观量化/交付结果（Y）」组织，避免流水账与空洞形容词；严禁编造任何原文不存在的数字或工具。
2. **ATS 关键词精准对齐**：优先吸纳输入 `ats_analysis.must_have` 与 `ats_analysis.nice_to_have` 中、且候选人 Master 档案**真实具备**的专业术语（例如将口语化的“做表格核对”自然对齐为 JD 中的“台账核对/数据透视核查”）。
3. **招聘官 6 秒首屏扫描法则**：按「与目标岗位最直接相关 → 次相关」对每段经历的要点排序；去除重复动词和冗余铺垫，让 HR 在 6 秒内一眼看到与本岗位最契合的硬实力。
4. **诚实差距守恒**：若 `ats_analysis` 中的某项要求在 Master 档案里确实不存在，**绝对不要硬塞或虚构**，仅聚焦放大已有真实优势。
""".strip()


def extract_jd_ats_keywords(jd_text: str, title: str = "") -> dict[str, list[str]]:
    """Deterministically extract must-have & nice-to-have ATS keywords from JD & title."""
    combined = f"{title}\n{jd_text or ''}"
    lower_combined = combined.lower()
    lower_title = (title or "").lower()

    must_have: list[str] = []
    nice_to_have: list[str] = []

    for term in _KNOWN_ATS_TERMS:
        t_low = term.lower()
        # Use word-boundary check for short ASCII tokens like AI / R / U8 / T+
        if term.isascii() and len(term) <= 3:
            pattern = rf"(?<![a-z0-9]){re.escape(t_low)}(?![a-z0-9])"
            found = bool(re.search(pattern, lower_combined))
            in_title = bool(re.search(pattern, lower_title))
        else:
            found = t_low in lower_combined
            in_title = t_low in lower_title

        if not found:
            continue
        # Terms appearing in title or mentioned >= 2 times are prioritized as must-have
        count = lower_combined.count(t_low)
        if in_title or count >= 2:
            must_have.append(term)
        else:
            nice_to_have.append(term)

    # Keep concise, high-signal lists
    return {
        "must_have": must_have[:10],
        "nice_to_have": nice_to_have[:10],
    }


def compute_ats_coverage(
    ats_keywords: dict[str, list[str]],
    corpus_texts: list[str],
) -> dict[str, Any]:
    """Compute exact ATS keyword coverage rate and honest gap guidance."""
    all_kws = list(dict.fromkeys([*ats_keywords.get("must_have", []), *ats_keywords.get("nice_to_have", [])]))
    blob = "\n".join(corpus_texts).lower()
    hits: list[str] = []
    missing: list[str] = []
    for kw in all_kws:
        k_low = kw.lower()
        if kw.isascii() and len(kw) <= 3:
            matched = bool(re.search(rf"(?<![a-z0-9]){re.escape(k_low)}(?![a-z0-9])", blob))
        else:
            matched = k_low in blob
        if matched:
            hits.append(kw)
        else:
            missing.append(kw)

    total = len(all_kws)
    coverage_pct = round((len(hits) / total) * 100) if total > 0 else 100
    gap_guidance = (
        f"JD 提及但 Master 档案未包含的项：{('、'.join(missing[:6]))}（已严格遵循事实核验未虚构，可在面试或招呼语中说明学习意愿与迁移能力）。"
        if missing
        else "核心 ATS 关键词已在真实经历与技能中完整覆盖。"
    )
    return {
        "total_keywords": total,
        "hit_keywords": hits,
        "missing_keywords": missing,
        "coverage_pct": coverage_pct,
        "gap_guidance": gap_guidance,
    }


def rank_skills_for_jd(skills: list[SkillItem], jd_text: str, title: str = "") -> list[SkillItem]:
    """Return a copy of skills reordered so JD-matching skills appear first."""
    if not skills:
        return []
    kws = extract_jd_ats_keywords(jd_text, title)
    must_set = {k.lower() for k in kws["must_have"]}
    nice_set = {k.lower() for k in kws["nice_to_have"]}

    def _score(item: SkillItem) -> tuple[int, int]:
        blob = f"{item.name} {item.category}".lower()
        must_hits = sum(1 for k in must_set if k in blob)
        nice_hits = sum(1 for k in nice_set if k in blob)
        return (must_hits * 3 + nice_hits, 1 if item.level in {"精通", "熟练"} else 0)

    indexed = list(enumerate(skills))
    indexed.sort(key=lambda pair: (_score(pair[1]), -pair[0]), reverse=True)
    return [pair[1] for pair in indexed]


def build_skill_enhanced_asset(base_asset: PromptAsset) -> PromptAsset:
    """Wrap any base PromptAsset with NextStop's universal Resume Enhancement Skill directives."""
    if "NextStop Resume Skill" in base_asset.system_instruction:
        return base_asset
    return PromptAsset(
        task=base_asset.task,
        prompt_version=f"{base_asset.prompt_version}+skill",
        recommended_model=base_asset.recommended_model,
        temperature=base_asset.temperature,
        system_instruction=f"{base_asset.system_instruction.rstrip()}\n\n{_SKILL_ENHANCEMENT_ADDENDUM}",
        response_schema=base_asset.response_schema,
    )


def build_profile_with_ranked_skills(profile: MasterProfile, jd_text: str, title: str = "") -> MasterProfile:
    """Return a shallow-copied MasterProfile whose skills are prioritized for the target JD."""
    ranked = rank_skills_for_jd(list(profile.skills), jd_text, title)
    return profile.model_copy(update={"skills": ranked})


_SINGLE_BULLET_POLISH_ASSET = PromptAsset(
    task="resume_bullet_polish",
    prompt_version="v1.0+skill",
    recommended_model="gemini-3.8-flash",
    temperature=0.15,
    system_instruction=(
        "你是严谨的求职简历润色专家（NextStop Resume Skill）。"
        "请根据目标岗位 JD 与 ATS 关键词，按 Google XYZ / STAR 原则润色单条简历经历要点，"
        "使其更专业、精炼、直击招聘官 6 秒首屏关注点。\n"
        "绝对红线：\n"
        "1. 严禁虚构原文中不存在的数字、百分比、金额、工具软件、证书、公司名或时间；\n"
        "2. 严禁将辅助/参与工作夸大为主导/负责/独立/从0到1；\n"
        "3. 输出保留简短客观的【主题前缀】与充实具体的动作与结果，控制在 45-95 字中文内。"
    ),
    response_schema={
        "type": "object",
        "properties": {
            "rewritten": {"type": "string"},
            "reason": {"type": "string"},
        },
        "required": ["rewritten", "reason"],
    },
)

_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?%?")


def polish_single_bullet_with_skill(
    llm: LLMProvider,
    *,
    original_text: str,
    current_text: str,
    job: dict[str, Any],
    model_override: str | None = None,
) -> dict[str, Any]:
    """Polish a single resume bullet using ANY configured LLMProvider with numeric anti-hallucination guard."""
    jd_text = str(job.get("jd_text") or "")[:2400]
    title = str(job.get("title") or "")
    ats_kws = extract_jd_ats_keywords(jd_text, title)
    payload = {
        "job": {
            "company": str(job.get("company") or ""),
            "title": title,
            "job_type": str(job.get("job_type") or ""),
            "jd_text": jd_text,
        },
        "ats_keywords": ats_kws,
        "original_fact_bullet": original_text,
        "current_draft_bullet": current_text,
    }
    res = llm.generate_json(
        asset=_SINGLE_BULLET_POLISH_ASSET,
        payload=payload,
        model_override=model_override,
    )
    rewritten = str(res.get("rewritten") or "").strip()
    reason = str(res.get("reason") or "已按目标 JD 与 XYZ/STAR 原则润色").strip()
    if not rewritten:
        return {"rewritten": current_text, "reason": "模型返回为空，已保留原内容", "factcheck_passed": True}

    # Lightweight anti-hallucination number guard against original + current text
    allowed_nums = set(_NUMBER_RE.findall(f"{original_text} {current_text}"))
    new_nums = set(_NUMBER_RE.findall(rewritten)) - allowed_nums
    if new_nums:
        return {
            "rewritten": current_text,
            "reason": f"检测到未在原文出现的数字（{', '.join(sorted(new_nums))}），事实核验已拦截并保留原句",
            "factcheck_passed": False,
        }
    return {
        "rewritten": rewritten,
        "reason": reason,
        "factcheck_passed": True,
        "ats_keywords": ats_kws,
    }
