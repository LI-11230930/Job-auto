"""Public API adapter for DeepOffer campus recruitment directory (deepoffer.cn)."""

from __future__ import annotations

import re
import time
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import httpx

from ..company_logo import normalize_logo_url
from .base import compute_dedup_hash, infer_channel, split_cities

DEEPOFFER_API_URL = "https://api.deepoffer.cn/api/v1/jobs"

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.deepoffer.cn/",
    "Origin": "https://www.deepoffer.cn",
}

_STUB_TITLES: frozenset[str] = frozenset({"官网查看", "（官网查看）", "(官网查看)", "-", "/"})


def _normalize_deepoffer_deadline(raw_deadline: Any) -> tuple[str, bool]:
    text = str(raw_deadline or "").strip().replace("/", "-")
    m = re.match(r"^(\d{4}-\d{1,2}-\d{1,2})", text)
    if not m:
        return "", False
    try:
        dt = datetime.strptime(m.group(1), "%Y-%m-%d").date()
        norm = dt.strftime("%Y-%m-%d")
        return norm, dt < datetime.now().date()
    except ValueError:
        return "", False


def _resolve_deepoffer_job_type(item: dict[str, Any]) -> str:
    raw_jt = str(item.get("job_type") or "").strip().lower()
    rec_type = str(item.get("recruitment_type") or "").strip()
    if raw_jt == "intern" or "实习" in rec_type:
        return "实习"
    if "社招" in rec_type or "社会" in rec_type:
        return "社招"
    if raw_jt == "campus" or any(tok in rec_type for tok in ("校招", "秋招", "春招", "届")):
        return "校招"
    return "未知"


def extract_wecruit_urls_from_deepoffer(payload: dict[str, Any]) -> list[tuple[str, str]]:
    """Extract (company, url) pairs pointing to wecruit.hotjob.cn portals from DeepOffer payload."""
    items = (payload.get("data") or {}).get("items") or []
    found: list[tuple[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        url = str(item.get("apply_url") or "").strip()
        if "wecruit.hotjob.cn/su" in url.lower():
            comp = str(item.get("company_name") or item.get("company") or "").strip()
            found.append((comp, url))
    return found


def parse_deepoffer_jobs(
    payload: dict[str, Any],
    *,
    exclude_social: bool = True,
) -> list[dict[str, Any]]:
    """Parse one DeepOffer API v1 jobs response page into standardized job dictionaries."""
    items = (payload.get("data") or {}).get("items") or []
    jobs: list[dict[str, Any]] = []

    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("status") not in (None, 1):
            continue

        company = str(item.get("company_name") or item.get("company") or "").strip()
        title = str(item.get("title") or "").strip()
        if not company or not title or title in _STUB_TITLES:
            continue

        job_type = _resolve_deepoffer_job_type(item)
        if exclude_social and job_type == "社招":
            continue

        deadline, is_expired = _normalize_deepoffer_deadline(
            item.get("deadline") or item.get("apply_end_date")
        )
        if is_expired:
            continue

        loc_raw = str(item.get("work_location") or item.get("location") or "").strip()
        apply_url = str(item.get("apply_url") or item.get("announcement_url") or "").strip()
        apply_channel, apply_target, priority_rank = infer_channel(apply_url, "", "deepoffer")

        desc = str(item.get("description") or "").strip()
        if desc in {"/", "-", "无"}:
            desc = ""
        req = str(item.get("requirements") or "").strip()
        positions = str(item.get("positions") or "").strip()
        major = str(item.get("major_required") or "").strip()
        edu = str(item.get("education_required") or "").strip()
        company_type = str(item.get("company_type") or "").strip()
        rec_type = str(item.get("recruitment_type") or "").strip()
        announcement_url = str(item.get("announcement_url") or "").strip()

        jd_parts = [
            f"【企业性质】{company_type}" if company_type else "",
            f"【招聘类型】{rec_type}" if rec_type else "",
            f"【学历要求】{edu}" if edu else "",
            f"【专业要求】{major}" if major else "",
            f"【涵盖岗位】{positions}" if positions and positions != title else "",
            f"【职位描述】{desc}" if desc else "",
            f"【任职要求】{req}" if req else "",
            f"【招聘公告】{announcement_url}" if announcement_url and announcement_url != apply_url else "",
        ]
        jd_text = "\n".join(p for p in jd_parts if p) or title

        company_logo_url = normalize_logo_url(
            str(item.get("company_logo") or item.get("logo") or item.get("logo_url") or ""),
            base_url="https://www.deepoffer.cn",
        )

        jobs.append(
            {
                "source": "deepoffer",
                "source_job_id": str(item.get("id") or ""),
                "company": company,
                "title": title,
                "cities": split_cities(loc_raw),
                "job_type": job_type,
                "jd_text": jd_text,
                "url": apply_url or announcement_url,
                "apply_channel": apply_channel,
                "apply_target": apply_target or announcement_url,
                "deadline": deadline,
                "industry": str(item.get("industry") or "").strip(),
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


class DeepOfferPublicAdapter:
    """Fetches public campus recruitment directory entries from api.deepoffer.cn."""

    source_name = "deepoffer"

    def __init__(
        self,
        *,
        max_pages: int = 3,
        page_size: int = 20,
        exclude_social: bool = True,
        request_delay_sec: float = 0.25,
    ) -> None:
        self.max_pages = max(1, max_pages)
        self.page_size = max(1, min(page_size, 20))
        self.exclude_social = exclude_social
        self.request_delay_sec = max(0.0, request_delay_sec)
        self.discovered_wecruit_portals: list[tuple[str, str]] = []

    def fetch_jobs(self) -> Iterator[dict[str, Any]]:
        seen_hashes: set[str] = set()
        self.discovered_wecruit_portals = []

        with httpx.Client(timeout=15.0, follow_redirects=True, trust_env=False) as client:
            for page in range(1, self.max_pages + 1):
                try:
                    resp = client.get(
                        DEEPOFFER_API_URL,
                        params={"page": page, "pageSize": self.page_size},
                        headers=_HEADERS,
                    )
                    resp.raise_for_status()
                    payload = resp.json()
                except (httpx.HTTPError, ValueError):
                    break

                if payload.get("code") != 200:
                    break

                self.discovered_wecruit_portals.extend(extract_wecruit_urls_from_deepoffer(payload))
                raw_items = (payload.get("data") or {}).get("items") or []
                if not raw_items:
                    break
                parsed = parse_deepoffer_jobs(payload, exclude_social=self.exclude_social)
                for item in parsed:
                    h = item["dedup_hash"]
                    if h in seen_hashes:
                        continue
                    seen_hashes.add(h)
                    yield item

                if len(raw_items) < self.page_size:
                    break
                if self.request_delay_sec > 0 and page < self.max_pages:
                    time.sleep(self.request_delay_sec)
