"""Public API adapter for Nowcoder campus & intern jobs (牛客校招, nowcoder.com)."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from typing import Any

import httpx

from ..company_logo import normalize_logo_url
from .base import compute_dedup_hash, infer_channel, split_cities

NOWCODER_SEARCH_URL = "https://www.nowcoder.com/np-api/u/job/square-search"

DEFAULT_NOWCODER_KEYWORDS: tuple[str, ...] = (
    "财务",
    "会计",
    "审计",
    "税务",
    "ERP",
    "管培生",
    "数据分析",
)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36 Edg/130.0.0.0"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Referer": "https://www.nowcoder.com/jobs/school/jobs",
    "Origin": "https://www.nowcoder.com",
}


def _format_nowcoder_date(ts_ms: Any) -> str:
    if not ts_ms:
        return ""
    try:
        sec = float(ts_ms) / 1000.0
        # Filter far-future sentinel timestamps (year > 2050)
        dt = datetime.fromtimestamp(sec, tz=UTC)
        if dt.year > 2050:
            return ""
        return dt.strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError):
        return ""


def _format_nowcoder_salary(data: dict[str, Any], job_type: str) -> str:
    show = str(data.get("salaryShow") or "").strip()
    if show:
        return show
    s_min = data.get("salaryMin")
    s_max = data.get("salaryMax")
    if not s_min and not s_max:
        return ""
    s_type = int(data.get("salaryType") or 0)
    if job_type == "实习" or s_type == 1:
        return f"{s_min}-{s_max}元/天"
    month_txt = f" · {data.get('salaryMonth')}薪" if data.get("salaryMonth") else ""
    return f"{s_min}-{s_max}K/月{month_txt}" if int(s_max or 0) < 200 else f"{s_min}-{s_max}元/月{month_txt}"


def _infer_nowcoder_type(title: str, recruit_type: Any) -> str:
    if "实习" in title or str(recruit_type) == "2":
        return "实习"
    if str(recruit_type) == "3":
        return "社招"
    return "校招"


def parse_nowcoder_payload(
    payload: dict[str, Any],
    *,
    exclude_social: bool = True,
) -> list[dict[str, Any]]:
    """Normalize Nowcoder square-search API payload into unified job records."""
    root_data = payload.get("data") or {}
    rows = root_data.get("datas") or []
    jobs: list[dict[str, Any]] = []

    for entry in rows:
        item = entry.get("data") if isinstance(entry, dict) and isinstance(entry.get("data"), dict) else entry
        if not isinstance(item, dict):
            continue
        job_id = str(item.get("id") or "").strip()
        title = str(item.get("jobName") or "").strip()
        comp_obj = item.get("recommendInternCompany") if isinstance(item.get("recommendInternCompany"), dict) else {}
        company = str(
            comp_obj.get("companyName")
            or comp_obj.get("companyShortName")
            or item.get("companyName")
            or ""
        ).strip()
        if not title or not company:
            continue

        job_type = _infer_nowcoder_type(title, item.get("recruitType"))
        if exclude_social and job_type == "社招":
            continue

        raw_cities = item.get("jobCityList") or ([item["jobCity"]] if item.get("jobCity") else [])
        cities: list[str] = []
        for rc in raw_cities:
            for c in split_cities(str(rc)):
                if c not in cities:
                    cities.append(c)

        ext_raw = item.get("ext")
        ext_obj: dict[str, Any] = {}
        if isinstance(ext_raw, str) and ext_raw.strip():
            try:
                parsed = json.loads(ext_raw)
                if isinstance(parsed, dict):
                    ext_obj = parsed
            except json.JSONDecodeError:
                pass
        elif isinstance(ext_raw, dict):
            ext_obj = ext_raw

        redirect_url = str(item.get("redirectExternalUrl") or "").strip()
        detail_url = redirect_url or (f"https://www.nowcoder.com/jobs/detail/{job_id}" if job_id else "")
        apply_channel, apply_target, priority_rank = infer_channel(
            redirect_url or detail_url,
            "",
            "nowcoder",
        )
        salary_txt = _format_nowcoder_salary(item, job_type)
        industry_list = comp_obj.get("industryTagNameList") or []
        industry = str(item.get("industryName") or (industry_list[0] if industry_list else "") or "").strip()
        scale = str(comp_obj.get("personScales") or "").strip()
        tags = str(item.get("jobKeys") or "").strip()

        jd_parts = ["【来源平台】牛客校招"]
        if salary_txt:
            jd_parts.append(f"【薪资待遇】{salary_txt}")
        if cities:
            jd_parts.append(f"【工作地点】{'、'.join(cities)}")
        if scale or industry:
            jd_parts.append(f"【企业概况】{' / '.join(x for x in (industry, scale) if x)}")
        if tags:
            jd_parts.append(f"【标签】{tags}")
        if ext_obj.get("infos"):
            jd_parts.append(f"【岗位职责】{ext_obj['infos']}")
        if ext_obj.get("requirements"):
            jd_parts.append(f"【任职要求】{ext_obj['requirements']}")

        company_logo_url = normalize_logo_url(
            str(
                comp_obj.get("logo")
                or comp_obj.get("logoUrl")
                or comp_obj.get("companyLogo")
                or item.get("companyLogo")
                or item.get("logoUrl")
                or ""
            ),
            base_url="https://www.nowcoder.com",
        )

        jobs.append(
            {
                "source": "nowcoder",
                "source_job_id": job_id or detail_url,
                "company": company,
                "title": title,
                "cities": cities,
                "job_type": job_type,
                "jd_text": "\n".join(jd_parts).strip(),
                "url": detail_url,
                "apply_channel": apply_channel,
                "apply_target": apply_target,
                "deadline": _format_nowcoder_date(item.get("deliverEnd")),
                "industry": industry,
                "company_logo_url": company_logo_url,
                "status": "active",
                "dedup_hash": compute_dedup_hash(
                    company=company,
                    title=title,
                    job_type=job_type,
                    official_req_id="",
                ),
                "priority_rank": priority_rank,
            }
        )
    return jobs


class NowcoderPublicAdapter:
    """Polite public JSON API adapter for 牛客网校招/实习频道."""

    source_name = "nowcoder"

    def __init__(
        self,
        *,
        keywords: Sequence[str] = DEFAULT_NOWCODER_KEYWORDS,
        recruit_types: Sequence[int] = (1, 2),  # 1=校招, 2=实习
        max_pages: int = 1,
        page_size: int = 20,
        exclude_social: bool = True,
        request_delay: float = 0.25,
        timeout: float = 12.0,
    ) -> None:
        self.keywords = list(keywords)
        self.recruit_types = list(recruit_types)
        self.max_pages = max(1, max_pages)
        self.page_size = max(1, min(50, page_size))
        self.exclude_social = exclude_social
        self.request_delay = request_delay
        self.timeout = timeout

    def fetch_jobs(self) -> Iterator[dict[str, Any]]:
        seen: set[str] = set()
        with httpx.Client(
            headers=_HEADERS,
            timeout=self.timeout,
            follow_redirects=True,
            trust_env=False,
        ) as client:
            for rtype in self.recruit_types:
                for kw in self.keywords:
                    for page in range(1, self.max_pages + 1):
                        resp = client.post(
                            NOWCODER_SEARCH_URL,
                            json={
                                "page": page,
                                "pageSize": self.page_size,
                                "query": kw,
                                "recruitType": int(rtype),
                            },
                        )
                        if resp.status_code >= 400:
                            break
                        payload = resp.json()
                        batch = parse_nowcoder_payload(payload, exclude_social=self.exclude_social)
                        if not batch:
                            break
                        for job in batch:
                            h = job["dedup_hash"]
                            if h not in seen:
                                seen.add(h)
                                yield job
                        if self.request_delay > 0:
                            time.sleep(self.request_delay)
