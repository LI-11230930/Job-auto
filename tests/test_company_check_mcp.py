"""Tests for Streamable-HTTP MCP company verification (Tianyancha / Qichacha) & Stage 2 integration."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import httpx


def _build_mock_mcp_transport(calls_log: list[str]):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("authorization") == "Bearer tyc-test-token-123"
        body = json.loads(request.content.decode("utf-8"))
        method = body.get("method")
        req_id = body.get("id")
        calls_log.append(str(method))

        if method == "initialize":
            return httpx.Response(
                200,
                headers={"mcp-session-id": "sess-tyc-001", "content-type": "application/json"},
                json={
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": "2025-03-26",
                        "serverInfo": {"name": "tyc-mcp-mock", "version": "1.0"},
                    },
                },
            )
        assert request.headers.get("mcp-session-id") == "sess-tyc-001"

        if method == "notifications/initialized":
            return httpx.Response(202, json={})

        if method == "tools/list":
            return httpx.Response(
                200,
                headers={"content-type": "application/json"},
                json={
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "tools": [
                            {
                                "name": "search_companies",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "keyword": {"type": "string"},
                                        "page": {"type": "integer"},
                                        "page_size": {"type": "integer"},
                                    },
                                },
                            },
                            {
                                "name": "get_company_basic_profile",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "company_id": {"type": "string"},
                                        "company_name": {"type": "string"},
                                    },
                                },
                            },
                        ]
                    },
                },
            )

        if method == "tools/call":
            params = body.get("params") or {}
            tname = params.get("name")
            args = params.get("arguments") or {}
            calls_log.append(f"tool:{tname}")
            if tname == "search_companies":
                kw = str(args.get("keyword") or "")
                # Return SSE stream framing to prove both SSE and JSON work
                if "高危注销" in kw:
                    res_payload = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [
                                {
                                    "type": "text",
                                    "text": json.dumps(
                                        {
                                            "items": [
                                                {
                                                    "company_id": "tyc-bad-999",
                                                    "company_name": "高危注销空壳科技有限公司",
                                                }
                                            ]
                                        },
                                        ensure_ascii=False,
                                    ),
                                }
                            ]
                        },
                    }
                else:
                    res_payload = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [
                                {
                                    "type": "text",
                                    "text": json.dumps(
                                        {
                                            "items": [
                                                {
                                                    "company_id": "tyc-good-001",
                                                    "company_name": "星图国有控股集团股份有限公司",
                                                }
                                            ]
                                        },
                                        ensure_ascii=False,
                                    ),
                                }
                            ]
                        },
                    }
                sse = f"event: message\ndata: {json.dumps(res_payload, ensure_ascii=False)}\n\n"
                return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=sse)

            if tname == "get_company_basic_profile":
                cid = str(args.get("company_id") or "")
                if cid == "tyc-bad-999":
                    prof = {
                        "company_name": "高危注销空壳科技有限公司",
                        "regStatus": "已注销",
                        "establishTime": "2024-01-10",
                        "socialSecurityStaffNum": 0,
                        "失信被执行人": 2,
                    }
                else:
                    prof = {
                        "company_name": "星图国有控股集团股份有限公司",
                        "regStatus": "存续",
                        "establishTime": "2010-05-18",
                        "regCapital": "50000万人民币",
                        "socialSecurityStaffNum": 320,
                        "tags": ["国有企业", "上市公司"],
                        "失信被执行人": 0,
                    }
                return httpx.Response(
                    200,
                    headers={"content-type": "application/json"},
                    json={
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"structuredContent": prof, "content": []},
                    },
                )

        return httpx.Response(404, json={"error": "unknown method"})

    return httpx.MockTransport(handler)


def test_company_check_mcp_roundtrip_cache_and_severe_block(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JOB_AUTO_ROOT", str(tmp_path))
    monkeypatch.setenv("TYC_MCP_API_KEY", "tyc-test-token-123")

    from job_agent.company_check import (
        filter_and_verify_prefilter_candidates,
        test_company_check_connection,
        verify_company_with_cache,
    )
    from job_agent.config import CompanyCheckConfig, UserConfig
    from job_agent.db import Database

    db = Database(tmp_path / "data" / "job_agent.db")
    db.init_schema()
    cfg = UserConfig(
        company_check=CompanyCheckConfig(
            enabled=True,
            provider="tianyancha_mcp",
            mcp_url="https://mcp.tianyancha.com/v1",
            api_key_env="TYC_MCP_API_KEY",
            cache_days=30,
            min_score_to_check=60,
            auto_reject_severe_risk=True,
        )
    )

    calls: list[str] = []
    transport = _build_mock_mcp_transport(calls)

    def _client_factory() -> httpx.Client:
        return httpx.Client(transport=transport)

    # 1. Connection & tools/list test
    conn_res = test_company_check_connection(cfg, root=tmp_path, client_factory=_client_factory)
    assert conn_res["status"] == "ok"
    assert conn_res["tool_count"] == 2
    assert "search_companies" in conn_res["sample_tools"]

    # 2. First verification hits MCP & persists to SQLite cache
    calls.clear()
    ok_res = verify_company_with_cache(
        db, cfg, "星图国有控股集团股份有限公司", root=tmp_path, client_factory=_client_factory
    )
    assert ok_res["risk_level"] == "pass"
    assert ok_res["reg_status"] == "存续"
    assert "320" in ok_res["risk_summary"]
    assert "国有企业" in ok_res["tags"]
    assert ok_res["cached"] is False
    assert "tool:search_companies" in calls
    assert "tool:get_company_basic_profile" in calls

    # 3. Second verification uses cache with ZERO HTTP calls
    calls.clear()
    cached_res = verify_company_with_cache(
        db, cfg, "星图国有控股集团股份有限公司", root=tmp_path, client_factory=_client_factory
    )
    assert cached_res["cached"] is True
    assert cached_res["risk_level"] == "pass"
    assert calls == []

    # 4. Stage 2 batch check blocks severe risk job BEFORE LLM tailoring while keeping pass & below-cutoff
    candidates_with_meta = [
        ({"id": 1, "company": "星图国有控股集团股份有限公司", "title": "会计"}, SimpleNamespace(rule_score_hint=80)),
        ({"id": 2, "company": "高危注销空壳科技有限公司", "title": "财务助理"}, SimpleNamespace(rule_score_hint=75)),
        ({"id": 3, "company": "低分未达触发线企业", "title": "出纳"}, SimpleNamespace(rule_score_hint=30)),
    ]
    kept, stats = filter_and_verify_prefilter_candidates(
        db, cfg, candidates_with_meta, root=tmp_path, client_factory=_client_factory
    )
    kept_ids = [int(j["id"]) for j in kept]
    assert kept_ids == [1, 3]
    assert stats["severe_blocked"] == 1
    assert stats["cached_hits"] == 1
    assert stats["checked_new"] == 1


def test_company_check_settings_api_and_workbench_integration(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JOB_AUTO_ROOT", str(tmp_path))
    from fastapi.testclient import TestClient

    from job_agent.db import Database
    from job_agent.demo_seed import seed_demo_workspace
    from job_agent.stage3.review_server import create_review_app

    db_path = tmp_path / "data" / "job_agent.db"
    out_root = tmp_path / "output"
    db = Database(db_path)
    seed_demo_workspace(db, output_root=out_root)

    # Pre-seed a company check record for one demo company
    db.upsert_company_verification(
        {
            "company_key": "星河科技集团示例企业",
            "company_name": "星河科技集团（示例企业）",
            "matched_company_name": "星河科技集团有限公司",
            "provider": "tianyancha_mcp",
            "reg_status": "存续",
            "risk_level": "pass",
            "risk_summary": "存续 · 2009年成立 · 参保2400人 · 工商核验正常",
            "tags": ["国有企业"],
            "raw": {},
            "source_tools": "search_companies, get_company_basic_profile",
        }
    )

    app = create_review_app(db_path=db_path, output_root=out_root)
    client = TestClient(app)

    # 1. Settings exposes company_check presets & persists secret into .env safely
    r_save = client.post(
        "/api/system/settings",
        json={
            "company_check": {
                "enabled": True,
                "provider": "tianyancha_mcp",
                "api_key_env": "TYC_MCP_API_KEY",
                "api_key": "tyc-secret-998877",
                "min_score_to_check": 65,
                "cache_days": 14,
                "auto_reject_severe_risk": True,
            }
        },
    )
    assert r_save.status_code == 200
    assert "TYC_MCP_API_KEY" in r_save.json()["updated_env_keys"]

    r_get = client.get("/api/system/settings").json()
    assert len(r_get["company_check_presets"]) >= 3
    cc = r_get["company_check"]
    assert cc["enabled"] is True
    assert cc["provider"] == "tianyancha_mcp"
    assert cc["api_key_set"] is True
    assert "998877" not in cc["api_key_masked"] or "*" in cc["api_key_masked"]
    assert cc["min_score_to_check"] == 65
    assert cc["cache_days"] == 14

    # 2. Packages & Data dashboard return company_check enrichment
    pkgs = client.get("/api/packages").json()["packages"]
    bank_pkg = next(p for p in pkgs if "星河科技集团" in p["company"])
    assert bank_pkg["company_check"]["risk_level"] == "pass"
    assert "参保2400人" in bank_pkg["company_check"]["risk_summary"]

    dash = client.get("/api/data/jobs-dashboard").json()
    bank_job = next(j for j in dash["jobs"] if "星河科技集团" in j["company"])
    assert bank_job["company_check"]["risk_level"] == "pass"

    # 3. Legacy HTML UI contains Company Check controls
    html = client.get("/legacy").text
    assert "cfgCcEnabled" in html
    assert "btnSaveCompanyCheck" in html
    assert "btnTestCompanyCheck" in html
    assert "btnVerifyCompanyNow" in html


def test_tyc_oauth_fallback_and_markdown_table_parsing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JOB_AUTO_ROOT", str(tmp_path))
    monkeypatch.delenv("TYC_MCP_API_KEY", raising=False)
    tyc_cfg = tmp_path / "tyc_config.json"
    tyc_cfg.write_text(
        json.dumps(
            {
                "url": "https://mcp.tianyancha.com/mcp",
                "headers": {"Authorization": "Bearer oauth-jwt-sample"},
                "oauth": {"accessTokenExpiresAt": 9999999999999},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("TYC_CONFIG_PATH", str(tyc_cfg))

    from job_agent.company_check import (
        assess_company_risk,
        test_company_check_connection,
        verify_company_with_cache,
    )
    from job_agent.config import CompanyCheckConfig, UserConfig
    from job_agent.db import Database

    db = Database(tmp_path / "data" / "job_agent.db")
    db.init_schema()
    cfg = UserConfig(
        company_check=CompanyCheckConfig(
            enabled=True,
            provider="tianyancha_mcp",
            mcp_url="https://mcp.tianyancha.com/v1",
        )
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("authorization") == "Bearer oauth-jwt-sample"
        assert str(request.url) == "https://mcp.tianyancha.com/mcp"
        body = json.loads(request.content.decode("utf-8"))
        method = body.get("method")
        req_id = body.get("id")
        if method == "initialize":
            return httpx.Response(
                200,
                headers={"mcp-session-id": "s-oauth", "content-type": "application/json"},
                json={"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": "2025-03-26"}},
            )
        if method == "notifications/initialized":
            return httpx.Response(202, json={})
        if method == "tools/list":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "tools": [
                            {"name": "search_companies", "inputSchema": {"properties": {"query": {"type": "string"}}}},
                            {
                                "name": "get_company_basic_profile",
                                "inputSchema": {"properties": {"company_name": {"type": "string"}}},
                            },
                        ]
                    },
                },
            )
        if method == "tools/call":
            tname = body["params"]["name"]
            args = body["params"]["arguments"]
            if tname == "search_companies":
                assert args["query"] == "特变电工"
                md = (
                    "| 序号 | 企业名称 | 企业ID | 状态 |\n"
                    "| --- | --- | --- | --- |\n"
                    "| 1 | 特变电工股份有限公司 | 2876123 | 存续 |"
                )
                return httpx.Response(
                    200,
                    json={"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": md}]}},
                )
            if tname == "get_company_basic_profile":
                assert args["company_name"] == "特变电工股份有限公司"
                md = (
                    "- **登记状态**：存续\n"
                    "- **成立日期**：1993-02-26\n"
                    "- **注册资本**：505279万人民币\n"
                    "- **参保人数**：1800\n"
                    "- 上市公司 国有企业"
                )
                return httpx.Response(
                    200,
                    json={"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": md}]}},
                )
        return httpx.Response(404, json={})

    transport = httpx.MockTransport(handler)
    conn_res = test_company_check_connection(cfg, root=tmp_path, client_factory=lambda: httpx.Client(transport=transport))
    assert conn_res["status"] == "ok"
    assert conn_res["auth_mode"] == "tyc_oauth"
    assert conn_res["mcp_url"] == "https://mcp.tianyancha.com/mcp"

    res = verify_company_with_cache(
        db, cfg, "特变电工", root=tmp_path, client_factory=lambda: httpx.Client(transport=transport)
    )
    assert res["risk_level"] == "pass"
    assert res["matched_company_name"] == "特变电工股份有限公司"
    assert res["reg_status"] == "存续"
    assert "参保1800人" in res["risk_summary"]

    assessed = assess_company_risk(
        company_name="特变电工",
        matched_company_name="特变电工股份有限公司",
        profile_payload={"text": "- **登记状态**：存续"},
    )
    assert assessed["reg_status"] == "存续"


def test_tyc_single_call_for_full_name_and_402_batch_early_stop(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JOB_AUTO_ROOT", str(tmp_path))
    monkeypatch.delenv("TYC_MCP_API_KEY", raising=False)
    tyc_cfg = tmp_path / "tyc_config.json"
    tyc_cfg.write_text(
        json.dumps(
            {
                "url": "https://mcp.tianyancha.com/mcp",
                "headers": {"Authorization": "Bearer oauth-jwt-sample"},
                "oauth": {"accessTokenExpiresAt": 9999999999999},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("TYC_CONFIG_PATH", str(tyc_cfg))

    from job_agent.company_check import verify_candidates_batch, verify_company_with_cache
    from job_agent.config import CompanyCheckConfig, UserConfig
    from job_agent.db import Database

    db = Database(tmp_path / "data" / "job_agent.db")
    db.init_schema()
    cfg = UserConfig(company_check=CompanyCheckConfig(enabled=True, provider="tianyancha_mcp"))

    tool_calls: list[str] = []

    def full_name_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        method = body.get("method")
        req_id = body.get("id")
        if method == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": "2025-03-26"}})
        if method == "notifications/initialized":
            return httpx.Response(202, json={})
        if method == "tools/list":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "tools": [
                            {"name": "search_companies", "inputSchema": {"properties": {"query": {"type": "string"}}}},
                            {"name": "get_company_basic_profile", "inputSchema": {"properties": {"company_name": {"type": "string"}}}},
                        ]
                    },
                },
            )
        if method == "tools/call":
            tool_calls.append(body["params"]["name"])
            return httpx.Response(
                200,
                json={"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": "**登记状态**：存续"}]}},
            )
        return httpx.Response(404, json={})

    res_single = verify_company_with_cache(
        db,
        cfg,
        "西电济南变压器股份有限公司",
        root=tmp_path,
        client_factory=lambda: httpx.Client(transport=httpx.MockTransport(full_name_handler)),
    )
    assert res_single["risk_level"] == "pass"
    # Saved 1 call by skipping redundant search_companies on full legal name
    assert tool_calls == ["get_company_basic_profile"]

    # Now simulate HTTP 402 quota_exhausted in batch: second uncached company must NOT hit network
    http_402_calls = 0

    def quota_handler(request: httpx.Request) -> httpx.Response:
        nonlocal http_402_calls
        body = json.loads(request.content.decode("utf-8"))
        method = body.get("method")
        req_id = body.get("id")
        if method == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": "2025-03-26"}})
        if method == "notifications/initialized":
            return httpx.Response(202, json={})
        if method == "tools/list":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "tools": [
                            {"name": "get_company_basic_profile", "inputSchema": {"properties": {"company_name": {"type": "string"}}}},
                        ]
                    },
                },
            )
        http_402_calls += 1
        return httpx.Response(
            402,
            json={"error": "quota_exhausted", "error_description": "no single source can cover this call"},
        )

    kept, stats = verify_candidates_batch(
        db,
        cfg,
        [
            {"id": 1, "company": "西电济南变压器股份有限公司", "title": "财务岗"},
            {"id": 2, "company": "新企业甲科技有限公司", "title": "会计"},
            {"id": 3, "company": "新企业乙科技有限公司", "title": "审计"},
        ],
        root=tmp_path,
        client_factory=lambda: httpx.Client(transport=httpx.MockTransport(quota_handler)),
    )
    assert len(kept) == 3
    assert stats["cached_hits"] == 1
    assert stats["errors"] == 1
    assert stats["quota_exhausted"] is True
    assert http_402_calls == 1


def test_tier1_and_tier2_free_company_checks(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JOB_AUTO_ROOT", str(tmp_path))

    from job_agent.company_check import (
        run_tier1_enterprise_prescreen,
        run_tier2_sme_check,
        test_company_check_connection,
        verify_candidates_batch,
    )
    from job_agent.config import CompanyCheckConfig, UserConfig
    from job_agent.db import Database

    def cninfo_handler(request: httpx.Request) -> httpx.Response:
        body_text = request.content.decode("utf-8")
        if "600089" in body_text or "%E7%89%B9%E5%8F%98%E7%94%B5%E5%B7%A5" in body_text:
            return httpx.Response(
                200,
                json=[{"code": "600089", "category": "A股", "delisted": "false", "zwjc": "特变电工"}],
            )
        if "%E6%B3%B0%E7%A6%BE%E9%80%80%E5%B8%82" in body_text or "ST" in body_text:
            return httpx.Response(
                200,
                json=[{"code": "000732", "category": "A股", "delisted": "false", "zwjc": "*ST泰禾"}],
            )
        return httpx.Response(200, json=[])

    def web_handler(request: httpx.Request) -> httpx.Response:
        if "good-sme.example.com" in str(request.url):
            return httpx.Response(200, text="<html><title>宏远智造官网</title></html>")
        return httpx.Response(404, text="not found")

    def cninfo_factory() -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(cninfo_handler))

    def web_factory() -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(web_handler))

    # Tier 1: A-share listed firm via cninfo
    t1_listed = run_tier1_enterprise_prescreen("特变电工股份有限公司", cninfo_client_factory=cninfo_factory)
    assert t1_listed is not None
    assert t1_listed["risk_level"] == "pass"
    assert t1_listed["source_tools"] == "tier1:cninfo"
    assert "600089" in t1_listed["risk_summary"]

    # Tier 1: Central SOE from job metadata
    t1_soe = run_tier1_enterprise_prescreen(
        "某省属建设集团公司",
        job_context={"industry": "国企 · 建筑业", "jd_text": "【企业性质】国企"},
        cninfo_client_factory=cninfo_factory,
    )
    assert t1_soe is not None
    assert t1_soe["risk_level"] == "pass"
    assert t1_soe["source_tools"] == "tier1:soe_giant_whitelist"

    # Tier 1 returns None for genuine SME
    assert run_tier1_enterprise_prescreen("某不知名科技有限责任公司", cninfo_client_factory=cninfo_factory) is None

    # Tier 2 SME checks: severe trap vs agency warning vs credible SME with live own domain
    t2_severe = run_tier2_sme_check(
        "虚构实训科技有限公司",
        job_context={"jd_text": "先学后付，入职前需缴纳培训费和服装费，转正后返还。", "apply_channel": "third_party"},
        probe_website=False,
    )
    assert t2_severe["risk_level"] == "severe"

    t2_warn = run_tier2_sme_check(
        "某某人力资源服务有限公司",
        job_context={"jd_text": "劳务派遣至合作企业财务部门，外包驻场。", "apply_channel": "third_party"},
        probe_website=False,
    )
    assert t2_warn["risk_level"] == "warning"

    t2_ok = run_tier2_sme_check(
        "宏远智造科技有限公司",
        job_context={
            "source": "ncss",
            "apply_channel": "company_portal",
            "apply_target": "https://good-sme.example.com/campus",
            "jd_text": "国家级专精特新企业，公司规模300-500人，招聘财务专员。",
        },
        web_client_factory=web_factory,
    )
    assert t2_ok["risk_level"] == "pass"
    assert "tier2:web_probe" in t2_ok["source_tools"]
    assert "独立官网可达" in t2_ok["risk_summary"]

    # Full batch under free_local mode
    db = Database(tmp_path / "data" / "job_agent.db")
    db.init_schema()
    cfg = UserConfig(company_check=CompanyCheckConfig(enabled=True, provider="free_local", auto_reject_severe_risk=True))
    assert test_company_check_connection(cfg)["status"] == "ok"

    kept, stats = verify_candidates_batch(
        db,
        cfg,
        [
            {"id": 1, "company": "特变电工股份有限公司", "title": "财务", "jd_text": "财务管培", "source": "wecruit"},
            {"id": 2, "company": "虚构实训科技有限公司", "title": "会计", "jd_text": "入职需缴纳培训费", "source": "zhaopin"},
            {"id": 3, "company": "宏远智造科技有限公司", "title": "税务专员", "jd_text": "专精特新 200人以上", "source": "ncss"},
        ],
        cninfo_client_factory=cninfo_factory,
        web_client_factory=web_factory,
    )
    assert [int(j["id"]) for j in kept] == [1, 3]
    assert stats["tier1_cleared"] == 1
    assert stats["tier2_checked"] == 2
    assert stats["severe_blocked"] == 1

    # Also test batch_run_free_company_checks over DB rows directly
    from job_agent.company_check import batch_run_free_company_checks
    from job_agent.sources.base import compute_dedup_hash

    db2 = Database(tmp_path / "data" / "batch_free.db")
    db2.init_schema()
    db2.upsert_jobs(
        [
            {
                "source": "wecruit",
                "source_job_id": "b1",
                "company": "特变电工股份有限公司",
                "title": "财务管培生",
                "cities": ["北京"],
                "job_type": "校招",
                "jd_text": "财务岗位",
                "url": "https://wecruit.hotjob.cn/SU1/pb/school.html?postId=1",
                "apply_channel": "company_portal",
                "apply_target": "https://wecruit.hotjob.cn/SU1/pb/school.html?postId=1",
                "deadline": "",
                "industry": "",
                "status": "active",
                "dedup_hash": compute_dedup_hash(company="特变电工股份有限公司", title="财务管培生", job_type="校招"),
                "priority_rank": 30,
            },
            {
                "source": "zhaopin",
                "source_job_id": "b2",
                "company": "宏远智造科技有限公司",
                "title": "会计",
                "cities": ["济南"],
                "job_type": "校招",
                "jd_text": "专精特新，公司规模300-500人，会计专员",
                "url": "https://good-sme.example.com/jobs",
                "apply_channel": "company_portal",
                "apply_target": "https://good-sme.example.com/jobs",
                "deadline": "",
                "industry": "",
                "status": "active",
                "dedup_hash": compute_dedup_hash(company="宏远智造科技有限公司", title="会计", job_type="校招"),
                "priority_rank": 30,
            },
        ]
    )
    bres = batch_run_free_company_checks(
        db2,
        limit=10,
        only_missing=True,
        probe_website=True,
        cninfo_client_factory=cninfo_factory,
        web_client_factory=web_factory,
    )
    assert bres["processed"] == 2
    assert bres["tier1_cleared"] == 1
    assert bres["tier2_pass"] == 1
    # Re-run skips already cached
    bres2 = batch_run_free_company_checks(
        db2,
        limit=10,
        only_missing=True,
        cninfo_client_factory=cninfo_factory,
        web_client_factory=web_factory,
    )
    assert bres2["processed"] == 0
    assert bres2["skipped_cached"] == 2
