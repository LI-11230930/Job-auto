"""Built-in sanitized guest demo dataset seeder (zero API key required)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from .db import Database


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for cand in (
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\arial.ttf",
    ):
        if Path(cand).is_file():
            try:
                return ImageFont.truetype(cand, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _render_demo_pdf(
    pdf_path: Path,
    *,
    company: str,
    job_title: str,
    track: str,
    score: int,
    highlights: list[str],
) -> None:
    """Render a crisp single-page A4 sample resume PDF cleanly via Pillow (no browser overhead)."""
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    w, h = 1240, 1754  # 150 DPI A4
    img = Image.new("RGB", (w, h), "#FFFFFF")
    draw = ImageDraw.Draw(img)

    # Top Charcoal-Gold executive stripe aligned with the desktop workbench
    draw.rectangle([0, 0, w, 18], fill="#18181B")
    draw.rectangle([0, 18, w, 24], fill="#D97706")

    f_h1 = _load_font(42)
    f_sec = _load_font(24)
    f_body = _load_font(20)
    f_small = _load_font(17)

    y = 66
    draw.text((78, y), "张三（示例简历档案）", fill="#111827", font=f_h1)
    draw.rounded_rectangle([820, y + 6, 1162, y + 52], radius=10, fill="#FFFBEB", outline="#F59E0B", width=2)
    draw.text((838, y + 14), f"定制目标：{track} · 匹配 {score}", fill="#B45309", font=f_small)
    y += 66
    draw.text(
        (78, y),
        f"求职意向：{company} - {job_title}   |   demo@example.com   |   北京 / 上海",
        fill="#4B5563",
        font=f_small,
    )
    y += 46
    draw.line([(78, y), (1162, y)], fill="#E5E7EB", width=3)

    def _wrap_line(text: str, font_obj: Any, max_width: int = 1040) -> list[str]:
        out: list[str] = []
        buf = ""
        for ch in text:
            cand = buf + ch
            if draw.textlength(cand, font=font_obj) > max_width and buf:
                out.append(buf)
                buf = ch
            else:
                buf = cand
        if buf:
            out.append(buf)
        return out

    def section(title: str, lines: list[str], cur_y: int) -> int:
        cur_y += 26
        draw.rectangle([78, cur_y + 4, 86, cur_y + 30], fill="#18181B")
        draw.text((98, cur_y), title, fill="#111827", font=f_sec)
        cur_y += 42
        for ln in lines:
            wrapped = _wrap_line(f"• {ln}", f_body, max_width=1050)
            for idx, part in enumerate(wrapped):
                x_pos = 92 if idx == 0 else 110
                draw.text((x_pos, cur_y), part, fill="#1F2937", font=f_body)
                cur_y += 30
            cur_y += 4
        return cur_y

    y = section(
        "教育背景  Education",
        [
            "北京大学  |  信息管理与信息系统（本科 · 示例档案）  |  主修数据结构、统计学、管理信息系统、商业分析",
            "事实核验说明：所有技能、经历与指标均严格按本机 Master 档案生成，严禁虚构",
            "常用工具：Python（Pandas / SQL）、Excel 高级数据透视与可视化看板、Tableau",
        ],
        y,
    )
    y = section("针对该岗位的 AI 重排要点  Tailored Highlights", highlights, y)
    y = section(
        "实习与项目经历  Selected Experience",
        [
            "星河数据研究小组（项目助理）：搭建多维度用户留存分析报表，清洗 50,000+ 行日志数据，输出周度洞察。",
            "校园跨学科创新实践（运营负责人）：策划并复盘 3 场线上产品调研活动，问卷有效回收率提升 45%。",
            "自动化数据看板实践：利用 Python 与 SQL 自动汇总业务指标异常，周报整理耗时缩短 70%。",
        ],
        y,
    )
    y = section(
        "网申自检说明  Local-First Fact Check",
        [
            "本 PDF 由内置示例演示模块在本地生成（零第三方统计，所有事实条目 100% 源自示例主档案）。",
            "点击右侧「通过并加入投递队列」后，可在投递追踪看板中切换列表 / 四列看板 / 月度日历查看完整流转。",
        ],
        y,
    )

    draw.text((78, h - 64), "Job-auto 独立桌面求职助手 · 炭墨金融金实务版示例演示页", fill="#9CA3AF", font=f_small)
    img.save(str(pdf_path), "PDF", resolution=150.0)


def seed_demo_workspace(db: Database, *, output_root: Path) -> dict[str, Any]:
    """Populate clean sample master profile, 3 curated jobs, PDFs, and welcome notifications."""
    db.init_schema()
    existing = db.list_packages_for_review(
        decision_filter="all",
        job_type_filter="all",
        min_score=0,
        limit=50,
    )
    if any(str(p.get("source") or "") == "demo_sample" for p in existing):
        return {
            "status": "already_seeded",
            "packages_count": len(existing),
            "message": "工作区已包含示例体验数据，无需重复载入。",
        }

    from .master import (
        MasterBullet,
        MasterEducation,
        MasterExperience,
        MasterProfile,
        QABank,
        QABankItem,
        SkillItem,
    )

    demo_profile_obj = MasterProfile(
        version_tag="v1.0-demo",
        education=MasterEducation(
            school="北京大学",
            college="信息管理系（示例）",
            major="信息管理与信息系统",
            degree="本科",
            period="2022.09 - 2026.06",
            graduation_year=2026,
        ),
        certifications=[],
        skills=[
            SkillItem(category="数据分析", name="Python", level="熟练"),
            SkillItem(category="数据分析", name="SQL", level="熟练"),
            SkillItem(category="办公软件", name="Excel", level="熟练"),
            SkillItem(category="可视化", name="Tableau", level="掌握"),
        ],
        experiences=[
            MasterExperience(
                id="demo_exp_1",
                category="training",
                organization="星河数据研究小组（示例）",
                role="数据分析实习助理",
                period="2025.07 - 2025.09",
                bullets=[
                    MasterBullet(
                        id="demo-b1",
                        text="参与业务指标体系梳理与周度漏斗看板搭建，发现并定位 4 处转化异常节点",
                        tags=["数据分析", "漏斗分析"],
                        facts=["4处转化异常节点"],
                    ),
                    MasterBullet(
                        id="demo-b2",
                        text="使用 SQL 与 Excel 数据透视表对 50,000+ 条业务日志做分层归因，报表整理效率提升 60%",
                        tags=["SQL", "Excel"],
                        facts=["50,000+条", "60%"],
                    ),
                ],
            ),
            MasterExperience(
                id="demo_exp_2",
                category="project",
                organization="Python 自动化数据看板实践（示例）",
                role="项目负责人",
                period="2025.03 - 2025.06",
                bullets=[
                    MasterBullet(
                        id="demo-b3",
                        text="基于 Pandas 搭建多维运营数据异常预警脚本，将人工复核时长从 3 小时压缩至 20 分钟",
                        tags=["Python", "自动化"],
                        facts=["3小时", "20分钟"],
                    ),
                    MasterBullet(
                        id="demo-b4",
                        text="协同产品与研发同学完成需求文档拆解、上线验收与核心指标复盘",
                        tags=["项目管理", "跨部门协作"],
                        facts=[],
                    ),
                ],
            ),
        ],
        proper_nouns_whitelist=["北京大学", "信息管理与信息系统", "Python", "SQL", "Excel", "Tableau"],
    )
    demo_qa_obj = QABank(
        version_tag="v1.0-demo",
        items=[
            QABankItem(
                id="demo_qa_1",
                question="为什么申请数据分析/产品运营方向？（示例）",
                category="motivation",
                draft_answer="具备扎实的数据分析实操经验与 Python/SQL 报表自动化能力。",
                evidence_ids=["demo-b1", "demo-b3"],
            )
        ],
    )
    master_id = db.upsert_master_version(
        version_tag="v1.0-demo",
        profile_json=demo_profile_obj.model_dump_json(),
        qa_bank_json=demo_qa_obj.model_dump_json(),
    )

    demo_jobs = [
        {
            "source": "demo_sample",
            "source_job_id": "demo-001",
            "company": "星河科技集团（示例企业）",
            "title": "综合管理管培生（校招）",
            "cities": ["北京", "上海"],
            "job_type": "校招",
            "jd_text": "【示例岗位】负责业务运营数据分析、跨部门项目推进与管理报表自动化，专业不限，本科及以上应届毕业生，熟悉 Excel、SQL 与 Python。",
            "url": "https://example.com/demo/mt-general",
            "apply_channel": "company_portal",
            "apply_target": "https://example.com/demo/mt-general",
            "deadline": "2026-11-28",
            "industry": "互联网/科技",
            "status": "active",
            "dedup_hash": "demo-hash-001",
            "priority_rank": 1,
            "score": 94,
            "reasons": [
                {"dimension": "背景匹配", "score": 29, "evidence": "信息管理本科背景与数据+管理复合定位高度契合"},
                {"dimension": "城市匹配", "score": 25, "evidence": "首选城市北京/上海直达"},
                {"dimension": "经历匹配", "score": 15, "evidence": "业务漏斗分析与跨部门协作经历高度吻合"},
            ],
            "gaps": ["建议在网申开放题中补充业务场景复盘细节，全部指标严格基于原档案"],
            "highlights": [
                "【匹配强项】具备 50,000+ 条业务日志分层归因与周度漏斗分析实操经验",
                "【效率增益】掌握 Python / SQL / Excel 自动化脚本，可快速搭建运营预警看板",
                "【事实约束】如实呈现原档案经历与北京/上海意向，零虚构指标",
            ],
            "greeting": "您好！我是北京大学本科应届生张三（示例），具备业务漏斗分析与 Python/SQL 自动化实战经验，非常希望申请贵司综合管理管培生岗位。",
        },
        {
            "source": "demo_sample",
            "source_job_id": "demo-002",
            "company": "启航数据科技（示例）",
            "title": "商业数据分析助理（校招直通）",
            "cities": ["深圳", "杭州"],
            "job_type": "校招",
            "jd_text": "【示例岗位】协助完成业务核心指标拆解、用户留存分析及可视化报表开发，熟练使用 SQL、Excel 与 Tableau。",
            "url": "https://example.com/demo/bi-analyst",
            "apply_channel": "email",
            "apply_target": "hr-demo@example.com",
            "deadline": "2026-12-05",
            "industry": "数据服务/SaaS",
            "status": "active",
            "dedup_hash": "demo-hash-002",
            "priority_rank": 2,
            "score": 91,
            "reasons": [
                {"dimension": "经历匹配", "score": 15, "evidence": "具备完整指标看板与异常归因分析实践"},
                {"dimension": "城市匹配", "score": 22, "evidence": "深圳/杭州目标区域覆盖"},
            ],
            "gaps": [],
            "highlights": [
                "【指标分析经验】曾定位 4 处核心转化异常节点，输出可执行优化方案",
                "【数据处理力】能用 SQL 与 Excel 透视表高效清洗大批量日志数据",
                "【沟通协作】具备跨部门需求拆解与上线指标复盘经验",
            ],
            "greeting": "您好，看到贵团队正在招聘商业数据分析助理，我有指标看板搭建与 SQL/Python 归因分析实践经验，已随信附上一页式定制简历请查阅。",
        },
        {
            "source": "demo_sample",
            "source_job_id": "demo-003",
            "company": "远景智联科技（示例）",
            "title": "运营数据分析实习生（可转正）",
            "cities": ["广州", "成都"],
            "job_type": "实习",
            "jd_text": "【示例岗位】协助完成月度经营报表自动化、业务异常监控及 Python/SQL 数据清洗，每周出勤 4 天以上。",
            "url": "https://example.com/demo/ops-data-intern",
            "apply_channel": "third_party",
            "apply_target": "https://example.com/demo/ops-data-intern",
            "deadline": "2026-11-22",
            "industry": "软件/云计算",
            "status": "active",
            "dedup_hash": "demo-hash-003",
            "priority_rank": 1,
            "score": 88,
            "reasons": [
                {"dimension": "技能匹配", "score": 15, "evidence": "Python Pandas 自动化脚本与数据分析背景双匹配"},
                {"dimension": "成长空间", "score": 18, "evidence": "实习可转正，技术+业务复合赛道"},
            ],
            "gaps": ["注意确认学期课程与每周 4 天到岗时间协调"],
            "highlights": [
                "【复合背景】信息管理与数据分析背景 + Python Pandas 自动化实战，能直接接手报表清洗",
                "【可量化成果】曾将周期性异常指标统计耗时从 3 小时压至 20 分钟",
                "【即刻衔接】熟悉 SQL 与看板结构，一周内即可投入实习支持",
            ],
            "greeting": "您好！我具备数据分析背景及 Python/SQL 报表自动化实战经验，一周内可到岗支持贵司运营数据分析实习。",
        },
    ]

    db.upsert_jobs(demo_jobs)
    created_pkgs = 0
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, company, title, job_type FROM jobs WHERE source = 'demo_sample' ORDER BY id ASC"
        ).fetchall()
    row_by_company = {str(r["company"]): r for r in rows}

    for item in demo_jobs:
        r = row_by_company.get(item["company"])
        if not r:
            continue
        job_id = int(r["id"])
        match_id = db.insert_match(
            job_id=job_id,
            master_version_id=master_id,
            rule_pass=True,
            score=item["score"],
            reasons=item["reasons"],
            gaps=item["gaps"],
            strategy={"focus_tags": [item["industry"]]},
            model="demo-sandbox",
            prompt_version="demo-v1",
        )
        pkg_dir = output_root / "packages" / f"demo_{job_id}"
        pkg_dir.mkdir(parents=True, exist_ok=True)
        pdf_path = pkg_dir / "resume.pdf"
        diff_path = pkg_dir / "diff.md"
        _render_demo_pdf(
            pdf_path,
            company=item["company"],
            job_title=item["title"],
            track=item["job_type"],
            score=item["score"],
            highlights=item["highlights"],
        )
        diff_path.write_text(
            "# 定制简历微调说明（示例模式）\n\n"
            f"- 目标企业：{item['company']}\n"
            f"- 目标岗位：{item['title']}\n"
            "- 事实核验结果：pass（全部要点命中示范主档案 `v1.0-demo`）\n"
            "- 重点前置经历：\n" + "\n".join(f"  - {h}" for h in item["highlights"]),
            encoding="utf-8",
        )
        db.insert_package(
            job_id=job_id,
            match_id=match_id,
            master_version_id=master_id,
            resume_pdf_path=str(pdf_path),
            diff_md_path=str(diff_path),
            qa={
                "最快到岗时间": "一周内到岗，可连续实习 3–6 个月",
                "为何适合该岗位": item["highlights"][0],
            },
            greeting=item["greeting"],
            retry_count=0,
            factcheck_status="pass",
        )
        created_pkgs += 1

    db.add_notification(
        title="示例模式已就绪：新增 3 个高匹配示范岗位",
        body="无需提前配置任何 API Key，现在即可在左侧挑选岗位、审阅右侧定制 PDF、体验通过加入看板和 Ctrl+K 快捷命令。",
        category="system",
        level="info",
        action_tab="detail",
    )
    db.add_notification(
        title="隐私保护提示：100% 本地优先，零第三方统计",
        body="当前所有示例简历、PDF 与投递队列只存放在您本机 local/data 目录中；云端加密中转保持解耦预留接口。",
        category="privacy",
        level="info",
        action_tab="settings",
    )

    return {
        "status": "ok",
        "packages_created": created_pkgs,
        "master_version": "v1.0-demo",
        "message": f"已载入 {created_pkgs} 份完整示范岗位与定制单页简历 PDF，立即开始体验！",
    }
