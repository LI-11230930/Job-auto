"""Deterministic Streamable-HTTP MCP company verification (Tianyancha / Qichacha).

Zero extra LLM tokens: directly invokes MCP JSON-RPC tools over HTTP, parses
structured enterprise registration & risk fields, and caches results in SQLite.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values, load_dotenv

from .company_logo import extract_logo_url_from_html
from .config import CompanyCheckConfig, UserConfig, get_project_root
from .db import Database, utc_now_iso
from .sources.base import canonicalize_company

CNINFO_SEARCH_URL = "https://www.cninfo.com.cn/new/information/topSearch/query"

COMPANY_MCP_PRESETS: dict[str, dict[str, str]] = {
    "free_local": {
        "label": "免费两层核验 (巨潮A股 + 央国企 + 中小企风控)",
        "mcp_url": "",
        "default_key_env": "",
        "portal_url": "https://www.cninfo.com.cn",
        "hint": "完全免费、不限额度：第一层自动识别央国企/大厂/巨潮A股上市公司；第二层对中小企业检查培训贷/外包陷阱、平台背书、规模与自建官网存活。",
    },
    "tianyancha_mcp": {
        "label": "天眼查 MCP (官方 HTTP / tyc OAuth)",
        "mcp_url": "https://mcp.tianyancha.com/mcp",
        "default_key_env": "TYC_MCP_API_KEY",
        "portal_url": "https://www.tianyancha.com/ai/guide.md",
        "hint": "直连天眼查 Streamable-HTTP MCP（0 大模型 Token 消耗）；支持自动复用本机 `tyc login` OAuth 授权凭证，也支持填入 API Key。",
    },
    "qichacha_mcp": {
        "label": "企查查 MCP (官方 HTTP 网关)",
        "mcp_url": "https://agent.qcc.com/mcp/company/stream",
        "default_key_env": "QCC_MCP_TOKEN",
        "portal_url": "https://openapi.qcc.com",
        "hint": "直连企查查企业数据 MCP 网关，0 大模型 Token 消耗；填入 Bearer Token 后自动完成背调缓存。",
    },
    "custom_mcp": {
        "label": "自定义企业背调 MCP (Streamable-HTTP)",
        "mcp_url": "",
        "default_key_env": "COMPANY_MCP_TOKEN",
        "portal_url": "",
        "hint": "支持任何兼容 MCP 2025-03-26 Streamable-HTTP 与 Bearer Token 的企业工商核验服务。",
    },
    "none": {
        "label": "暂不启用企业工商背调",
        "mcp_url": "",
        "default_key_env": "",
        "portal_url": "",
        "hint": "仅运行本地自定义规则与 AI 匹配，不发起外部工商背调请求。",
    },
}

_SEVERE_STATUS_TOKENS = ("注销", "吊销", "清算", "停业", "撤销", "除名", "迁出")
_SEVERE_RISK_TOKENS = ("失信被执行人", "严重违法", "列入严重违法失信", "限制高消费")
_WARN_RISK_TOKENS = ("经营异常", "行政处罚", "欠税公告", "税收违法", "股权出质", "被执行人")
_SOE_OR_LISTED_TAGS = ("国有企业", "央企", "国企", "上市公司", "A股", "港股", "独角兽", "专精特新", "高新技术企业")


def normalize_company_key(company_name: str) -> str:
    """Normalize company display names into stable deduplication keys."""
    raw = str(company_name or "").strip()
    if not raw:
        return ""
    cleaned = re.sub(r"[\s·•\-—_()（）\[\]【】]+", "", raw)
    return cleaned.lower()


def _get_tyc_config_path() -> Path:
    override = os.environ.get("TYC_CONFIG_PATH", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".tyc" / "config.json"


def resolve_tyc_cli_auth(*, allow_refresh: bool = True) -> tuple[str, str]:
    """Read (mcp_url, bearer_token) from local `tyc` CLI OAuth config (~/.tyc/config.json)."""
    cfg_path = _get_tyc_config_path()
    if not cfg_path.is_file():
        return "", ""
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "", ""
    if not isinstance(data, dict):
        return "", ""

    url = str(data.get("url") or "").strip()
    headers = data.get("headers") if isinstance(data.get("headers"), dict) else {}
    auth = str(headers.get("Authorization") or headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        auth = auth[7:].strip()

    oauth = data.get("oauth") if isinstance(data.get("oauth"), dict) else {}
    expires_raw = oauth.get("accessTokenExpiresAt")
    is_expired = False
    if expires_raw is not None:
        try:
            exp_ms = float(expires_raw)
            now_ms = datetime.now(UTC).timestamp() * 1000.0
            is_expired = exp_ms <= (now_ms + 60_000.0)
        except (TypeError, ValueError):
            is_expired = False

    if allow_refresh and (is_expired or not auth):
        refresh_token = str(oauth.get("refreshToken") or "").strip()
        token_endpoint = str(oauth.get("tokenEndpoint") or "").strip()
        client_id = str(oauth.get("clientId") or "").strip()
        if refresh_token and token_endpoint and client_id:
            try:
                form_data = {
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                    "client_id": client_id,
                }
                if oauth.get("resource"):
                    form_data["resource"] = str(oauth["resource"])
                resp = httpx.Client(trust_env=False, timeout=12.0).post(token_endpoint, data=form_data)
                if resp.status_code == 200:
                    refreshed = resp.json()
                    new_access = str(refreshed.get("access_token") or "").strip()
                    if new_access:
                        auth = new_access
                        headers["Authorization"] = f"Bearer {new_access}"
                        data["headers"] = headers
                        if refreshed.get("refresh_token"):
                            oauth["refreshToken"] = str(refreshed["refresh_token"])
                        if refreshed.get("expires_in"):
                            oauth["accessTokenExpiresAt"] = int(
                                (datetime.now(UTC).timestamp() + float(refreshed["expires_in"])) * 1000
                            )
                        data["oauth"] = oauth
                        cfg_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            except (httpx.HTTPError, OSError, ValueError):
                pass

    return url, auth


def resolve_company_check_endpoint(cfg: UserConfig) -> tuple[str, str]:
    """Return (mcp_url, api_key_env) from CompanyCheckConfig + preset defaults."""
    cc: CompanyCheckConfig = cfg.company_check
    preset = COMPANY_MCP_PRESETS.get(cc.provider, {})
    url = (cc.mcp_url or "").strip() or preset.get("mcp_url", "")
    key_env = (cc.api_key_env or "").strip() or preset.get("default_key_env", "TYC_MCP_API_KEY")
    return url, key_env


def resolve_company_api_key(cfg: UserConfig, *, root: Path | None = None) -> tuple[str, str]:
    """Read (token, env_name_or_tyc_oauth) safely from .env, os.environ, or ~/.tyc/config.json."""
    _, env_name = resolve_company_check_endpoint(cfg)
    if not env_name:
        return "", ""
    resolved_root = (root or get_project_root()).resolve()
    env_path = resolved_root / ".env"
    load_dotenv(env_path, override=False)
    val = os.environ.get(env_name, "").strip()
    if not val and env_path.is_file():
        vals = dotenv_values(env_path)
        val = str(vals.get(env_name) or "").strip()
    if val:
        return val, env_name
    if cfg.company_check.provider == "tianyancha_mcp":
        _, tyc_token = resolve_tyc_cli_auth()
        if tyc_token:
            return tyc_token, "tyc_oauth"
    return "", env_name


class McpClientError(RuntimeError):
    """Structured error raised when Streamable-HTTP MCP negotiation or call fails."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _parse_mcp_response_body(resp: httpx.Response) -> dict[str, Any]:
    content_type = (resp.headers.get("content-type") or "").lower()
    raw_text = resp.text or ""
    if "text/event-stream" in content_type or raw_text.lstrip().startswith(("event:", "data:")):
        last_json: dict[str, Any] | None = None
        for line in raw_text.splitlines():
            stripped = line.strip()
            if not stripped.startswith("data:"):
                continue
            payload = stripped[5:].strip()
            if not payload or payload == "[DONE]":
                continue
            try:
                parsed = json.loads(payload)
                if isinstance(parsed, dict):
                    last_json = parsed
            except json.JSONDecodeError:
                continue
        if last_json is not None:
            return last_json
        raise McpClientError("invalid_sse", "MCP SSE 响应未能解析出有效 JSON-RPC 数据")
    try:
        parsed = resp.json()
        return parsed if isinstance(parsed, dict) else {"result": parsed}
    except Exception as exc:
        raise McpClientError("invalid_json", f"MCP 响应非 JSON ({resp.status_code}): {raw_text[:180]}") from exc


class StreamableHttpMcpClient:
    """Minimal, self-contained Streamable-HTTP MCP JSON-RPC 2.0 client using httpx."""

    def __init__(
        self,
        mcp_url: str,
        *,
        bearer_token: str = "",
        timeout: float = 18.0,
        client_factory: Callable[[], httpx.Client] | None = None,
    ) -> None:
        self.mcp_url = mcp_url.strip()
        self.bearer_token = bearer_token.strip()
        self.timeout = timeout
        self._client_factory = client_factory
        self._session_id: str = ""
        self._req_id = 0

    def _build_client(self) -> httpx.Client:
        if self._client_factory is not None:
            return self._client_factory()
        # Disable broken Windows proxy env vars when calling domestic HTTPS MCP gateways
        return httpx.Client(trust_env=False, timeout=self.timeout, follow_redirects=True)

    def _headers(self) -> dict[str, str]:
        hdrs = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.bearer_token:
            hdrs["Authorization"] = f"Bearer {self.bearer_token}"
        if self._session_id:
            hdrs["Mcp-Session-Id"] = self._session_id
        return hdrs

    def _post_rpc(
        self,
        client: httpx.Client,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        is_notification: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            body["params"] = params
        if not is_notification:
            self._req_id += 1
            body["id"] = self._req_id

        try:
            resp = client.post(self.mcp_url, json=body, headers=self._headers())
        except httpx.HTTPError as exc:
            raise McpClientError("network_error", f"MCP 网络连接失败：{exc}") from exc

        sid = resp.headers.get("mcp-session-id") or resp.headers.get("Mcp-Session-Id") or ""
        if sid:
            self._session_id = sid.strip()

        if resp.status_code == 402 or (
            resp.status_code >= 400
            and ("quota_exhausted" in resp.text or "quota_exceeded" in resp.text)
        ):
            raise McpClientError(
                "quota_exhausted",
                "天眼查 AI 调用额度已用完 (HTTP 402 quota_exhausted)，请等待额度重置或前往天眼查 AI 平台查看套餐；已核查企业仍可直接命中本地缓存。",
            )
        if resp.status_code in (401, 403):
            raise McpClientError(
                "auth_failed",
                f"MCP 鉴权失败 (HTTP {resp.status_code})，请检查 API Key / Token 是否有效或已开通对应权益。",
            )
        if resp.status_code == 429:
            raise McpClientError("rate_limited", "MCP 请求触发限流 (HTTP 429)，请稍后再试。")
        if is_notification and resp.status_code in (200, 202, 204):
            return {}
        if resp.status_code >= 400:
            raise McpClientError("http_error", f"MCP 服务端返回 HTTP {resp.status_code}: {resp.text[:200]}")

        data = _parse_mcp_response_body(resp)
        if "error" in data and isinstance(data["error"], dict):
            err = data["error"]
            ecode = str(err.get("code") or "")
            emsg = str(err.get("message") or err)
            if "200001" in ecode or "200001" in emsg:
                raise McpClientError("auth_failed", f"鉴权失败 (200001)：{emsg}")
            if "300008" in ecode or "-32001" in ecode:
                raise McpClientError("rate_limited", f"MCP 接口限流 ({ecode})：{emsg}")
            raise McpClientError("rpc_error", f"MCP 调用错误 ({ecode}): {emsg}")
        return data.get("result") if isinstance(data.get("result"), dict) else data

    def initialize(self, client: httpx.Client) -> dict[str, Any]:
        res = self._post_rpc(
            client,
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "job-auto", "version": "1.8.0"},
            },
        )
        # Send best-effort initialized notification
        try:
            self._post_rpc(client, "notifications/initialized", {}, is_notification=True)
        except McpClientError:
            pass
        return res

    def list_tools(self) -> list[dict[str, Any]]:
        with self._build_client() as client:
            self.initialize(client)
            res = self._post_rpc(client, "tools/list", {})
        tools = res.get("tools") or []
        return [t for t in tools if isinstance(t, dict) and t.get("name")]

    def call_tool_with_client(
        self,
        client: httpx.Client,
        name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        res = self._post_rpc(client, "tools/call", {"name": name, "arguments": arguments})
        return _extract_tool_payload(res)


def _try_parse_json_blob(text: str) -> Any:
    raw = text.strip()
    if not raw:
        return None
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.DOTALL).strip()
    if raw.startswith(("{", "[")):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            pass
    return None


def _extract_tool_payload(res: dict[str, Any]) -> dict[str, Any]:
    """Normalize MCP tools/call result across structuredContent and content[].text."""
    if res.get("isError"):
        texts = [str(c.get("text") or "") for c in res.get("content") or [] if isinstance(c, dict)]
        msg = " ".join(texts).strip() or "MCP tool returned isError=true"
        if "200001" in msg:
            raise McpClientError("auth_failed", f"鉴权失败 (200001)：{msg}")
        if "300008" in msg or "-32001" in msg:
            raise McpClientError("rate_limited", f"MCP 限流：{msg}")
        raise McpClientError("tool_error", msg)

    structured = res.get("structuredContent")
    texts: list[str] = []
    parsed_items: list[Any] = []
    for item in res.get("content") or []:
        if not isinstance(item, dict):
            continue
        t = str(item.get("text") or "").strip()
        if t:
            texts.append(t)
            maybe = _try_parse_json_blob(t)
            if maybe is not None:
                parsed_items.append(maybe)

    return {
        "structured": structured,
        "parsed": parsed_items[0] if len(parsed_items) == 1 else (parsed_items or None),
        "text": "\n".join(texts).strip(),
    }


def _pick_tool(tools: list[dict[str, Any]], preferred_names: tuple[str, ...], keywords: tuple[str, ...]) -> dict[str, Any] | None:
    by_name = {str(t["name"]): t for t in tools}
    for name in preferred_names:
        if name in by_name:
            return by_name[name]
    for t in tools:
        low = str(t["name"]).lower()
        if all(kw in low for kw in keywords):
            return t
    return None


def _build_search_args(tool_def: dict[str, Any] | None, company_name: str) -> dict[str, Any]:
    props = ((tool_def or {}).get("inputSchema") or {}).get("properties") or {}
    args: dict[str, Any] = {}
    matched_key = ""
    for cand in ("keyword", "searchKey", "query", "company_name", "companyName", "name", "keyWord"):
        if cand in props:
            matched_key = cand
            args[cand] = company_name
            break
    if not matched_key:
        args["keyword"] = company_name
    if "page" in props:
        args["page"] = 1
    if "page_size" in props:
        args["page_size"] = 5
    elif "pageSize" in props:
        args["pageSize"] = 5
    return args


def _build_profile_args(
    tool_def: dict[str, Any] | None,
    *,
    company_name: str,
    company_id: str,
) -> dict[str, Any]:
    props = ((tool_def or {}).get("inputSchema") or {}).get("properties") or {}
    args: dict[str, Any] = {}
    if company_id:
        for k in ("company_id", "companyId", "id", "gid", "keyNo"):
            if k in props:
                args[k] = company_id
                break
    for k in ("company_name", "companyName", "name", "keyword", "searchKey"):
        if k in props:
            args[k] = company_name
            break
    if not args:
        if company_id:
            args["company_id"] = company_id
        args["company_name"] = company_name
    return args


def _walk_dicts(node: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        found.append(node)
        for v in node.values():
            found.extend(_walk_dicts(v))
    elif isinstance(node, list):
        for item in node:
            found.extend(_walk_dicts(item))
    return found


def _extract_candidate_entity(payload: dict[str, Any], target_name: str) -> tuple[str, str]:
    """Extract (company_id, matched_company_name) from search_companies output."""
    target_norm = normalize_company_key(target_name)
    candidates: list[tuple[int, str, str]] = []
    for obj in _walk_dicts(payload.get("structured") or payload.get("parsed")):
        cname = str(
            obj.get("company_name")
            or obj.get("companyName")
            or obj.get("name")
            or obj.get("entName")
            or ""
        ).strip()
        cid = str(
            obj.get("company_id")
            or obj.get("companyId")
            or obj.get("gid")
            or obj.get("keyNo")
            or obj.get("id")
            or ""
        ).strip()
        if not cname and not cid:
            continue
        cnorm = normalize_company_key(cname)
        score = 3 if cnorm == target_norm else (2 if target_norm and target_norm in cnorm else 1)
        candidates.append((score, cid, cname or target_name))
    if candidates:
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1], candidates[0][2]

    text = str(payload.get("text") or "")
    # Markdown table row parser (Tianyancha /mcp search_companies output)
    md_candidates: list[tuple[int, str, str]] = []
    headers: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|") or "|" not in stripped[1:]:
            continue
        cells = [re.sub(r"[`*]", "", c).strip() for c in stripped.strip("|").split("|")]
        if all(re.fullmatch(r":?-+:?", c or "-") for c in cells):
            continue
        if not headers and any(h in "|".join(cells).lower() for h in ("企业名称", "公司名称", "company_name", "name")):
            headers = [c.lower() for c in cells]
            continue
        if headers and len(cells) >= len(headers):
            name_idx = next(
                (i for i, h in enumerate(headers) if any(k in h for k in ("企业名称", "公司名称", "company_name", "name"))),
                -1,
            )
            id_idx = next(
                (i for i, h in enumerate(headers) if h in {"id", "gid", "company_id", "企业id"} or "企业id" in h),
                -1,
            )
            cname = cells[name_idx] if 0 <= name_idx < len(cells) else ""
            cid = cells[id_idx] if 0 <= id_idx < len(cells) else ""
            if cname:
                cnorm = normalize_company_key(cname)
                score = 3 if cnorm == target_norm else (2 if target_norm and target_norm in cnorm else 1)
                md_candidates.append((score, cid, cname))
    if md_candidates:
        md_candidates.sort(key=lambda x: x[0], reverse=True)
        return md_candidates[0][1], md_candidates[0][2]

    id_match = re.search(r"(?:company_id|企业ID|gid|id)\s*[:：|]\s*`?([A-Za-z0-9_-]{4,})`?", text, re.IGNORECASE)
    return (id_match.group(1) if id_match else ""), target_name


def _has_positive_risk_signal(token: str, full_text: str, dicts: list[dict[str, Any]]) -> bool:
    """Return True only when risk token indicates an actual >0/non-empty risk hit."""
    for d in dicts:
        if token in d:
            val = d[token]
            if isinstance(val, (int, float)):
                return val > 0
            if isinstance(val, list):
                return len(val) > 0
            sval = str(val or "").strip()
            return bool(sval and sval not in {"0", "无", "暂无", "false", "False", "none", "None"})

    if re.search(rf"{token}[\"'`]*\s*[:：|=]\s*(?:0\b|无|暂无|false|\[\s*\]|null)", full_text, re.IGNORECASE):
        return False
    if re.search(rf"{token}[\"'`]*\s*[:：|=]?\s*[1-9]\d*", full_text):
        return True
    return token in full_text


def assess_company_risk(
    *,
    company_name: str,
    matched_company_name: str,
    profile_payload: dict[str, Any],
    search_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministically assess company risk level & factual summary from MCP payloads."""
    merged_blobs = [
        json.dumps(profile_payload.get("structured") or profile_payload.get("parsed") or {}, ensure_ascii=False),
        str(profile_payload.get("text") or ""),
    ]
    if search_payload:
        merged_blobs.append(
            json.dumps(search_payload.get("structured") or search_payload.get("parsed") or {}, ensure_ascii=False)
        )
        merged_blobs.append(str(search_payload.get("text") or ""))
    full_text = "\n".join(x for x in merged_blobs if x)

    dicts = _walk_dicts(profile_payload.get("structured") or profile_payload.get("parsed"))
    if search_payload:
        dicts.extend(_walk_dicts(search_payload.get("structured") or search_payload.get("parsed")))

    reg_status = ""
    staff_count: int | None = None
    establish_date = ""
    reg_capital = ""

    for d in dicts:
        if not reg_status:
            for k in ("regStatus", "reg_status", "status", "entStatus", "经营状态", "登记状态"):
                if d.get(k):
                    reg_status = str(d[k]).strip()
                    break
        if staff_count is None:
            for k in ("socialSecurityStaffNum", "insuredCount", "staffNum", "参保人数"):
                val = d.get(k)
                if val is not None and str(val).strip() != "":
                    m = re.search(r"\d+", str(val))
                    if m:
                        staff_count = int(m.group(0))
                        break
        if not establish_date:
            for k in ("establishTime", "estiblishTime", "startDate", "成立日期"):
                if d.get(k):
                    establish_date = str(d[k]).strip()[:10]
                    break
        if not reg_capital:
            for k in ("regCapital", "reg_capital", "注册资本"):
                if d.get(k):
                    reg_capital = str(d[k]).strip()
                    break

    if not reg_status:
        m = re.search(r"(?:\*\*)?(?:经营状态|登记状态|企业状态)(?:\*\*)?\s*[:：|]\s*\**([^\s|，,。;；*]+)", full_text)
        if m:
            reg_status = m.group(1).strip()
    if staff_count is None:
        m = re.search(r"(?:\*\*)?参保人数(?:\*\*)?\s*[:：|]\s*\**(\d+)", full_text)
        if m:
            staff_count = int(m.group(1))
    if not establish_date:
        m = re.search(r"(?:\*\*)?成立日期(?:\*\*)?\s*[:：|]\s*\**(\d{4}-\d{2}-\d{2})", full_text)
        if m:
            establish_date = m.group(1)
    if not reg_capital:
        m = re.search(r"(?:\*\*)?注册资本(?:\*\*)?\s*[:：|]\s*\**([^\n|；;*]+)", full_text)
        if m:
            reg_capital = m.group(1).strip()

    risk_hits_severe: list[str] = [tok for tok in _SEVERE_STATUS_TOKENS if tok in reg_status]
    for tok in _SEVERE_RISK_TOKENS:
        if _has_positive_risk_signal(tok, full_text, dicts):
            risk_hits_severe.append(tok)

    risk_hits_warn: list[str] = []
    for tok in _WARN_RISK_TOKENS:
        if _has_positive_risk_signal(tok, full_text, dicts):
            risk_hits_warn.append(tok)

    tags = [t for t in _SOE_OR_LISTED_TAGS if t in full_text]
    if staff_count == 0 and establish_date:
        try:
            est_dt = datetime.fromisoformat(establish_date)
            if (datetime.now() - est_dt).days < 365:
                risk_hits_warn.append("新设且0参保")
        except ValueError:
            pass

    if risk_hits_severe:
        risk_level = "severe"
    elif risk_hits_warn:
        risk_level = "warning"
    elif reg_status or dicts or len(full_text.strip()) >= 12:
        risk_level = "pass"
    else:
        risk_level = "unknown"

    summary_parts: list[str] = []
    if reg_status:
        summary_parts.append(reg_status)
    if establish_date:
        summary_parts.append(f"{establish_date[:4]}年成立")
    if reg_capital:
        summary_parts.append(f"注册资本{reg_capital}")
    if staff_count is not None:
        summary_parts.append(f"参保{staff_count}人")
    if tags:
        summary_parts.append("/".join(tags[:2]))
    if risk_hits_severe:
        summary_parts.append("高危:" + "、".join(dict.fromkeys(risk_hits_severe)))
    elif risk_hits_warn:
        summary_parts.append("提示:" + "、".join(dict.fromkeys(risk_hits_warn)))
    elif risk_level == "pass":
        summary_parts.append("工商核验正常")

    return {
        "matched_company_name": matched_company_name or company_name,
        "reg_status": reg_status or ("正常" if risk_level == "pass" else ""),
        "risk_level": risk_level,
        "risk_summary": " · ".join(summary_parts) if summary_parts else "已获取工商档案",
        "tags": tags,
        "raw": {
            "staff_count": staff_count,
            "establish_date": establish_date,
            "reg_capital": reg_capital,
            "severe_hits": list(dict.fromkeys(risk_hits_severe)),
            "warn_hits": list(dict.fromkeys(risk_hits_warn)),
        },
    }


def _is_cache_fresh(record: dict[str, Any] | None, *, cache_days: int) -> bool:
    if not record or record.get("risk_level") == "unknown":
        return False
    checked_at = str(record.get("checked_at") or "").strip()
    if not checked_at:
        return False
    try:
        dt = datetime.fromisoformat(checked_at)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return (datetime.now(UTC) - dt) <= timedelta(days=max(1, int(cache_days)))
    except ValueError:
        return False


_TIER1_SOE_GIANT_PREFIXES: tuple[str, ...] = (
    "中国石油",
    "中国石化",
    "中国海油",
    "国家电网",
    "南方电网",
    "中国电信",
    "中国移动",
    "中国联通",
    "中国建筑",
    "中国中铁",
    "中国铁建",
    "中国交建",
    "中国电建",
    "中国能建",
    "中国中车",
    "中国船舶",
    "中国航天",
    "中国航空工业",
    "中国核工业",
    "中国中煤",
    "中国神华",
    "国家能源",
    "中国华能",
    "中国大唐",
    "中国华电",
    "国家电投",
    "中国宝武",
    "中国五矿",
    "中粮集团",
    "中国邮政",
    "中国工商银行",
    "中国农业银行",
    "中国银行",
    "中国建设银行",
    "交通银行",
    "中国邮政储蓄银行",
    "招商银行",
    "中信银行",
    "中国光大银行",
    "中国民生银行",
    "兴业银行",
    "浦发银行",
    "国家开发银行",
    "中国进出口银行",
    "中远海运",
    "华润集团",
    "招商局",
    "保利集团",
    "中国中化",
    "中国兵器",
    "中国电子",
    "中国电科",
    "华为技术",
    "腾讯科技",
    "深圳市腾讯",
    "阿里巴巴",
    "字节跳动",
    "北京抖音",
    "百度在线",
    "北京百度",
    "美团",
    "北京三快",
    "京东世纪",
    "网易",
    "小米科技",
    "比亚迪",
    "宁德时代",
    "顺丰速运",
    "海康威视",
    "迈瑞生物",
    "汇川技术",
    "格力电器",
    "美的集团",
)
_TIER1_INSTITUTION_SUFFIXES: tuple[str, ...] = (
    "大学",
    "学院",
    "医院",
    "法院",
    "检察院",
    "人民政府",
    "委员会",
    "财政局",
    "税务局",
    "审计局",
    "事业单位",
)
_TIER2_SEVERE_TRAP_TOKENS: tuple[str, ...] = (
    "培训费",
    "收费培训",
    "贷款培训",
    "先学后付",
    "缴纳押金",
    "保证金",
    "收费内推",
    "服装费",
)
_TIER2_WARN_AGENCY_TOKENS: tuple[str, ...] = (
    "劳务派遣",
    "人力外包",
    "外包驻场",
    "人力资源服务",
    "人才派遣",
    "招生代理",
)
_SHARED_PORTAL_HOSTS: tuple[str, ...] = (
    "hotjob.cn",
    "zhiye.com",
    "mokahr.com",
    "ncss.cn",
    "nowcoder.com",
    "shixiseng.com",
    "zhaopin.com",
    "zhipin.com",
    "51job.com",
    "iguopin.com",
    "ciiczhaopin.com",
    "deepoffer.cn",
    "givemeoc.com",
    "yingjiesheng.com",
    "liepin.com",
    "feishu.cn",
    "wjx.cn",
    "jinshuju.net",
    "qq.com",
    "163.com",
)
_SCALE_HINT_RE = re.compile(r"(\d{2,5}\s*[-~至]?\s*\d{0,5}\s*人(?:以上)?)")
_FINANCING_HINT_RE = re.compile(r"(D轮及以上|D轮|C轮|B轮|A轮|天使轮|已上市|不需要融资)")


def _query_cninfo_listed(
    company_name: str,
    *,
    client_factory: Callable[[], httpx.Client] | None = None,
    client: httpx.Client | None = None,
) -> dict[str, Any] | None:
    """Query CSRC Cninfo public topSearch API to check if company is A-share/BSE listed."""
    clean_name = str(company_name or "").strip()
    if len(clean_name) < 2:
        return None
    comp_canon = canonicalize_company(clean_name)
    if len(comp_canon) < 2:
        return None

    queries = [clean_name]
    if comp_canon != clean_name and len(comp_canon) >= 4:
        queries.append(comp_canon)

    has_branch_noise = any(
        b in clean_name for b in ("分公司", "分厂", "办事处", "销售公司", "代理", "服务部")
    )
    rows: list[dict[str, Any]] = []
    try:
        if client is not None and client_factory is None:
            for q in queries:
                resp = client.post(CNINFO_SEARCH_URL, data={"keyWord": q, "maxNum": 5})
                if resp.status_code != 200:
                    continue
                parsed = resp.json()
                if isinstance(parsed, list) and parsed:
                    rows = [r for r in parsed if isinstance(r, dict)]
                    if rows:
                        break
        else:
            with (
                client_factory()
                if client_factory is not None
                else httpx.Client(trust_env=False, timeout=5.0, follow_redirects=True)
            ) as tmp_client:
                for q in queries:
                    resp = tmp_client.post(CNINFO_SEARCH_URL, data={"keyWord": q, "maxNum": 5})
                    if resp.status_code != 200:
                        continue
                    parsed = resp.json()
                    if isinstance(parsed, list) and parsed:
                        rows = [r for r in parsed if isinstance(r, dict)]
                        if rows:
                            break
    except (httpx.HTTPError, ValueError, OSError):
        return None

    for item in rows:
        zwjc = str(item.get("zwjc") or "").strip()
        code = str(item.get("code") or "").strip()
        category = str(item.get("category") or "A股").strip()
        if not zwjc or not code:
            continue
        zwjc_norm = canonicalize_company(zwjc.lstrip("*stST退")) or normalize_company_key(zwjc)
        exact_match = zwjc_norm == comp_canon
        safe_stem_match = (
            not has_branch_noise and len(zwjc_norm) >= 4 and zwjc_norm in comp_canon
        )
        if not (exact_match or safe_stem_match):
            continue

        is_delisted = str(item.get("delisted") or "").lower() == "true" or "退" in zwjc
        is_st = "ST" in zwjc.upper()
        if is_delisted:
            return {
                "risk_level": "warning",
                "reg_status": "已退市",
                "risk_summary": f"一级免费核验 · 巨潮资讯({category} {code} {zwjc}) 提示已退市/退市整理",
                "tags": ["退市警示"],
                "raw": {"cninfo_code": code, "cninfo_category": category, "cninfo_name": zwjc},
            }
        if is_st:
            return {
                "risk_level": "warning",
                "reg_status": "风险警示(ST)",
                "risk_summary": f"一级免费核验 · 巨潮资讯({category} {code} {zwjc}) 属 ST/*ST 风险警示企业",
                "tags": ["上市公司", "ST警示"],
                "raw": {"cninfo_code": code, "cninfo_category": category, "cninfo_name": zwjc},
            }
        return {
            "risk_level": "pass",
            "reg_status": "上市正常",
            "risk_summary": f"一级免费核验 · 巨潮资讯上市公司({category} {code} {zwjc}) · 在市正常",
            "tags": ["上市公司"],
            "raw": {"cninfo_code": code, "cninfo_category": category, "cninfo_name": zwjc},
        }
    return None


def run_tier1_enterprise_prescreen(
    company_name: str,
    *,
    job_context: dict[str, Any] | None = None,
    cninfo_client_factory: Callable[[], httpx.Client] | None = None,
    cninfo_client: httpx.Client | None = None,
    skip_cninfo_network: bool = False,
) -> dict[str, Any] | None:
    """Layer 1 (0 quota): auto-clear verified SOEs, public institutions, giants, or A-share listed firms."""
    clean_name = str(company_name or "").strip()
    key = normalize_company_key(clean_name)
    if not key:
        return None

    ctx = job_context or {}
    industry = str(ctx.get("industry") or "")
    jd_text = str(ctx.get("jd_text") or "")

    # 1. Explicit institutional / SOE metadata from authoritative recruitment channels
    explicit_soe_tags: list[str] = []
    if any(industry.startswith(p) for p in ("央企", "国企", "事业单位")):
        explicit_soe_tags.append(industry.split(" · ")[0])
    prop_match = re.search(r"【企业性质】([^\r\n]+)", jd_text)
    if prop_match:
        prop_val = prop_match.group(1).strip()
        if any(t in prop_val for t in ("央企", "国企", "国有", "事业单位", "上市公司")):
            explicit_soe_tags.append(prop_val)

    is_known_giant_or_soe = any(clean_name.startswith(p) for p in _TIER1_SOE_GIANT_PREFIXES)
    is_public_inst = clean_name.endswith(_TIER1_INSTITUTION_SUFFIXES)

    if explicit_soe_tags or is_known_giant_or_soe or is_public_inst:
        tag_label = explicit_soe_tags[0] if explicit_soe_tags else ("事业单位/机关" if is_public_inst else "央国企/知名大型企业")
        return {
            "company_key": key,
            "company_name": clean_name,
            "matched_company_name": clean_name,
            "provider": "tier1_free",
            "reg_status": "正常(免核)",
            "risk_level": "pass",
            "risk_summary": f"一级免费核验 · {tag_label} · 免占外部配额直接放行",
            "tags": list(dict.fromkeys([tag_label, *(t for t in _SOE_OR_LISTED_TAGS if t in (industry + jd_text))])),
            "raw": {"tier": 1, "rule": tag_label},
            "source_tools": "tier1:soe_giant_whitelist",
            "error_message": "",
            "logo_url": str(ctx.get("company_logo_url") or "").strip(),
            "checked_at": utc_now_iso(),
        }

    # 2. CSRC Cninfo public A-share / BSE verification
    if not skip_cninfo_network or cninfo_client_factory is not None or cninfo_client is not None:
        listed = _query_cninfo_listed(
            clean_name,
            client_factory=cninfo_client_factory,
            client=cninfo_client,
        )
        if listed is not None:
            return {
                "company_key": key,
                "company_name": clean_name,
                "matched_company_name": listed["raw"].get("cninfo_name") or clean_name,
                "provider": "tier1_free",
                "reg_status": listed["reg_status"],
                "risk_level": listed["risk_level"],
                "risk_summary": listed["risk_summary"],
                "tags": listed["tags"],
                "raw": {"tier": 1, **listed["raw"]},
                "source_tools": "tier1:cninfo",
                "error_message": "",
                "logo_url": str(ctx.get("company_logo_url") or "").strip(),
                "checked_at": utc_now_iso(),
            }
    return None


def _extract_own_domain_url(url_str: str) -> str:
    raw = str(url_str or "").strip()
    if not raw.lower().startswith(("http://", "https://")):
        return ""
    from urllib.parse import urlparse

    host = urlparse(raw).netloc.lower()
    if not host or any(shared in host for shared in _SHARED_PORTAL_HOSTS):
        return ""
    return raw


def _probe_company_portal_with_logo(
    url: str,
    *,
    client_factory: Callable[[], httpx.Client] | None = None,
    client: httpx.Client | None = None,
) -> tuple[str, str, str]:
    """Check whether company's own website/portal resolves cleanly and extract logo URL."""
    from urllib.parse import urljoin

    try:
        if client is not None and client_factory is None:
            resp = client.get(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        else:
            with (
                client_factory()
                if client_factory is not None
                else httpx.Client(trust_env=False, timeout=4.0, follow_redirects=True)
            ) as tmp_client:
                resp = tmp_client.get(
                    url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
                )
        if resp.status_code >= 400:
            return "dead", f"官网返回HTTP {resp.status_code}", ""
        title_match = re.search(r"<title[^>]*>(.*?)</title>", resp.text[:4096], re.IGNORECASE | re.DOTALL)
        title = re.sub(r"\s+", " ", title_match.group(1)).strip()[:40] if title_match else ""
        if any(bad in title for bad in ("域名出售", "网站已过期", "站点不存在", "404")):
            return "dead", f"官网异常页面({title})", ""
        final_url = str(getattr(resp, "url", "") or url)
        logo_url = extract_logo_url_from_html(resp.text, final_url) or urljoin(final_url, "/favicon.ico")
        return "alive", title or "官网可访问", logo_url
    except (httpx.HTTPError, OSError):
        return "unreachable", "官网连接超时或不可达", ""


def _probe_company_portal(
    url: str,
    *,
    client_factory: Callable[[], httpx.Client] | None = None,
    client: httpx.Client | None = None,
) -> tuple[str, str]:
    """Check whether company's own website/portal URL resolves cleanly with valid title."""
    status, note, _ = _probe_company_portal_with_logo(
        url, client_factory=client_factory, client=client
    )
    return status, note


def run_tier2_sme_check(
    company_name: str,
    *,
    job_context: dict[str, Any] | None = None,
    probe_website: bool = True,
    web_client_factory: Callable[[], httpx.Client] | None = None,
    web_client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Layer 2 (0 quota): risk & legitimacy check tailored for SMEs using JD, source, and own-domain signals."""
    clean_name = str(company_name or "").strip()
    key = normalize_company_key(clean_name)
    ctx = job_context or {}
    jd_text = str(ctx.get("jd_text") or "")
    title = str(ctx.get("title") or "")
    source = str(ctx.get("source") or "").strip().lower()
    industry = str(ctx.get("industry") or "").strip()
    apply_channel = str(ctx.get("apply_channel") or "").strip().lower()
    raw_url = str(ctx.get("apply_target") or ctx.get("url") or "").strip()
    blob = f"{clean_name}\n{title}\n{industry}\n{jd_text}"

    severe_hits = [tok for tok in _TIER2_SEVERE_TRAP_TOKENS if tok in blob]
    warn_hits = [tok for tok in _TIER2_WARN_AGENCY_TOKENS if tok in blob]
    positive_signals: list[str] = []
    tools_used = ["tier2:sme_rules"]

    if source == "wecruit" or apply_channel == "company_portal":
        positive_signals.append("官网直招/ATS系统")
    elif source == "ncss":
        positive_signals.append("24365营业执照核验渠道")
    elif source == "ciiczhaopin":
        positive_signals.append("中智平台认证")

    qual_tags = [
        t
        for t in ("专精特新", "高新技术企业", "小巨人", "独角兽")
        if t in blob
    ]
    if "高新技术" in blob and "高新技术企业" not in qual_tags:
        qual_tags.append("高新技术")
    if qual_tags:
        positive_signals.append("/".join(qual_tags[:2]))

    scale_m = _SCALE_HINT_RE.search(blob)
    if scale_m:
        positive_signals.append(f"规模{scale_m.group(1)}")
    fin_m = _FINANCING_HINT_RE.search(blob)
    if fin_m:
        positive_signals.append(fin_m.group(1))

    own_url = _extract_own_domain_url(raw_url)
    web_status = ""
    portal_logo = ""
    if own_url and (probe_website or web_client_factory is not None):
        tools_used.append("tier2:web_probe")
        web_status, web_note, portal_logo = _probe_company_portal_with_logo(
            own_url,
            client_factory=web_client_factory,
            client=web_client,
        )
        if web_status == "alive":
            positive_signals.append("独立官网可达")
        elif web_status == "dead":
            warn_hits.append(web_note)

    if jd_text and len(jd_text.strip()) < 35 and apply_channel == "third_party" and not positive_signals:
        warn_hits.append("职位描述过短且无官网背书")

    if severe_hits:
        risk_level = "severe"
        summary = "二级免费核验 · 高危拦截:" + "、".join(dict.fromkeys(severe_hits))
    elif warn_hits:
        risk_level = "warning"
        summary = "二级免费核验 · 提示:" + "、".join(dict.fromkeys(warn_hits))
        if positive_signals:
            summary += " · " + "/".join(positive_signals[:2])
    elif positive_signals:
        risk_level = "pass"
        summary = "二级免费核验(中小企) · " + " · ".join(positive_signals[:4]) + " · 未见明显陷阱词"
    else:
        risk_level = "warning"
        summary = "二级免费核验(中小企) · 暂缺官网与规模背书，建议投前快速核对工商"

    return {
        "company_key": key,
        "company_name": clean_name,
        "matched_company_name": clean_name,
        "provider": "tier2_free",
        "reg_status": "未接入第三方工商" if risk_level != "severe" else "高危风险",
        "risk_level": risk_level,
        "risk_summary": summary,
        "tags": list(dict.fromkeys([*qual_tags, *positive_signals[:2]])),
        "raw": {
            "tier": 2,
            "severe_hits": list(dict.fromkeys(severe_hits)),
            "warn_hits": list(dict.fromkeys(warn_hits)),
            "positive_signals": positive_signals,
            "own_url": own_url,
            "web_status": web_status,
        },
        "source_tools": ", ".join(tools_used),
        "error_message": "",
        "logo_url": portal_logo or str(ctx.get("company_logo_url") or "").strip(),
        "checked_at": utc_now_iso(),
    }


def _resolve_effective_mcp_connection(cfg: UserConfig, *, root: Path | None = None) -> tuple[str, str, str]:
    """Resolve (effective_mcp_url, bearer_token, auth_source_label) across .env and tyc OAuth."""
    url, key_env = resolve_company_check_endpoint(cfg)
    token, source_label = resolve_company_api_key(cfg, root=root)
    if source_label == "tyc_oauth":
        tyc_url, _ = resolve_tyc_cli_auth(allow_refresh=False)
        if not url or url.rstrip("/") == "https://mcp.tianyancha.com/v1":
            url = tyc_url or "https://mcp.tianyancha.com/mcp"
    return url, token, source_label or key_env


def test_company_check_connection(
    cfg: UserConfig,
    *,
    root: Path | None = None,
    client_factory: Callable[[], httpx.Client] | None = None,
) -> dict[str, Any]:
    """Test MCP endpoint connectivity & token auth using initialize + tools/list."""
    cc = cfg.company_check
    if cc.provider == "none":
        return {"status": "disabled", "message": "企业工商背调当前设置为关闭。"}
    if cc.provider == "free_local":
        return {
            "status": "ok",
            "provider": "free_local",
            "mcp_url": CNINFO_SEARCH_URL,
            "tool_count": 2,
            "sample_tools": ["tier1:cninfo+soe_whitelist", "tier2:sme_rules+web_probe"],
            "message": "免费两层核验已就绪（巨潮资讯A股 + 央国企/大厂放行 + 中小企业免费风控，0 额度消耗）。",
        }
    url, token, auth_source = _resolve_effective_mcp_connection(cfg, root=root)
    if not url:
        return {"status": "error", "error": "请先填写 MCP 服务端地址 (URL)"}
    if not token:
        return {
            "status": "error",
            "error": (
                f"缺少鉴权密钥（未找到环境变量 {auth_source} 或本机 `tyc login` OAuth 授权），"
                "请在上方输入 API Key / Token 或先执行 `tyc login`。"
            ),
        }
    mcp = StreamableHttpMcpClient(url, bearer_token=token, client_factory=client_factory)
    try:
        tools = mcp.list_tools()
        names = [str(t["name"]) for t in tools]
        mode_note = "（已自动复用本机 tyc CLI OAuth 授权）" if auth_source == "tyc_oauth" else ""
        return {
            "status": "ok",
            "provider": cc.provider,
            "mcp_url": url,
            "auth_mode": auth_source,
            "tool_count": len(names),
            "sample_tools": names[:12],
            "message": f"连接成功{mode_note}！已发现 {len(names)} 个 MCP 工具。",
        }
    except McpClientError as exc:
        return {"status": "error", "error_code": exc.code, "error": exc.message}


_FULL_ENTITY_SUFFIXES: tuple[str, ...] = (
    "有限公司",
    "股份有限公司",
    "有限责任公司",
    "集团公司",
    "合伙)",
    "合伙）",
    "会计师事务所",
    "律师事务所",
    "银行",
)


def _is_full_legal_company_name(name: str) -> bool:
    cleaned = str(name or "").strip()
    if len(cleaned) < 5 or any(sep in cleaned for sep in ("/", "、", " ")):
        return False
    return cleaned.endswith(_FULL_ENTITY_SUFFIXES)


def verify_company_with_cache(
    db: Database,
    cfg: UserConfig,
    company_name: str,
    *,
    root: Path | None = None,
    force_refresh: bool = False,
    client_factory: Callable[[], httpx.Client] | None = None,
    job_context: dict[str, Any] | None = None,
    cninfo_client_factory: Callable[[], httpx.Client] | None = None,
    web_client_factory: Callable[[], httpx.Client] | None = None,
) -> dict[str, Any]:
    """Verify one company via Layer 1 (SOE/listed), Layer 2 (SME rules), and optional Layer 3 MCP."""
    clean_name = str(company_name or "").strip()
    key = normalize_company_key(clean_name)
    if not key or "示例" in clean_name:
        return {
            "company_key": key,
            "company_name": clean_name,
            "risk_level": "unknown",
            "risk_summary": "示例或空企业名，跳过核查",
            "cached": True,
        }

    cc = cfg.company_check
    cached = db.get_company_verification(key)
    if not force_refresh and _is_cache_fresh(cached, cache_days=cc.cache_days):
        return {**cached, "cached": True}

    if not cc.enabled or cc.provider == "none":
        if cached:
            return {**cached, "cached": True}
        return {
            "company_key": key,
            "company_name": clean_name,
            "risk_level": "unknown",
            "risk_summary": "未启用企业背调",
            "cached": False,
        }

    # Layer 1 (0 quota): giant / SOE / public institution / CSRC Cninfo A-share check
    tier1 = run_tier1_enterprise_prescreen(
        clean_name,
        job_context=job_context,
        cninfo_client_factory=cninfo_client_factory,
        skip_cninfo_network=(client_factory is not None and cninfo_client_factory is None),
    )
    if tier1 is not None:
        db.upsert_company_verification(tier1)
        return {**tier1, "cached": False}

    # Layer 2 (0 quota): SME risk traps + source/scale/ATS + own-domain probe
    tier2 = run_tier2_sme_check(
        clean_name,
        job_context=job_context,
        probe_website=(client_factory is None or web_client_factory is not None),
        web_client_factory=web_client_factory,
    )
    if tier2["risk_level"] == "severe" or cc.provider == "free_local":
        db.upsert_company_verification(tier2)
        return {**tier2, "cached": False}

    url, token, auth_source = _resolve_effective_mcp_connection(cfg, root=root)
    if not url or not token:
        return {
            **tier2,
            "error_message": f"missing_{auth_source}",
            "cached": False,
        }

    mcp = StreamableHttpMcpClient(url, bearer_token=token, client_factory=client_factory)
    called_tools: list[str] = []
    try:
        with mcp._build_client() as client:
            mcp.initialize(client)
            tools_res = mcp._post_rpc(client, "tools/list", {})
            tools = [t for t in (tools_res.get("tools") or []) if isinstance(t, dict) and t.get("name")]

            search_tool = _pick_tool(
                tools,
                ("search_companies", "search_company", "verify_company_accuracy", "get_company_profile"),
                ("search", "compan"),
            )
            profile_tool = _pick_tool(
                tools,
                ("get_company_basic_profile", "get_company_registration_info", "get_company_profile", "verify_company_accuracy"),
                ("profile", "compan"),
            )

            search_payload: dict[str, Any] = {}
            profile_payload: dict[str, Any] = {}
            matched_id = ""
            matched_name = clean_name
            skip_search_first = (
                auth_source == "tyc_oauth"
                and profile_tool is not None
                and _is_full_legal_company_name(clean_name)
            )
            if skip_search_first:
                pname = str(profile_tool["name"])
                called_tools.append(pname)
                profile_payload = mcp.call_tool_with_client(
                    client,
                    pname,
                    _build_profile_args(profile_tool, company_name=clean_name, company_id=""),
                )
            elif search_tool is not None:
                tname = str(search_tool["name"])
                called_tools.append(tname)
                search_payload = mcp.call_tool_with_client(
                    client,
                    tname,
                    _build_search_args(search_tool, clean_name),
                )
                matched_id, matched_name = _extract_candidate_entity(search_payload, clean_name)

            if not skip_search_first and profile_tool is not None and (
                search_tool is None or str(profile_tool["name"]) != str(search_tool["name"])
            ):
                pname = str(profile_tool["name"])
                called_tools.append(pname)
                profile_payload = mcp.call_tool_with_client(
                    client,
                    pname,
                    _build_profile_args(
                        profile_tool,
                        company_name=matched_name or clean_name,
                        company_id=matched_id,
                    ),
                )

            if skip_search_first and not (profile_payload.get("text") or profile_payload.get("structured")):
                if search_tool is not None:
                    tname = str(search_tool["name"])
                    called_tools.append(tname)
                    search_payload = mcp.call_tool_with_client(
                        client,
                        tname,
                        _build_search_args(search_tool, clean_name),
                    )
                    matched_id, matched_name = _extract_candidate_entity(search_payload, clean_name)
                    profile_payload = search_payload
                else:
                    profile_payload = search_payload

            assessed = assess_company_risk(
                company_name=clean_name,
                matched_company_name=matched_name,
                profile_payload=profile_payload,
                search_payload=search_payload if search_tool else None,
            )
            record = {
                "company_key": key,
                "company_name": clean_name,
                "matched_company_name": assessed["matched_company_name"],
                "provider": cc.provider,
                "reg_status": assessed["reg_status"],
                "risk_level": assessed["risk_level"],
                "risk_summary": assessed["risk_summary"],
                "tags": assessed["tags"],
                "raw": assessed["raw"],
                "source_tools": ", ".join(called_tools),
                "error_message": "",
                "checked_at": utc_now_iso(),
            }
            db.upsert_company_verification(record)
            return {**record, "cached": False}
    except McpClientError as exc:
        # Preserve Layer 2 SME inspection verdict as graceful fallback when Layer 3 MCP errors/exhausts
        fallback_summary = (
            f"{tier2['risk_summary']}（{exc.code}降级保留）"
            if tier2.get("risk_summary")
            else f"背调暂停：{exc.message}"
        )
        return {
            **tier2,
            "risk_summary": fallback_summary,
            "error_message": exc.code,
            "cached": False,
        }


def verify_candidates_batch(
    db: Database,
    cfg: UserConfig,
    candidates: list[dict[str, Any]],
    *,
    root: Path | None = None,
    client_factory: Callable[[], httpx.Client] | None = None,
    cninfo_client_factory: Callable[[], httpx.Client] | None = None,
    web_client_factory: Callable[[], httpx.Client] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Deduplicate & verify candidate companies via Tier 1/2 free checks and optional Tier 3 MCP."""
    cc = cfg.company_check
    if not cc.enabled or cc.provider == "none":
        return candidates, {"enabled": False, "checked": 0, "cached": 0, "severe_blocked": 0}

    seen_keys: dict[str, dict[str, Any]] = {}
    new_calls = 0
    cache_hits = 0
    tier1_cleared = 0
    tier2_checked = 0
    severe_blocked = 0
    warnings = 0
    errors = 0
    quota_exhausted = False

    kept: list[dict[str, Any]] = []
    for job in candidates:
        cname = str(job.get("company") or "").strip()
        key = normalize_company_key(cname)
        if not key:
            kept.append(job)
            continue

        if key not in seen_keys:
            existing = db.get_company_verification(key)
            if _is_cache_fresh(existing, cache_days=cc.cache_days):
                seen_keys[key] = {**existing, "cached": True}
                cache_hits += 1
            elif quota_exhausted or new_calls >= cc.max_companies_per_run:
                # Even when external MCP quota is exhausted or capped, Layer 1 & Layer 2 stay 100% available
                free_verdict = run_tier1_enterprise_prescreen(
                    cname,
                    job_context=job,
                    cninfo_client_factory=cninfo_client_factory,
                    skip_cninfo_network=(client_factory is not None and cninfo_client_factory is None),
                )
                if free_verdict is not None:
                    db.upsert_company_verification(free_verdict)
                    seen_keys[key] = {**free_verdict, "cached": False}
                    tier1_cleared += 1
                else:
                    sme_verdict = run_tier2_sme_check(
                        cname,
                        job_context=job,
                        probe_website=(client_factory is None or web_client_factory is not None),
                        web_client_factory=web_client_factory,
                    )
                    if quota_exhausted:
                        sme_verdict["error_message"] = "quota_exhausted"
                    seen_keys[key] = {**sme_verdict, "cached": False}
                    tier2_checked += 1
            else:
                res = verify_company_with_cache(
                    db,
                    cfg,
                    cname,
                    root=root,
                    client_factory=client_factory,
                    job_context=job,
                    cninfo_client_factory=cninfo_client_factory,
                    web_client_factory=web_client_factory,
                )
                seen_keys[key] = res
                if res.get("provider") == "tier1_free":
                    tier1_cleared += 1
                elif res.get("provider") == "tier2_free":
                    tier2_checked += 1
                if res.get("error_message"):
                    errors += 1
                    if res.get("error_message") == "quota_exhausted":
                        quota_exhausted = True
                elif res.get("provider") not in {"tier1_free", "tier2_free"}:
                    new_calls += 1

        verdict = seen_keys[key]
        level = verdict.get("risk_level", "unknown")
        if level == "warning":
            warnings += 1
        if level == "severe" and cc.auto_reject_severe_risk:
            severe_blocked += 1
            continue
        kept.append(job)

    return kept, {
        "enabled": True,
        "provider": cc.provider,
        "checked_new": new_calls,
        "tier1_cleared": tier1_cleared,
        "tier2_checked": tier2_checked,
        "cached_hits": cache_hits,
        "warnings": warnings,
        "severe_blocked": severe_blocked,
        "errors": errors,
        "quota_exhausted": quota_exhausted,
    }


def filter_and_verify_prefilter_candidates(
    db: Database,
    cfg: UserConfig,
    candidates_with_meta: list[tuple[dict[str, Any], Any]],
    *,
    root: Path | None = None,
    client_factory: Callable[[], httpx.Client] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run company MCP check on candidates meeting min_score_to_check and block severe risks."""
    candidate_jobs = [j for j, _ in candidates_with_meta]
    if not cfg.company_check.enabled or cfg.company_check.provider == "none":
        return candidate_jobs, {"enabled": False}

    min_cc = int(cfg.company_check.min_score_to_check or 0)
    to_check = (
        [j for j, out in candidates_with_meta if int(getattr(out, "rule_score_hint", 0) or 0) >= min_cc]
        if min_cc > 0
        else candidate_jobs
    )
    kept_checked, cc_stats = verify_candidates_batch(
        db,
        cfg,
        to_check,
        root=root,
        client_factory=client_factory,
    )
    blocked_ids = {int(j["id"]) for j in to_check} - {int(j["id"]) for j in kept_checked}
    filtered = [j for j in candidate_jobs if int(j["id"]) not in blocked_ids]
    return filtered, cc_stats


def batch_run_free_company_checks(
    db: Database,
    *,
    limit: int = 60,
    only_missing: bool = True,
    probe_website: bool = True,
    cninfo_client_factory: Callable[[], httpx.Client] | None = None,
    web_client_factory: Callable[[], httpx.Client] | None = None,
    max_workers: int = 6,
) -> dict[str, Any]:
    """Run 0-quota Tier 1 (SOE/Cninfo) + Tier 2 (SME rules/domain) checks across active DB companies."""
    existing_map = db.list_company_verifications_map()
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT j.source, j.company, j.title, j.jd_text, j.url, j.apply_channel,
                   j.apply_target, j.industry, j.company_logo_url,
                   CASE WHEN p.id IS NOT NULL THEN 2 WHEN m.id IS NOT NULL THEN 1 ELSE 0 END AS prio
            FROM jobs j
            LEFT JOIN matches m ON m.job_id = j.id
            LEFT JOIN packages p ON p.job_id = j.id
            WHERE j.status = 'active'
              AND j.company != ''
              AND j.title NOT LIKE '%官网查看%'
            ORDER BY prio DESC, j.id DESC
            LIMIT 2000
            """
        ).fetchall()

    max_targets = max(1, int(limit))
    skipped_cached = 0
    seen_keys: set[str] = set()
    targets: list[tuple[str, dict[str, Any]]] = []

    for r in rows:
        if len(targets) >= max_targets:
            break
        ctx = dict(r)
        cname = str(ctx.get("company") or "").strip()
        key = normalize_company_key(cname)
        if not key or "示例" in cname or key in seen_keys:
            continue
        seen_keys.add(key)

        prev = existing_map.get(key)
        if only_missing and prev and prev.get("risk_level") != "unknown":
            skipped_cached += 1
            continue

        targets.append((cname, ctx))

    if not targets:
        return {
            "status": "ok",
            "processed": 0,
            "tier1_cleared": 0,
            "tier2_pass": 0,
            "tier2_warning": 0,
            "tier2_severe": 0,
            "skipped_cached": skipped_cached,
        }

    workers = max(1, min(int(max_workers), 10))
    pool_limits = httpx.Limits(max_connections=workers * 2, max_keepalive_connections=workers)
    cninfo_pool = (
        None
        if cninfo_client_factory is not None
        else httpx.Client(trust_env=False, timeout=5.0, follow_redirects=True, limits=pool_limits)
    )
    web_pool = (
        None
        if web_client_factory is not None
        else httpx.Client(trust_env=False, timeout=4.0, follow_redirects=True, limits=pool_limits)
    )

    def _check_one(item: tuple[str, dict[str, Any]]) -> tuple[str, dict[str, Any]]:
        cname, ctx = item
        verdict = run_tier1_enterprise_prescreen(
            cname,
            job_context=ctx,
            cninfo_client_factory=cninfo_client_factory,
            cninfo_client=cninfo_pool,
        )
        if verdict is not None:
            return "tier1", verdict
        verdict = run_tier2_sme_check(
            cname,
            job_context=ctx,
            probe_website=probe_website,
            web_client_factory=web_client_factory,
            web_client=web_pool,
        )
        return "tier2", verdict

    try:
        if workers == 1 or len(targets) <= 1:
            results = [_check_one(t) for t in targets]
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                results = list(pool.map(_check_one, targets))
    finally:
        if cninfo_pool is not None:
            cninfo_pool.close()
        if web_pool is not None:
            web_pool.close()

    tier1_cleared = 0
    tier2_pass = 0
    tier2_warning = 0
    tier2_severe = 0
    verdicts: list[dict[str, Any]] = []

    for kind, verdict in results:
        if kind == "tier1":
            tier1_cleared += 1
        else:
            lvl = verdict.get("risk_level")
            if lvl == "severe":
                tier2_severe += 1
            elif lvl == "warning":
                tier2_warning += 1
            else:
                tier2_pass += 1
        verdicts.append(verdict)

    db.upsert_company_verifications_batch(verdicts)

    return {
        "status": "ok",
        "processed": len(verdicts),
        "tier1_cleared": tier1_cleared,
        "tier2_pass": tier2_pass,
        "tier2_warning": tier2_warning,
        "tier2_severe": tier2_severe,
        "skipped_cached": skipped_cached,
    }

