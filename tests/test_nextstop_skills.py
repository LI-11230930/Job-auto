"""Unit tests for NextStop 4-template resume renderer & safe CDP HR outreach engine."""

from __future__ import annotations

from pathlib import Path

from job_agent.db import Database
from job_agent.master import (
    MasterBullet,
    MasterEducation,
    MasterExperience,
    MasterProfile,
    SkillItem,
)
from job_agent.stage2.pdf_render import get_resume_templates, render_resume_html
from job_agent.stage4.hr_outreach import (
    _page_has_risk_signal,
    count_sent_today,
    detect_outreach_platform,
    list_outreach_candidates,
    log_outreach_attempt,
)


def _sample_profile() -> MasterProfile:
    return MasterProfile(
        version_tag="test-v1",
        education=MasterEducation(
            school="示例大学",
            college="信息工程学院",
            major="数据科学",
            degree="本科",
            graduation_year=2027,
            period="2023.09 - 2027.06",
            core_courses=["Python", "数据库", "财务分析"],
        ),
        certifications=["CET-6"],
        experiences=[
            MasterExperience(
                id="exp1",
                category="internship",
                organization="健诚会计师事务所",
                role="审计助理实习生",
                period="2025.07 - 2025.10",
                bullets=[
                    MasterBullet(id="b1", text="使用 Python 与 Excel 完成 120 份底稿核对，效率提升 40%。", tags=["审计", "Python"]),
                ],
            )
        ],
        skills=[SkillItem(name="Python / SQL / Excel", level="熟练", category="核心工具")],
    )


def test_all_four_resume_templates_have_guidance_and_render_distinct_css() -> None:
    templates = get_resume_templates()
    ids = [t["id"] for t in templates]
    assert ids == ["obsidian_column", "executive_classic", "banner_modern", "editorial_academic"]
    for t in templates:
        assert t["name"]
        assert t["best_for"]
        assert t["style_note"]

    profile = _sample_profile()
    tailored = {"summary": "测试摘要", "selected": [{"id": "b1", "rewritten": "使用 Python 完成 120 份底稿核对。"}]}
    job = {"company": "健诚会计师事务所", "title": "审计助理", "cities": ["济南"], "job_type": "校招"}

    htmls = {tid: render_resume_html(profile=profile, tailored=tailored, job=job, template_id=tid) for tid in ids}
    assert "/* Template: obsidian_column" in htmls["obsidian_column"]
    assert "/* Template: banner_modern" in htmls["banner_modern"]
    assert "/* Template: editorial_academic" in htmls["editorial_academic"]
    assert len(set(htmls.values())) == 4


def test_hr_outreach_platform_detection_dedup_and_risk_circuit_breaker(tmp_path: Path) -> None:
    assert detect_outreach_platform("https://www.zhipin.com/job_detail/abc.html") == "boss"
    assert detect_outreach_platform("https://jobs.zhaopin.com/CC12345.htm") == "zhilian"
    assert detect_outreach_platform("https://careers.company.com/apply/1") is None

    assert _page_has_risk_signal("请拖动滑块完成安全验证") == "安全验证"
    assert _page_has_risk_signal("今日沟通已达上限，明天再来") == "今日沟通已达上限"
    assert _page_has_risk_signal("欢迎沟通该岗位") is None

    db = Database(tmp_path / "outreach.db")
    db.init_schema()
    db.upsert_jobs(
        [
            {
                "dedup_hash": "hash_boss_001",
                "source": "boss",
                "source_job_id": "boss_001",
                "company": "山东健诚会计师事务所",
                "title": "审计助理",
                "cities": ["济南"],
                "job_type": "校招",
                "apply_channel": "boss",
                "apply_target": "https://www.zhipin.com/job_detail/boss_001.html",
                "url": "https://www.zhipin.com/job_detail/boss_001.html",
                "jd_text": "负责审计底稿整理与财务核查。",
            }
        ]
    )
    with db.connect() as conn:
        job_id = int(conn.execute("SELECT id FROM jobs LIMIT 1").fetchone()["id"])
        cur = conn.execute(
            "INSERT INTO applications (job_id, package_id, channel, mode, status, updated_at) VALUES (?, NULL, 'boss', 'assist', '待提交', '2026-12-04T00:00:00Z')",
            (job_id,),
        )
        app_id = int(cur.lastrowid)
        conn.commit()

    before = list_outreach_candidates(db, major="审计学", grad_year=2027, daily_cap=20)
    assert len(before["candidates"]) == 1
    assert before["candidates"][0]["platform"] == "boss"
    assert before["candidates"][0]["already_sent"] is False
    assert before["sent_today"] == 0

    log_outreach_attempt(
        db,
        application_id=app_id,
        job_id=job_id,
        platform="boss",
        company="山东健诚会计师事务所",
        title="审计助理",
        url="https://www.zhipin.com/job_detail/boss_001.html",
        greeting="您好，期待交流",
        resume_sent=True,
        status="sent",
    )

    assert count_sent_today(db) == 1
    after = list_outreach_candidates(db, daily_cap=20)
    assert after["candidates"][0]["already_sent"] is True
    assert after["remaining_today"] == 19


def test_resume_enhancement_skill_engine_provider_agnostic_and_csv_adapter(tmp_path: Path) -> None:
    from job_agent.llm.base import PromptAsset
    from job_agent.sources.campus_native import AutoLocalCsvAdapter
    from job_agent.stage2.resume_skill import (
        build_skill_enhanced_asset,
        compute_ats_coverage,
        extract_jd_ats_keywords,
        polish_single_bullet_with_skill,
        rank_skills_for_jd,
    )

    jd = "负责财务分析、审计底稿核查与合并报表编制，熟练使用 Python、SQL、用友 U8 与 Excel 数据透视表，有 CPA 优先。"
    kws = extract_jd_ats_keywords(jd, title="财务分析与审计管培生")
    assert "财务分析" in kws["must_have"] or "审计" in kws["must_have"]
    assert "Python" in kws["must_have"] or "Python" in kws["nice_to_have"]

    cov = compute_ats_coverage(kws, ["使用 Python 与 Excel 完成审计底稿核对"])
    assert 0 < cov["coverage_pct"] <= 100
    assert "CPA" in cov["missing_keywords"]

    skills = [
        SkillItem(name="PPT / Word 办公文档", level="熟练", category="通用"),
        SkillItem(name="Python / SQL / 用友 U8", level="熟练", category="专业工具"),
    ]
    ranked = rank_skills_for_jd(skills, jd, "财务分析")
    assert ranked[0].name.startswith("Python")

    base_asset = PromptAsset(
        task="resume_tailor",
        prompt_version="v1.0",
        recommended_model="any-model",
        temperature=0.1,
        system_instruction="Base system prompt.",
        response_schema={"type": "object"},
    )
    enhanced = build_skill_enhanced_asset(base_asset)
    assert "NextStop Resume Skill" in enhanced.system_instruction
    assert "+skill" in enhanced.prompt_version

    class _FakeHallucinatingLLM:
        def generate_json(self, *, asset, payload, model_override=None):
            return {"rewritten": "使用 Python 提升效率 999%，节省 500 万元。", "reason": "test"}

    guarded = polish_single_bullet_with_skill(
        _FakeHallucinatingLLM(),
        original_text="使用 Python 完成 120 份底稿核对。",
        current_text="使用 Python 完成 120 份底稿核对。",
        job={"company": "测试公司", "title": "审计助理", "jd_text": jd},
    )
    assert guarded["factcheck_passed"] is False
    assert guarded["rewritten"] == "使用 Python 完成 120 份底稿核对。"

    csv_file = tmp_path / "campus_sample.csv"
    csv_file.write_text(
        "公司名称,岗位名称,招聘类型,工作地点,投递链接,岗位职责\n"
        "山东健诚会计师事务所,审计助理,秋招,济南,https://example.com/1,负责审计底稿整理\n",
        encoding="utf-8-sig",
    )
    rows = list(AutoLocalCsvAdapter([csv_file]).fetch_jobs())
    assert len(rows) == 1
    assert rows[0]["company"] == "山东健诚会计师事务所"
    assert rows[0]["job_type"] == "校招"

