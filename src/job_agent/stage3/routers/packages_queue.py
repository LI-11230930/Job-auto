"""Review packages, PDF preview, application queue, autofill export, and digest routes."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from ...config import load_user_config
from ...db import normalize_job_type_filter
from .context import ApplicationStatusRequest, DecisionRequest, WorkbenchContext


def build_packages_queue_router(ctx: WorkbenchContext) -> APIRouter:
    router = APIRouter()
    resolved_output = ctx.resolved_output
    cfg = ctx.cfg
    db = ctx.db
    logo_cache_dir = ctx.logo_cache_dir

    @router.get("/api/packages")
    def api_list_packages(
        decision: str = "all",
        job_type: str = "all",
        min_score: int = 0,
        ignore_global_filter: bool = False,
    ) -> dict[str, Any]:
        from ...filters import compile_custom_filter, describe_custom_filter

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
        from ...company_check import normalize_company_key
        from ...company_logo import list_cached_logo_stems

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
            item["company_logo_url"] = ctx.resolve_item_logo_url(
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


    @router.get("/api/packages/{package_id}")
    def api_package_detail(package_id: int) -> dict[str, Any]:
        from ...company_check import normalize_company_key
        from ...company_logo import list_cached_logo_stems

        detail = db.get_package_detail(package_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="Package not found")
        comp_name = str(detail.get("company") or "")
        cc_rec = db.get_company_verification(normalize_company_key(comp_name))
        detail["company_logo_url"] = ctx.resolve_item_logo_url(
            comp_name,
            job_logo=str(detail.get("company_logo_url") or ""),
            cc_rec=cc_rec,
            portal_url=str(detail.get("apply_target") or detail.get("url") or ""),
            cached_stems=list_cached_logo_stems(logo_cache_dir),
        )
        return detail

    @router.get("/api/packages/{package_id}/pdf")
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

    @router.post("/api/packages/{package_id}/decision")
    def api_record_decision(package_id: int, req: DecisionRequest) -> dict[str, Any]:
        from ..digest import resolve_delivery_mode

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

    @router.get("/api/applications")
    def api_list_applications(
        status: str | None = None,
        job_type: str | None = None,
    ) -> dict[str, Any]:
        from ...company_check import normalize_company_key
        from ...company_logo import list_cached_logo_stems

        apps = db.list_applications(status=status, job_type=job_type, limit=200)
        cc_map = db.list_company_verifications_map()
        cached_stems = list_cached_logo_stems(logo_cache_dir)
        for item in apps:
            comp_name = str(item.get("company") or "")
            cc_rec = cc_map.get(normalize_company_key(comp_name))
            item["company_logo_url"] = ctx.resolve_item_logo_url(
                comp_name,
                job_logo=str(item.get("company_logo_url") or ""),
                cc_rec=cc_rec,
                portal_url=str(item.get("apply_target") or item.get("url") or ""),
                cached_stems=cached_stems,
            )
        return {"applications": apps}

    @router.get("/api/applications/summary")
    def api_applications_summary(stale_days: int = 7) -> dict[str, Any]:
        from ...stage4 import summarize_delivery_tracker

        return summarize_delivery_tracker(db, stale_days=stale_days)

    @router.post("/api/export-autofill")
    def api_export_autofill() -> dict[str, Any]:
        from ...stage4 import export_autofill_profile

        res = export_autofill_profile(cfg=load_user_config(), db=db)
        return {"status": "ok", **res}

    @router.get("/api/autofill/bundle")
    def api_autofill_bundle(limit: int = 12) -> dict[str, Any]:
        from ...stage4 import export_autofill_profile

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

    @router.post("/api/prepare-delivery")
    def api_prepare_delivery(enrich: bool = True) -> dict[str, Any]:
        from ...stage4 import prepare_delivery_bundles

        res = prepare_delivery_bundles(db, output_root=resolved_output, enrich_ncss=enrich)
        return {
            "status": "ok",
            "ready_root": res["ready_root"],
            "checklist_path": res["checklist_path"],
            "prepared_count": res["prepared_count"],
            "enriched_count": res["enriched_count"],
            "staged_pdfs": res["staged_pdfs"],
        }

    @router.post("/api/applications/{application_id}/open-edge")
    def api_open_application_in_edge(application_id: int) -> dict[str, Any]:
        from ...stage4 import open_application_in_edge

        rows = [a for a in db.list_applications(limit=500) if int(a["id"]) == application_id]
        if not rows:
            raise HTTPException(status_code=404, detail="Application not found")
        target = str(rows[0].get("apply_target") or rows[0].get("url") or "").strip()
        return open_application_in_edge(target)

    @router.post("/api/applications/{application_id}/status")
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

    @router.post("/api/export-queue")
    def api_export_queue() -> dict[str, Any]:
        from ..digest import export_approved_queue

        res = export_approved_queue(db, output_dir=resolved_output / "digest")
        return {"status": "ok", **res}

    @router.post("/api/digest")
    def api_digest() -> dict[str, Any]:
        from ..digest import build_daily_digest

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


    return router
