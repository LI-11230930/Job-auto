"""Contract tests for the v5 Astrolabe React SPA cutover on /, /review, /v3, and /legacy."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from job_agent.db import Database
from job_agent.demo_seed import seed_demo_workspace
from job_agent.stage3.review_server import create_review_app


def test_v5_astrolabe_spa_routes_assets_and_zero_telemetry(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("JOB_AUTO_ROOT", str(tmp_path))
    db_path = tmp_path / "data" / "job_agent.db"
    out_root = tmp_path / "output"
    db = Database(db_path)
    seed_demo_workspace(db, output_root=out_root)

    app = create_review_app(db_path=db_path, output_root=out_root)
    client = TestClient(app)

    dist_index = Path(__file__).resolve().parents[1] / "frontend" / "dist" / "index.html"
    assert dist_index.is_file(), "frontend/dist/index.html must be built before running route tests"

    for route in ("/", "/review", "/v3"):
        resp = client.get(route)
        assert resp.status_code == 200
        assert '<div id="root"></div>' in resp.text
        assert "/v3/assets/" in resp.text

    # Verify all referenced JS/CSS assets resolve cleanly with 200
    asset_urls = re.findall(r'(/v3/assets/[^"\'>\s]+)', client.get("/review").text)
    assert len(asset_urls) >= 2
    for asset_url in asset_urls:
        ar = client.get(asset_url)
        assert ar.status_code == 200, f"Missing asset: {asset_url}"
        low = ar.text.lower()
        for blocked in (
            "fonts.googleapis.com",
            "cdn.jsdelivr.net",
            "unpkg.com",
            "googletagmanager.com",
            "google-analytics.com",
        ):
            assert blocked not in low

    # Legacy route remains intact as fallback
    legacy = client.get("/legacy")
    assert legacy.status_code == 200
    assert "page-review" in legacy.text
