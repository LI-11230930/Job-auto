"""Public SSR adapter & WOFF font decoder for Shixiseng (实习僧, shixiseng.com)."""

from __future__ import annotations

import html as _html
import json
import re
import struct
import threading
import time
import zlib
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import quote, urljoin

import httpx

from ..company_logo import normalize_logo_url
from .base import compute_dedup_hash, infer_channel, split_cities

DEFAULT_SHIXISENG_KEYWORDS: tuple[str, ...] = ("数据分析", "产品", "运营", "管培", "财务")
DEFAULT_SHIXISENG_CITIES: tuple[str, ...] = ("全国", "北京", "上海", "深圳", "杭州", "成都")

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

_PUA_RE = re.compile(r"[\ue000-\uf8ff]")
_HEX_ENTITY_RE = re.compile(r"&#x([0-9a-fA-F]{4});?")
_CARD_SPLIT_RE = re.compile(r'<div[^>]*data-intern-id="([^"]+)"[^>]*>')
_FONT_URL_RE = re.compile(
    r"url\(['\"]?((?:https?://[^'\")]+)?/interns/iconfonts/file[^'\")]*)['\"]?\)",
    re.IGNORECASE,
)

# Subset of Apple Mac standard glyph names (indices 0..97) for SFNT/WOFF post v2.0 tables.
_MAC_STANDARD_NAMES: tuple[str, ...] = (
    ".notdef", ".null", "nonmarkingreturn", "space", "exclam", "quotedbl", "numbersign", "dollar",
    "percent", "ampersand", "quotesingle", "parenleft", "parenright", "asterisk", "plus", "comma",
    "hyphen", "period", "slash", "zero", "one", "two", "three", "four", "five", "six", "seven",
    "eight", "nine", "colon", "semicolon", "less", "equal", "greater", "question", "at",
    "A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L", "M", "N", "O", "P", "Q", "R",
    "S", "T", "U", "V", "W", "X", "Y", "Z", "bracketleft", "backslash", "bracketright",
    "asciicircum", "underscore", "grave", "a", "b", "c", "d", "e", "f", "g", "h", "i", "j", "k",
    "l", "m", "n", "o", "p", "q", "r", "s", "t", "u", "v", "w", "x", "y", "z",
)
_MAC_CHAR_MAP: dict[str, str] = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "hyphen": "-", "period": ".", "slash": "/", "plus": "+", "space": " ",
}


def decode_shixiseng_woff_cmap(font_bytes: bytes) -> dict[int, str]:
    """Decode Shixiseng WOFF/TTF iconfont into `{codepoint: real_char}` in pure Python."""
    if not font_bytes or len(font_bytes) < 16:
        return {}
    tables: dict[str, bytes] = {}
    try:
        if font_bytes[:4] == b"wOFF":
            if len(font_bytes) < 44:
                return {}
            _, _, _, num_tables = struct.unpack(">4sIIH", font_bytes[:14])
            pos = 44
            for _ in range(num_tables):
                if pos + 20 > len(font_bytes):
                    break
                tag, offset, comp_len, orig_len, _ = struct.unpack(
                    ">4sIIII", font_bytes[pos : pos + 20]
                )
                pos += 20
                raw = font_bytes[offset : offset + comp_len]
                tbl = zlib.decompress(raw) if comp_len < orig_len else raw
                tables[tag.decode("ascii", errors="ignore")] = tbl
        else:
            _, num_tables = struct.unpack(">IH", font_bytes[:6])
            pos = 12
            for _ in range(num_tables):
                if pos + 16 > len(font_bytes):
                    break
                tag, _, offset, length = struct.unpack(">4sIII", font_bytes[pos : pos + 16])
                pos += 16
                tables[tag.decode("ascii", errors="ignore")] = font_bytes[offset : offset + length]
    except (struct.error, zlib.error, ValueError):
        return {}

    post = tables.get("post", b"")
    cmap = tables.get("cmap", b"")
    if len(post) < 34 or len(cmap) < 4:
        return {}

    try:
        ver_maj, ver_min = struct.unpack(">HH", post[:4])
        if (ver_maj, ver_min) != (2, 0):
            return {}
        num_glyphs = struct.unpack(">H", post[32:34])[0]
        if 34 + 2 * num_glyphs > len(post):
            return {}
        name_indices = struct.unpack(f">{num_glyphs}H", post[34 : 34 + 2 * num_glyphs])
        p = 34 + 2 * num_glyphs
        extra_names: list[str] = []
        while p < len(post):
            nlen = post[p]
            p += 1
            extra_names.append(post[p : p + nlen].decode("latin1", errors="replace"))
            p += nlen

        gid_to_name: dict[int, str] = {}
        for gid, nidx in enumerate(name_indices):
            if nidx < 258:
                gid_to_name[gid] = (
                    _MAC_STANDARD_NAMES[nidx] if nidx < len(_MAC_STANDARD_NAMES) else ""
                )
            else:
                ei = nidx - 258
                gid_to_name[gid] = extra_names[ei] if ei < len(extra_names) else ""

        _, num_sub = struct.unpack(">HH", cmap[:4])
        cp_to_gid: dict[int, int] = {}
        for s in range(num_sub):
            sub_pos = 4 + s * 8
            if sub_pos + 8 > len(cmap):
                break
            _, _, off = struct.unpack(">HHI", cmap[sub_pos : sub_pos + 8])
            if off + 2 > len(cmap):
                continue
            fmt = struct.unpack(">H", cmap[off : off + 2])[0]
            if fmt == 4 and off + 14 <= len(cmap):
                seg_count = struct.unpack(">H", cmap[off + 6 : off + 8])[0] // 2
                end_off = off + 14
                start_off = end_off + 2 * seg_count + 2
                delta_off = start_off + 2 * seg_count
                range_off = delta_off + 2 * seg_count
                if range_off + 2 * seg_count > len(cmap):
                    continue
                end_codes = struct.unpack(f">{seg_count}H", cmap[end_off : end_off + 2 * seg_count])
                start_codes = struct.unpack(
                    f">{seg_count}H", cmap[start_off : start_off + 2 * seg_count]
                )
                id_deltas = struct.unpack(
                    f">{seg_count}h", cmap[delta_off : delta_off + 2 * seg_count]
                )
                id_range_offsets = struct.unpack(
                    f">{seg_count}H", cmap[range_off : range_off + 2 * seg_count]
                )
                for i in range(seg_count):
                    sc, ec, delta, ro = (
                        start_codes[i],
                        end_codes[i],
                        id_deltas[i],
                        id_range_offsets[i],
                    )
                    if sc == 0xFFFF and ec == 0xFFFF:
                        break
                    for cp in range(sc, ec + 1):
                        if ro == 0:
                            gid = (cp + delta) & 0xFFFF
                        else:
                            g_pos = range_off + 2 * i + ro + 2 * (cp - sc)
                            if g_pos + 2 > len(cmap):
                                continue
                            gid = struct.unpack(">H", cmap[g_pos : g_pos + 2])[0]
                            if gid != 0:
                                gid = (gid + delta) & 0xFFFF
                        if gid != 0:
                            cp_to_gid[cp] = gid
                if cp_to_gid:
                    break
            elif fmt == 12 and off + 16 <= len(cmap):
                num_groups = struct.unpack(">I", cmap[off + 12 : off + 16])[0]
                g_off = off + 16
                for _ in range(num_groups):
                    if g_off + 12 > len(cmap):
                        break
                    sc, ec, start_gid = struct.unpack(">III", cmap[g_off : g_off + 12])
                    g_off += 12
                    for cp in range(sc, min(ec + 1, sc + 4096)):
                        gid = start_gid + (cp - sc)
                        if gid != 0:
                            cp_to_gid[cp] = gid
                if cp_to_gid:
                    break
    except (struct.error, ValueError):
        return {}

    mapping: dict[int, str] = {}
    for cp, gid in cp_to_gid.items():
        gname = gid_to_name.get(gid, "")
        if gname.startswith("uni"):
            hex_part = gname[3:]
            if re.fullmatch(r"[0-9a-fA-F]{2,6}", hex_part):
                try:
                    mapping[cp] = chr(int(hex_part, 16))
                except ValueError:
                    pass
        elif gname in _MAC_CHAR_MAP:
            mapping[cp] = _MAC_CHAR_MAP[gname]
        elif len(gname) == 1:
            mapping[cp] = gname
    return mapping


def extract_shixiseng_font_url(html_text: str) -> str:
    """Return the absolute URL of Shixiseng's dynamic obfuscation iconfont if present."""
    m = _FONT_URL_RE.search(html_text or "")
    if not m:
        return ""
    return urljoin("https://www.shixiseng.com", m.group(1).strip())


def fetch_shixiseng_font_map(
    html_text: str,
    *,
    client: httpx.Client | None = None,
    cache: dict[str, dict[int, str]] | None = None,
    cache_lock: threading.Lock | None = None,
) -> dict[int, str]:
    """Fetch and decode the WOFF iconfont referenced by a Shixiseng HTML page."""
    font_url = extract_shixiseng_font_url(html_text)
    if not font_url:
        return {}
    if cache is not None:
        if cache_lock is not None:
            with cache_lock:
                if font_url in cache:
                    return cache[font_url]
        elif font_url in cache:
            return cache[font_url]
    try:
        if client is not None:
            resp = client.get(font_url)
            resp.raise_for_status()
            data = resp.content
        else:
            with httpx.Client(
                headers=_HEADERS,
                timeout=10.0,
                follow_redirects=True,
                trust_env=False,
            ) as tmp_client:
                resp = tmp_client.get(font_url)
                resp.raise_for_status()
                data = resp.content
        fmap = decode_shixiseng_woff_cmap(data)
    except httpx.HTTPError:
        fmap = {}
    if cache is not None and fmap:
        if cache_lock is not None:
            with cache_lock:
                cache[font_url] = fmap
        else:
            cache[font_url] = fmap
    return fmap


def _clean_shixiseng_text(raw: str, font_map: dict[int, str] | None = None) -> str:
    fmap = font_map or {}

    def _replace_hex(m: re.Match[str]) -> str:
        cp = int(m.group(1), 16)
        if cp in fmap:
            return fmap[cp]
        try:
            return chr(cp)
        except ValueError:
            return ""

    text = _HEX_ENTITY_RE.sub(_replace_hex, raw or "")
    text = _html.unescape(text)
    if fmap:
        text = "".join(fmap.get(ord(ch), ch) for ch in text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = _PUA_RE.sub("", text)
    return " ".join(text.split())


def decode_shixiseng_text(raw: str, font_map: dict[int, str] | None = None) -> str:
    """Public helper to decode Shixiseng PUA/HTML-entity text using an optional WOFF cmap."""
    return _clean_shixiseng_text(raw, font_map=font_map)


def _extract_company_logo_from_html(scope: str) -> str:
    for m in re.finditer(r"<img\b([^>]+)>", scope, re.IGNORECASE | re.DOTALL):
        attrs_raw = m.group(1)
        if re.search(r'class="[^"]*(?:vip|icon|badge)[^"]*"', attrs_raw, re.IGNORECASE):
            continue
        src_m = re.search(r'(?:data-src|src)\s*=\s*"([^"]+)"', attrs_raw, re.IGNORECASE)
        if not src_m:
            src_m = re.search(r"(?:data-src|src)\s*=\s*'([^']+)'", attrs_raw, re.IGNORECASE)
        if src_m:
            norm = normalize_logo_url(src_m.group(1), base_url="https://www.shixiseng.com")
            if norm:
                return norm
    return ""


def _extract_company_from_card(block: str, font_map: dict[int, str] | None) -> tuple[str, str, str, str]:
    """Extract (company, industry, company_scale, company_logo_url) scoped to the card's company column."""
    comp_section_m = re.search(
        r'<div[^>]*class="[^"]*intern-detail__company[^"]*"[^>]*>(.*?)</div>\s*</div>',
        block,
        re.DOTALL,
    ) or re.search(
        r'<div[^>]*class="[^"]*intern-detail__company[^"]*"[^>]*>(.*?)<div[^>]*advantage-wrap',
        block,
        re.DOTALL,
    )
    comp_scope = comp_section_m.group(1) if comp_section_m else block

    comp_m = (
        re.search(r'<a[^>]*title="([^"]+)"[^>]*class="title ellipsis"', comp_scope)
        or re.search(r'<a[^>]*class="title ellipsis"[^>]*>([^<]+)</a>', comp_scope)
        or re.search(r'<a[^>]*href="[^"]*/com/[^"]*"[^>]*>(.*?)</a>', comp_scope, re.DOTALL)
    )
    company = _clean_shixiseng_text(comp_m.group(1), font_map) if comp_m else ""
    company_logo_url = _extract_company_logo_from_html(comp_scope)

    industry = ""
    scale = ""
    if comp_section_m:
        tip_m = re.search(r'<p[^>]*class="tip"[^>]*>(.*?)</p>', comp_scope, re.DOTALL)
        if tip_m:
            tip_html = tip_m.group(1)
            ind_m = re.search(r'class="ellipsis"[^>]*>(.*?)</span>', tip_html, re.DOTALL)
            if ind_m:
                industry = _clean_shixiseng_text(ind_m.group(1), font_map)
            sc_m = re.search(r'class="font"[^>]*>(.*?)</span>', tip_html, re.DOTALL)
            if sc_m:
                scale = _clean_shixiseng_text(sc_m.group(1), font_map)
    return company, industry, scale, company_logo_url


def parse_shixiseng_html(
    html_text: str,
    *,
    font_map: dict[int, str] | None = None,
) -> list[dict[str, Any]]:
    """Parse Shixiseng Nuxt SSR search result cards cleanly with optional WOFF font decoding."""
    parts = _CARD_SPLIT_RE.split(html_text)
    if len(parts) < 3:
        return []

    jobs: list[dict[str, Any]] = []
    # parts alternates: [prefix, intern_id_1, block_1, intern_id_2, block_2, ...]
    for idx in range(1, len(parts) - 1, 2):
        intern_id = parts[idx].strip()
        block = parts[idx + 1][:4500]
        url_m = re.search(r'href="(https://www\.shixiseng\.com/intern/[^"?]+)', block)
        if not url_m:
            continue
        detail_url = url_m.group(1).strip()

        title_m = re.search(r'class="title ellipsis font"[^>]*>(.*?)</a>', block, re.DOTALL)
        title = _clean_shixiseng_text(title_m.group(1), font_map) if title_m else ""

        company, industry, scale, company_logo_url = _extract_company_from_card(block, font_map)
        if not company or not title:
            continue

        city_m = re.search(r'class="city ellipsis"[^>]*>(.*?)</span>', block, re.DOTALL)
        raw_city = _clean_shixiseng_text(city_m.group(1), font_map) if city_m else ""
        cities = split_cities(raw_city)

        pay_m = re.search(r'class="day font"[^>]*>(.*?)</span>', block, re.DOTALL)
        salary = _clean_shixiseng_text(pay_m.group(1), font_map) if pay_m else ""

        job_col_m = re.search(
            r'<div[^>]*class="[^"]*intern-detail__job[^"]*"[^>]*>(.*?)</div>',
            block,
            re.DOTALL,
        )
        schedule_parts: list[str] = []
        if job_col_m:
            for sp in re.findall(r'<span[^>]*class="font"[^>]*>(.*?)</span>', job_col_m.group(1), re.DOTALL):
                cleaned_sp = _clean_shixiseng_text(sp, font_map)
                if cleaned_sp:
                    schedule_parts.append(cleaned_sp)

        tags = [
            _clean_shixiseng_text(t, font_map)
            for t in re.findall(r'class="(?:intern-label|company-label)"[^>]*>(.*?)</span>', block, re.DOTALL)
        ]
        tags = [t for t in dict.fromkeys(tags) if t]

        jd_lines = ["【来源平台】实习僧"]
        if salary:
            jd_lines.append(f"【薪资待遇】{salary}")
        jd_lines.append(f"【城市】{raw_city or '未标明'}")
        if schedule_parts:
            jd_lines.append(f"【实习周期】{' · '.join(schedule_parts)}")
        if industry or scale:
            jd_lines.append(f"【行业规模】{' / '.join(x for x in (industry, scale) if x)}")
        if tags:
            jd_lines.append(f"【岗位标签】{'、'.join(tags)}")

        apply_channel, apply_target, priority_rank = infer_channel(detail_url, "", "shixiseng")
        jobs.append(
            {
                "source": "shixiseng",
                "source_job_id": intern_id,
                "company": company,
                "title": title,
                "cities": cities,
                "job_type": "实习",
                "jd_text": "\n".join(jd_lines),
                "url": detail_url,
                "apply_channel": apply_channel,
                "apply_target": apply_target,
                "deadline": "",
                "industry": industry,
                "company_logo_url": company_logo_url,
                "status": "active",
                "dedup_hash": compute_dedup_hash(
                    company=company,
                    title=title,
                    job_type="实习",
                    official_req_id=intern_id,
                ),
                "priority_rank": priority_rank,
            }
        )
    return jobs


def parse_shixiseng_detail_html(
    html_text: str,
    *,
    url: str = "",
    font_map: dict[int, str] | None = None,
) -> dict[str, Any]:
    """Parse a Shixiseng job detail page (/intern/inn_...) into rich un-obfuscated fields."""
    if not html_text:
        return {}

    def _match_field(cls: str) -> str:
        m = re.search(rf'class="[^"]*{cls}[^"]*"[^>]*>(.*?)</(?:div|span|a|p)>', html_text, re.DOTALL)
        return _clean_shixiseng_text(m.group(1), font_map) if m else ""

    title = _match_field("new_job_name")
    if not title:
        tt = re.search(r"<title>(.*?)</title>", html_text, re.DOTALL)
        if tt:
            t_raw = _clean_shixiseng_text(tt.group(1), font_map)
            title = re.sub(r"实习招聘.*$", "", t_raw).strip()

    company = _match_field("com-name")
    logo_m = re.search(
        r'<img[^>]*class="[^"]*com[-_]logo[^"]*"[^>]*(?:data-src|src)="([^"]+)"',
        html_text,
        re.IGNORECASE | re.DOTALL,
    ) or re.search(
        r'class="[^"]*com[-_]logo[^"]*"[^>]*>.*?<img[^>]*(?:data-src|src)="([^"]+)"',
        html_text,
        re.IGNORECASE | re.DOTALL,
    )
    company_logo_url = (
        normalize_logo_url(logo_m.group(1), base_url="https://www.shixiseng.com") if logo_m else ""
    )
    city_raw = _match_field("job_position")
    salary = _match_field("job_money")
    academic = _match_field("job_academic")
    week = _match_field("job_week")
    duration = _match_field("job_time")
    benefits = _match_field("job_good")
    deadline = _match_field("cut_time")
    if deadline:
        dl_m = re.search(r"20\d{2}[-./]\d{1,2}[-./]\d{1,2}", deadline)
        deadline = dl_m.group(0).replace(".", "-").replace("/", "-") if dl_m else ""

    detail_m = re.search(
        r'<div[^>]*class="[^"]*job_detail[^"]*"[^>]*>(.*?)</div>\s*(?:<!---->|</div>)',
        html_text,
        re.DOTALL,
    ) or re.search(r'class="[^"]*job_detail[^"]*"[^>]*>(.*?)</div>', html_text, re.DOTALL)
    detail_text = ""
    if detail_m:
        raw_jd = re.sub(r"<br\s*/?>", "\n", detail_m.group(1), flags=re.IGNORECASE)
        raw_jd = re.sub(r"</p>", "\n", raw_jd, flags=re.IGNORECASE)
        raw_jd = re.sub(r"<[^>]+>", "", raw_jd)
        raw_jd = _HEX_ENTITY_RE.sub(
            lambda m: (font_map or {}).get(int(m.group(1), 16), chr(int(m.group(1), 16))),
            raw_jd,
        )
        raw_jd = _html.unescape(raw_jd)
        if font_map:
            raw_jd = "".join(font_map.get(ord(ch), ch) for ch in raw_jd)
        raw_jd = _PUA_RE.sub("", raw_jd)
        lines = [line.strip() for line in raw_jd.splitlines() if line.strip()]
        detail_text = "\n".join(lines)

    jd_lines = ["【来源平台】实习僧"]
    if salary:
        jd_lines.append(f"【薪资待遇】{salary}")
    if city_raw:
        jd_lines.append(f"【工作地点】{city_raw}")
    if academic:
        jd_lines.append(f"【学历要求】{academic}")
    if week or duration:
        jd_lines.append(f"【实习周期】{' · '.join(x for x in (week, duration) if x)}")
    if benefits:
        jd_lines.append(f"【岗位亮点】{benefits}")
    if detail_text:
        jd_lines.append(f"【岗位详情】\n{detail_text}")

    is_expired = any(
        marker in html_text
        for marker in ("该职位已下线", "职位已停招", "岗位已下架", "已停止招聘")
    )
    return {
        "title": title,
        "company": company,
        "company_logo_url": company_logo_url,
        "cities": split_cities(city_raw),
        "salary": salary,
        "academic": academic,
        "deadline": deadline,
        "jd_text": "\n".join(jd_lines) if (detail_text or academic or salary or benefits) else "",
        "url": url,
        "expired": is_expired,
    }


def fetch_shixiseng_detail(
    url: str,
    *,
    client: httpx.Client | None = None,
    font_cache: dict[str, dict[int, str]] | None = None,
    font_cache_lock: threading.Lock | None = None,
) -> dict[str, Any]:
    """Fetch and parse one Shixiseng detail page (/intern/inn_...)."""
    clean_url = (url or "").split("?", 1)[0].strip()
    if "shixiseng.com/intern/" not in clean_url:
        return {}
    try:
        if client is not None:
            resp = client.get(clean_url)
            if resp.status_code == 404:
                return {"url": clean_url, "expired": True}
            resp.raise_for_status()
            html_text = resp.text
            fmap = fetch_shixiseng_font_map(
                html_text, client=client, cache=font_cache, cache_lock=font_cache_lock
            )
        else:
            with httpx.Client(
                headers=_HEADERS,
                timeout=12.0,
                follow_redirects=True,
                trust_env=False,
            ) as tmp_client:
                resp = tmp_client.get(clean_url)
                if resp.status_code == 404:
                    return {"url": clean_url, "expired": True}
                resp.raise_for_status()
                html_text = resp.text
                fmap = fetch_shixiseng_font_map(
                    html_text, client=tmp_client, cache=font_cache, cache_lock=font_cache_lock
                )
        return parse_shixiseng_detail_html(html_text, url=clean_url, font_map=fmap)
    except httpx.HTTPError:
        return {}


def repair_shixiseng_jobs(
    db: Any,
    *,
    target_cities: Sequence[str] | None = None,
    limit: int = 250,
    request_interval: float = 0.2,
    only_target_cities: bool = False,
    max_workers: int = 4,
) -> dict[str, Any]:
    """Repair existing PUA-mangled or short-JD Shixiseng rows in SQLite via live detail pages."""
    from ..db import utc_now_iso

    city_tokens = [c.strip() for c in (target_cities or []) if str(c).strip()]
    with db.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, source, source_job_id, company, title, cities_json, jd_text, url, deadline, status
                FROM jobs
                WHERE (source = 'shixiseng' OR source = 'campus_site:shixiseng' OR url LIKE '%shixiseng.com/intern/%')
                  AND status = 'active'
                  AND url LIKE '%shixiseng.com/intern/%'
                ORDER BY id DESC
                """
            ).fetchall()
        ]

    candidates: list[tuple[int, dict[str, Any]]] = []
    for row in rows:
        jd_len = len(str(row.get("jd_text") or ""))
        title = str(row.get("title") or "")
        cities_blob = str(row.get("cities_json") or "")
        in_target = any(tok in cities_blob for tok in city_tokens) if city_tokens else False
        if only_target_cities and city_tokens and not in_target:
            continue
        needs_repair = (
            jd_len < 90
            or bool(_PUA_RE.search(title))
            or len(title) <= 3
            or ("务" in title and "财务" not in title and "税务" not in title and "业务" not in title and "法务" not in title)
            or ("审" in title and "审计" not in title and "审核" not in title and "评审" not in title)
        )
        if not needs_repair:
            continue
        prio = 0 if in_target else 1
        candidates.append((prio, row))

    candidates.sort(key=lambda pair: (pair[0], -int(pair[1]["id"])))
    selected = [row for _, row in candidates[: max(1, int(limit))]] if limit > 0 else []

    repaired = 0
    titles_fixed = 0
    expired = 0
    failed = 0
    font_cache: dict[str, dict[int, str]] = {}
    font_lock = threading.Lock()
    now = utc_now_iso()
    workers = max(1, min(int(max_workers), 8))

    details: list[dict[str, Any]] = []
    if selected:
        with httpx.Client(
            headers=_HEADERS,
            timeout=12.0,
            follow_redirects=True,
            trust_env=False,
            limits=httpx.Limits(max_connections=workers * 2, max_keepalive_connections=workers),
        ) as client:
            if workers == 1 or len(selected) <= 1:
                for idx, row in enumerate(selected):
                    if idx > 0 and request_interval > 0:
                        time.sleep(request_interval)
                    details.append(
                        fetch_shixiseng_detail(
                            str(row["url"]),
                            client=client,
                            font_cache=font_cache,
                            font_cache_lock=font_lock,
                        )
                    )
            else:
                per_worker_delay = (request_interval / workers) if request_interval > 0 else 0.0

                def _fetch_one(item: tuple[int, dict[str, Any]]) -> dict[str, Any]:
                    idx, row = item
                    if idx >= workers and per_worker_delay > 0:
                        time.sleep(per_worker_delay)
                    return fetch_shixiseng_detail(
                        str(row["url"]),
                        client=client,
                        font_cache=font_cache,
                        font_cache_lock=font_lock,
                    )

                with ThreadPoolExecutor(max_workers=workers) as pool:
                    details = list(pool.map(_fetch_one, enumerate(selected)))

    if selected:
        expired_only_updates: list[tuple[str, int]] = []
        full_updates: list[tuple[str, str, str, str, str, str, str, str, str, int]] = []
        for row, detail in zip(selected, details, strict=True):
            if not detail:
                failed += 1
                continue
            if detail.get("expired") and not detail.get("title"):
                expired_only_updates.append((now, int(row["id"])))
                expired += 1
                continue

            old_title = str(row.get("title") or "").strip()
            new_title = str(detail.get("title") or "").strip() or old_title
            old_comp = str(row.get("company") or "").strip()
            new_comp = str(detail.get("company") or "").strip() or old_comp
            old_cities = json.loads(row.get("cities_json") or "[]")
            merged_cities = list(dict.fromkeys([*(detail.get("cities") or []), *old_cities]))
            old_jd = str(row.get("jd_text") or "")
            new_jd = str(detail.get("jd_text") or "")
            final_jd = new_jd if len(new_jd) > len(old_jd) else old_jd
            new_deadline = str(detail.get("deadline") or "").strip() or str(row.get("deadline") or "")
            new_status = "expired" if detail.get("expired") else str(row.get("status") or "active")
            new_logo = str(detail.get("company_logo_url") or "").strip()

            full_updates.append(
                (
                    new_title,
                    new_comp,
                    json.dumps(merged_cities, ensure_ascii=False),
                    final_jd,
                    new_deadline,
                    new_status,
                    new_logo,
                    new_logo,
                    now,
                    int(row["id"]),
                )
            )
            repaired += 1
            if new_title != old_title:
                titles_fixed += 1
            if new_status == "expired":
                expired += 1

        with db.connect() as conn:
            if expired_only_updates:
                conn.executemany(
                    "UPDATE jobs SET status = 'expired', updated_at = ? WHERE id = ?",
                    expired_only_updates,
                )
            if full_updates:
                conn.executemany(
                    """
                    UPDATE jobs
                    SET title = ?, company = ?, cities_json = ?, jd_text = ?,
                        deadline = ?, status = ?,
                        company_logo_url = CASE WHEN company_logo_url = '' AND ? != '' THEN ? ELSE company_logo_url END,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    full_updates,
                )

    return {
        "status": "ok",
        "candidates": len(candidates),
        "processed": len(selected),
        "repaired": repaired,
        "titles_fixed": titles_fixed,
        "expired": expired,
        "failed": failed,
    }


class ShixisengPublicAdapter:
    """Polite SSR adapter for Shixiseng intern listings with WOFF font decoding."""

    source_name = "shixiseng"

    def __init__(
        self,
        *,
        cities: Sequence[str] = DEFAULT_SHIXISENG_CITIES,
        keywords: Sequence[str] = DEFAULT_SHIXISENG_KEYWORDS,
        max_pages: int = 1,
        request_interval: float = 0.45,
        enrich_detail_limit: int = 0,
        max_workers: int = 4,
    ) -> None:
        self.cities = list(cities)
        self.keywords = list(keywords)
        self.max_pages = max(1, max_pages)
        self.request_interval = request_interval
        self.enrich_detail_limit = max(0, int(enrich_detail_limit))
        self.max_workers = max(1, min(int(max_workers), 8))
        self.errors: list[str] = []

    def fetch_jobs(self) -> Iterator[dict[str, Any]]:
        raw_jobs: list[dict[str, Any]] = []
        seen_raw_hashes: set[str] = set()
        font_cache: dict[str, dict[int, str]] = {}
        font_lock = threading.Lock()
        with httpx.Client(
            headers=_HEADERS,
            timeout=12.0,
            follow_redirects=True,
            trust_env=False,
            limits=httpx.Limits(
                max_connections=self.max_workers * 2,
                max_keepalive_connections=self.max_workers,
            ),
        ) as client:
            for city in self.cities:
                for kw in self.keywords:
                    for page in range(1, self.max_pages + 1):
                        if self.request_interval > 0:
                            time.sleep(self.request_interval)
                        url = (
                            f"https://www.shixiseng.com/interns"
                            f"?keyword={quote(kw)}&city={quote(city)}&page={page}"
                        )
                        try:
                            resp = client.get(url)
                            resp.raise_for_status()
                        except httpx.HTTPError as exc:
                            self.errors.append(f"shixiseng {city}/{kw}/p{page}: {exc}")
                            break
                        fmap = fetch_shixiseng_font_map(
                            resp.text, client=client, cache=font_cache, cache_lock=font_lock
                        )
                        jobs = parse_shixiseng_html(resp.text, font_map=fmap)
                        if not jobs:
                            break
                        for job in jobs:
                            dh = job["dedup_hash"]
                            if dh not in seen_raw_hashes:
                                seen_raw_hashes.add(dh)
                                raw_jobs.append(job)

            if self.enrich_detail_limit > 0 and raw_jobs:
                enrich_targets = [
                    (idx, job)
                    for idx, job in enumerate(raw_jobs)
                    if job.get("url")
                ][: self.enrich_detail_limit]
                if enrich_targets:
                    if self.max_workers == 1 or len(enrich_targets) <= 1:
                        details: list[dict[str, Any]] = []
                        for i, (_, job) in enumerate(enrich_targets):
                            if i > 0 and self.request_interval > 0:
                                time.sleep(min(self.request_interval, 0.25))
                            details.append(
                                fetch_shixiseng_detail(
                                    str(job["url"]),
                                    client=client,
                                    font_cache=font_cache,
                                    font_cache_lock=font_lock,
                                )
                            )
                    else:
                        per_delay = (
                            min(self.request_interval, 0.25) / self.max_workers
                            if self.request_interval > 0
                            else 0.0
                        )

                        def _fetch_detail(entry: tuple[int, tuple[int, dict[str, Any]]]) -> dict[str, Any]:
                            pos, (_, job) = entry
                            if pos >= self.max_workers and per_delay > 0:
                                time.sleep(per_delay)
                            return fetch_shixiseng_detail(
                                str(job["url"]),
                                client=client,
                                font_cache=font_cache,
                                font_cache_lock=font_lock,
                            )

                        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
                            details = list(pool.map(_fetch_detail, enumerate(enrich_targets)))

                    for (_, job), detail in zip(enrich_targets, details, strict=True):
                        if not detail:
                            continue
                        if detail.get("title"):
                            job["title"] = detail["title"]
                        if detail.get("company"):
                            job["company"] = detail["company"]
                        if detail.get("cities"):
                            job["cities"] = list(
                                dict.fromkeys([*detail["cities"], *(job.get("cities") or [])])
                            )
                        if len(detail.get("jd_text") or "") > len(job.get("jd_text") or ""):
                            job["jd_text"] = detail["jd_text"]
                        if detail.get("deadline"):
                            job["deadline"] = detail["deadline"]
                        job["dedup_hash"] = compute_dedup_hash(
                            company=job["company"],
                            title=job["title"],
                            job_type="实习",
                            official_req_id=str(job.get("source_job_id") or ""),
                        )

        seen_hashes: set[str] = set()
        for job in raw_jobs:
            dh = job["dedup_hash"]
            if dh not in seen_hashes:
                seen_hashes.add(dh)
                yield job
