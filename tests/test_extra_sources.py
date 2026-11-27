"""Tests for NCSS, Zhaopin SSR, Shixiseng SSR, HTML snapshot import, and assisted browser normalizer."""

from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

from job_agent.db import Database
from job_agent.sources.assisted_browser import normalize_dom_rows
from job_agent.sources.html_import import extract_jobs_from_snapshot, import_snapshot_path
from job_agent.sources.ncss import parse_ncss_payload
from job_agent.sources.shixiseng import (
    decode_shixiseng_woff_cmap,
    parse_shixiseng_detail_html,
    parse_shixiseng_html,
)
from job_agent.sources.zhaopin_public import parse_zhaopin_html


def test_parse_ncss_payload_extracts_campus_and_intern() -> None:
    payload = {
        "flag": True,
        "data": {
            "list": [
                {
                    "jobId": "JOB123",
                    "jobName": "财务管理岗",
                    "recName": "中铁三局集团有限公司",
                    "areaCodeName": "浙江",
                    "recruitType": "0",
                    "degreeName": "本科及以上",
                    "major": "会计学,财务管理",
                    "lowMonthPay": 6.0,
                    "highMonthPay": 8.0,
                    "recProperty": "国有企业",
                    "recScale": "5000以上",
                    "publishDate": 1794495600000,
                },
                {
                    "jobId": "JOB456",
                    "jobName": "审计实习生",
                    "recName": "北京某咨询事务所",
                    "areaCodeName": "北京",
                    "recruitType": "1",
                    "sourcesType": "0",
                    "sourcesNameCh": "智联招聘",
                },
                {
                    "jobId": "JOB789",
                    "jobName": "财务管培生",
                    "recName": "某受限国企",
                    "areaCodeName": "北京",
                    "recruitType": "0",
                    "sourcesType": "12",
                    "sourcesNameCh": "中南大学",
                },
                {
                    "jobId": "JOB999",
                    "jobName": "会计专员",
                    "recName": "绵阳某科技企业",
                    "areaCodeName": "绵阳",
                    "recruitType": "0",
                    "sourcesType": "12",
                    "sourcesNameCh": "示范大学",
                },
            ]
        },
    }
    jobs = parse_ncss_payload(payload, fallback_city="北京", allowed_schools=("示范大学",))
    assert len(jobs) == 3
    assert [j["source_job_id"] for j in jobs] == ["JOB123", "JOB456", "JOB999"]
    assert jobs[0]["source"] == "ncss"
    assert jobs[0]["job_type"] == "校招"
    assert jobs[0]["cities"] == ["北京", "浙江"]
    assert jobs[0]["url"] == "https://www.ncss.cn/student/jobs/JOB123/detail.html"
    assert jobs[0]["apply_channel"] == "third_party"
    assert jobs[1]["job_type"] == "实习"
    assert jobs[2]["company"] == "绵阳某科技企业"

    # Also verify opt-out preserves all entries when explicitly requested.
    all_jobs = parse_ncss_payload(payload, fallback_city="北京", exclude_restricted_campus=False)
    assert len(all_jobs) == 4


def test_parse_zhaopin_html_filters_social_and_detects_gate() -> None:
    state = {
        "positionList": [
            {
                "name": "财务管培生（27届）",
                "companyName": "海信集团",
                "workCity": "青岛",
                "cityDistrict": "崂山",
                "workingExp": "经验不限",
                "education": "本科",
                "salary60": "8000-12000元",
                "positionURL": "https://www.zhaopin.com/jobdetail/ZP1.htm",
                "skillLabel": [{"value": "上市公司"}],
            },
            {
                "name": "资深财务经理",
                "companyName": "某公司",
                "workCity": "北京",
                "workingExp": "5-10年",
                "positionURL": "https://www.zhaopin.com/jobdetail/ZP2.htm",
            },
        ]
    }
    html_ok = f"<html><script>window.__INITIAL_STATE__={json.dumps(state, ensure_ascii=False)};</script></html>"
    jobs, gated = parse_zhaopin_html(html_ok, exclude_social=True)
    assert gated is False
    assert len(jobs) == 1
    assert jobs[0]["company"] == "海信集团"
    assert jobs[0]["job_type"] == "校招"
    assert jobs[0]["cities"] == ["青岛"]

    gated_jobs, gated_flag = parse_zhaopin_html(
        "<html><body>请完成滑动验证</body></html>",
        final_url="https://passport.zhaopin.com/login",
    )
    assert gated_jobs == []
    assert gated_flag is True


def test_parse_shixiseng_html_cleans_pua_icons() -> None:
    sample_html = """
    <div data-intern-id="inn_abc123" class="intern-item">
      <a href="https://www.shixiseng.com/intern/inn_abc123" class="title ellipsis font">财&#x52a1;\ue001实习生</a>
      <a title="华东建投集团" href="javascript:;" class="title ellipsis">华东建投集团</a>
      <span class="city ellipsis">北京</span>
    </div>
    """
    jobs = parse_shixiseng_html(sample_html)
    assert len(jobs) == 1
    assert jobs[0]["title"] == "财务实习生"
    assert jobs[0]["company"] == "华东建投集团"
    assert jobs[0]["cities"] == ["北京"]
    assert jobs[0]["job_type"] == "实习"


def _build_synthetic_woff(pua_to_unicode: dict[int, int]) -> bytes:
    """Build a minimal valid WOFF font with post v2.0 + cmap Format 4 for offline testing."""
    sorted_pairs = sorted(pua_to_unicode.items())
    # Glyph 0 = .notdef, Glyphs 1..N = custom uniXXXX names
    num_glyphs = 1 + len(sorted_pairs)
    name_indices = [0] + [258 + i for i in range(len(sorted_pairs))]
    extra_bytes = bytearray()
    for _, real_cp in sorted_pairs:
        gname = f"uni{real_cp:04X}".encode("ascii")
        extra_bytes.append(len(gname))
        extra_bytes.extend(gname)
    post = bytearray(32)
    struct.pack_into(">HH", post, 0, 2, 0)
    post.extend(struct.pack(f">H{num_glyphs}H", num_glyphs, *name_indices))
    post.extend(extra_bytes)

    # cmap Format 4 with 1 segment per codepoint + 0xFFFF terminator
    seg_count = len(sorted_pairs) + 1
    end_codes = [pua for pua, _ in sorted_pairs] + [0xFFFF]
    start_codes = [pua for pua, _ in sorted_pairs] + [0xFFFF]
    id_deltas = [((i + 1) - pua) & 0xFFFF for i, (pua, _) in enumerate(sorted_pairs)] + [1]
    id_range_offsets = [0] * seg_count
    sub = bytearray()
    sub.extend(struct.pack(">HHHHHHH", 4, 16 + 8 * seg_count, 0, seg_count * 2, 2, 0, 0))
    sub.extend(struct.pack(f">{seg_count}H", *end_codes))
    sub.extend(struct.pack(">H", 0))
    sub.extend(struct.pack(f">{seg_count}H", *start_codes))
    sub.extend(struct.pack(f">{seg_count}H", *id_deltas))
    sub.extend(struct.pack(f">{seg_count}H", *id_range_offsets))
    cmap = struct.pack(">HH", 0, 1) + struct.pack(">HHI", 3, 1, 12) + bytes(sub)

    tables = [("cmap", bytes(cmap)), ("post", bytes(post))]
    dir_end = 44 + 20 * len(tables)
    body = bytearray()
    entries = bytearray()
    for tag, tbl in tables:
        comp = zlib.compress(tbl)
        use = comp if len(comp) < len(tbl) else tbl
        off = dir_end + len(body)
        entries.extend(struct.pack(">4sIIII", tag.encode("ascii"), off, len(use), len(tbl), 0))
        body.extend(use)
        while len(body) % 4:
            body.append(0)
    total_len = dir_end + len(body)
    hdr = struct.pack(">4sIIH", b"wOFF", 0x00010000, total_len, len(tables)) + bytes(30)
    return hdr + bytes(entries) + bytes(body)


def test_shixiseng_woff_decode_detail_parse_and_db_title_repair(tmp_path: Path) -> None:
    woff_bytes = _build_synthetic_woff(
        {
            0xED6A: ord("财"),
            0xED2F: ord("生"),
            0xE14E: ord("8"),
            0xE208: ord("0"),
            0xF6E8: ord("1"),
            0xEB48: ord("2"),
            0xEA60: ord("5"),
            0xE204: ord("3"),
        }
    )
    fmap = decode_shixiseng_woff_cmap(woff_bytes)
    assert fmap[0xED6A] == "财"
    assert fmap[0xED2F] == "生"

    card_html = """
    <div data-intern-id="inn_pskk7vymu5yv" class="intern-wrap">
      <div class="f-l intern-detail__job">
        <p>
          <a href="https://www.shixiseng.com/intern/inn_pskk7vymu5yv?pcm=pc_SearchList" class="title ellipsis font">&#xed6a务实习&#xed2f</a>
          <span class="day font">&#xe14e&#xe208-&#xf6e8&#xeb48&#xe208/天</span>
        </p>
        <p class="tip"><span class="city ellipsis">成都</span><span class="font">&#xea60天/周</span><span class="font">&#xe204个月</span></p>
      </div>
      <div class="f-r intern-detail__company">
        <p><a title="赛拉诺" href="javascript:;" class="title ellipsis">赛拉诺</a></p>
        <p class="tip"><span class="ellipsis">医疗/健康</span>/<span class="font">&#xea60&#xe208-&#xf6e8&#xea60&#xe208人</span></p>
      </div>
      <div class="clearfix advantage-wrap tip"><span class="intern-label">零基础实习</span></div>
    </div>
    """
    jobs = parse_shixiseng_html(card_html, font_map=fmap)
    assert len(jobs) == 1
    assert jobs[0]["title"] == "财务实习生"
    assert jobs[0]["company"] == "赛拉诺"
    assert jobs[0]["cities"] == ["成都"]
    assert "80-120/天" in jobs[0]["jd_text"]
    assert "5天/周" in jobs[0]["jd_text"]
    assert jobs[0]["industry"] == "医疗/健康"

    detail_html = """
    <html><head><title>财务实习生实习招聘-赛拉诺实习生招聘-实习僧</title></head><body>
      <div class="new_job_name"><span>财务实习生</span></div>
      <a class="com-name">赛拉诺</a>
      <span class="job_money">80-120/天</span>
      <span class="job_position">成都</span>
      <span class="job_academic">大专</span>
      <span class="job_week">5天／周</span>
      <span class="job_time">实习3个月</span>
      <div class="job_good">零基础实习</div>
      <div class="job_detail">岗位职责：1.财务凭证装订<br/>任职资格：财务、会计相关专业，五险一金</div>
    </body></html>
    """
    detail = parse_shixiseng_detail_html(detail_html, url="https://www.shixiseng.com/intern/inn_pskk7vymu5yv")
    assert detail["title"] == "财务实习生"
    assert detail["company"] == "赛拉诺"
    assert detail["cities"] == ["成都"]
    assert "大专" in detail["jd_text"]
    assert "五险一金" in detail["jd_text"]

    # Database.upsert_jobs repairs previously mangled title ("务实习" -> "财务实习生") on exact URL match
    db = Database(tmp_path / "sxs.db")
    db.init_schema()
    mangled = dict(jobs[0])
    mangled["title"] = "务实习"
    mangled["jd_text"] = "【来源平台】实习僧\n【城市】成都"
    mangled["dedup_hash"] = "old_mangled_hash"
    db.upsert_jobs([mangled])
    res = db.upsert_jobs([jobs[0]])
    assert res["updated"] == 1
    with db.connect() as conn:
        row = conn.execute("SELECT title, jd_text FROM jobs WHERE source_job_id='inn_pskk7vymu5yv'").fetchone()
    assert row["title"] == "财务实习生"
    assert "80-120/天" in row["jd_text"]


def test_extract_snapshots_for_zhipin_51job_and_iguopin(tmp_path: Path) -> None:
    zhipin_html = """
    <ul class="job-list-box">
      <li class="job-card-wrapper">
        <a href="/job_detail/zp_001.html"><span class="job-name">会计实习生</span></a>
        <span class="salary">3-4K</span>
        <span class="job-area">北京·海淀区</span>
        <h3 class="company-name"><a href="/gongsi/1.html">北京某科技公司</a></h3>
        <ul><li>在校/应届</li><li>本科</li></ul>
      </li>
    </ul>
    """
    jobs_zp = extract_jobs_from_snapshot(zhipin_html, site="auto")
    assert len(jobs_zp) == 1
    assert jobs_zp[0]["source"] == "zhipin"
    assert jobs_zp[0]["job_type"] == "实习"
    assert "北京" in jobs_zp[0]["cities"][0]

    job51_html = """
    <div class="j_joblist">
      <div class="joblist-item">
        <a class="jname" title="财务专员（2027校招）" href="https://jobs.51job.com/beijing/123.html">财务专员（2027校招）</a>
        <a class="cname" title="晋能控股">晋能控股</a>
        <span class="area">北京</span>
        <span class="sal">6-8千</span>
      </div>
    </div>
    """
    (tmp_path / "51job_beijing.html").write_text(job51_html, encoding="utf-8")
    imported = import_snapshot_path(tmp_path, site="auto")
    assert len(imported) == 1
    assert imported[0]["source"] == "51job"
    assert imported[0]["company"] == "晋能控股"
    assert imported[0]["job_type"] == "校招"

    iguopin_json = json.dumps(
        {
            "code": 200,
            "data": {
                "list": [
                    {
                        "id": "GP999",
                        "job_name": "财务会计（校园招聘）",
                        "company_name": "中国中铁电气化局",
                        "district_names": "北京,西安",
                    }
                ]
            },
        },
        ensure_ascii=False,
    )
    jobs_gp = extract_jobs_from_snapshot(iguopin_json, site="iguopin")
    assert len(jobs_gp) == 1
    assert jobs_gp[0]["url"] == "https://www.iguopin.com/job/detail/GP999"
    assert jobs_gp[0]["cities"] == ["北京", "西安"]


def test_normalize_assisted_browser_dom_rows() -> None:
    rows = [
        {
            "title": "ERP实施顾问（2027校招）",
            "company": "用友网络华东分公司",
            "city": "北京",
            "salary": "7-10K",
            "tags": ["应届生", "本科"],
            "url": "https://www.zhipin.com/job_detail/erp1.html",
        }
    ]
    jobs = normalize_dom_rows(rows, site="zhipin")
    assert len(jobs) == 1
    assert jobs[0]["source"] == "zhipin"
    assert jobs[0]["job_type"] == "校招"
    assert jobs[0]["cities"] == ["北京"]


def test_extract_zhaopin_logged_in_spa_dom_snapshot() -> None:
    zhaopin_spa = """
    <div class="position-list">
      <div class="position-list__item">
        <div class="position-card" data-sensors-exposure-option="{&quot;properties&quot;:{&quot;jdno&quot;:&quot;CC166275810J40926060303&quot;}}">
          <div class="position-card__job-name">物料成本财务专员（2027届校招）</div>
          <div class="position-card__city-name">「北京」</div>
          <div class="position-card__salary">面议</div>
          <ul class="position-card__tags"><li class="position-card__tags__item">校园</li><li class="position-card__tags__item">本科</li></ul>
          <div class="position-card__company__name">无锡先导智能装备股份有限公司</div>
          <div class="position-card__company__tabs-item">工业自动化</div>
        </div>
      </div>
    </div>
    """
    jobs = extract_jobs_from_snapshot(zhaopin_spa, filename_hint="zhaopin.com/campus")
    assert len(jobs) == 1
    assert jobs[0]["source"] == "zhaopin"
    assert jobs[0]["title"] == "物料成本财务专员（2027届校招）"
    assert jobs[0]["company"] == "无锡先导智能装备股份有限公司"
    assert jobs[0]["cities"] == ["北京"]
    assert jobs[0]["job_type"] == "校招"
    assert jobs[0]["url"] == "https://jobs.zhaopin.com/CC166275810J40926060303.htm"


def test_extract_iguopin_live_job_card_spa_and_social_filter() -> None:
    iguopin_spa = """
    <div class="job-list-container">
      <div class="job-card" data-tracker="222400378828818177">
        <div class="job-left">
          <div class="job-title"><div class="job-name">会计</div><div class="job-district">「成都-双流区」</div></div>
          <div class="job-info"><span class="job-salary">6.3~7.1K</span><span class="tag-item">校招</span><span class="tag-item">应届生</span><span class="tag-item">本科</span></div>
          <div class="job-tag"><span class="ant-tag">会计专员/助理</span></div>
        </div>
        <div class="job-right">
          <div><a class="substring company-name" href="/company?id=1001">示例建设工程咨询集团</a></div>
        </div>
      </div>
      <div class="job-card" data-tracker="222400378828818199">
        <div class="job-left">
          <div class="job-title"><div class="job-name">会计主管</div><div class="job-district">「南京-浦口区」</div></div>
          <div class="job-info"><span class="job-salary">面议</span><span class="tag-item">社招</span><span class="tag-item">3-5年</span><span class="tag-item">本科</span></div>
        </div>
        <div class="job-right">
          <div><a class="substring company-name" href="/company?id=1002">示例社招企业</a></div>
        </div>
      </div>
    </div>
    """
    jobs = extract_jobs_from_snapshot(iguopin_spa, filename_hint="https://www.iguopin.com/job/list", exclude_social=True)
    assert len(jobs) == 1
    assert jobs[0]["source"] == "iguopin"
    assert jobs[0]["title"] == "会计"
    assert jobs[0]["company"] == "示例建设工程咨询集团"
    assert jobs[0]["cities"] == ["成都-双流区"]
    assert jobs[0]["job_type"] == "校招"
    assert jobs[0]["url"] == "https://www.iguopin.com/job/detail?id=222400378828818177"


def test_parse_nowcoder_payload_and_yingjiesheng_liepin_extractors() -> None:
    from job_agent.inbox_server import resolve_site_from_url
    from job_agent.sources.edge_takeover import detect_tab_site
    from job_agent.sources.nowcoder import parse_nowcoder_payload

    assert detect_tab_site("https://q.yingjiesheng.com/jobs/search/") == "yingjiesheng"
    assert detect_tab_site("https://www.nowcoder.com/jobs/school/jobs") == "nowcoder"
    assert detect_tab_site("https://www.liepin.com/zhaopin/") == "liepin"
    assert resolve_site_from_url("https://q.yingjiesheng.com/jobs/search/") == "yingjiesheng"
    assert resolve_site_from_url("https://www.nowcoder.com/jobs/school/jobs") == "nowcoder"
    assert resolve_site_from_url("https://campus.liepin.com/") == "liepin"

    nc_payload = {
        "code": 0,
        "data": {
            "datas": [
                {
                    "data": {
                        "id": 473986,
                        "recruitType": 1,
                        "jobName": "财务岗-27届校招",
                        "jobCityList": ["成都", "西安"],
                        "salaryMin": 8,
                        "salaryMax": 12,
                        "salaryType": 0,
                        "ext": json.dumps(
                            {
                                "infos": "预算管理与经营分析",
                                "requirements": "会计学/财务管理本科，熟练使用Excel",
                            },
                            ensure_ascii=False,
                        ),
                        "recommendInternCompany": {
                            "companyName": "示例商管集团",
                            "industryTagNameList": ["消费服务"],
                            "personScales": "500-999人",
                        },
                    }
                },
                {
                    "data": {
                        "id": 999001,
                        "recruitType": 3,
                        "jobName": "高级财务总监",
                        "jobCityList": ["北京"],
                        "recommendInternCompany": {"companyName": "示例公司B"},
                    }
                },
            ]
        },
    }
    nc_jobs = parse_nowcoder_payload(nc_payload, exclude_social=True)
    assert len(nc_jobs) == 1
    assert nc_jobs[0]["source"] == "nowcoder"
    assert nc_jobs[0]["company"] == "示例商管集团"
    assert nc_jobs[0]["cities"] == ["成都", "西安"]
    assert nc_jobs[0]["job_type"] == "校招"
    assert "预算管理" in nc_jobs[0]["jd_text"]
    assert nc_jobs[0]["url"] == "https://www.nowcoder.com/jobs/detail/473986"

    yj_html = """
    <div class="search-list">
      <div class="job-list-item">
        <a class="job-name" href="/job/12345.html">财务管培生（2027校招）</a>
        <span class="company-name">示例能源有限公司</span>
        <span class="job-city">济南</span>
        <span class="job-salary">8-12k</span>
      </div>
    </div>
    """
    yj_jobs = extract_jobs_from_snapshot(yj_html, filename_hint="https://q.yingjiesheng.com/jobs/search/")
    assert len(yj_jobs) == 1
    assert yj_jobs[0]["source"] == "yingjiesheng"
    assert yj_jobs[0]["company"] == "示例能源有限公司"
    assert yj_jobs[0]["cities"] == ["济南"]

    lp_html = """
    <div class="job-list">
      <div class="job-card-pc-container">
        <a href="https://www.liepin.com/job/196888.shtml"><span class="job-title">审计专员（2027应届）</span></a>
        <span class="company-name">示例控股集团</span>
        <span class="job-dq-box">北京-海淀区</span>
        <span class="job-salary">7-10k</span>
      </div>
    </div>
    """
    lp_jobs = extract_jobs_from_snapshot(lp_html, filename_hint="https://www.liepin.com/zhaopin/")
    assert len(lp_jobs) == 1
    assert lp_jobs[0]["source"] == "liepin"
    assert lp_jobs[0]["company"] == "示例控股集团"
    assert lp_jobs[0]["cities"] == ["北京-海淀区"]

