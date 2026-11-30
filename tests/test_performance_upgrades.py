"""Unit tests for packaging/cold-start, concurrent I/O, and SQLite/dashboard speedups."""

from __future__ import annotations

import importlib.util
import time
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient


def _load_build_backend_module() -> Any:
    path = Path(__file__).resolve().parents[1] / "desktop" / "build_backend.py"
    spec = importlib.util.spec_from_file_location("build_backend_mod", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_sqlite_indexes_pragmas_and_upsert_jd_len(tmp_path: Path) -> None:
    from job_agent.db import Database

    db = Database(tmp_path / "data" / "job_agent.db")
    db.init_schema()

    with db.connect() as conn:
        indexes = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()
        }
        busy_timeout = int(conn.execute("PRAGMA busy_timeout").fetchone()[0])
        temp_store = int(conn.execute("PRAGMA temp_store").fetchone()[0])

    for expected_idx in (
        "idx_jobs_status_source",
        "idx_jobs_status_job_type",
        "idx_jobs_status_id",
        "idx_jobs_created_at",
        "idx_jobs_url",
        "idx_matches_job_id_id",
        "idx_matches_master_rule_score",
        "idx_packages_job_id_id",
        "idx_packages_match_id",
        "idx_decisions_package_id_id",
        "idx_applications_package_id_id",
    ):
        assert expected_idx in indexes
    assert busy_timeout >= 5000
    assert temp_store == 2  # MEMORY

    assert db.upsert_jobs([]) == {"inserted": 0, "updated": 0, "skipped": 0}

    base_job = {
        "source": "ncss",
        "source_job_id": "j-100",
        "company": "星河数据科技有限公司",
        "title": "数据分析管培生",
        "cities": ["北京"],
        "job_type": "校招",
        "jd_text": "基础描述",
        "url": "https://example.com/jobs/100",
        "apply_channel": "company_portal",
        "apply_target": "https://example.com/jobs/100",
        "dedup_hash": "hash-j-100",
        "priority_rank": 1,
    }
    assert db.upsert_jobs([base_job]) == {"inserted": 1, "updated": 0, "skipped": 0}
    assert db.upsert_jobs([base_job]) == {"inserted": 0, "updated": 0, "skipped": 1}

    richer_job = {**base_job, "jd_text": "更丰富的岗位职责描述：负责SQL数据分析与商业建模支持。"}
    assert db.upsert_jobs([richer_job]) == {"inserted": 0, "updated": 1, "skipped": 0}

    with db.connect() as conn:
        row = conn.execute("SELECT jd_text FROM jobs WHERE dedup_hash = 'hash-j-100'").fetchone()
        assert row is not None
        assert "商业建模支持" in str(row["jd_text"])


def test_compiled_custom_filter_matches_evaluate_custom_rules() -> None:
    from job_agent.config import CustomFilterConfig, CustomFilterRule, PreferencesConfig, UserConfig
    from job_agent.filters import compile_custom_filter, evaluate_custom_rules

    cfg = UserConfig(
        preferences=PreferencesConfig(
            primary_cities=["北京", "上海"],
            secondary_cities=["杭州"],
            custom_filter=CustomFilterConfig(
                enabled=True,
                mode="override",
                base_score=40,
                min_display_score=55,
                city_scope="primary_and_secondary",
                rules=[
                    CustomFilterRule(
                        name="城市加分",
                        field="city",
                        match_mode="multi_any",
                        values=["北京", "上海"],
                        action="add",
                        score=20,
                        enabled=True,
                    ),
                    CustomFilterRule(
                        name="核心岗位",
                        field="title",
                        match_mode="multi_any",
                        values=["数据分析", "产品"],
                        action="add",
                        score=25,
                        enabled=True,
                    ),
                    CustomFilterRule(
                        name="排除销售",
                        field="title",
                        match_mode="multi_any",
                        values=["销售", "电销"],
                        action="exclude",
                        score=0,
                        enabled=True,
                    ),
                ],
            ),
        )
    )
    compiled = compile_custom_filter(cfg)
    assert compiled.needs_jd_text is False

    cfg_with_any_text = UserConfig(
        preferences=PreferencesConfig(
            custom_filter=CustomFilterConfig(
                enabled=True,
                rules=[
                    CustomFilterRule(
                        name="技能词",
                        field="any_text",
                        match_mode="multi_any",
                        values=["Python"],
                        action="add",
                        score=15,
                    )
                ],
            )
        )
    )
    assert compile_custom_filter(cfg_with_any_text).needs_jd_text is True

    samples = [
        {"id": 1, "company": "A公司", "title": "数据分析师", "cities": ["北京"], "job_type": "校招", "apply_channel": "company_portal", "source": "ncss"},
        {"id": 2, "company": "B公司", "title": "销售代表", "cities": ["北京"], "job_type": "校招", "apply_channel": "third_party", "source": "shixiseng"},
        {"id": 3, "company": "C公司", "title": "运营专员", "cities": ["杭州"], "job_type": "实习", "apply_channel": "email", "source": "nowcoder"},
        {"id": 4, "company": "D公司", "title": "产品经理", "cities": ["广州"], "job_type": "校招", "apply_channel": "company_portal", "source": "wecruit"},
    ]
    for sample in samples:
        assert compiled.evaluate(sample) == evaluate_custom_rules(sample, cfg)


def test_dashboard_and_package_detail_fast_paths_and_cache_invalidation(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JOB_AUTO_ROOT", str(tmp_path))
    from job_agent.db import Database
    from job_agent.demo_seed import seed_demo_workspace
    from job_agent.stage3.review_server import create_review_app

    db_path = tmp_path / "data" / "job_agent.db"
    out_root = tmp_path / "output"
    db = Database(db_path)
    seed_demo_workspace(db, output_root=out_root)

    pkgs = db.list_packages_for_review(limit=5)
    assert pkgs
    first_pkg_id = int(pkgs[0]["package_id"])
    detail = db.get_package_detail(first_pkg_id)
    assert detail is not None
    assert int(detail["package_id"]) == first_pkg_id
    assert db.get_package_detail(999999) is None

    app = create_review_app(db_path=db_path, output_root=out_root)
    client = TestClient(app)

    r1 = client.get("/api/data/jobs-dashboard?status=active&limit=50")
    assert r1.status_code == 200
    d1 = r1.json()
    before_total = d1["summary"]["total_jobs"]
    assert before_total >= 3
    assert d1["breakdowns"]["by_source"]
    assert d1["breakdowns"]["by_job_type"]

    # Insert a new job and verify cache invalidates immediately
    db.upsert_jobs(
        [
            {
                "source": "shixiseng",
                "source_job_id": "inn_perf_1",
                "company": "北大科技示例有限公司",
                "title": "数据分析实习生",
                "cities": ["上海"],
                "job_type": "实习",
                "jd_text": "负责 Python 与 SQL 数据分析工作",
                "url": "https://www.shixiseng.com/intern/inn_perf_1",
                "apply_channel": "third_party",
                "apply_target": "https://www.shixiseng.com/intern/inn_perf_1",
                "dedup_hash": "hash-inn-perf-1",
                "priority_rank": 1,
            }
        ]
    )
    r2 = client.get("/api/data/jobs-dashboard?source=shixiseng&status=active&q=北大科技")
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["summary"]["total_jobs"] == before_total + 1
    assert d2["summary"]["matched_query_count"] == 1
    assert d2["jobs"][0]["company"] == "北大科技示例有限公司"


def test_concurrent_batch_free_company_checks(tmp_path: Path) -> None:
    from job_agent.company_check import batch_run_free_company_checks
    from job_agent.db import Database

    db = Database(tmp_path / "data" / "job_agent.db")
    db.init_schema()

    jobs = [
        {
            "source": "ncss",
            "source_job_id": f"c-{i}",
            "company": f"创新智能科技第{i}有限公司",
            "title": "数据分析专员",
            "cities": ["北京"],
            "job_type": "校招",
            "jd_text": "岗位职责：负责日常数据分析与报表搭建，欢迎2027届同学投递。",
            "url": f"https://company{i}.example.com/jobs/{i}",
            "apply_channel": "company_portal",
            "apply_target": f"https://company{i}.example.com/jobs/{i}",
            "dedup_hash": f"hash-cc-{i}",
            "priority_rank": 2,
        }
        for i in range(1, 9)
    ]
    jobs.append(
        {
            "source": "ncss",
            "source_job_id": "c-soe",
            "company": "中国移动通信集团有限公司",
            "title": "财务管培生",
            "cities": ["北京"],
            "job_type": "校招",
            "jd_text": "央企校招正式岗位",
            "url": "https://job.10086.cn/1",
            "apply_channel": "company_portal",
            "apply_target": "https://job.10086.cn/1",
            "dedup_hash": "hash-cc-soe",
            "priority_rank": 3,
        }
    )
    db.upsert_jobs(jobs)

    cninfo_transport = httpx.MockTransport(lambda req: httpx.Response(200, json=[]))
    web_transport = httpx.MockTransport(
        lambda req: httpx.Response(200, text="<html><head><title>企业官网招聘</title></head></html>")
    )

    res = batch_run_free_company_checks(
        db,
        limit=20,
        only_missing=True,
        probe_website=True,
        cninfo_client_factory=lambda: httpx.Client(transport=cninfo_transport),
        web_client_factory=lambda: httpx.Client(transport=web_transport),
        max_workers=4,
    )
    assert res["status"] == "ok"
    assert res["processed"] == 9
    assert res["tier1_cleared"] == 1
    assert res["tier2_pass"] == 8
    assert len(db.list_company_verifications_map()) == 9


def test_concurrent_shixiseng_repair_and_adapter_enrichment(tmp_path: Path, monkeypatch) -> None:
    from job_agent.db import Database
    from job_agent.sources import shixiseng as sxs_mod

    db = Database(tmp_path / "data" / "job_agent.db")
    db.init_schema()
    db.upsert_jobs(
        [
            {
                "source": "shixiseng",
                "source_job_id": f"inn_test_{i}",
                "company": f"测试数据第{i}公司",
                "title": "实\ue123",
                "cities": ["北京"],
                "job_type": "实习",
                "jd_text": "短描述",
                "url": f"https://www.shixiseng.com/intern/inn_test_{i}",
                "apply_channel": "third_party",
                "apply_target": f"https://www.shixiseng.com/intern/inn_test_{i}",
                "dedup_hash": f"hash-sxs-{i}",
                "priority_rank": 1,
            }
            for i in range(1, 6)
        ]
    )

    def _fake_detail(url: str, **kwargs: Any) -> dict[str, Any]:
        slug = url.rsplit("/", 1)[-1]
        return {
            "title": f"数据分析实习生-{slug}",
            "company": "测试数据公司",
            "cities": ["北京"],
            "jd_text": "【来源平台】实习僧\n【岗位详情】\n负责SQL分析与日常报表输出，要求熟练使用Excel与Python。",
            "deadline": "2027-06-30",
            "url": url,
            "expired": False,
        }

    monkeypatch.setattr(sxs_mod, "fetch_shixiseng_detail", _fake_detail)

    rep = sxs_mod.repair_shixiseng_jobs(
        db,
        target_cities=["北京"],
        limit=10,
        request_interval=0.0,
        max_workers=3,
    )
    assert rep["processed"] == 5
    assert rep["repaired"] == 5
    assert rep["titles_fixed"] == 5
    assert rep["failed"] == 0

    sample_list_html = "".join(
        f"""
        <div data-intern-id="inn_a_{i}" class="intern-wrap">
          <div class="intern-detail__job">
            <a href="https://www.shixiseng.com/intern/inn_a_{i}" class="title ellipsis font">数据实习生{i}</a>
            <span class="day font">200/天</span>
            <span class="city ellipsis">北京</span>
          </div>
          <div class="intern-detail__company">
            <a title="星辰科技{i}" class="title ellipsis">星辰科技{i}</a>
          </div>
        </div>
        """
        for i in range(1, 5)
    )
    orig_client_cls = httpx.Client
    monkeypatch.setattr(
        sxs_mod.httpx,
        "Client",
        lambda **kwargs: orig_client_cls(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, text=sample_list_html))
        ),
    )
    adapter = sxs_mod.ShixisengPublicAdapter(
        cities=["北京"],
        keywords=["数据分析"],
        max_pages=1,
        request_interval=0.0,
        enrich_detail_limit=3,
        max_workers=3,
    )
    fetched = list(adapter.fetch_jobs())
    assert len(fetched) == 4
    assert "SQL分析" in fetched[0]["jd_text"]
    assert "SQL分析" in fetched[2]["jd_text"]


def test_daily_cycle_public_sync_runs_concurrently_with_isolation(tmp_path: Path, monkeypatch) -> None:
    from job_agent.config import DataSourcesConfig, UserConfig
    from job_agent.db import Database
    from job_agent.stage5 import daily_cycle as dc

    db = Database(tmp_path / "data" / "job_agent.db")
    db.init_schema()
    cfg = UserConfig(data_sources=DataSourcesConfig(enable_extra_public_sources=True))

    class _OkAdapter:
        def __init__(self, name: str) -> None:
            self.source_name = name

        def fetch_jobs(self):
            yield {
                "source": self.source_name,
                "source_job_id": f"{self.source_name}-1",
                "company": f"{self.source_name}企业",
                "title": "产品运营专员",
                "cities": ["上海"],
                "job_type": "校招",
                "jd_text": "校招岗位",
                "url": f"https://example.com/{self.source_name}/1",
                "apply_channel": "company_portal",
                "apply_target": f"https://example.com/{self.source_name}/1",
                "dedup_hash": f"hash-{self.source_name}-1",
                "priority_rank": 2,
            }

    class _FailAdapter:
        source_name = "broken_src"

        def fetch_jobs(self):
            raise httpx.ConnectTimeout("simulated timeout")

    import job_agent.sources.ciiczhaopin as ciic_mod
    import job_agent.sources.deepoffer as deep_mod
    import job_agent.sources.wecruit as wec_mod
    from job_agent import sources as _sources_pkg  # noqa: F401

    monkeypatch.setattr(deep_mod, "DeepOfferPublicAdapter", lambda **kw: type("D", (), {"source_name": "deepoffer", "discovered_wecruit_portals": [], "fetch_jobs": lambda self: []})())
    monkeypatch.setattr(dc, "NcssPublicAdapter", lambda **kw: _OkAdapter("ncss"))
    monkeypatch.setattr(dc, "NowcoderPublicAdapter", lambda **kw: _OkAdapter("nowcoder"))
    monkeypatch.setattr(dc, "ZhaopinPublicAdapter", lambda **kw: _FailAdapter())
    monkeypatch.setattr(dc, "ShixisengPublicAdapter", lambda **kw: _OkAdapter("shixiseng"))
    monkeypatch.setattr(wec_mod, "WeCruitPublicAdapter", lambda **kw: _OkAdapter("wecruit"))
    monkeypatch.setattr(ciic_mod, "CiicZhaopinPublicAdapter", lambda **kw: _OkAdapter("ciiczhaopin"))

    res = dc._run_public_sync_step(db, cfg)
    assert res["sources"]["ncss"]["inserted"] == 1
    assert res["sources"]["shixiseng"]["inserted"] == 1
    assert len(res["errors"]) == 1
    assert "broken_src" in res["errors"][0]


def test_build_backend_exclusions_pruning_and_launcher_fast_health(tmp_path: Path) -> None:
    mod = _load_build_backend_module()
    cmd = mod.build_pyinstaller_command(
        tmp_path,
        dist_dir=tmp_path / "dist",
        work_dir=tmp_path / "work",
        python_exe="python",
    )
    assert "--onedir" in cmd
    assert "playwright.async_api" in mod.EXCLUDED_MODULES
    assert "tkinter" in mod.EXCLUDED_MODULES
    assert "--exclude-module" in cmd

    bundle = tmp_path / "job-agent-backend"
    internal = bundle / "_internal"
    vite_dir = internal / "playwright" / "driver" / "package" / "lib" / "vite"
    types_dir = internal / "playwright" / "driver" / "package" / "types"
    node_exe = internal / "playwright" / "driver" / "node.exe"
    stub_file = internal / "pkg" / "mod.pyi"
    cache_file = internal / "pkg" / "__pycache__" / "mod.pyc"

    for p in (vite_dir / "traceViewer.js", types_dir / "types.d.ts", node_exe, stub_file, cache_file):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 1024)

    pruned = mod.prune_pyinstaller_bundle(bundle)
    assert pruned["removed_files"] >= 4
    assert pruned["saved_bytes"] >= 4096
    assert not vite_dir.exists()
    assert not types_dir.exists()
    assert not stub_file.exists()
    assert node_exe.is_file()

    from job_agent.launcher import is_http_healthy

    t0 = time.perf_counter()
    assert is_http_healthy("http://127.0.0.1:59997/health", timeout=1.2) is False
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.6
