"""Stage 3 local FastAPI review workbench (/review) for human-in-the-loop approval."""

from __future__ import annotations

import heapq
import importlib
import json
import re
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from ..config import get_code_root, get_project_root, load_user_config
from ..db import Database, normalize_job_type_filter
from ..inbox_server import IngestPageRequest, get_inbox_health, ingest_extension_page
from ..launcher import bootstrap_workspace, collect_system_status
from ..notifications import dispatch_notification
from ..progress import collect_live_db_metrics, default_progress_spec, render_progress_html
from ..settings_store import (
    configure_daily_email_schedule,
    import_resume_artifact,
    read_safe_app_settings,
    save_app_settings,
)
from . import workbench_ui as _workbench_ui_mod


class DecisionRequest(BaseModel):
    decision: str = Field(..., pattern="^(approve|reject|later)$")
    reason: str = ""


class ApplicationStatusRequest(BaseModel):
    status: str = Field(..., min_length=1, max_length=32)
    notes: str | None = None


class ResumeImportRequest(BaseModel):
    filename: str = "resume.txt"
    content_text: str | None = None
    content_base64: str | None = None


class ScheduleUpdateRequest(BaseModel):
    enabled: bool = True
    send_time: str = "16:00"


class MarkNotificationsReadRequest(BaseModel):
    ids: list[int] | None = None


class CompanyVerifyRequest(BaseModel):
    company: str = Field(..., min_length=1, max_length=200)
    force: bool = False


def create_review_app(
    *,
    db_path: Path | None = None,
    output_root: Path | None = None,
) -> FastAPI:
    """Create the Stage 3 local human-review FastAPI application."""
    root = get_project_root()
    resolved_db = db_path or (root / "data" / "job_agent.db")
    resolved_output = output_root or (root / "output")
    cfg = load_user_config()
    db = Database(resolved_db)
    db.init_schema()
    dash_cache: dict[str, Any] = {}
    logo_cache_dir = resolved_db.parent / "logo_cache"
    logo_neg_cache: dict[str, float] = {}

    def _resolve_item_logo_url(
        company: str,
        *,
        job_logo: str = "",
        cc_rec: dict[str, Any] | None = None,
        portal_url: str = "",
        cached_stems: set[str] | None = None,
    ) -> str:
        from ..company_logo import build_company_logo_api_url

        raw_logo = str(job_logo or (cc_rec.get("logo_url") if cc_rec else "") or "").strip()
        return build_company_logo_api_url(
            company,
            raw_logo_url=raw_logo,
            own_portal_url=portal_url,
            cached_stems=cached_stems,
        )

    app = FastAPI(title="Job-auto Stage 3 Review Workbench", version="1.5.0-demo")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "db": str(resolved_db)}

    @app.get("/api/health")
    @app.get("/api/inbox/health")
    def inbox_health() -> dict[str, Any]:
        return get_inbox_health(resolved_db)

    @app.post("/api/ingest-page")
    @app.post("/api/inbox/ingest-page")
    def inbox_ingest_page(req: IngestPageRequest) -> dict[str, Any]:
        refresh = resolved_db.resolve() == (root / "data" / "job_agent.db").resolve()
        return ingest_extension_page(
            req,
            db_path=resolved_db,
            inbox_dir=resolved_db.parent / "inbox",
            refresh_progress=refresh,
        )

    @app.get("/progress", response_class=HTMLResponse)
    def progress_page() -> HTMLResponse:
        cur_cfg = load_user_config()
        spec = default_progress_spec()
        live = collect_live_db_metrics(
            resolved_db,
            primary_cities=cur_cfg.preferences.primary_cities,
            secondary_cities=cur_cfg.preferences.secondary_cities,
        )
        return HTMLResponse(render_progress_html({**spec, "live_metrics": live}))

    @app.get("/relay-mobile", response_class=HTMLResponse)
    def relay_mobile_page() -> HTMLResponse:
        from ..relay_mobile_ui import render_relay_mobile_html

        cur_cfg = load_user_config()
        rc = cur_cfg.cloud_relay
        default_ep = rc.endpoint_url if (rc.enabled and rc.provider != "none") else ""
        return HTMLResponse(
            render_relay_mobile_html(
                default_endpoint=default_ep,
                default_pairing_id=rc.pairing_id or "",
            ),
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/system/status")
    def api_system_status() -> dict[str, Any]:
        return collect_system_status(root=root, db_path=resolved_db)

    @app.post("/api/system/bootstrap")
    def api_system_bootstrap() -> dict[str, Any]:
        return bootstrap_workspace(root=root, db_path=resolved_db, copy_examples=True)

    @app.post("/api/system/seed-demo")
    def api_system_seed_demo() -> dict[str, Any]:
        from ..demo_seed import seed_demo_workspace

        return seed_demo_workspace(db, output_root=resolved_output)

    @app.get("/api/system/settings")
    def api_get_system_settings() -> dict[str, Any]:
        return read_safe_app_settings(root=root, db_path=resolved_db)

    @app.post("/api/system/settings")
    def api_save_system_settings(payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return save_app_settings(payload, root=root)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/relay/status")
    def api_relay_status() -> dict[str, Any]:
        from ..cloud_relay import build_relay_client

        cur_cfg = load_user_config()
        client = build_relay_client(cur_cfg.cloud_relay, project_root=root)
        return {
            "status": "ok",
            "enabled": cur_cfg.cloud_relay.enabled,
            "provider": cur_cfg.cloud_relay.provider,
            "fallback_to_email": cur_cfg.cloud_relay.auto_fallback_to_email,
            **client.health(),
        }

    @app.post("/api/relay/sync-preview")
    def api_relay_sync_preview() -> dict[str, Any]:
        from ..cloud_relay import run_relay_sync_preview

        cur_cfg = load_user_config()
        pkgs = db.list_packages_for_review(
            decision_filter="all",
            job_type_filter="all",
            min_score=0,
            limit=10,
        )
        summary = [
            {
                "id": p.get("package_id") or p.get("id"),
                "company": p.get("company"),
                "title": p.get("title"),
                "score": p.get("score"),
                "job_type": p.get("job_type"),
            }
            for p in pkgs
        ]
        return run_relay_sync_preview(cur_cfg, jobs_summary=summary, project_root=root)

    @app.post("/api/relay/push")
    def api_relay_push(limit: int = 20, decision_filter: str = "pending") -> dict[str, Any]:
        from ..cloud_relay import push_packages_to_relay

        cur_cfg = load_user_config()
        return push_packages_to_relay(
            db,
            cur_cfg,
            limit=limit,
            decision_filter=decision_filter,
            project_root=root,
        )

    @app.post("/api/relay/pull")
    def api_relay_pull() -> dict[str, Any]:
        from ..cloud_relay import pull_and_apply_relay_actions

        cur_cfg = load_user_config()
        return pull_and_apply_relay_actions(db, cur_cfg, project_root=root)

    def _safe_stub_pid(raw: str) -> str:
        cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", str(raw or "").strip())
        return cleaned[:96] or "demo-pair-local"

    @app.get("/api/relay/stub/health")
    def api_relay_stub_health() -> dict[str, Any]:
        from ..cloud_relay import LocalLoopbackRelayStub

        return LocalLoopbackRelayStub(root / "local" / "relay_stub").health()

    @app.get("/api/relay/stub/pull-batch")
    def api_relay_stub_pull_batch(pairing_id: str = "demo-pair-local") -> dict[str, Any]:
        from ..cloud_relay import LocalLoopbackRelayStub

        return LocalLoopbackRelayStub(root / "local" / "relay_stub").pull_batch(
            _safe_stub_pid(pairing_id)
        )

    @app.post("/api/relay/stub/push-batch")
    def api_relay_stub_push_batch(payload: dict[str, Any]) -> dict[str, Any]:
        from ..cloud_relay import LocalLoopbackRelayStub

        env = dict(payload.get("envelope") or payload)
        env["pairing_id"] = _safe_stub_pid(str(env.get("pairing_id") or ""))
        return LocalLoopbackRelayStub(root / "local" / "relay_stub").push_batch(env)

    @app.post("/api/relay/stub/ack-actions")
    def api_relay_stub_ack_actions(payload: dict[str, Any]) -> dict[str, Any]:
        from ..cloud_relay import LocalLoopbackRelayStub

        env = dict(payload.get("envelope") or payload)
        env["pairing_id"] = _safe_stub_pid(str(env.get("pairing_id") or ""))
        return LocalLoopbackRelayStub(root / "local" / "relay_stub").ack_actions(env)

    @app.get("/api/relay/stub/pull-actions")
    def api_relay_stub_pull_actions(pairing_id: str = "demo-pair-local") -> dict[str, Any]:
        from ..cloud_relay import LocalLoopbackRelayStub

        return LocalLoopbackRelayStub(root / "local" / "relay_stub").pull_actions(
            _safe_stub_pid(pairing_id)
        )

    @app.post("/api/system/import-resume")
    def api_import_resume(req: ResumeImportRequest) -> dict[str, Any]:
        try:
            return import_resume_artifact(
                filename=req.filename,
                content_text=req.content_text,
                content_base64=req.content_base64,
                db_path=resolved_db,
                root=root,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/system/test-llm")
    def api_test_llm() -> dict[str, Any]:
        from ..llm.openai_compat import test_llm_connection

        return test_llm_connection(load_user_config(), project_root=root)

    @app.post("/api/system/test-company-check")
    def api_test_company_check() -> dict[str, Any]:
        from ..company_check import test_company_check_connection

        return test_company_check_connection(load_user_config(), root=root)

    @app.post("/api/company-check/verify")
    def api_verify_single_company(req: CompanyVerifyRequest) -> dict[str, Any]:
        from ..company_check import verify_company_with_cache

        cur_cfg = load_user_config()
        job_ctx: dict[str, Any] | None = None
        with db.connect() as conn:
            jrow = conn.execute(
                """
                SELECT source, company, title, jd_text, url, apply_channel, apply_target, industry
                FROM jobs
                WHERE company = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (req.company,),
            ).fetchone()
            if jrow is not None:
                job_ctx = dict(jrow)
        result = verify_company_with_cache(
            db,
            cur_cfg,
            req.company,
            root=root,
            force_refresh=req.force,
            job_context=job_ctx,
        )
        return {"status": "ok", "company_check": result}

    @app.post("/api/company-check/batch-free")
    def api_batch_free_company_check(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        from ..company_check import batch_run_free_company_checks

        body = payload or {}
        limit = max(1, min(200, int(body.get("limit") or 50)))
        probe_web = bool(body.get("probe_website", True))
        return batch_run_free_company_checks(db, limit=limit, only_missing=True, probe_website=probe_web)

    @app.post("/api/data/archive-expired")
    def api_archive_expired_jobs() -> dict[str, Any]:
        return {"status": "ok", **db.archive_expired_jobs()}

    @app.post("/api/system/test-email")
    def api_test_email() -> dict[str, Any]:
        from .digest import send_email_digest

        cur_cfg = load_user_config()
        try:
            return send_email_digest(
                cur_cfg,
                subject="[Job-auto] 邮箱连通测试邮件",
                body_text="你好，这是一封来自 Job-auto 设置向导的测试邮件。说明你的 SMTP 发件配置已生效！",
                html_body="<div style='font-family:sans-serif;padding:16px;border:1px solid #e2e8f0;border-radius:10px;'><h3>Job-auto 邮箱配置测试成功</h3><p>当你看到这封邮件时，每日求职简报的 SMTP 通知通道已完全可用。</p></div>",
            )
        except OSError as exc:
            return {"status": "error", "error": str(exc)}

    @app.get("/api/system/schedule")
    def api_get_schedule() -> dict[str, Any]:
        from ..settings_store import query_daily_email_schedule

        return query_daily_email_schedule()

    @app.post("/api/system/schedule")
    def api_set_schedule(req: ScheduleUpdateRequest) -> dict[str, Any]:
        try:
            return configure_daily_email_schedule(
                enabled=req.enabled,
                send_time=req.send_time,
                root=root,
            )
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/system/launch-browser")
    def api_system_launch_browser() -> dict[str, Any]:
        from ..launcher import launch_cdp_browser

        return launch_cdp_browser(root=root)

    @app.get("/api/notifications")
    def api_list_notifications(unread_only: bool = False, limit: int = 30) -> dict[str, Any]:
        return {
            "status": "ok",
            "unread_count": db.count_unread_notifications(),
            "items": db.list_notifications(unread_only=unread_only, limit=limit),
        }

    @app.post("/api/notifications/read")
    def api_mark_notifications_read(req: MarkNotificationsReadRequest) -> dict[str, Any]:
        updated = db.mark_notifications_read(req.ids)
        return {
            "status": "ok",
            "marked": updated,
            "unread_count": db.count_unread_notifications(),
        }

    @app.post("/api/notifications/test")
    def api_test_app_notification() -> dict[str, Any]:
        cur_cfg = load_user_config()
        res = dispatch_notification(
            db,
            cur_cfg,
            title="Job-auto 测试提醒：发现高分推荐岗位",
            body="这是一条独立 App 测试消息。优先通过桌面系统弹窗与应用内消息中心通知你，仅在不可用时才降级邮件。",
            category="system",
            level="info",
            action_tab="detail",
            force_email=False,
            project_root=root,
        )
        return {"status": "ok", **res}

    def _resolve_v3_dist_dir() -> Path:
        for base in (get_code_root(), root, Path(__file__).resolve().parents[3]):
            cand = base / "frontend" / "dist"
            if (cand / "index.html").is_file():
                return cand
        return get_code_root() / "frontend" / "dist"

    @app.get("/legacy", response_class=HTMLResponse)
    def legacy_review_page() -> HTMLResponse:
        # Preserve legacy inline HTML workbench as explicit fallback route.
        importlib.reload(_workbench_ui_mod)
        return HTMLResponse(_workbench_ui_mod.REVIEW_HTML, headers={"Cache-Control": "no-store"})

    @app.get("/", response_class=HTMLResponse)
    @app.get("/review", response_class=HTMLResponse)
    def review_page() -> HTMLResponse:
        dist_dir = _resolve_v3_dist_dir()
        index_file = dist_dir / "index.html"
        if index_file.is_file():
            return HTMLResponse(
                index_file.read_text(encoding="utf-8"),
                headers={"Cache-Control": "no-store"},
            )
        importlib.reload(_workbench_ui_mod)
        return HTMLResponse(_workbench_ui_mod.REVIEW_HTML, headers={"Cache-Control": "no-store"})

    @app.get("/v3", response_class=HTMLResponse)
    @app.get("/v3/", response_class=HTMLResponse)
    def v3_preview_page() -> HTMLResponse:
        dist_dir = _resolve_v3_dist_dir()
        index_file = dist_dir / "index.html"
        if not index_file.is_file():
            raise HTTPException(
                status_code=404,
                detail="Frontend v3 bundle not built yet. Run `npm run build` inside frontend/.",
            )
        return HTMLResponse(
            index_file.read_text(encoding="utf-8"),
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/v3/assets/{asset_path:path}")
    def v3_preview_asset(asset_path: str) -> FileResponse:
        assets_dir = (_resolve_v3_dist_dir() / "assets").resolve()
        target = (assets_dir / asset_path).resolve()
        if not target.is_relative_to(assets_dir) or not target.is_file():
            raise HTTPException(status_code=404, detail="Asset not found")
        return FileResponse(path=str(target))

    @app.get("/api/company-logo")
    def api_company_logo(company: str = "", url: str = "", fetch: bool = True) -> FileResponse:
        from ..company_logo import get_or_fetch_company_logo

        clean_company = company.strip()
        if not clean_company:
            raise HTTPException(status_code=404, detail="Company name required")
        hit = get_or_fetch_company_logo(
            db,
            clean_company,
            cache_dir=logo_cache_dir,
            explicit_url=url.strip(),
            allow_network=fetch,
            negative_cache=logo_neg_cache,
        )
        if hit is None:
            raise HTTPException(status_code=404, detail="Company logo not available")
        logo_path, media_type = hit
        return FileResponse(
            path=str(logo_path),
            media_type=media_type,
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @app.get("/api/packages")
    def api_list_packages(
        decision: str = "all",
        job_type: str = "all",
        min_score: int = 0,
        ignore_global_filter: bool = False,
    ) -> dict[str, Any]:
        from ..filters import compile_custom_filter, describe_custom_filter

        cur_cfg = load_user_config()
        cf = cur_cfg.preferences.custom_filter
        cf_active = (not ignore_global_filter) and bool(cf.enabled)
        cf_compiled = compile_custom_filter(cur_cfg) if cf_active else None
        has_active_rules = bool(cf_compiled and cf_compiled.active_rules)

        def _apply_cf(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
            if not cf_active or cf_compiled is None:
                return rows
            out: list[dict[str, Any]] = []
            for item in rows:
                ev = cf_compiled.evaluate(item)
                if not ev["passed"]:
                    continue
                enriched = dict(item)
                enriched["ai_score"] = int(item.get("score") or 0)
                enriched["custom_rule_score"] = int(ev["custom_score"])
                enriched["custom_rule_hits"] = [
                    f"{h['name']}"
                    + (f"+{h['score_delta']}" if h["score_delta"] > 0 else (str(h["score_delta"]) if h["score_delta"] < 0 else ""))
                    for h in ev["hits"]
                ]
                if has_active_rules:
                    enriched["score"] = int(ev["effective_score"])
                out.append(enriched)
            if has_active_rules:
                out.sort(key=lambda r: (int(r.get("score") or 0), int(r.get("package_id") or 0)), reverse=True)
            return out

        all_for_decision = _apply_cf(
            db.list_packages_for_review(
                decision_filter=decision,
                job_type_filter="all",
                min_score=min_score,
                limit=500,
            )
        )
        campus_count = sum(1 for p in all_for_decision if p.get("job_type") != "实习")
        intern_count = sum(1 for p in all_for_decision if p.get("job_type") == "实习")
        norm_job_type = normalize_job_type_filter(job_type)
        if norm_job_type == "all":
            pkgs = [dict(p) for p in all_for_decision[:200]]
        else:
            pkgs = [dict(p) for p in all_for_decision if p.get("job_type") == norm_job_type][:200]
        from ..company_check import normalize_company_key
        from ..company_logo import list_cached_logo_stems

        cc_map = db.list_company_verifications_map()
        cached_stems = list_cached_logo_stems(logo_cache_dir)
        for item in pkgs:
            comp_name = str(item.get("company") or "")
            cc_rec = cc_map.get(normalize_company_key(comp_name))
            if cc_rec:
                item["company_check"] = {
                    "risk_level": cc_rec.get("risk_level", "unknown"),
                    "risk_summary": cc_rec.get("risk_summary", ""),
                    "reg_status": cc_rec.get("reg_status", ""),
                    "tags": cc_rec.get("tags") or [],
                    "checked_at": cc_rec.get("checked_at", ""),
                    "provider": cc_rec.get("provider", ""),
                }
            item["company_logo_url"] = _resolve_item_logo_url(
                comp_name,
                job_logo=str(item.get("company_logo_url") or ""),
                cc_rec=cc_rec,
                portal_url=str(item.get("apply_target") or item.get("url") or ""),
                cached_stems=cached_stems,
            )
        apps = db.list_applications(limit=200)
        return {
            "packages": pkgs,
            "applications_count": len(apps),
            "campus_count": campus_count,
            "intern_count": intern_count,
            "global_filter_active": cf_active,
            "global_filter_summary": describe_custom_filter(cur_cfg) if cf_active else "",
        }

    @app.get("/api/data/jobs-dashboard")
    def api_data_jobs_dashboard(
        source: str = "all",
        job_type: str = "all",
        status: str = "active",
        q: str = "",
        only_custom_matched: bool = False,
        limit: int = 120,
    ) -> dict[str, Any]:
        """Return detailed captured job breakdowns, metrics, runs, and filterable rows."""
        from datetime import UTC, datetime, timedelta

        from ..company_check import normalize_company_key
        from ..company_logo import list_cached_logo_stems
        from ..filters import compile_custom_filter, describe_custom_filter

        cur_cfg = load_user_config()
        cf_active = bool(cur_cfg.preferences.custom_filter.enabled)
        cf_compiled = compile_custom_filter(cur_cfg) if cf_active else None
        cc_map = db.list_company_verifications_map()
        cached_stems = list_cached_logo_stems(logo_cache_dir)

        cutoff_24h = (datetime.now(UTC) - timedelta(hours=24)).isoformat(timespec="seconds")
        source_labels = {
            "iguopin": "国聘网",
            "zhaopin": "智联招聘",
            "zhipin": "Boss直聘",
            "51job": "前程无忧",
            "ncss": "国家24365",
            "shixiseng": "实习僧",
            "yingjiesheng": "应届生求职网",
            "nowcoder": "牛客校招",
            "liepin": "猎聘",
            "wecruit": "微招聘ATS",
            "deepoffer": "DeepOffer",
            "ciiczhaopin": "中智央国企",
            "demo_sample": "示例演示",
            "manual": "手动录入",
        }
        channel_labels = {
            "company_portal": "企业官网",
            "third_party": "招聘平台/第三方",
            "email": "邮箱直投",
            "unknown": "未标注",
        }

        def _src_bucket(s: str) -> str:
            low = (s or "").strip().lower()
            if low.startswith("campus_site"):
                return "campus_site"
            return low or "other"

        q_low = (q or "").strip().lower()
        src_filter = (source or "all").strip().lower()
        type_filter = (job_type or "all").strip()
        status_filter = (status or "all").strip().lower()
        bounded = max(1, min(int(limit), 300))

        cf_fp = (
            (
                cur_cfg.preferences.custom_filter.model_dump_json()
                + "|"
                + ",".join(cur_cfg.preferences.primary_cities)
                + "|"
                + ",".join(cur_cfg.preferences.secondary_cities)
            )
            if cf_active
            else ""
        )

        with db.connect() as conn:
            fp_row = conn.execute(
                """
                SELECT (SELECT COUNT(*) FROM jobs),
                       (SELECT COALESCE(MAX(id), 0) FROM jobs),
                       (SELECT COALESCE(MAX(updated_at), '') FROM jobs),
                       (SELECT COUNT(*) FROM matches),
                       (SELECT COUNT(*) FROM packages),
                       (SELECT COUNT(*) FROM runs)
                """
            ).fetchone()
            db_fp = tuple(fp_row) if fp_row is not None else (0, 0, "", 0, 0, 0)

            recent_24h = int(
                conn.execute("SELECT COUNT(*) FROM jobs WHERE created_at >= ?", (cutoff_24h,)).fetchone()[0]
            )

            cached_agg = dash_cache.get("agg") if dash_cache.get("db_fp") == db_fp else None
            if cached_agg is None:
                tot_row = conn.execute(
                    """
                    SELECT COUNT(*) AS total_jobs,
                           COALESCE(SUM(CASE WHEN status = 'active' THEN 1 ELSE 0 END), 0) AS active_jobs,
                           COUNT(DISTINCT CASE WHEN trim(company) != '' THEN trim(company) END) AS unique_companies
                    FROM jobs
                    """
                ).fetchone()
                total_jobs = int(tot_row["total_jobs"] or 0)
                active_jobs = int(tot_row["active_jobs"] or 0)
                unique_companies = int(tot_row["unique_companies"] or 0)

                source_counts: dict[str, dict[str, int]] = {}
                for s_row in conn.execute("SELECT source, status, COUNT(*) FROM jobs GROUP BY source, status"):
                    sb = _src_bucket(str(s_row[0] or ""))
                    st_val = str(s_row[1] or "active")
                    cnt = int(s_row[2] or 0)
                    entry = source_counts.setdefault(sb, {"total": 0, "active": 0})
                    entry["total"] += cnt
                    if st_val == "active":
                        entry["active"] += cnt

                type_counts: dict[str, int] = {}
                for t_row in conn.execute("SELECT job_type, COUNT(*) FROM jobs GROUP BY job_type"):
                    jt_key = str(t_row[0] or "未知")
                    type_counts[jt_key] = type_counts.get(jt_key, 0) + int(t_row[1] or 0)

                channel_counts: dict[str, int] = {}
                for c_row in conn.execute("SELECT apply_channel, COUNT(*) FROM jobs GROUP BY apply_channel"):
                    ch_key = str(c_row[0] or "unknown")
                    channel_counts[ch_key] = channel_counts.get(ch_key, 0) + int(c_row[1] or 0)

                city_counts: dict[str, int] = {}
                for (cjson,) in conn.execute(
                    "SELECT cities_json FROM jobs WHERE status = 'active' AND cities_json != '[]' AND cities_json != ''"
                ):
                    try:
                        parsed_cities = json.loads(cjson or "[]")
                    except json.JSONDecodeError:
                        continue
                    for c in parsed_cities:
                        c_clean = str(c).strip()
                        if c_clean:
                            city_counts[c_clean] = city_counts.get(c_clean, 0) + 1

                daily_rows = conn.execute(
                    """
                    SELECT substr(created_at, 1, 10) AS day_key, COUNT(*) AS cnt
                    FROM jobs
                    WHERE length(created_at) >= 10
                    GROUP BY day_key
                    ORDER BY day_key DESC
                    LIMIT 10
                    """
                ).fetchall()
                daily_trend = [
                    {"date": str(dr[0]), "count": int(dr[1])}
                    for dr in reversed(daily_rows)
                ]

                latest_match_map: dict[int, int] = {
                    int(mr[0]): int(mr[1])
                    for mr in conn.execute(
                        """
                        SELECT m.job_id, m.score
                        FROM matches m
                        INNER JOIN (SELECT job_id, MAX(id) AS max_id FROM matches GROUP BY job_id) lm
                            ON lm.max_id = m.id
                        INNER JOIN jobs j ON j.id = m.job_id
                        """
                    )
                }
                latest_pkg_map: dict[int, int] = {
                    int(pr[0]): int(pr[1])
                    for pr in conn.execute(
                        """
                        SELECT p.job_id, MAX(p.id)
                        FROM packages p
                        INNER JOIN jobs j ON j.id = p.job_id
                        GROUP BY p.job_id
                        """
                    )
                }

                run_rows = conn.execute(
                    "SELECT id, run_type, status, stats_json, started_at FROM runs ORDER BY id DESC LIMIT 10"
                ).fetchall()
                recent_runs: list[dict[str, Any]] = []
                for rr in run_rows:
                    try:
                        stats_obj = json.loads(rr["stats_json"] or "{}")
                    except json.JSONDecodeError:
                        stats_obj = {}
                    recent_runs.append(
                        {
                            "id": int(rr["id"]),
                            "run_type": rr["run_type"],
                            "status": rr["status"],
                            "stats": stats_obj,
                            "started_at": rr["started_at"],
                        }
                    )

                cached_agg = {
                    "total_jobs": total_jobs,
                    "active_jobs": active_jobs,
                    "unique_companies": unique_companies,
                    "matched_jobs": len(latest_match_map),
                    "packages_jobs": len(latest_pkg_map),
                    "latest_match_map": latest_match_map,
                    "latest_pkg_map": latest_pkg_map,
                    "by_source": [
                        {
                            "key": k,
                            "label": source_labels.get(k, "校招站点" if k == "campus_site" else k),
                            "count": v["total"],
                            "active": v["active"],
                        }
                        for k, v in sorted(source_counts.items(), key=lambda kv: (-kv[1]["total"], kv[0]))
                    ],
                    "by_job_type": [
                        {"key": k, "label": k, "count": v}
                        for k, v in sorted(type_counts.items(), key=lambda kv: (-kv[1], kv[0]))
                    ],
                    "by_channel": [
                        {"key": k, "label": channel_labels.get(k, k), "count": v}
                        for k, v in sorted(channel_counts.items(), key=lambda kv: (-kv[1], kv[0]))
                    ],
                    "top_cities": [
                        {"city": k, "count": v}
                        for k, v in sorted(city_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:14]
                    ],
                    "daily_trend": daily_trend,
                    "recent_runs": recent_runs,
                }
                dash_cache["db_fp"] = db_fp
                dash_cache["agg"] = cached_agg
                dash_cache.pop("cf_fp", None)
                dash_cache.pop("custom_passed_jobs", None)

            total_jobs = cached_agg["total_jobs"]
            active_jobs = cached_agg["active_jobs"]
            latest_match_map = cached_agg["latest_match_map"]
            latest_pkg_map = cached_agg["latest_pkg_map"]

            where_clauses: list[str] = []
            where_params: list[Any] = []
            if status_filter != "all":
                where_clauses.append("status = ?")
                where_params.append(status_filter)
            if src_filter != "all":
                if src_filter == "campus_site":
                    where_clauses.append("lower(source) LIKE 'campus_site%'")
                elif src_filter == "other":
                    where_clauses.append("(trim(source) = '' AND status IS NOT NULL)")
                else:
                    where_clauses.append("lower(source) = ?")
                    where_params.append(src_filter)
            if type_filter != "all":
                if type_filter == "未知":
                    where_clauses.append("(job_type = '未知' OR job_type = '')")
                else:
                    where_clauses.append("job_type = ?")
                    where_params.append(type_filter)
            where_sql = (" WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

            def _build_job_out(
                *,
                jid: int,
                src_raw: str,
                comp: str,
                title: str,
                cities: list[Any],
                jtype: str,
                ch: str,
                deadline: str,
                st: str,
                url: str,
                created: str,
                ev: dict[str, Any],
                job_logo: str = "",
                apply_target: str = "",
            ) -> dict[str, Any]:
                sb = _src_bucket(src_raw)
                cc_rec = cc_map.get(normalize_company_key(comp))
                return {
                    "id": jid,
                    "source": sb,
                    "source_raw": src_raw,
                    "source_label": source_labels.get(sb, "校招站点" if sb == "campus_site" else sb),
                    "company": comp,
                    "title": title,
                    "cities": cities,
                    "job_type": jtype,
                    "apply_channel": ch,
                    "channel_label": channel_labels.get(ch, ch),
                    "deadline": deadline,
                    "status": st,
                    "url": url,
                    "match_score": latest_match_map.get(jid),
                    "package_id": latest_pkg_map.get(jid),
                    "created_at": created,
                    "custom_passed": bool(ev["passed"]),
                    "custom_score": int(ev["effective_score"]),
                    "custom_hits": [
                        f"{h['name']}"
                        + (f"+{h['score_delta']}" if h["score_delta"] > 0 else (str(h["score_delta"]) if h["score_delta"] < 0 else ""))
                        for h in ev["hits"]
                    ],
                    "company_check": cc_rec,
                    "company_logo_url": _resolve_item_logo_url(
                        comp,
                        job_logo=job_logo,
                        cc_rec=cc_rec,
                        portal_url=apply_target or url,
                        cached_stems=cached_stems,
                    ),
                }

            filtered_items: list[dict[str, Any]] = []
            matched_query_count = 0
            custom_passed_jobs: int

            if not cf_active or cf_compiled is None:
                custom_passed_jobs = active_jobs
                if not q_low:
                    matched_query_count = int(
                        conn.execute(f"SELECT COUNT(*) FROM jobs{where_sql}", where_params).fetchone()[0]
                    )
                    rows = conn.execute(
                        f"""
                        SELECT id, source, company, title, cities_json, job_type,
                               url, apply_channel, deadline, status, created_at,
                               company_logo_url, apply_target
                        FROM jobs{where_sql}
                        ORDER BY id DESC
                        LIMIT ?
                        """,
                        [*where_params, bounded],
                    ).fetchall()
                    for r in rows:
                        jid = int(r[0])
                        try:
                            cities = json.loads(r[4] or "[]")
                        except json.JSONDecodeError:
                            cities = []
                        filtered_items.append(
                            _build_job_out(
                                jid=jid,
                                src_raw=str(r[1] or ""),
                                comp=str(r[2] or "").strip(),
                                title=str(r[3] or ""),
                                cities=cities,
                                jtype=str(r[5] or "未知"),
                                ch=str(r[7] or "unknown"),
                                deadline=str(r[8] or ""),
                                st=str(r[9] or "active"),
                                url=str(r[6] or ""),
                                created=str(r[10] or ""),
                                ev={"passed": True, "effective_score": int(latest_match_map.get(jid) or 0), "hits": []},
                                job_logo=str(r[11] or ""),
                                apply_target=str(r[12] or ""),
                            )
                        )
                else:
                    cur = conn.execute(
                        f"""
                        SELECT id, source, company, title, cities_json, job_type,
                               url, apply_channel, deadline, status, created_at,
                               company_logo_url, apply_target
                        FROM jobs{where_sql}
                        ORDER BY id DESC
                        """,
                        where_params,
                    )
                    for r in cur:
                        src_raw = str(r[1] or "")
                        comp = str(r[2] or "").strip()
                        title = str(r[3] or "")
                        try:
                            cities = json.loads(r[4] or "[]")
                        except json.JSONDecodeError:
                            cities = []
                        blob = f"{comp} {title} {' '.join(str(x) for x in cities)} {src_raw}".lower()
                        if q_low not in blob:
                            continue
                        matched_query_count += 1
                        if len(filtered_items) < bounded:
                            jid = int(r[0])
                            filtered_items.append(
                                _build_job_out(
                                    jid=jid,
                                    src_raw=src_raw,
                                    comp=comp,
                                    title=title,
                                    cities=cities,
                                    jtype=str(r[5] or "未知"),
                                    ch=str(r[7] or "unknown"),
                                    deadline=str(r[8] or ""),
                                    st=str(r[9] or "active"),
                                    url=str(r[6] or ""),
                                    created=str(r[10] or ""),
                                    ev={"passed": True, "effective_score": int(latest_match_map.get(jid) or 0), "hits": []},
                                    job_logo=str(r[11] or ""),
                                    apply_target=str(r[12] or ""),
                                )
                            )
            else:
                need_jd = cf_compiled.needs_jd_text
                cached_cf_ok = (
                    dash_cache.get("cf_fp") == cf_fp
                    and dash_cache.get("custom_passed_jobs") is not None
                )
                can_compute_active_in_scan = (
                    not cached_cf_ok
                    and status_filter in ("active", "all")
                    and src_filter == "all"
                    and type_filter == "all"
                    and not q_low
                )
                jd_col = ", jd_text" if need_jd else ""
                cur = conn.execute(
                    f"""
                    SELECT id, source, company, title, cities_json, job_type,
                           url, apply_channel, deadline, status, created_at,
                           company_logo_url, apply_target{jd_col}
                    FROM jobs{where_sql}
                    ORDER BY id DESC
                    """,
                    where_params,
                )
                top_heap: list[tuple[int, int, int, tuple[Any, ...], list[Any], dict[str, Any]]] = []
                active_passed_in_scan = 0

                for r in cur:
                    jid = int(r[0])
                    src_raw = str(r[1] or "")
                    comp = str(r[2] or "").strip()
                    title = str(r[3] or "")
                    try:
                        cities = json.loads(r[4] or "[]")
                    except json.JSONDecodeError:
                        cities = []
                    jtype = str(r[5] or "未知")
                    ch = str(r[7] or "unknown")
                    st = str(r[9] or "active")
                    jd_val = str(r[13] or "") if need_jd else ""

                    ev_in = {
                        "id": jid,
                        "source": src_raw,
                        "company": comp,
                        "title": title,
                        "cities": cities,
                        "job_type": jtype,
                        "apply_channel": ch,
                        "jd_text": jd_val,
                        "match_score": latest_match_map.get(jid),
                    }
                    ev = cf_compiled.evaluate(ev_in)
                    if can_compute_active_in_scan and st == "active" and ev["passed"]:
                        active_passed_in_scan += 1

                    if only_custom_matched and not ev["passed"]:
                        continue
                    if q_low:
                        blob = f"{comp} {title} {' '.join(str(x) for x in cities)} {src_raw}".lower()
                        if q_low not in blob:
                            continue

                    matched_query_count += 1
                    entry = (
                        1 if ev["passed"] else 0,
                        int(ev["effective_score"]),
                        jid,
                        r,
                        cities,
                        ev,
                    )
                    if len(top_heap) < bounded:
                        heapq.heappush(top_heap, entry)
                    elif entry[:3] > top_heap[0][:3]:
                        heapq.heapreplace(top_heap, entry)

                top_heap.sort(key=lambda x: x[:3], reverse=True)
                for _, _, jid, r, cities, ev in top_heap:
                    filtered_items.append(
                        _build_job_out(
                            jid=jid,
                            src_raw=str(r[1] or ""),
                            comp=str(r[2] or "").strip(),
                            title=str(r[3] or ""),
                            cities=cities,
                            jtype=str(r[5] or "未知"),
                            ch=str(r[7] or "unknown"),
                            deadline=str(r[8] or ""),
                            st=str(r[9] or "active"),
                            url=str(r[6] or ""),
                            created=str(r[10] or ""),
                            ev=ev,
                            job_logo=str(r[11] or ""),
                            apply_target=str(r[12] or ""),
                        )
                    )

                if cached_cf_ok:
                    custom_passed_jobs = int(dash_cache["custom_passed_jobs"])
                elif can_compute_active_in_scan:
                    custom_passed_jobs = active_passed_in_scan
                    dash_cache["cf_fp"] = cf_fp
                    dash_cache["custom_passed_jobs"] = custom_passed_jobs
                else:
                    cnt_passed = 0
                    for r in conn.execute(
                        f"SELECT id, source, company, title, cities_json, job_type, apply_channel{jd_col} FROM jobs WHERE status = 'active'"
                    ):
                        try:
                            cities = json.loads(r[4] or "[]")
                        except json.JSONDecodeError:
                            cities = []
                        ev = cf_compiled.evaluate(
                            {
                                "id": int(r[0]),
                                "source": str(r[1] or ""),
                                "company": str(r[2] or "").strip(),
                                "title": str(r[3] or ""),
                                "cities": cities,
                                "job_type": str(r[5] or "未知"),
                                "apply_channel": str(r[6] or "unknown"),
                                "jd_text": str(r[7] or "") if need_jd else "",
                                "match_score": latest_match_map.get(int(r[0])),
                            }
                        )
                        if ev["passed"]:
                            cnt_passed += 1
                    custom_passed_jobs = cnt_passed
                    dash_cache["cf_fp"] = cf_fp
                    dash_cache["custom_passed_jobs"] = custom_passed_jobs

        return {
            "status": "ok",
            "summary": {
                "total_jobs": total_jobs,
                "active_jobs": active_jobs,
                "filtered_out_jobs": total_jobs - active_jobs,
                "matched_jobs": cached_agg["matched_jobs"],
                "packages_count": cached_agg["packages_jobs"],
                "unique_companies": cached_agg["unique_companies"],
                "recent_24h": recent_24h,
                "custom_filter_active": cf_active,
                "custom_filter_summary": describe_custom_filter(cur_cfg) if cf_active else "",
                "custom_passed_jobs": custom_passed_jobs if cf_active else active_jobs,
                "matched_query_count": matched_query_count,
                "returned_count": len(filtered_items),
            },
            "breakdowns": {
                "by_source": cached_agg["by_source"],
                "by_job_type": cached_agg["by_job_type"],
                "by_channel": cached_agg["by_channel"],
                "top_cities": cached_agg["top_cities"],
                "daily_trend": cached_agg["daily_trend"],
            },
            "recent_runs": cached_agg["recent_runs"],
            "jobs": filtered_items,
        }

    @app.get("/api/packages/{package_id}")
    def api_package_detail(package_id: int) -> dict[str, Any]:
        from ..company_check import normalize_company_key
        from ..company_logo import list_cached_logo_stems

        detail = db.get_package_detail(package_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="Package not found")
        comp_name = str(detail.get("company") or "")
        cc_rec = db.get_company_verification(normalize_company_key(comp_name))
        detail["company_logo_url"] = _resolve_item_logo_url(
            comp_name,
            job_logo=str(detail.get("company_logo_url") or ""),
            cc_rec=cc_rec,
            portal_url=str(detail.get("apply_target") or detail.get("url") or ""),
            cached_stems=list_cached_logo_stems(logo_cache_dir),
        )
        return detail

    @app.get("/api/packages/{package_id}/pdf")
    def api_package_pdf(package_id: int, download: bool = False) -> FileResponse:
        detail = db.get_package_detail(package_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="Package not found")
        pdf_path = Path(detail.get("resume_pdf_path") or "").resolve()
        if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
            raise HTTPException(status_code=404, detail="PDF file not found")
        if download:
            company_name = str(detail.get("company") or "").strip()
            safe_company = re.sub(r'[\\/:*?"<>|]+', "_", company_name).strip("_ ")
            safe_name = f"{safe_company}.pdf" if safe_company else "resume.pdf"
            return FileResponse(
                path=str(pdf_path),
                media_type="application/pdf",
                filename=safe_name,
                content_disposition_type="attachment",
            )
        return FileResponse(
            path=str(pdf_path),
            media_type="application/pdf",
            filename=pdf_path.name,
            content_disposition_type="inline",
        )

    @app.post("/api/packages/{package_id}/decision")
    def api_record_decision(package_id: int, req: DecisionRequest) -> dict[str, Any]:
        from .digest import resolve_delivery_mode

        try:
            detail = db.get_package_detail(package_id)
            if detail is None:
                raise HTTPException(status_code=404, detail="Package not found")
            channel = str(detail.get("apply_channel") or "unknown")
            mode = resolve_delivery_mode(cfg, channel)
            result = db.record_decision(
                package_id=package_id,
                decision=req.decision,
                reason=req.reason,
                default_mode=mode,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "ok", **result}

    @app.get("/api/applications")
    def api_list_applications(
        status: str | None = None,
        job_type: str | None = None,
    ) -> dict[str, Any]:
        from ..company_check import normalize_company_key
        from ..company_logo import list_cached_logo_stems

        apps = db.list_applications(status=status, job_type=job_type, limit=200)
        cc_map = db.list_company_verifications_map()
        cached_stems = list_cached_logo_stems(logo_cache_dir)
        for item in apps:
            comp_name = str(item.get("company") or "")
            cc_rec = cc_map.get(normalize_company_key(comp_name))
            item["company_logo_url"] = _resolve_item_logo_url(
                comp_name,
                job_logo=str(item.get("company_logo_url") or ""),
                cc_rec=cc_rec,
                portal_url=str(item.get("apply_target") or item.get("url") or ""),
                cached_stems=cached_stems,
            )
        return {"applications": apps}

    @app.get("/api/applications/summary")
    def api_applications_summary(stale_days: int = 7) -> dict[str, Any]:
        from ..stage4 import summarize_delivery_tracker

        return summarize_delivery_tracker(db, stale_days=stale_days)

    @app.post("/api/export-autofill")
    def api_export_autofill() -> dict[str, Any]:
        from ..stage4 import export_autofill_profile

        res = export_autofill_profile(cfg=load_user_config(), db=db)
        return {"status": "ok", **res}

    @app.get("/api/autofill/bundle")
    def api_autofill_bundle(limit: int = 12) -> dict[str, Any]:
        from ..stage4 import export_autofill_profile

        cur_cfg = load_user_config()
        export_res = export_autofill_profile(cfg=cur_cfg, db=db)
        backup_path = Path(str(export_res.get("backup_path") or ""))
        profiles: list[dict[str, Any]] = []
        if backup_path.is_file():
            raw = json.loads(backup_path.read_text(encoding="utf-8"))
            profiles = list(((raw.get("data") or {}).get("resumeProfiles")) or [])

        bounded = max(1, min(int(limit), 30))
        pkgs = db.list_packages_for_review(
            decision_filter="approved", job_type_filter="all", min_score=0, limit=bounded
        )
        if not pkgs:
            pkgs = db.list_packages_for_review(
                decision_filter="pending", job_type_filter="all", min_score=0, limit=bounded
            )
        pkg_summaries = [
            {
                "package_id": int(p["package_id"]),
                "company": p.get("company") or "",
                "title": p.get("title") or "",
                "job_type": p.get("job_type") or "",
                "score": int(p.get("score") or 0),
                "url": p.get("url") or "",
                "greeting": p.get("greeting") or "",
                "qa": p.get("qa") or {},
            }
            for p in pkgs
        ]
        return {
            "status": "ok",
            "profiles": profiles,
            "packages": pkg_summaries,
            "basic_fields_filled": export_res.get("basic_fields_filled", 0),
        }

    @app.post("/api/prepare-delivery")
    def api_prepare_delivery(enrich: bool = True) -> dict[str, Any]:
        from ..stage4 import prepare_delivery_bundles

        res = prepare_delivery_bundles(db, output_root=resolved_output, enrich_ncss=enrich)
        return {
            "status": "ok",
            "ready_root": res["ready_root"],
            "checklist_path": res["checklist_path"],
            "prepared_count": res["prepared_count"],
            "enriched_count": res["enriched_count"],
            "staged_pdfs": res["staged_pdfs"],
        }

    @app.post("/api/applications/{application_id}/open-edge")
    def api_open_application_in_edge(application_id: int) -> dict[str, Any]:
        from ..stage4 import open_application_in_edge

        rows = [a for a in db.list_applications(limit=500) if int(a["id"]) == application_id]
        if not rows:
            raise HTTPException(status_code=404, detail="Application not found")
        target = str(rows[0].get("apply_target") or rows[0].get("url") or "").strip()
        return open_application_in_edge(target)

    @app.post("/api/applications/{application_id}/status")
    def api_update_application(application_id: int, req: ApplicationStatusRequest) -> dict[str, Any]:
        try:
            res = db.update_application_status(
                application_id=application_id,
                status=req.status,
                notes=req.notes,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"status": "ok", **res}

    @app.post("/api/export-queue")
    def api_export_queue() -> dict[str, Any]:
        from .digest import export_approved_queue

        res = export_approved_queue(db, output_dir=resolved_output / "digest")
        return {"status": "ok", **res}

    @app.post("/api/digest")
    def api_digest() -> dict[str, Any]:
        from .digest import build_daily_digest

        cur_cfg = load_user_config()
        res = build_daily_digest(
            db,
            output_dir=resolved_output / "digest",
            min_score=cur_cfg.scoring.min_score_for_package,
            top_n=cur_cfg.scoring.daily_top_n,
            cfg=cur_cfg,
        )
        res.pop("digest_markdown", None)
        return {"status": "ok", **res}

    @app.get("/api/stage5/overview")
    def api_stage5_overview(
        days: int = 7,
        deadline_days: int = 7,
        stale_days: int = 7,
    ) -> dict[str, Any]:
        from ..stage5 import build_weekly_report, collect_reminders
        from ..stage5.analytics import extract_rejection_tuning_actions

        reminders = collect_reminders(db, deadline_days=deadline_days, stale_days=stale_days)
        report = build_weekly_report(
            db,
            days=days,
            stale_days=stale_days,
            write_files=False,
        )
        report.pop("markdown", None)
        rejection_tuning = extract_rejection_tuning_actions(db, min_count=1)
        return {
            "status": "ok",
            "reminders": reminders,
            "weekly_report": report,
            "rejection_tuning": rejection_tuning,
        }

    @app.post("/api/stage5/apply-rejection-tuning")
    def api_apply_rejection_tuning(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        from ..settings_store import save_app_settings
        from ..stage5.analytics import extract_rejection_tuning_actions

        body = payload or {}
        raw_kws = body.get("keywords")
        if isinstance(raw_kws, list) and raw_kws:
            candidate_kws = [str(k).strip() for k in raw_kws if str(k).strip()]
        else:
            candidate_kws = extract_rejection_tuning_actions(db, min_count=1)[
                "suggested_excluded_keywords"
            ]
        cur_cfg = load_user_config()
        existing = list(cur_cfg.preferences.excluded_keywords)
        added = [k for k in candidate_kws if k not in existing]
        merged = list(dict.fromkeys([*existing, *added]))
        if added:
            save_app_settings(
                {"preferences": {"excluded_keywords": merged}},
                root=root,
            )
        return {
            "status": "ok",
            "added_keywords": added,
            "total_excluded_keywords": merged,
        }

    @app.post("/api/stage5/weekly-report")
    def api_stage5_weekly_report(days: int = 7, stale_days: int = 7) -> dict[str, Any]:
        from ..stage5 import build_weekly_report

        report = build_weekly_report(
            db,
            output_dir=resolved_output / "reports",
            days=days,
            stale_days=stale_days,
            write_files=True,
        )
        report.pop("markdown", None)
        return {"status": "ok", **report}

    def _resolve_prompts_root() -> Path:
        code_prompts = get_code_root() / "prompts"
        if code_prompts.is_dir():
            return code_prompts
        return root / "prompts"

    @app.post("/api/stage5/refresh-cycle")
    def api_stage5_refresh_cycle() -> dict[str, Any]:
        from ..stage5 import run_daily_cycle

        cur_cfg = load_user_config()
        res = run_daily_cycle(
            db,
            cfg=cur_cfg,
            output_root=resolved_output,
            prompts_root=_resolve_prompts_root(),
            sync_sources=False,
            sync_edge=False,
            run_prefilter=False,
            run_llm=False,
            send_email=False,
            sync_relay=False,
        )
        return res

    @app.post("/api/stage5/expand-only")
    def api_stage5_expand_only() -> dict[str, Any]:
        from ..stage5 import run_daily_cycle

        cur_cfg = load_user_config()
        return run_daily_cycle(
            db,
            cfg=cur_cfg,
            output_root=resolved_output,
            prompts_root=_resolve_prompts_root(),
            sync_sources=True,
            sync_edge=True,
            edge_sweep=False,
            run_prefilter=False,
            run_llm=False,
            send_email=False,
        )

    @app.post("/api/stage5/run-screen")
    def api_stage5_run_screen() -> dict[str, Any]:
        from ..stage5 import run_daily_cycle

        cur_cfg = load_user_config()
        return run_daily_cycle(
            db,
            cfg=cur_cfg,
            output_root=resolved_output,
            prompts_root=_resolve_prompts_root(),
            sync_sources=False,
            sync_edge=False,
            run_prefilter=True,
            run_llm=True,
            match_limit=25,
            package_limit=15,
            send_email=False,
        )

    @app.post("/api/stage5/send-reminder")
    @app.post("/api/stage5/send-email")
    def api_stage5_send_email() -> dict[str, Any]:
        from ..stage5 import run_daily_cycle

        cur_cfg = load_user_config()
        return run_daily_cycle(
            db,
            cfg=cur_cfg,
            output_root=resolved_output,
            prompts_root=_resolve_prompts_root(),
            sync_sources=False,
            sync_edge=False,
            run_prefilter=False,
            run_llm=False,
            send_email=False,
            send_reminder=True,
        )

    return app
