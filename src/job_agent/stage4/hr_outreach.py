"""Safe human-in-the-loop HR outreach engine for Boss直聘 & 智联招聘 via local CDP browser.

Safety & compliance principles:
1. Never bypasses CAPTCHAs, sliders, login walls, or platform daily limits — immediately
   trips a circuit breaker and asks the user to intervene in the visible browser.
2. Uses the user's own already-logged-in persistent Edge/Chrome via CDP (127.0.0.1:9222).
3. Enforces SQLite deduplication, randomized human-paced delays, batch cooldowns,
   and a configurable daily cap.
4. Only sends messages explicitly reviewed & approved in batch by the user.
"""

from __future__ import annotations

import random
import sqlite3
import time
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..db import Database

SUPPORTED_PLATFORMS = {
    "boss": ("zhipin.com", "boss直聘", "boss"),
    "zhilian": ("zhaopin.com", "智联招聘", "zhilian"),
}

RISK_SIGNALS = (
    "安全验证",
    "滑动验证",
    "人机验证",
    "拖动滑块",
    "点击验证",
    "今日沟通已达上限",
    "沟通次数已达上限",
    "账号存在风险",
    "请先登录",
    "扫码登录",
    "ACCOUNT_RISK",
)


def detect_outreach_platform(url: str, source: str = "", channel: str = "") -> str | None:
    hay = f"{url} {source} {channel}".lower()
    for key, markers in SUPPORTED_PLATFORMS.items():
        if any(m in hay for m in markers):
            return key
    return None


def _connect_db(db: Database) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db.db_path))
    conn.row_factory = sqlite3.Row
    return conn


def ensure_outreach_table(db: Database) -> None:
    with _connect_db(db) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS hr_outreach_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                application_id INTEGER,
                job_id INTEGER,
                platform TEXT NOT NULL,
                company TEXT NOT NULL,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                greeting TEXT NOT NULL,
                resume_sent INTEGER DEFAULT 0,
                status TEXT NOT NULL,
                detail TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def count_sent_today(db: Database) -> int:
    ensure_outreach_table(db)
    today_prefix = datetime.now(UTC).strftime("%Y-%m-%d")
    with _connect_db(db) as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM hr_outreach_logs WHERE status = 'sent' AND created_at LIKE ?",
            (f"{today_prefix}%",),
        ).fetchone()
    return int(row["cnt"]) if row else 0


def list_sent_job_ids(db: Database) -> set[int]:
    ensure_outreach_table(db)
    with _connect_db(db) as conn:
        rows = conn.execute(
            "SELECT DISTINCT job_id FROM hr_outreach_logs WHERE status = 'sent' AND job_id IS NOT NULL"
        ).fetchall()
    return {int(r["job_id"]) for r in rows}


def log_outreach_attempt(
    db: Database,
    *,
    application_id: int | None,
    job_id: int | None,
    platform: str,
    company: str,
    title: str,
    url: str,
    greeting: str,
    resume_sent: bool,
    status: str,
    detail: str = "",
) -> None:
    ensure_outreach_table(db)
    now_iso = datetime.now(UTC).isoformat()
    with _connect_db(db) as conn:
        conn.execute(
            """
            INSERT INTO hr_outreach_logs (
                application_id, job_id, platform, company, title, url,
                greeting, resume_sent, status, detail, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                application_id,
                job_id,
                platform,
                company,
                title,
                url,
                greeting,
                1 if resume_sent else 0,
                status,
                detail,
                now_iso,
            ),
        )
        conn.commit()


def build_default_greeting(app_row: dict[str, Any], major: str = "", grad_year: int = 2027) -> str:
    existing = str(app_row.get("greeting") or "").strip()
    if existing:
        return existing
    company = str(app_row.get("company") or "贵司").strip()
    title = str(app_row.get("title") or "该岗位").strip()
    major_part = f"{grad_year}届{major}背景，" if major else ""
    return (
        f"您好！看到{company}正在招聘「{title}」，我具备{major_part}与岗位高度相关的项目与实践经历，"
        f"已针对贵司岗位要求整理了精简版一页简历。方便的话我可以把简历发您参考，期待进一步交流！"
    )


def list_outreach_candidates(
    db: Database,
    *,
    major: str = "",
    grad_year: int = 2027,
    daily_cap: int = 25,
) -> dict[str, Any]:
    ensure_outreach_table(db)
    apps = db.list_applications(limit=200)
    sent_job_ids = list_sent_job_ids(db)
    sent_today = count_sent_today(db)

    candidates: list[dict[str, Any]] = []
    for row in apps:
        url = str(row.get("apply_target") or row.get("url") or "").strip()
        platform = detect_outreach_platform(
            url,
            str(row.get("source") or ""),
            str(row.get("apply_channel") or ""),
        )
        if not platform:
            continue
        job_id = int(row.get("job_id") or 0)
        pdf_path = str(row.get("resume_pdf_path") or "").strip()
        candidates.append(
            {
                "application_id": int(row["id"]),
                "job_id": job_id,
                "platform": platform,
                "platform_label": "Boss直聘" if platform == "boss" else "智联招聘",
                "company": str(row.get("company") or ""),
                "title": str(row.get("title") or ""),
                "cities": row.get("cities") or [],
                "url": url,
                "status": str(row.get("status") or ""),
                "resume_pdf_path": pdf_path,
                "pdf_exists": bool(pdf_path and Path(pdf_path).is_file()),
                "greeting": build_default_greeting(row, major=major, grad_year=grad_year),
                "already_sent": job_id in sent_job_ids,
            }
        )

    return {
        "status": "ok",
        "sent_today": sent_today,
        "daily_cap": daily_cap,
        "remaining_today": max(0, daily_cap - sent_today),
        "candidates": candidates,
    }


def _page_has_risk_signal(page_text: str) -> str | None:
    text = page_text or ""
    for sig in RISK_SIGNALS:
        if sig in text:
            return sig
    return None


def execute_outreach_batch(
    db: Database,
    *,
    items: list[dict[str, Any]],
    cdp_url: str = "http://127.0.0.1:9222",
    send_resume_when_allowed: bool = True,
    daily_cap: int = 25,
    min_delay_sec: float = 6.0,
    max_delay_sec: float = 14.0,
) -> dict[str, Any]:
    """Execute user-confirmed HR greetings via an already-logged-in persistent CDP browser."""
    ensure_outreach_table(db)
    sent_today = count_sent_today(db)
    sent_job_ids = list_sent_job_ids(db)

    if not items:
        return {
            "status": "ok",
            "sent_count": 0,
            "halted": False,
            "halt_reason": "",
            "results": [],
        }

    if sent_today >= daily_cap:
        return {
            "status": "cap_reached",
            "sent_count": 0,
            "halted": True,
            "halt_reason": f"今日已达安全沟通上限（{sent_today}/{daily_cap}），为保护账号安全已暂停。",
            "results": [],
        }

    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright

    results: list[dict[str, Any]] = []
    sent_in_run = 0
    halted = False
    halt_reason = ""

    try:
        with sync_playwright() as p:
            try:
                browser = p.chromium.connect_over_cdp(cdp_url, timeout=5000)
            except (PlaywrightError, OSError, RuntimeError) as exc:
                return {
                    "status": "cdp_unavailable",
                    "sent_count": 0,
                    "halted": True,
                    "halt_reason": (
                        f"未检测到已启动的持久浏览器（{cdp_url}）。请先点击「启动持久浏览器」"
                        f"并手动登录 Boss直聘 / 智联招聘后再发起批量沟通。详情：{exc}"
                    ),
                    "results": [],
                }

            contexts = browser.contexts
            if not contexts:
                return {
                    "status": "cdp_unavailable",
                    "sent_count": 0,
                    "halted": True,
                    "halt_reason": "持久浏览器中暂无可用上下文，请先在浏览器窗口打开 Boss直聘 / 智联招聘并登录。",
                    "results": [],
                }
            ctx = contexts[0]
            page = ctx.new_page()

            try:
                for idx, item in enumerate(items):
                    if sent_today + sent_in_run >= daily_cap:
                        halted = True
                        halt_reason = f"已达到今日安全上限（{daily_cap} 次），自动停止以防风控。"
                        break

                    app_id = int(item.get("application_id") or 0)
                    job_id = int(item.get("job_id") or 0)
                    company = str(item.get("company") or "")
                    title = str(item.get("title") or "")
                    url = str(item.get("url") or "").strip()
                    greeting = str(item.get("greeting") or "").strip()
                    platform = str(item.get("platform") or detect_outreach_platform(url) or "")

                    if not url or not greeting or platform not in SUPPORTED_PLATFORMS:
                        results.append(
                            {
                                "application_id": app_id,
                                "company": company,
                                "status": "skipped",
                                "detail": "缺少有效招聘链接、沟通话术或非 Boss/智联岗位",
                            }
                        )
                        continue

                    if job_id and job_id in sent_job_ids:
                        results.append(
                            {
                                "application_id": app_id,
                                "company": company,
                                "status": "duplicate_skipped",
                                "detail": "该岗位已发起过沟通，已自动去重跳过",
                            }
                        )
                        continue

                    # Navigate & inspect for CAPTCHA / login / limit signals FIRST
                    page.goto(url, wait_until="domcontentloaded", timeout=20000)
                    page.wait_for_timeout(random.randint(1400, 2400))
                    body_text = page.locator("body").inner_text(timeout=4000)
                    risk = _page_has_risk_signal(body_text)
                    if risk:
                        halted = True
                        halt_reason = f"检测到平台风控/验证提示「{risk}」，已触发安全熔断停止。请在可见浏览器窗口手动处理后再继续。"
                        log_outreach_attempt(
                            db,
                            application_id=app_id or None,
                            job_id=job_id or None,
                            platform=platform,
                            company=company,
                            title=title,
                            url=url,
                            greeting=greeting,
                            resume_sent=False,
                            status="circuit_breaker",
                            detail=halt_reason,
                        )
                        results.append(
                            {
                                "application_id": app_id,
                                "company": company,
                                "status": "circuit_breaker",
                                "detail": halt_reason,
                            }
                        )
                        break

                    # Click "立即沟通 / 继续沟通 / 聊一聊"
                    chat_btn = None
                    for selector in (
                        "a:has-text('立即沟通')",
                        "button:has-text('立即沟通')",
                        "a:has-text('继续沟通')",
                        "button:has-text('继续沟通')",
                        "button:has-text('聊一聊')",
                        "a:has-text('聊一聊')",
                    ):
                        loc = page.locator(selector).first
                        if loc.count() > 0 and loc.is_visible():
                            chat_btn = loc
                            break

                    if chat_btn is None:
                        detail = "页面未找到「立即沟通 / 聊一聊」按钮（可能岗位已下线或页面改版）"
                        log_outreach_attempt(
                            db,
                            application_id=app_id or None,
                            job_id=job_id or None,
                            platform=platform,
                            company=company,
                            title=title,
                            url=url,
                            greeting=greeting,
                            resume_sent=False,
                            status="not_found",
                            detail=detail,
                        )
                        results.append(
                            {
                                "application_id": app_id,
                                "company": company,
                                "status": "not_found",
                                "detail": detail,
                            }
                        )
                        continue

                    chat_btn.click()
                    page.wait_for_timeout(random.randint(1800, 3000))

                    # Re-check risk/limit modal after clicking greet
                    post_text = page.locator("body").inner_text(timeout=4000)
                    post_risk = _page_has_risk_signal(post_text)
                    if post_risk:
                        halted = True
                        halt_reason = f"点击沟通后触发平台提示「{post_risk}」，已立即安全熔断。"
                        log_outreach_attempt(
                            db,
                            application_id=app_id or None,
                            job_id=job_id or None,
                            platform=platform,
                            company=company,
                            title=title,
                            url=url,
                            greeting=greeting,
                            resume_sent=False,
                            status="circuit_breaker",
                            detail=halt_reason,
                        )
                        results.append(
                            {
                                "application_id": app_id,
                                "company": company,
                                "status": "circuit_breaker",
                                "detail": halt_reason,
                            }
                        )
                        break

                    # Locate chat input box & send user-confirmed greeting
                    input_box = None
                    for sel in (
                        "#chat-input",
                        "div[contenteditable='true']",
                        "textarea[placeholder*='消息']",
                        "textarea[placeholder*='回复']",
                        "textarea",
                    ):
                        loc = page.locator(sel).first
                        if loc.count() > 0 and loc.is_visible():
                            input_box = loc
                            break

                    if input_box is not None:
                        input_box.click()
                        page.wait_for_timeout(random.randint(250, 600))
                        input_box.fill(greeting)
                        page.wait_for_timeout(random.randint(350, 750))
                        send_btn = page.locator("button:has-text('发送')").first
                        if send_btn.count() > 0 and send_btn.is_visible():
                            send_btn.click()
                        else:
                            page.keyboard.press("Enter")
                        page.wait_for_timeout(random.randint(900, 1600))

                    # Optional resume attachment ONLY when explicitly allowed in chat UI
                    resume_sent = False
                    if send_resume_when_allowed and item.get("send_resume", True):
                        for r_sel in (
                            "span:has-text('发简历')",
                            "button:has-text('发简历')",
                            "a:has-text('发简历')",
                            "button:has-text('发送简历')",
                        ):
                            rloc = page.locator(r_sel).first
                            if rloc.count() > 0 and rloc.is_visible():
                                rloc.click()
                                page.wait_for_timeout(random.randint(700, 1200))
                                confirm_btn = page.locator("button:has-text('确定'), span:has-text('确定')").first
                                if confirm_btn.count() > 0 and confirm_btn.is_visible():
                                    confirm_btn.click()
                                    resume_sent = True
                                break

                    sent_in_run += 1
                    if job_id:
                        sent_job_ids.add(job_id)
                    log_outreach_attempt(
                        db,
                        application_id=app_id or None,
                        job_id=job_id or None,
                        platform=platform,
                        company=company,
                        title=title,
                        url=url,
                        greeting=greeting,
                        resume_sent=resume_sent,
                        status="sent",
                        detail="已发出个性化沟通" + ("并触发发送简历" if resume_sent else ""),
                    )
                    if app_id:
                        try:
                            db.update_application_status(
                                application_id=app_id,
                                status="已投递",
                                notes=f"已通过安全 CDP 向 {platform} HR 发起沟通",
                            )
                        except LookupError:
                            pass

                    results.append(
                        {
                            "application_id": app_id,
                            "company": company,
                            "status": "sent",
                            "resume_sent": resume_sent,
                            "detail": "已发送沟通" + (" + 已发简历" if resume_sent else ""),
                        }
                    )

                    # Human-paced random delay & batch cooldown between messages
                    if idx < len(items) - 1:
                        delay = random.uniform(min_delay_sec, max_delay_sec)
                        if sent_in_run > 0 and sent_in_run % 8 == 0:
                            delay += random.uniform(15.0, 25.0)
                        time.sleep(delay)
            finally:
                with suppress(PlaywrightError, OSError, RuntimeError):
                    page.close()
    except (PlaywrightError, OSError, RuntimeError) as exc:
        return {
            "status": "error",
            "sent_count": sent_in_run,
            "halted": True,
            "halt_reason": f"批量沟通执行异常：{exc}",
            "results": results,
        }

    return {
        "status": "halted" if halted else "ok",
        "sent_count": sent_in_run,
        "sent_today": sent_today + sent_in_run,
        "daily_cap": daily_cap,
        "halted": halted,
        "halt_reason": halt_reason,
        "results": results,
    }
