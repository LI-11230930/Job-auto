"""Stage 5 insights, weekly reports, rejection tuning, and pipeline operation routes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter

from ...config import get_code_root, load_user_config
from .context import WorkbenchContext


def build_stage5_ops_router(ctx: WorkbenchContext) -> APIRouter:
    router = APIRouter()
    root = ctx.root
    resolved_output = ctx.resolved_output
    db = ctx.db

    @router.get("/api/stage5/overview")
    def api_stage5_overview(
        days: int = 7,
        deadline_days: int = 7,
        stale_days: int = 7,
    ) -> dict[str, Any]:
        from ...stage5 import build_weekly_report, collect_reminders
        from ...stage5.analytics import extract_rejection_tuning_actions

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

    @router.post("/api/stage5/apply-rejection-tuning")
    def api_apply_rejection_tuning(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        from ...settings_store import save_app_settings
        from ...stage5.analytics import extract_rejection_tuning_actions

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

    @router.post("/api/stage5/weekly-report")
    def api_stage5_weekly_report(days: int = 7, stale_days: int = 7) -> dict[str, Any]:
        from ...stage5 import build_weekly_report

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

    @router.post("/api/stage5/refresh-cycle")
    def api_stage5_refresh_cycle() -> dict[str, Any]:
        from ...stage5 import run_daily_cycle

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

    @router.post("/api/stage5/expand-only")
    def api_stage5_expand_only() -> dict[str, Any]:
        from ...stage5 import run_daily_cycle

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

    @router.post("/api/stage5/sync-all-sources")
    def api_stage5_sync_all_sources() -> dict[str, Any]:
        from ...stage5.daily_cycle import run_all_detected_sources_sync

        cur_cfg = load_user_config()
        return run_all_detected_sources_sync(db, cur_cfg, root=root)

    @router.post("/api/stage5/run-screen")
    def api_stage5_run_screen() -> dict[str, Any]:
        from ...stage5 import run_daily_cycle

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

    @router.post("/api/stage5/send-reminder")
    @router.post("/api/stage5/send-email")
    def api_stage5_send_email() -> dict[str, Any]:
        from ...stage5 import run_daily_cycle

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


    return router
