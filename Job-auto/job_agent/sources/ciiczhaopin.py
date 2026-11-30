"""Public API adapter for CIIC Recruitment (中智招聘网央国企平台, ciiczhaopin.com)."""

from __future__ import annotations

import re
import time
from collections.abc import Iterator, Sequence
from typing import Any

import httpx

from ..company_logo import normalize_logo_url
from .base import compute_dedup_hash, infer_channel

CIIC_SEARCH_URL = "https://www.ciiczhaopin.com/api/position/search"
CIIC_DETAIL_URL_TEMPLATE = "https://www.ciiczhaopin.com/position/detail?uuid={job_id}"

DEFAULT_CIIC_QUERIES: tuple[tuple[str, str], ...] = (
    ("校招", ""),
    ("校招", "财务"),
    ("校招", "会计"),
    ("校招", "审计"),
)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Content-Type": "application/json",
    "Origin": "https://www.ciiczhaopin.com",
    "Referer": "https://www.ciiczhaopin.com/position/list",
}


def _parse_ciic_cities(raw_workplace: str | None) -> list[str]:
    """Convert CIIC workplace strings like '浙江|杭州|西湖区' or '上海|上海' into city tokens."""
    text = (raw_workplace or "").strip()
    if not text:
        return []
    cities: list[str] = []
    for seg in re.split(r"[,，、;/\s]+", text):
        parts = [p.strip() for p in seg.split("|") if p.strip() and p.strip() not in {"不限", "全国"}]
        if not parts:
            continue
        city = parts[1] if len(parts) >= 2 else parts[0]
        if len(city) >= 3 and city.endswith("市"):
            city = city[:-1]
        if city and city not in cities:
            cities.append(city)
    return cities


def _map_ciic_job_type(worknature: Any, title: str) -> str:
    wn = str(worknature or "").strip()
    if "实习" in wn or "实习" in title:
        return "实习"
    if "社招" in wn:
        return "社招"
    if "校招" in wn or "校园" in wn:
        return "校招"
    return "未知"


def parse_ciic_positions(
    payload: dict[str, Any],
    *,
    exclude_social: bool = True,
) -> list[dict[str, Any]]:
    """Parse one page of ciiczhaopin /api/position/search JSON into standard job dicts."""
    result_wrap = payload.get("result") or {}
    items = result_wrap.get("result") or []
    jobs: list[dict[str, Any]] = []

    for row in items:
        if not isinstance(row, dict):
            continue
        job_id = str(row.get("id") or "").strip()
        title = str(row.get("jobname_show") or "").strip()
        company = str(row.get("orgname_show") or row.get("shortname_show") or "").strip()
        if not job_id or not title or not company:
            continue

        job_type = _map_ciic_job_type(row.get("worknature"), title)
        if exclude_social and job_type == "社招":
            continue

        pclink = str(row.get("pclink_show") or "").strip()
        position_url = str(row.get("positionUrl") or "").strip()
        url = pclink or position_url or CIIC_DETAIL_URL_TEMPLATE.format(job_id=job_id)
        apply_channel, apply_target, priority_rank = infer_channel(url, "", "ciiczhaopin")

        qualitative = str(row.get("qualitative") or "").strip()
        industry_show = str(row.get("industry_show") or "").strip()
        industry = " · ".join(p for p in (qualitative, industry_show) if p)
        education = str(row.get("education_show") or row.get("education") or "").strip()
        workplace = str(row.get("workplace_show") or row.get("workplace") or "").strip()
        pub_time = str(row.get("publishtime_show") or row.get("publishtime") or "").strip()[:10]
        rec_num = str(row.get("recnum_show") or "").strip()
        s_low = row.get("sallow_show") or row.get("sallow")
        s_up = row.get("salup_show") or row.get("salup")
        salary = f"{s_low}-{s_up}" if s_low or s_up else ""
        desc = str(row.get("postdes_show") or "").strip()
        company_intro = str(row.get("brief_introduction_show") or "").strip()

        jd_parts = [
            f"【企业性质】{qualitative}" if qualitative else "",
            f"【所属行业】{industry_show}" if industry_show else "",
            f"【学历要求】{education}" if education else "",
            f"【薪资范围】{salary}" if salary else "",
            f"【招聘人数】{rec_num}" if rec_num else "",
            f"【工作地点】{workplace}" if workplace else "",
            f"【发布日期】{pub_time}" if pub_time else "",
            f"【岗位职责与要求】\n{desc}" if desc else "",
            f"【企业简介】\n{company_intro[:400]}" if company_intro else "",
        ]
        jd_text = "\n".join(p for p in jd_parts if p) or title

        company_logo_url = normalize_logo_url(
            str(
                row.get("orglogo_show")
                or row.get("orglogo")
                or row.get("logo")
                or row.get("companyLogo")
                or ""
            ),
            base_url="https://www.ciiczhaopin.com",
        )

        jobs.append(
            {
                "source": "ciiczhaopin",
                "source_job_id": job_id,
                "company": company,
                "title": title,
                "cities": _parse_ciic_cities(workplace),
                "job_type": job_type,
                "jd_text": jd_text,
                "url": url,
                "apply_channel": apply_channel,
                "apply_target": apply_target,
                "deadline": "",
                "industry": industry,
                "company_logo_url": company_logo_url,
                "status": "active",
                "dedup_hash": compute_dedup_hash(
                    company=company,
                    title=title,
                    job_type=job_type,
                ),
                "priority_rank": priority_rank,
            }
        )
    return jobs


class CiicZhaopinPublicAdapter:
    """Fetches public SOE and national campus recruitment jobs from ciiczhaopin.com."""

    source_name = "ciiczhaopin"

    def __init__(
        self,
        *,
        queries: Sequence[tuple[str, str]] = DEFAULT_CIIC_QUERIES,
        max_pages: int = 2,
        page_size: int = 20,
        exclude_social: bool = True,
        request_delay_sec: float = 0.25,
    ) -> None:
        self.queries = list(queries)
        self.max_pages = max(1, max_pages)
        self.page_size = max(1, min(page_size, 20))
        self.exclude_social = exclude_social
        self.request_delay_sec = max(0.0, request_delay_sec)

    def fetch_jobs(self) -> Iterator[dict[str, Any]]:
        seen_hashes: set[str] = set()

        with httpx.Client(timeout=15.0, follow_redirects=True, trust_env=False) as client:
            for worknature, keyword in self.queries:
                pages_for_query = self.max_pages if not keyword else 1
                for page in range(1, pages_for_query + 1):
                    body: dict[str, Any] = {
                        "pageNo": page,
                        "pageSize": self.page_size,
                        "worknature": worknature,
                    }
                    if keyword:
                        body["keyword"] = keyword
                    try:
                        resp = client.post(CIIC_SEARCH_URL, json=body, headers=_HEADERS)
                        resp.raise_for_status()
                        payload = resp.json()
                    except (httpx.HTTPError, ValueError):
                        break

                    raw_items = ((payload.get("result") or {}).get("result")) or []
                    if not raw_items:
                        break
                    parsed = parse_ciic_positions(payload, exclude_social=self.exclude_social)
                    for item in parsed:
                        h = item["dedup_hash"]
                        if h in seen_hashes:
                            continue
                        seen_hashes.add(h)
                        yield item

                    if len(raw_items) < self.page_size:
                        break
                    if self.request_delay_sec > 0 and page < pages_for_query:
                        time.sleep(self.request_delay_sec)
