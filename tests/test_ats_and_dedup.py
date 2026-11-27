"""Offline tests for Pillar 2/3/4 public adapters and cross-source deduplication."""

from __future__ import annotations

import json
from pathlib import Path

from job_agent.db import Database
from job_agent.sources.base import (
    CHANNEL_PRIORITY,
    canonicalize_company,
    canonicalize_title,
    compute_dedup_hash,
    normalize_job_url,
)
from job_agent.sources.ciiczhaopin import parse_ciic_positions
from job_agent.sources.deepoffer import (
    extract_wecruit_urls_from_deepoffer,
    parse_deepoffer_jobs,
)
from job_agent.sources.wecruit import (
    extract_wecruit_portals_from_pairs,
    parse_wecruit_positions,
)


def test_cross_source_canonical_dedup_and_channel_upgrade(tmp_path: Path) -> None:
    assert canonicalize_company("中铁三局集团有限公司") == "中铁三局"
    assert canonicalize_company("特变电工股份有限公司") == "特变电工"
    assert canonicalize_title("2027届财务管培生（校园招聘）") == canonicalize_title("财务管培生")

    u1 = normalize_job_url(
        "https://wecruit.hotjob.cn/SU612/pb/school.html?postId=abc&utm_source=niuke",
        require_specific=True,
    )
    u2 = normalize_job_url(
        "http://wecruit.hotjob.cn/SU612/pb/school.html?postId=abc&sourceToken=xyz",
        require_specific=True,
    )
    assert u1 == u2 and u1 != ""

    db = Database(tmp_path / "dedup.db")
    db.init_schema()

    first = {
        "source": "ciiczhaopin",
        "source_job_id": "c-1",
        "company": "中铁三局集团有限公司",
        "title": "2027届财务管理岗（校园招聘）",
        "cities": ["北京"],
        "job_type": "校招",
        "jd_text": "基础JD",
        "url": "https://www.ciiczhaopin.com/position/detail?uuid=1",
        "apply_channel": "third_party",
        "apply_target": "https://www.ciiczhaopin.com/position/detail?uuid=1",
        "deadline": "",
        "industry": "央企 · 建筑业",
        "status": "active",
        "dedup_hash": compute_dedup_hash(
            company="中铁三局集团有限公司",
            title="2027届财务管理岗（校园招聘）",
            job_type="校招",
        ),
        "priority_rank": CHANNEL_PRIORITY["third_party"],
    }
    second_same_job = {
        "source": "wecruit",
        "source_job_id": "SU1:p1",
        "company": "中铁三局",
        "title": "财务管理岗",
        "cities": ["济南", "北京"],
        "job_type": "校招",
        "jd_text": "企业官网完整财务管理岗位职责与专业要求",
        "url": "https://wecruit.hotjob.cn/SU1/pb/school.html?postId=p1",
        "apply_channel": "company_portal",
        "apply_target": "https://wecruit.hotjob.cn/SU1/pb/school.html?postId=p1",
        "deadline": "2027-06-30",
        "industry": "财务类",
        "status": "active",
        "dedup_hash": compute_dedup_hash(
            company="中铁三局",
            title="财务管理岗",
            job_type="校招",
        ),
        "priority_rank": CHANNEL_PRIORITY["company_portal"],
    }
    third_duplicate_in_batch = {
        **second_same_job,
        "source": "deepoffer",
        "url": "https://wecruit.hotjob.cn/SU1/pb/school.html?postId=p1&from=share",
        "apply_channel": "third_party",
        "apply_target": "https://wecruit.hotjob.cn/SU1/pb/school.html?postId=p1&from=share",
        "priority_rank": CHANNEL_PRIORITY["third_party"],
        "jd_text": "短JD",
        "deadline": "",
    }
    fourth_intern_must_not_merge = {
        **second_same_job,
        "job_type": "实习",
        "dedup_hash": compute_dedup_hash(
            company="中铁三局",
            title="财务管理岗",
            job_type="实习",
        ),
    }

    res = db.upsert_jobs([first, second_same_job, third_duplicate_in_batch, fourth_intern_must_not_merge])
    assert res == {"inserted": 2, "updated": 1, "skipped": 1}
    assert db.count_jobs() == 2

    with db.connect() as conn:
        campus_row = conn.execute("SELECT * FROM jobs WHERE job_type = '校招'").fetchone()
    assert campus_row["source"] == "wecruit"
    assert campus_row["apply_channel"] == "company_portal"
    assert json.loads(campus_row["cities_json"]) == ["北京", "济南"]


def test_parse_wecruit_positions_and_portal_extraction() -> None:
    portals = extract_wecruit_portals_from_pairs(
        [
            ("特变电工", "https://wecruit.hotjob.cn/SU612f55eebef57c0616450aa2/pb/index.html"),
            ("特变电工重复", "https://wecruit.hotjob.cn/SU612f55eebef57c0616450aa2/pb/school.html"),
            ("非微招聘", "https://example.zhiye.com/campus"),
        ]
    )
    assert portals == [("特变电工", "SU612f55eebef57c0616450aa2")]

    payload = {
        "state": "200",
        "data": {
            "pageForm": {
                "totalPage": 1,
                "pageData": [
                    {
                        "postId": "p1001",
                        "postName": "2027届财务会计管培生",
                        "company": "鲁缆公司",
                        "department": "财务部",
                        "subject": "会计学、财务管理",
                        "postTypeName": "财经金融类",
                        "educationStr": "本科及以上",
                        "recruitNumStr": "若干",
                        "workPlaceStr": "扬州市-高邮市/北京市",
                        "recruitType": 1,
                        "projectName": "2027届校园招聘项目",
                        "publishDate": "2026-11-13 14:26:19",
                        "endDate": "2099-12-31 23:59:59",
                        "longTermRelease": 0,
                    },
                    {
                        "postId": "p1002",
                        "postName": "已过期岗位",
                        "company": "鲁缆公司",
                        "recruitType": 1,
                        "endDate": "2020-01-01 23:59:59",
                        "longTermRelease": 0,
                    },
                    {
                        "postId": "p1003",
                        "postName": "社招会计经理",
                        "company": "鲁缆公司",
                        "recruitType": 2,
                        "projectName": "社会招聘",
                        "endDate": "2099-12-31 23:59:59",
                    },
                ],
            }
        },
    }
    jobs = parse_wecruit_positions(
        payload,
        site_id="SU612f55eebef57c0616450aa2",
        fallback_company="特变电工",
    )
    assert len(jobs) == 1
    job = jobs[0]
    assert job["source"] == "wecruit"
    assert job["company"] == "特变电工（鲁缆公司）"
    assert job["cities"] == ["扬州", "北京"]
    assert job["job_type"] == "校招"
    assert job["apply_channel"] == "company_portal"
    assert job["priority_rank"] == CHANNEL_PRIORITY["company_portal"]
    assert "会计学、财务管理" in job["jd_text"]


def test_parse_deepoffer_and_ciiczhaopin() -> None:
    deep_payload = {
        "code": 200,
        "data": {
            "items": [
                {
                    "id": 101,
                    "title": "财务管培生",
                    "company_name": "中联重科",
                    "job_type": "campus",
                    "recruitment_type": "27届秋招",
                    "work_location": "长沙、成都",
                    "education_required": "本科, 硕士",
                    "major_required": "会计学、财务管理",
                    "apply_url": "https://wecruit.hotjob.cn/SU60a6449a2f9d2430fdc11a19/pb/school.html",
                    "deadline": "2099/12/31",
                    "status": 1,
                },
                {
                    "id": 102,
                    "title": "（官网查看）",
                    "company_name": "占位公司",
                    "job_type": "campus",
                    "status": 1,
                },
            ]
        },
    }
    discovered = extract_wecruit_urls_from_deepoffer(deep_payload)
    assert discovered == [
        ("中联重科", "https://wecruit.hotjob.cn/SU60a6449a2f9d2430fdc11a19/pb/school.html")
    ]
    deep_jobs = parse_deepoffer_jobs(deep_payload)
    assert len(deep_jobs) == 1
    assert deep_jobs[0]["cities"] == ["长沙", "成都"]
    assert deep_jobs[0]["deadline"] == "2099-12-31"

    ciic_payload = {
        "result": {
            "total": "1",
            "result": [
                {
                    "id": "ciic-1",
                    "jobname_show": "会计助理",
                    "orgname_show": "中智华东经济技术合作有限公司",
                    "qualitative": "央企",
                    "industry_show": "人力资源服务",
                    "worknature": "校招",
                    "education_show": "本科",
                    "workplace_show": "浙江|杭州|西湖区",
                    "sallow_show": 5000,
                    "salup_show": 7000,
                    "publishtime_show": "2026-11-18 10:00:00",
                    "postdes_show": "协助完成总账凭证审核与税务申报。",
                    "pclink_show": "",
                    "positionUrl": "https://www.ciiczhaopin.com/position/detail?uuid=ciic-1",
                }
            ],
        }
    }
    ciic_jobs = parse_ciic_positions(ciic_payload)
    assert len(ciic_jobs) == 1
    assert ciic_jobs[0]["source"] == "ciiczhaopin"
    assert ciic_jobs[0]["cities"] == ["杭州"]
    assert ciic_jobs[0]["industry"] == "央企 · 人力资源服务"
    assert ciic_jobs[0]["apply_channel"] == "third_party"
