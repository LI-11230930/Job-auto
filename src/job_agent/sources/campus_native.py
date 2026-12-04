"""Standalone campus recruitment adapters migrated directly into NextStop.

Includes:
- TencentCareersPublicAdapter (careers.tencent.com)
- NeteaseCareersPublicAdapter (hr.163.com)
- GiveMeOCPublicAdapter (givemeoc.com, optional cookie session support)
- AutoLocalCsvAdapter (auto-detects local CSV job tables)
"""

from __future__ import annotations

import csv
import html as html_lib
import json
import math
import re
import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from .base import compute_dedup_hash, infer_channel, split_cities

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9",
}


def _map_batch_to_job_type(batch: str, title: str = "") -> str:
    text = f"{batch} {title}".strip()
    if "实习" in text:
        return "实习"
    if any(k in text for k in ("秋招", "春招", "校招", "校园招聘", "管培")):
        return "校招"
    if "社招" in text:
        return "社招"
    return "校招"


class TencentCareersPublicAdapter:
    """Direct public adapter for careers.tencent.com (no login required)."""

    source_name = "tencent_careers"
    endpoint = "https://careers.tencent.com/tencentcareer/api/post/Query"

    def __init__(self, *, max_pages: int = 3, page_size: int = 30, exclude_social: bool = True) -> None:
        self.max_pages = max(1, max_pages)
        self.page_size = max(10, min(50, page_size))
        self.exclude_social = exclude_social

    def fetch_jobs(self) -> Iterator[dict[str, Any]]:
        seen: set[str] = set()
        with httpx.Client(headers=_HEADERS, timeout=12.0, trust_env=False, follow_redirects=True) as client:
            for page in range(1, self.max_pages + 1):
                params = {
                    "pageIndex": page,
                    "pageSize": self.page_size,
                    "language": "zh-cn",
                    "area": "cn",
                }
                resp = client.get(self.endpoint, params=params)
                resp.raise_for_status()
                reply = resp.json()
                if reply.get("Code") != 200:
                    break
                data = reply.get("Data") or {}
                rows = data.get("Posts") or []
                if not isinstance(rows, list) or not rows:
                    break
                for row in rows:
                    if not isinstance(row, dict) or row.get("IsValid") is False:
                        continue
                    if row.get("CountryName") and row.get("CountryName") != "中国":
                        continue
                    post_id = str(row.get("PostId") or "").strip()
                    title = str(row.get("RecruitPostName") or "").strip()
                    if not post_id or not title or post_id in seen:
                        continue
                    seen.add(post_id)

                    is_intern = "实习" in title
                    is_campus = any(w in title for w in ("秋招", "春招", "校园招聘", "校招", "实习"))
                    job_type = "实习" if is_intern else ("校招" if is_campus else "社招")
                    if self.exclude_social and job_type == "社招":
                        continue

                    url = f"https://careers.tencent.com/jobdesc.html?postId={post_id}"
                    cities = split_cities(str(row.get("LocationName") or ""))
                    jd_text = "\n".join(
                        part
                        for part in (
                            f"【岗位职责】\n{row.get('Responsibility') or ''}".strip(),
                            f"【任职要求】\n{row.get('RequireWorkYearsName') or ''}".strip(),
                        )
                        if part
                    )[:8000]
                    apply_channel, apply_target, priority_rank = infer_channel(url, "", self.source_name)
                    yield {
                        "source": self.source_name,
                        "source_job_id": post_id,
                        "company": "腾讯",
                        "title": title,
                        "cities": cities,
                        "job_type": job_type,
                        "apply_channel": apply_channel,
                        "apply_target": apply_target,
                        "priority_rank": priority_rank,
                        "url": url,
                        "jd_text": jd_text,
                        "status": "active",
                        "dedup_hash": compute_dedup_hash(
                            company="腾讯", title=title, job_type=job_type, official_req_id=post_id
                        ),
                    }
                time.sleep(0.15)


class NeteaseCareersPublicAdapter:
    """Direct public adapter for hr.163.com (no login required)."""

    source_name = "netease_careers"
    endpoint = "https://hr.163.com/api/hr163/position/queryPage"

    def __init__(self, *, max_pages: int = 3, page_size: int = 30, exclude_social: bool = True) -> None:
        self.max_pages = max(1, max_pages)
        self.page_size = max(10, min(50, page_size))
        self.exclude_social = exclude_social

    def fetch_jobs(self) -> Iterator[dict[str, Any]]:
        seen: set[str] = set()
        with httpx.Client(headers=_HEADERS, timeout=12.0, trust_env=False, follow_redirects=True) as client:
            for page in range(1, self.max_pages + 1):
                resp = client.post(
                    self.endpoint,
                    json={"currentPage": page, "pageSize": self.page_size},
                )
                resp.raise_for_status()
                reply = resp.json()
                if reply.get("code") != 200:
                    break
                data = reply.get("data") or {}
                rows = data.get("list") or []
                if not isinstance(rows, list) or not rows:
                    break
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    post_id = str(row.get("id") or "").strip()
                    title = str(row.get("name") or "").strip()
                    if not post_id or not title or post_id in seen:
                        continue
                    seen.add(post_id)

                    is_intern = str(row.get("workType") or "") == "1" or "实习" in title
                    is_campus = is_intern or any(w in title for w in ("秋招", "春招", "校园招聘", "校招"))
                    job_type = "实习" if is_intern else ("校招" if is_campus else "社招")
                    if self.exclude_social and job_type == "社招":
                        continue

                    url = f"https://hr.163.com/job-detail.html?id={post_id}"
                    loc_list = row.get("workPlaceNameList") or []
                    cities = split_cities("、".join(str(x) for x in loc_list if x))
                    jd_text = "\n".join(
                        part
                        for part in (
                            f"【岗位职责】\n{row.get('description') or ''}".strip(),
                            f"【任职要求】\n{row.get('requirement') or ''}".strip(),
                        )
                        if part
                    )[:8000]
                    updated = ""
                    try:
                        ts = row.get("updateTime")
                        if ts:
                            updated = (
                                datetime.fromtimestamp(float(ts) / 1000.0, ZoneInfo("Asia/Shanghai"))
                                .date()
                                .isoformat()
                            )
                    except (ValueError, TypeError, OSError):
                        updated = ""

                    apply_channel, apply_target, priority_rank = infer_channel(url, "", self.source_name)
                    yield {
                        "source": self.source_name,
                        "source_job_id": post_id,
                        "company": "网易",
                        "title": title,
                        "cities": cities,
                        "job_type": job_type,
                        "apply_channel": apply_channel,
                        "apply_target": apply_target,
                        "priority_rank": priority_rank,
                        "url": url,
                        "jd_text": jd_text,
                        "updated_at": updated,
                        "status": "active",
                        "dedup_hash": compute_dedup_hash(
                            company="网易", title=title, job_type=job_type, official_req_id=post_id
                        ),
                    }
                time.sleep(0.15)


class GiveMeOCPublicAdapter:
    """Standalone adapter for givemeoc.com campus recruitment table."""

    source_name = "givemeoc"
    home_url = "https://www.givemeoc.com/"
    ajax_url = "https://www.givemeoc.com/wp-admin/admin-ajax.php"
    hidden_placeholders = frozenset({"会员可见", "登录后可见", "登录", "", "-", "…"})

    def __init__(
        self,
        *,
        max_pages: int = 4,
        exclude_social: bool = True,
        cookie_path: Path | None = None,
    ) -> None:
        self.max_pages = max(1, max_pages)
        self.exclude_social = exclude_social
        self.cookie_path = cookie_path

    def _load_cookies(self) -> dict[str, str]:
        if not self.cookie_path or not self.cookie_path.is_file():
            return {}
        try:
            raw = json.loads(self.cookie_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, list):
            return {}
        now = time.time()
        out: dict[str, str] = {}
        for item in raw:
            if not isinstance(item, dict) or not item.get("name"):
                continue
            expires = item.get("expires") or 0
            if expires and float(expires) < now:
                continue
            out[str(item["name"])] = str(item.get("value") or "")
        return out

    def _strip_tags(self, fragment: str) -> str:
        text = re.sub(r"<[^>]+>", " ", fragment)
        return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()

    def _clean_cell_html(self, fragment: str) -> str:
        text = self._strip_tags(fragment)
        if text in self.hidden_placeholders or "会员可见" in text or "登录后可见" in text:
            return ""
        return text

    def _clean_link_html(self, fragment: str) -> str:
        for m in re.finditer(r'href=["\']([^"\']+)["\']', fragment, re.IGNORECASE):
            href = html_lib.unescape(m.group(1)).strip()
            if href and href != "#" and not href.startswith("javascript:"):
                return href
        return ""

    def _parse_rows(self, html_fragment: str) -> list[dict[str, str]]:
        rows: list[dict[str, str]] = []
        tr_re = re.compile(r'<tr\b[^>]*\bdata-id=["\']([^"\']+)["\'][^>]*>(.*?)</tr>', re.IGNORECASE | re.DOTALL)
        td_re = re.compile(r'<td\b[^>]*\bclass=["\']([^"\']+)["\'][^>]*>(.*?)</td>', re.IGNORECASE | re.DOTALL)
        for tr_m in tr_re.finditer(html_fragment):
            row_id = tr_m.group(1).strip()
            tr_body = tr_m.group(2)
            cells: dict[str, str] = {}
            for td_m in td_re.finditer(tr_body):
                cls_tokens = td_m.group(1).split()
                td_inner = td_m.group(2)
                for tok in cls_tokens:
                    if tok.startswith("crt-col-"):
                        cells[tok] = td_inner
            rows.append(
                {
                    "row_id": row_id,
                    "company": self._strip_tags(cells.get("crt-col-company", "")),
                    "company_type": self._strip_tags(cells.get("crt-col-type", "")),
                    "industry": self._strip_tags(cells.get("crt-col-industry", "")),
                    "batch": self._strip_tags(cells.get("crt-col-recruitment-type", "")),
                    "target": self._strip_tags(cells.get("crt-col-target", "")),
                    "deadline": self._strip_tags(cells.get("crt-col-deadline", "")),
                    "location": self._clean_cell_html(cells.get("crt-col-location", "")),
                    "position": self._clean_cell_html(cells.get("crt-col-position", "")),
                    "apply_url": self._clean_link_html(cells.get("crt-col-apply", ""))
                    or self._clean_link_html(cells.get("crt-col-announce", "")),
                }
            )
        return rows

    def fetch_jobs(self) -> Iterator[dict[str, Any]]:
        cookies = self._load_cookies()
        with httpx.Client(
            headers=_HEADERS,
            cookies=cookies or None,
            timeout=14.0,
            trust_env=False,
            follow_redirects=True,
        ) as client:
            resp = client.get(self.home_url)
            resp.raise_for_status()
            html = resp.text
            nonce_match = re.search(r"crt_ajax\s*=\s*(\{.*?\})\s*;", html, re.DOTALL)
            nonce = ""
            if nonce_match:
                try:
                    nonce = str(json.loads(nonce_match.group(1)).get("nonce") or "")
                except ValueError:
                    nonce = ""

            all_rows = self._parse_rows(html)
            total_match = re.search(r"共\s*(?:<[^>]+>)?\s*(\d+)\s*(?:<[^>]+>)?\s*条", html)
            reported_total = int(total_match.group(1)) if total_match else len(all_rows)
            pages_to_fetch = min(self.max_pages, max(1, math.ceil(reported_total / 30)))

            if nonce and pages_to_fetch > 1:
                for pg in range(2, pages_to_fetch + 1):
                    try:
                        p_resp = client.post(
                            self.ajax_url,
                            data={"action": "filter_companies", "nonce": nonce, "paged": str(pg)},
                        )
                        if p_resp.status_code == 200:
                            payload = p_resp.json()
                            if payload.get("success"):
                                all_rows.extend(self._parse_rows(str((payload.get("data") or {}).get("html") or "")))
                    except (httpx.HTTPError, ValueError):
                        break
                    time.sleep(0.15)

        seen: set[str] = set()
        for row in all_rows:
            company = row.get("company", "").strip()
            if not company:
                continue
            rid = row.get("row_id") or f"{company}_{row.get('batch', '')}"
            if rid in seen:
                continue
            seen.add(rid)

            title = row.get("position") or f"{row.get('batch') or '校招'}综合岗位"
            job_type = _map_batch_to_job_type(row.get("batch", ""), title)
            if self.exclude_social and job_type == "社招":
                continue

            cities = split_cities(row.get("location", ""))
            url = row.get("apply_url") or self.home_url
            jd_parts = [
                f"行业：{row['industry']}" if row.get("industry") else "",
                f"企业性质：{row['company_type']}" if row.get("company_type") else "",
                f"招聘批次：{row['batch']}" if row.get("batch") else "",
                f"面向届次：{row['target']}" if row.get("target") else "",
                f"投递截止：{row['deadline']}" if row.get("deadline") else "",
            ]
            jd_text = " | ".join(p for p in jd_parts if p)
            apply_channel, apply_target, priority_rank = infer_channel(url, "", self.source_name)
            yield {
                "source": self.source_name,
                "source_job_id": rid,
                "company": company,
                "title": title,
                "cities": cities,
                "job_type": job_type,
                "apply_channel": apply_channel,
                "apply_target": apply_target,
                "priority_rank": priority_rank,
                "url": url,
                "jd_text": jd_text,
                "deadline": row.get("deadline", ""),
                "status": "active",
                "dedup_hash": compute_dedup_hash(company=company, title=title, job_type=job_type),
            }


class AutoLocalCsvAdapter:
    """Ingests jobs from any auto-detected local CSV tables."""

    source_name = "local_csv"

    def __init__(self, csv_paths: list[Path], *, exclude_social: bool = True) -> None:
        self.csv_paths = [p for p in csv_paths if p.is_file()]
        self.exclude_social = exclude_social

    def fetch_jobs(self) -> Iterator[dict[str, Any]]:
        for csv_path in self.csv_paths:
            try:
                text = csv_path.read_text(encoding="utf-8-sig")
            except UnicodeDecodeError:
                try:
                    text = csv_path.read_text(encoding="gb18030", errors="ignore")
                except OSError:
                    continue
            except OSError:
                continue

            reader = csv.DictReader(text.splitlines())
            for idx, row in enumerate(reader, start=1):
                if not isinstance(row, dict):
                    continue
                company = str(
                    row.get("公司名称") or row.get("公司") or row.get("企业名称") or row.get("company") or ""
                ).strip()
                title = str(
                    row.get("岗位名称") or row.get("岗位") or row.get("职位") or row.get("title") or row.get("position") or ""
                ).strip()
                if not company:
                    continue
                if not title:
                    title = "校招综合岗位"
                batch = str(row.get("招聘类型") or row.get("批次") or row.get("batch") or "").strip()
                job_type = _map_batch_to_job_type(batch, title)
                if self.exclude_social and job_type == "社招":
                    continue
                loc = str(row.get("工作地点") or row.get("城市") or row.get("location") or "").strip()
                cities = split_cities(loc)
                url = str(
                    row.get("投递链接") or row.get("网申链接") or row.get("链接") or row.get("apply_url") or row.get("url") or ""
                ).strip()
                jd_text = str(row.get("岗位职责") or row.get("岗位描述") or row.get("description") or "").strip()
                apply_channel, apply_target, priority_rank = infer_channel(url, "", self.source_name)
                yield {
                    "source": f"local_csv:{csv_path.stem}",
                    "source_job_id": f"{csv_path.stem}_{idx}",
                    "company": company,
                    "title": title,
                    "cities": cities,
                    "job_type": job_type,
                    "apply_channel": apply_channel,
                    "apply_target": apply_target,
                    "priority_rank": priority_rank,
                    "url": url,
                    "jd_text": jd_text[:6000],
                    "status": "active",
                    "dedup_hash": compute_dedup_hash(company=company, title=title, job_type=job_type),
                }
