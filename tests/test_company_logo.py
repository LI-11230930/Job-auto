"""Unit tests for company logo extraction, safe caching, DB migration, and API serving."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from job_agent.company_check import normalize_company_key, run_tier2_sme_check
from job_agent.company_logo import (
    extract_logo_url_from_html,
    get_or_fetch_company_logo,
    is_safe_logo_url,
    logo_cache_stem,
    normalize_logo_url,
)
from job_agent.db import Database
from job_agent.sources.assisted_browser import normalize_dom_rows
from job_agent.sources.ciiczhaopin import parse_ciic_positions
from job_agent.sources.deepoffer import parse_deepoffer_jobs
from job_agent.sources.ncss import parse_ncss_payload
from job_agent.sources.nowcoder import parse_nowcoder_payload
from job_agent.sources.shixiseng import parse_shixiseng_detail_html, parse_shixiseng_html
from job_agent.sources.zhaopin_public import parse_zhaopin_html
from job_agent.stage3.review_server import create_review_app

_VALID_PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"


def test_db_schema_migration_and_upsert_logo_preservation(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT NOT NULL,
            source_job_id TEXT NOT NULL DEFAULT '',
            company TEXT NOT NULL,
            title TEXT NOT NULL,
            cities_json TEXT NOT NULL DEFAULT '[]',
            job_type TEXT NOT NULL DEFAULT '未知',
            jd_text TEXT NOT NULL DEFAULT '',
            url TEXT NOT NULL DEFAULT '',
            apply_channel TEXT NOT NULL DEFAULT 'unknown',
            apply_target TEXT NOT NULL DEFAULT '',
            deadline TEXT NOT NULL DEFAULT '',
            industry TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active',
            dedup_hash TEXT NOT NULL UNIQUE,
            priority_rank INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE company_verifications (
            company_key TEXT PRIMARY KEY,
            company_name TEXT NOT NULL,
            matched_company_name TEXT NOT NULL DEFAULT '',
            provider TEXT NOT NULL DEFAULT '',
            reg_status TEXT NOT NULL DEFAULT '',
            risk_level TEXT NOT NULL DEFAULT 'unknown',
            risk_summary TEXT NOT NULL DEFAULT '',
            tags_json TEXT NOT NULL DEFAULT '[]',
            raw_json TEXT NOT NULL DEFAULT '{}',
            source_tools TEXT NOT NULL DEFAULT '',
            error_message TEXT NOT NULL DEFAULT '',
            checked_at TEXT NOT NULL
        );
        """
    )
    conn.commit()
    conn.close()

    db = Database(db_path)
    db.init_schema()

    with db.connect() as c:
        job_cols = {r[1] for r in c.execute("PRAGMA table_info(jobs)").fetchall()}
        cv_cols = {r[1] for r in c.execute("PRAGMA table_info(company_verifications)").fetchall()}
    assert "company_logo_url" in job_cols
    assert "logo_url" in cv_cols

    db.upsert_jobs(
        [
            {
                "source": "ncss",
                "source_job_id": "101",
                "company": "星河科技集团",
                "title": "数据分析管培生",
                "cities": ["北京"],
                "job_type": "校招",
                "jd_text": "负责数据分析",
                "url": "https://www.ncss.cn/student/jobs/101/detail.html",
                "apply_channel": "third_party",
                "apply_target": "https://www.ncss.cn/student/jobs/101/detail.html",
                "dedup_hash": "hash_101",
                "priority_rank": 1,
                "company_logo_url": "",
            }
        ]
    )
    # Duplicate arrival with a logo should backfill empty company_logo_url
    res2 = db.upsert_jobs(
        [
            {
                "source": "ncss",
                "source_job_id": "101",
                "company": "星河科技集团",
                "title": "数据分析管培生",
                "cities": ["北京"],
                "job_type": "校招",
                "jd_text": "负责数据分析",
                "url": "https://www.ncss.cn/student/jobs/101/detail.html",
                "apply_channel": "third_party",
                "apply_target": "https://www.ncss.cn/student/jobs/101/detail.html",
                "dedup_hash": "hash_101",
                "priority_rank": 1,
                "company_logo_url": "https://cdn.example.com/xinghe.png",
            }
        ]
    )
    assert res2["updated"] == 1
    candidates = db.resolve_company_logo_candidates("星河科技集团", normalize_company_key("星河科技集团"))
    assert candidates["logo_urls"] == ["https://cdn.example.com/xinghe.png"]


def test_logo_url_normalization_ssrf_and_html_extraction() -> None:
    assert normalize_logo_url("//cdn.example.com/logo.png") == "https://cdn.example.com/logo.png"
    assert normalize_logo_url("/static/logo.png", "https://example.com/jobs") == "https://example.com/static/logo.png"
    assert normalize_logo_url("data:image/png;base64,AAA") == ""
    assert normalize_logo_url("https://example.com/default_logo.png") == ""

    assert is_safe_logo_url("https://cdn.example.com/logo.png") is True
    assert is_safe_logo_url("http://127.0.0.1/logo.png") is False
    assert is_safe_logo_url("http://192.168.1.10/logo.png") is False
    assert is_safe_logo_url("http://localhost:8080/a.ico") is False

    html = """
    <html><head>
      <link rel="icon" href="/favicon.ico">
      <link rel="apple-touch-icon" href="//static.example.com/apple-icon.png">
    </head></html>
    """
    assert extract_logo_url_from_html(html, "https://www.example.com/careers") == "https://static.example.com/apple-icon.png"


def test_get_or_fetch_company_logo_caches_on_disk_and_negative_cache(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    db.init_schema()
    db.upsert_jobs(
        [
            {
                "source": "nowcoder",
                "source_job_id": "201",
                "company": "启明数据研究院",
                "title": "商业分析实习生",
                "cities": ["上海"],
                "job_type": "实习",
                "jd_text": "负责数据建模",
                "url": "https://www.nowcoder.com/jobs/detail/201",
                "apply_channel": "third_party",
                "apply_target": "https://www.nowcoder.com/jobs/detail/201",
                "dedup_hash": "hash_201",
                "priority_rank": 1,
                "company_logo_url": "https://cdn.example.com/qiming.png",
            }
        ]
    )

    mock_client = MagicMock()
    ok_resp = MagicMock()
    ok_resp.status_code = 200
    ok_resp.content = _VALID_PNG_BYTES
    ok_resp.headers = {"content-type": "image/png"}
    mock_client.get.return_value = ok_resp

    cache_dir = tmp_path / "logo_cache"
    neg_cache: dict[str, float] = {}

    hit1 = get_or_fetch_company_logo(
        db, "启明数据研究院", cache_dir=cache_dir, client=mock_client, negative_cache=neg_cache
    )
    assert hit1 is not None
    assert hit1[0].is_file()
    assert hit1[1] == "image/png"
    assert mock_client.get.call_count == 1

    # Second call should serve from disk with zero network calls
    hit2 = get_or_fetch_company_logo(
        db, "启明数据研究院", cache_dir=cache_dir, client=mock_client, negative_cache=neg_cache
    )
    assert hit2 == hit1
    assert mock_client.get.call_count == 1

    # Missing company hits negative cache
    miss = get_or_fetch_company_logo(
        db, "无图标公司", cache_dir=cache_dir, client=mock_client, negative_cache=neg_cache
    )
    assert miss is None
    assert normalize_company_key("无图标公司") in neg_cache


def test_review_server_serves_cached_logo_and_404_for_missing(tmp_path: Path) -> None:
    db_path = tmp_path / "data" / "job_agent.db"
    db = Database(db_path)
    db.init_schema()
    db.upsert_jobs(
        [
            {
                "source": "ncss",
                "source_job_id": "301",
                "company": "星河科技集团",
                "title": "产品经理",
                "cities": ["北京"],
                "job_type": "校招",
                "jd_text": "产品规划",
                "url": "https://www.ncss.cn/student/jobs/301/detail.html",
                "apply_channel": "third_party",
                "apply_target": "https://www.ncss.cn/student/jobs/301/detail.html",
                "dedup_hash": "hash_301",
                "priority_rank": 1,
                "company_logo_url": "https://cdn.example.com/xinghe.png",
            }
        ]
    )
    cache_dir = db_path.parent / "logo_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    stem = logo_cache_stem(normalize_company_key("星河科技集团"))
    (cache_dir / f"{stem}.png").write_bytes(_VALID_PNG_BYTES)

    app = create_review_app(db_path=db_path, output_root=tmp_path / "output")
    client = TestClient(app)

    r_ok = client.get("/api/company-logo", params={"company": "星河科技集团", "fetch": "false"})
    assert r_ok.status_code == 200
    assert r_ok.headers["content-type"].startswith("image/png")
    assert r_ok.content == _VALID_PNG_BYTES

    r_miss = client.get("/api/company-logo", params={"company": "未知公司", "fetch": "false"})
    assert r_miss.status_code == 404

    dash = client.get("/api/data/jobs-dashboard").json()
    assert dash["jobs"][0]["company_logo_url"] == "/api/company-logo?company=%E6%98%9F%E6%B2%B3%E7%A7%91%E6%8A%80%E9%9B%86%E5%9B%A2"


def test_scraper_parsers_and_tier2_probe_extract_logo_urls() -> None:
    sxs_html = """
    <div data-intern-id="inn_123">
      <a href="https://www.shixiseng.com/intern/inn_123" class="title ellipsis font">产品实习生</a>
      <div class="intern-detail__company">
        <img src="//img.shixiseng.com/logo123.png" class="logo" />
        <a title="星河科技" class="title ellipsis">星河科技</a>
      </div>
    </div>
    """
    sxs_jobs = parse_shixiseng_html(sxs_html)
    assert len(sxs_jobs) == 1
    assert sxs_jobs[0]["company_logo_url"] == "https://img.shixiseng.com/logo123.png"

    sxs_detail = parse_shixiseng_detail_html(
        '<div class="new_job_name">产品实习生</div><div class="com-name">星河科技</div>'
        '<img class="com-logo" src="/static/xinghe.jpg" />',
        url="https://www.shixiseng.com/intern/inn_123",
    )
    assert sxs_detail["company_logo_url"] == "https://www.shixiseng.com/static/xinghe.jpg"

    nc_jobs = parse_ncss_payload(
        {"data": {"list": [{"jobId": "1", "jobName": "数据分析", "recName": "星河科技", "corpLogo": "//ncss.cn/a.png"}]}}
    )
    assert nc_jobs[0]["company_logo_url"] == "https://ncss.cn/a.png"

    now_jobs = parse_nowcoder_payload(
        {"data": {"datas": [{"id": "2", "jobName": "产品", "recommendInternCompany": {"companyName": "启明数据", "logoUrl": "https://cdn.nowcoder.com/q.png"}}]}}
    )
    assert now_jobs[0]["company_logo_url"] == "https://cdn.nowcoder.com/q.png"

    zp_html = '<script>__INITIAL_STATE__={"positionList":[{"companyName":"远景数智","name":"管培生","companyLogo":"//img.zhaopin.com/y.png","positionURL":"https://www.zhaopin.com/j1"}]};</script>'
    zp_jobs, gated = parse_zhaopin_html(zp_html)
    assert gated is False
    assert zp_jobs[0]["company_logo_url"] == "https://img.zhaopin.com/y.png"

    do_jobs = parse_deepoffer_jobs(
        {"data": {"items": [{"id": 3, "company_name": "云帆智造", "title": "财务管培", "company_logo": "https://cdn.deepoffer.cn/yf.png"}]}}
    )
    assert do_jobs[0]["company_logo_url"] == "https://cdn.deepoffer.cn/yf.png"

    ciic_jobs = parse_ciic_positions(
        {"result": {"result": [{"id": "4", "jobname_show": "审计专员", "orgname_show": "中智示例", "orglogo_show": "/img/ciic.png"}]}}
    )
    assert ciic_jobs[0]["company_logo_url"] == "https://www.ciiczhaopin.com/img/ciic.png"

    dom_jobs = normalize_dom_rows(
        [{"title": "运营实习", "company": "新辰科技", "city": "杭州", "logo": "//cdn.example.com/xc.png", "url": "https://www.zhipin.com/job_detail/1.html"}],
        site="zhipin",
    )
    assert dom_jobs[0]["company_logo_url"] == "https://cdn.example.com/xc.png"

    # Tier 2 SME portal probe extracts logo_url
    portal_resp = MagicMock()
    portal_resp.status_code = 200
    portal_resp.url = "https://careers.xinghe-demo.com/"
    portal_resp.text = '<html><head><title>星河科技招聘</title><link rel="icon" href="/assets/brand.png"></head></html>'
    portal_client = MagicMock()
    portal_client.get.return_value = portal_resp

    verdict = run_tier2_sme_check(
        "星河科技",
        job_context={"url": "https://careers.xinghe-demo.com/"},
        probe_website=True,
        web_client=portal_client,
    )
    assert verdict["logo_url"] == "https://careers.xinghe-demo.com/assets/brand.png"
