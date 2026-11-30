"""Public Enterprise ATS adapter for Beisen/Dayee WeCruit portals (wecruit.hotjob.cn)."""

from __future__ import annotations

import re
import time
from collections.abc import Iterable, Iterator, Sequence
from datetime import datetime
from typing import Any

import httpx

from ..company_logo import normalize_logo_url
from .base import compute_dedup_hash, infer_channel

WECRUIT_LIST_URL_TEMPLATE = "https://wecruit.hotjob.cn/wecruit/positionInfo/listPosition/{site_id}"
WECRUIT_PORTAL_URL_TEMPLATE = "https://wecruit.hotjob.cn/{site_id}/pb/school.html"

WECRUIT_SITE_ID_RE = re.compile(r"(SU[0-9a-fA-F]{16,})")

# Verified enterprise/SOE campus portals hosted on wecruit.hotjob.cn
DEFAULT_WECRUIT_PORTALS: tuple[tuple[str, str], ...] = (
    ("特变电工", "SU612f55eebef57c0616450aa2"),
    ("中国电信-天翼云", "SU62b2ae672f9d24458d72f9cc"),
    ("中联重科", "SU60a6449a2f9d2430fdc11a19"),
    ("中伟股份", "SU61ebbdfdbef57c632beecbc5"),
    ("洛阳钼业", "SU67e513c01c240e188726a2e9"),
    ("国机重装", "SU66c1ffa81eb8054b1a691126"),
    ("泉峰科技", "SU6396cdcc0dcad40b2a419d69"),
    ("双环传动", "SU63e33df0bef57c62009492b4"),
    ("高仙机器人", "SU6629d2ce1eb8053acd8065ac"),
)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}


def extract_wecruit_portals_from_pairs(pairs: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    """Extract unique (company_name, site_id) tuples from portal (company, url) pairs."""
    seen_ids: set[str] = set()
    portals: list[tuple[str, str]] = []
    for company, url in pairs:
        m = WECRUIT_SITE_ID_RE.search(url or "")
        if not m:
            continue
        site_id = m.group(1)
        if site_id in seen_ids:
            continue
        seen_ids.add(site_id)
        clean_company = (company or "").strip()
        portals.append((clean_company, site_id))
    return portals


def _parse_wecruit_cities(raw_location: str | None) -> list[str]:
    text = (raw_location or "").strip()
    if not text:
        return []
    cities: list[str] = []
    for seg in re.split(r"[,，、;/|\s]+", text):
        token = seg.strip()
        if not token or token in {"全国", "不限", "全部地区", "全部", "其它", "其他"}:
            continue
        # Handle "扬州市-高邮市" or "北京市-海淀区"
        primary = token.split("-")[0].strip()
        if len(primary) >= 3 and primary.endswith("市"):
            primary = primary[:-1]
        if primary and primary not in cities:
            cities.append(primary)
    return cities


def _parse_wecruit_date(raw_date: Any, *, long_term: Any = 0) -> tuple[str, bool]:
    """Return (YYYY-MM-DD, is_expired) for Beisen WeCruit date strings."""
    text = str(raw_date or "").strip()
    if not text or str(long_term) == "1" or text.startswith(("3000", "2099", "9999")):
        return "", False
    date_part = text[:10]
    try:
        dt = datetime.strptime(date_part, "%Y-%m-%d").date()
        return date_part, dt < datetime.now().date()
    except ValueError:
        return "", False


def parse_wecruit_positions(
    payload: dict[str, Any],
    *,
    site_id: str,
    fallback_company: str = "",
    exclude_social: bool = True,
) -> list[dict[str, Any]]:
    """Parse one page of wecruit positionInfo/listPosition JSON into standard job dicts."""
    data = payload.get("data") or {}
    page_form = data.get("pageForm") or {}
    items = page_form.get("pageData") or []
    jobs: list[dict[str, Any]] = []

    for row in items:
        if not isinstance(row, dict):
            continue
        post_id = str(row.get("postId") or row.get("externalKey") or "").strip()
        title = str(row.get("postName") or "").strip()
        if not post_id or not title:
            continue

        project_name = str(row.get("projectName") or "").strip()
        recruit_type = int(row.get("recruitType") or 1)
        if exclude_social and (recruit_type == 2 or "社招" in project_name or "社会招聘" in project_name):
            continue

        if "实习" in title or "实习" in project_name:
            job_type = "实习"
        elif recruit_type == 1 or "校招" in project_name or "校园" in project_name or "届" in project_name:
            job_type = "校招"
        else:
            job_type = "未知"

        deadline, is_expired = _parse_wecruit_date(
            row.get("endDate"),
            long_term=row.get("longTermRelease"),
        )
        if is_expired:
            continue

        item_comp = str(row.get("company") or "").strip()
        base_comp = (fallback_company or "").strip()
        if base_comp and item_comp and base_comp not in item_comp and item_comp not in base_comp:
            company = f"{base_comp}（{item_comp}）"
        else:
            company = item_comp or base_comp
        if not company:
            continue

        department = str(row.get("department") or "").strip()
        subject = str(row.get("subject") or "").strip()
        post_type_name = str(row.get("postTypeName") or "").strip()
        education = str(row.get("educationStr") or "").strip()
        recruit_num = str(row.get("recruitNumStr") or "").strip()
        work_place = str(row.get("workPlaceStr") or "").strip()
        publish_date, _ = _parse_wecruit_date(row.get("publishDate"))

        url = f"https://wecruit.hotjob.cn/{site_id}/pb/school.html?postId={post_id}"
        apply_channel, apply_target, priority_rank = infer_channel(url, "", "wecruit")

        jd_parts = [
            f"【所属企业】{company}",
            f"【招聘项目】{project_name}" if project_name else "",
            f"【用人部门】{department}" if department else "",
            f"【岗位类别】{post_type_name}" if post_type_name else "",
            f"【适用专业】{subject}" if subject else "",
            f"【学历要求】{education}" if education else "",
            f"【招聘人数】{recruit_num}" if recruit_num else "",
            f"【工作地点】{work_place}" if work_place else "",
            f"【发布时间】{publish_date}" if publish_date else "",
            f"【截止时间】{deadline}" if deadline else "",
        ]
        jd_text = "\n".join(p for p in jd_parts if p)

        company_logo_url = normalize_logo_url(
            str(row.get("companyLogo") or row.get("logo") or data.get("logo") or ""),
            base_url="https://wecruit.hotjob.cn",
        )

        jobs.append(
            {
                "source": "wecruit",
                "source_job_id": f"{site_id}:{post_id}",
                "company": company,
                "title": title,
                "cities": _parse_wecruit_cities(work_place),
                "job_type": job_type,
                "jd_text": jd_text,
                "url": url,
                "apply_channel": apply_channel,
                "apply_target": apply_target,
                "deadline": deadline,
                "industry": post_type_name,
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


class WeCruitPublicAdapter:
    """Drills into enterprise wecruit.hotjob.cn ATS portals to fetch first-party campus jobs."""

    source_name = "wecruit"

    def __init__(
        self,
        *,
        portals: Sequence[tuple[str, str]] | None = None,
        max_portals: int = 20,
        max_pages_per_portal: int = 2,
        page_size: int = 20,
        exclude_social: bool = True,
        request_delay_sec: float = 0.2,
    ) -> None:
        self.portals = list(portals) if portals is not None else list(DEFAULT_WECRUIT_PORTALS)
        self.max_portals = max(1, max_portals)
        self.max_pages_per_portal = max(1, max_pages_per_portal)
        self.page_size = max(1, min(page_size, 50))
        self.exclude_social = exclude_social
        self.request_delay_sec = max(0.0, request_delay_sec)

    def fetch_jobs(self) -> Iterator[dict[str, Any]]:
        seen_hashes: set[str] = set()
        # Deduplicate tenant list while preserving order
        ordered_portals: list[tuple[str, str]] = []
        seen_site_ids: set[str] = set()
        for comp, site_id in self.portals:
            if not site_id or site_id in seen_site_ids:
                continue
            seen_site_ids.add(site_id)
            ordered_portals.append((comp, site_id))
            if len(ordered_portals) >= self.max_portals:
                break

        with httpx.Client(timeout=15.0, follow_redirects=True, trust_env=False) as client:
            for comp, site_id in ordered_portals:
                api_url = WECRUIT_LIST_URL_TEMPLATE.format(site_id=site_id)
                referer = WECRUIT_PORTAL_URL_TEMPLATE.format(site_id=site_id)
                for page in range(1, self.max_pages_per_portal + 1):
                    try:
                        resp = client.post(
                            api_url,
                            data={
                                "recruitType": "1",
                                "currentPage": str(page),
                                "pageSize": str(self.page_size),
                                "isFrompb": "true",
                            },
                            headers={**_HEADERS, "Referer": referer},
                        )
                        resp.raise_for_status()
                        payload = resp.json()
                    except (httpx.HTTPError, ValueError):
                        break

                    if str(payload.get("state") or "") != "200":
                        break

                    parsed = parse_wecruit_positions(
                        payload,
                        site_id=site_id,
                        fallback_company=comp,
                        exclude_social=self.exclude_social,
                    )
                    if not parsed:
                        break
                    for item in parsed:
                        h = item["dedup_hash"]
                        if h in seen_hashes:
                            continue
                        seen_hashes.add(h)
                        yield item

                    total_pages = int(((payload.get("data") or {}).get("pageForm") or {}).get("totalPage") or 1)
                    if page >= total_pages:
                        break
                    if self.request_delay_sec > 0:
                        time.sleep(self.request_delay_sec)
