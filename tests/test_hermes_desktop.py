"""Unit and contract tests for Hermes Desktop Plugin SDK support."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import types
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from x_search import desktop_api, hermes_tools, logging_state
from x_search.client import (
    XAPIAuthError,
    XClient,
    XCredentialsError,
    XRateLimitError,
)
from x_search.models import (
    Author,
    CountBucket,
    Post,
    PostCountsResponse,
    PublicMetrics,
    RateLimitStatus,
    SearchResponse,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _install_secret_scope(
    monkeypatch: pytest.MonkeyPatch,
    *,
    home: str = "/tmp/hermes-profile-default",
    env_backed: bool = True,
) -> dict[str, str]:
    """Install a fake agent.secret_scope module for isolated unit tests."""
    store: dict[str, str] = {}
    state: dict[str, str | None] = {"home": home}
    fake_agent = types.ModuleType("agent")
    fake_secret_scope = types.ModuleType("agent.secret_scope")

    def _get_secret(name: str) -> str | None:
        if name in store:
            return store[name]
        return os.environ.get(name) if env_backed else None

    fake_secret_scope.get_secret = _get_secret  # type: ignore[attr-defined]
    fake_secret_scope.current_secret_scope_home = lambda: state["home"]  # type: ignore[attr-defined]
    fake_agent.secret_scope = fake_secret_scope  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "agent", fake_agent)
    monkeypatch.setitem(sys.modules, "agent.secret_scope", fake_secret_scope)
    return store


@pytest.fixture(autouse=True)
async def _reset_desktop(monkeypatch: pytest.MonkeyPatch) -> Any:
    await desktop_api.reset_desktop_client()
    hermes_tools.reset_runtime()
    logging_state.reset_all_state()
    _install_secret_scope(monkeypatch)
    monkeypatch.setenv("X_BEARER_TOKEN", "desktop_test_token")
    yield
    await desktop_api.reset_desktop_client()
    hermes_tools.reset_runtime()
    logging_state.reset_all_state()


def test_dashboard_manifest_is_valid() -> None:
    manifest_path = REPO_ROOT / "dashboard" / "manifest.json"
    assert manifest_path.is_file()
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert data["name"] == "x-search"
    assert data["api"] == "plugin_api.py"


@pytest.mark.asyncio
async def test_get_status_unconfigured_and_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("X_BEARER_TOKEN", raising=False)
    monkeypatch.delenv("TWITTER_BEARER_TOKEN", raising=False)
    res = await desktop_api.get_status()
    assert res["ok"] is True
    assert res["configured"] is False
    assert res["masked_token"] is None
    assert res["settings"]["default_max_results"] == 10
    assert res["settings"]["default_sort_order"] == "recency"
    assert res["settings"]["log_level"] in {"DEBUG", "INFO", "WARNING", "ERROR"}
    assert isinstance(res["settings"]["log_requests"], bool)
    assert set(res["rate_limits"].keys()) == {"search", "search_all", "tweets", "counts"}

    monkeypatch.setenv("X_BEARER_TOKEN", "abcd1234wxyz")
    res2 = await desktop_api.get_status()
    assert res2["configured"] is True
    assert res2["masked_token"] == "abcd••••wxyz"


@pytest.mark.asyncio
async def test_read_plugin_settings_from_hermes_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_pkg = types.ModuleType("hermes_cli")
    fake_cfg = types.ModuleType("hermes_cli.config")
    fake_cfg.load_config_readonly = lambda: {  # type: ignore[attr-defined]
        "plugins": {
            "entries": {
                "x-search": {
                    "settings": {
                        "default_max_results": 50,
                        "default_sort_order": "relevancy",
                        "log_level": "DEBUG",
                        "log_requests": False,
                    }
                }
            }
        }
    }
    fake_pkg.config = fake_cfg  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "hermes_cli", fake_pkg)
    monkeypatch.setitem(sys.modules, "hermes_cli.config", fake_cfg)

    settings = desktop_api._read_plugin_settings()
    assert settings == {
        "default_max_results": 50,
        "default_sort_order": "relevancy",
        "log_level": "DEBUG",
        "log_requests": False,
    }
    logging_state.apply_logging_config(log_level="INFO", log_requests=True)


@pytest.mark.asyncio
async def test_run_search_recent_and_full_archive() -> None:
    mock_client = AsyncMock(spec=XClient)
    post = Post(
        id="101",
        text="Desktop SDK post",
        author=Author(id="1", username="alice", name="Alice", verified=True),
        metrics=PublicMetrics(like_count=5, retweet_count=1, reply_count=0),
    )
    mock_client.search_recent.return_value = SearchResponse(
        posts=[post],
        result_count=1,
        next_token="tok2",
    )
    mock_client.search_all.return_value = SearchResponse(posts=[], result_count=0)

    with patch("x_search.desktop_api._get_async_client", return_value=mock_client):
        res_recent = await desktop_api.run_search({"mode": "recent", "query": "hermes"})
        res_archive = await desktop_api.run_search(
            {
                "mode": "full_archive",
                "query": "hermes",
                "start_time": "2020-01-01T00:00:00Z",
            }
        )

    assert res_recent["ok"] is True
    assert res_recent["scope"] == "recent"
    assert res_recent["next_token"] == "tok2"
    assert res_recent["posts"][0]["author"]["username"] == "alice"

    assert res_archive["ok"] is True
    assert res_archive["scope"] == "full_archive"
    assert res_archive["result_count"] == 0


@pytest.mark.asyncio
async def test_run_counts_and_get_post_and_rate_limits() -> None:
    mock_client = AsyncMock(spec=XClient)
    post_dt = datetime(2026, 11, 30, 0, 0)
    mock_client.get_counts.return_value = PostCountsResponse(
        total_count=77,
        granularity="hour",
        buckets=[
            CountBucket(
                start=post_dt,
                end=post_dt,
                tweet_count=77,
            )
        ],
    )
    mock_client.get_post.return_value = Post(id="999", text="Single")
    mock_client.get_rate_limit_status = MagicMock(
        return_value=RateLimitStatus(limit=180, remaining=170)
    )

    with patch("x_search.desktop_api._get_async_client", return_value=mock_client):
        counts_res = await desktop_api.run_counts({"query": "x", "granularity": "hour"})
        post_res = await desktop_api.run_get_post({"post_id_or_url": "999"})
        rl_res = await desktop_api.get_rate_limits("search")

    assert counts_res["ok"] is True
    assert counts_res["total_count"] == 77
    assert post_res["ok"] is True
    assert post_res["post"]["id"] == "999"
    assert rl_res["ok"] is True
    assert rl_res["remaining"] == 170


@pytest.mark.asyncio
async def test_desktop_api_error_boundaries() -> None:
    bad_body = await desktop_api.run_search("not-a-dict")  # type: ignore[arg-type]
    assert bad_body["ok"] is False
    assert bad_body["code"] == "invalid_arguments"

    bad_mode = await desktop_api.run_search({"mode": "invalid", "query": "x"})
    assert bad_mode["ok"] is False
    assert bad_mode["code"] == "validation_error"

    mock_client = AsyncMock(spec=XClient)
    mock_client.search_recent.side_effect = XRateLimitError("slow down")
    with patch("x_search.desktop_api._get_async_client", return_value=mock_client):
        rl_err = await desktop_api.run_search({"query": "x"})
    assert rl_err["ok"] is False
    assert rl_err["code"] == "rate_limit_exceeded"

    mock_client.search_all.side_effect = XAPIAuthError("forbidden")
    with patch("x_search.desktop_api._get_async_client", return_value=mock_client):
        auth_err = await desktop_api.run_search({"mode": "full_archive", "query": "x"})
    assert auth_err["ok"] is False
    assert auth_err["code"] == "auth_error"
    assert "Pro or Academic" in auth_err["hint"]

    with patch("x_search.desktop_api._get_async_client", side_effect=XCredentialsError("missing")):
        cred_err = await desktop_api.run_get_post({"post_id_or_url": "123"})
    assert cred_err["ok"] is False
    assert cred_err["code"] == "missing_credentials"


def test_dashboard_plugin_api_router_wiring(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify dashboard/plugin_api.py registers all 10 expected routes on FastAPI APIRouter."""
    recorded_routes: list[tuple[str, str]] = []

    class _StubAPIRouter:
        def get(self, path: str) -> Any:
            def _dec(fn: Any) -> Any:
                recorded_routes.append(("GET", path))
                return fn

            return _dec

        def post(self, path: str) -> Any:
            def _dec(fn: Any) -> Any:
                recorded_routes.append(("POST", path))
                return fn

            return _dec

    fake_fastapi = types.ModuleType("fastapi")
    fake_fastapi.APIRouter = _StubAPIRouter  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "fastapi", fake_fastapi)

    api_path = REPO_ROOT / "dashboard" / "plugin_api.py"
    spec = importlib.util.spec_from_file_location("x_search_dashboard_plugin_api", api_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assert hasattr(mod, "router")
    assert recorded_routes == [
        ("GET", "/status"),
        ("POST", "/search"),
        ("POST", "/counts"),
        ("POST", "/post"),
        ("GET", "/rate-limits"),
        ("POST", "/credentials"),
        ("POST", "/test-connection"),
        ("GET", "/logs"),
        ("POST", "/logs/clear"),
        ("POST", "/logging"),
    ]


def test_desktop_plugin_js_sdk_compliance() -> None:
    """Verify desktop/plugin.js obeys Hermes Desktop SDK rules and valid ESM syntax."""
    plugin_js = REPO_ROOT / "desktop" / "plugin.js"
    assert plugin_js.is_file()
    source = plugin_js.read_text(encoding="utf-8")

    # 1. Only allowed module specifiers
    imports = re.findall(r"""from\s+['"]([^'"]+)['"]""", source)
    assert set(imports) == {"@hermes/plugin-sdk", "react", "react/jsx-runtime"}

    # 2. Plugin id matches plugin.yaml
    assert "const PLUGIN_ID = 'x-search'" in source

    # 3. No hardcoded hex/rgb colors or untracked window globals
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", source)
    assert "rgb(" not in source
    assert "window.setInterval" not in source
    assert "window.addEventListener" not in source

    # 4. Real SDK prop & Tailwind v4 contract checks
    assert "fmtDateTime(" not in source
    assert "border-[var(" not in source
    assert "text-[var(" not in source
    assert "host.composer.insertText" in source
    assert "ctx.registerMany" in source
    assert "ctx.contribute" not in source
    assert "ctx.rest(" in source
    assert "pluginFetch" not in source
    assert "PANES_AREA" in source
    assert "ROUTES_AREA" not in source
    assert "SIDEBAR_NAV_AREA" not in source
    assert "host.revealPane" in source
    assert "host.openWorkspace" in source
    assert "ctx.onDispose" in source
    assert "atom" in source
    assert "useValue" in source
    assert "KEYBINDS_AREA" in source
    assert "TITLEBAR_AREAS" in source
    assert "surface: 'tool-panel'" in source
    assert "tabLead: () =>" in source
    assert "registerSettingsPage" in source
    assert "useQuery" in source
    assert "useQueryClient" in source
    assert "gatewayActivationEpoch" in source
    assert "errorPageText" in source
    assert "isSubmitEnter" in source
    assert "pluginSettingsHref" in source
    assert "LogView" in source
    assert "ToggleRow" in source
    assert "ListRow" in source
    assert "SegmentedControl" in source
    assert "/credentials" in source
    assert "/test-connection" in source
    assert "/logs" in source
    assert "plugins.manage" in source
    assert "min-h-0" in source
    assert "overflow-hidden" in source
    assert "overflowWrap: 'anywhere'" in source
    assert "opacity-85" not in source

    # 4b. Verify every Tailwind class exists in Hermes Desktop's compiled CSS when installed locally
    assets_dir = (
        Path(os.environ.get("HERMES_AGENT_ROOT", str(Path.home() / ".hermes" / "hermes-agent")))
        / "apps"
        / "desktop"
        / "dist-webapp"
        / "assets"
    )
    css_candidates = list(assets_dir.glob("main-*.css"))
    if css_candidates:
        css_text = css_candidates[0].read_text(encoding="utf-8")
        used_classes: set[str] = set()
        for match in re.finditer(r"className:\s*'([^']+)'", source):
            used_classes.update(match.group(1).split())
        missing_classes = []
        for cls in sorted(used_classes):
            escaped = re.sub(r"([:()\[\]/\.])", r"\\\1", cls)
            if f".{escaped}" not in css_text:
                missing_classes.append(cls)
        assert missing_classes == [], f"Classes missing from Desktop CSS: {missing_classes}"

    # 5. Valid JS ESM syntax via node --check when node is available
    node_bin = shutil.which("node")
    if node_bin is not None:
        proc = subprocess.run(
            [node_bin, "--check", str(plugin_js)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"node --check failed: {proc.stderr}"


def test_desktop_plugin_bundle_in_sync_with_src() -> None:
    """Verify desktop-src/ modules are modular, valid ESM, and synced to desktop/plugin.js."""
    src_root = REPO_ROOT / "desktop-src"
    build_script = REPO_ROOT / "scripts" / "build_desktop_plugin.mjs"
    assert src_root.is_dir()
    assert build_script.is_file()

    src_files = sorted(src_root.rglob("*.js"))
    assert len(src_files) >= 10
    for src_file in src_files:
        line_count = len(src_file.read_text(encoding="utf-8").splitlines())
        assert line_count <= 360, (
            f"{src_file.relative_to(REPO_ROOT)} exceeds 360 lines ({line_count})"
        )

    node_bin = shutil.which("node")
    if node_bin is not None:
        for src_file in src_files:
            syntax = subprocess.run(
                [node_bin, "--check", str(src_file)],
                capture_output=True,
                text=True,
                check=False,
            )
            assert syntax.returncode == 0, f"node --check failed for {src_file}: {syntax.stderr}"

        sync = subprocess.run(
            [node_bin, str(build_script), "--check"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert sync.returncode == 0, f"desktop/plugin.js out of sync: {sync.stderr}{sync.stdout}"


@pytest.mark.parametrize(
    "bad_cfg",
    [
        None,
        {"plugins": None},
        {"plugins": {"entries": None}},
        {"plugins": {"entries": {"x-search": None}}},
        {"plugins": {"entries": {"x-search": {"settings": None}}}},
    ],
)
def test_read_plugin_settings_handles_null_yaml_sections(
    monkeypatch: pytest.MonkeyPatch,
    bad_cfg: Any,
) -> None:
    fake_pkg = types.ModuleType("hermes_cli")
    fake_cfg = types.ModuleType("hermes_cli.config")
    fake_cfg.load_config_readonly = lambda: bad_cfg  # type: ignore[attr-defined]
    fake_pkg.config = fake_cfg  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "hermes_cli", fake_pkg)
    monkeypatch.setitem(sys.modules, "hermes_cli.config", fake_cfg)

    assert desktop_api._read_plugin_settings()["default_max_results"] == 10
    assert desktop_api._read_plugin_settings()["default_sort_order"] == "recency"


def test_logging_state_redaction_and_filtering(monkeypatch: pytest.MonkeyPatch) -> None:
    import logging

    logging_state.clear_log_entries()
    logging_state.apply_logging_config(log_level="INFO", log_requests=True)
    monkeypatch.setenv("X_BEARER_TOKEN", "super_secret_token_12345")

    logging.getLogger("x_search.test").info("Authorization: Bearer super_secret_token_12345 failed")
    logging.getLogger("x_search.test").debug("Debug detail hidden at INFO")
    logging.getLogger("x_search.test").warning("Rate limit warning")

    entries = logging_state.get_log_entries()
    joined = "\n".join(e["message"] for e in entries)
    assert "super_secret_token_12345" not in joined
    assert "[REDACTED]" in joined
    assert "Debug detail hidden at INFO" not in joined

    warn_only = logging_state.get_log_entries(level="WARNING")
    assert all(e["level"] in {"WARNING", "ERROR"} for e in warn_only)
    logging_state.clear_log_entries()


@pytest.mark.asyncio
async def test_test_connection_counts_and_fallback_and_auth_error() -> None:
    import httpx

    def _counts_ok(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"data": [], "meta": {"total_tweet_count": 5}},
            headers={"x-rate-limit-limit": "300", "x-rate-limit-remaining": "299"},
        )

    real_async_client = httpx.AsyncClient
    with patch(
        "x_search.client.httpx.AsyncClient",
        side_effect=lambda **kw: real_async_client(transport=httpx.MockTransport(_counts_ok), **kw),
    ):
        ok_res = await desktop_api.test_connection({"bearer_token": "cand_tok_9999"})
    assert ok_res["ok"] is True
    assert ok_res["reachable"] is True
    assert ok_res["masked_token"] == "cand••••9999"
    assert ok_res["rate_limit"]["endpoint"] == "counts"

    def _counts_403_search_200(request: httpx.Request) -> httpx.Response:
        if "/tweets/counts/" in request.url.path:
            return httpx.Response(403, json={"title": "Forbidden"})
        return httpx.Response(
            200,
            json={"data": [], "meta": {"result_count": 0}},
            headers={"x-rate-limit-limit": "180", "x-rate-limit-remaining": "179"},
        )

    with patch(
        "x_search.client.httpx.AsyncClient",
        side_effect=lambda **kw: real_async_client(
            transport=httpx.MockTransport(_counts_403_search_200), **kw
        ),
    ):
        fb_res = await desktop_api.test_connection({"bearer_token": "cand_tok_8888"})
    assert fb_res["ok"] is True
    assert fb_res["rate_limit"]["endpoint"] == "search"


@pytest.mark.asyncio
async def test_save_credentials_verifies_persists_and_never_echoes_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    saved_calls: list[tuple[str, str]] = []
    broadcast_calls: list[tuple[str, str, dict[str, Any]]] = []

    fake_cli = types.ModuleType("hermes_cli")
    fake_cfg = types.ModuleType("hermes_cli.config")
    fake_cfg.save_env_value_secure = lambda k, v: saved_calls.append((k, v))  # type: ignore[attr-defined]
    fake_cfg.load_config_readonly = lambda: {}  # type: ignore[attr-defined]
    fake_events = types.ModuleType("hermes_cli.plugin_events")
    fake_events.broadcast_plugin_event = lambda pid, ev, p: broadcast_calls.append((pid, ev, p))  # type: ignore[attr-defined]
    fake_cli.config = fake_cfg  # type: ignore[attr-defined]
    fake_cli.plugin_events = fake_events  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "hermes_cli", fake_cli)
    monkeypatch.setitem(sys.modules, "hermes_cli.config", fake_cfg)
    monkeypatch.setitem(sys.modules, "hermes_cli.plugin_events", fake_events)

    real_async_client = httpx.AsyncClient
    # 1. Failing verification must NOT overwrite saved credentials
    with patch(
        "x_search.client.httpx.AsyncClient",
        side_effect=lambda **kw: real_async_client(
            transport=httpx.MockTransport(lambda _r: httpx.Response(401, json={"title": "Bad"})),
            **kw,
        ),
    ):
        fail_res = await desktop_api.save_credentials(
            {"bearer_token": "bad_secret_val", "verify": True}
        )
    assert fail_res["ok"] is False
    assert fail_res["code"] == "auth_error"
    assert saved_calls == []

    # 2. Passing verification saves securely, broadcasts, and never echoes raw token
    with patch(
        "x_search.client.httpx.AsyncClient",
        side_effect=lambda **kw: real_async_client(
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(200, json={"data": [], "meta": {"total_tweet_count": 1}})
            ),
            **kw,
        ),
    ):
        ok_res = await desktop_api.save_credentials(
            {"bearer_token": "valid_secret_token_9876", "verify": True}
        )
    assert ok_res["ok"] is True
    assert ok_res["verified"] is True
    assert ok_res["masked_token"] == "vali••••9876"
    assert "valid_secret_token_9876" not in json.dumps(ok_res)
    assert saved_calls == [("X_BEARER_TOKEN", "valid_secret_token_9876")]
    assert broadcast_calls == [("x-search", "settings.changed", {"written": []})]


@pytest.mark.asyncio
async def test_logging_endpoints_update_get_and_clear() -> None:
    upd = await desktop_api.update_logging({"log_level": "DEBUG", "log_requests": True})
    assert upd == {"ok": True, "log_level": "DEBUG", "log_requests": True}

    logs = await desktop_api.get_logs(level="INFO", limit=50)
    assert logs["ok"] is True
    assert logs["log_level"] == "DEBUG"
    assert isinstance(logs["entries"], list)

    clr = await desktop_api.clear_logs()
    assert clr == {"ok": True}
    assert logging_state.get_log_entries() == []
    logging_state.apply_logging_config(log_level="INFO", log_requests=True)


@pytest.mark.asyncio
async def test_per_endpoint_rate_limits_do_not_cross_pollute() -> None:
    import httpx

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"data": [], "meta": {"result_count": 0}},
            headers={
                "x-rate-limit-limit": "180",
                "x-rate-limit-remaining": "179",
                "x-rate-limit-reset": "1800000000",
            },
        )

    real_async_client = httpx.AsyncClient
    with patch(
        "x_search.client.httpx.AsyncClient",
        side_effect=lambda **kw: real_async_client(transport=httpx.MockTransport(_handler), **kw),
    ):
        await desktop_api.run_search({"mode": "recent", "query": "isolation"})
        status = await desktop_api.get_status()

    assert status["rate_limits"]["search"]["tracked"] is True
    assert status["rate_limits"]["search_all"]["tracked"] is False
    assert status["rate_limits"]["tweets"]["tracked"] is False
    assert status["rate_limits"]["counts"]["tracked"] is False


@pytest.mark.asyncio
async def test_desktop_api_100_concurrent_calls_and_token_rotation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    import httpx

    class _SlowTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(0.005)
            return httpx.Response(
                200,
                json={"data": [], "meta": {"result_count": 0}},
            )

    real_async_client = httpx.AsyncClient

    async def _call(idx: int) -> dict[str, Any]:
        if idx % 10 == 0:
            monkeypatch.setenv("X_BEARER_TOKEN", f"async_rot_{idx}")
        return await desktop_api.run_search({"mode": "recent", "query": f"async {idx}"})

    with patch(
        "x_search.client.httpx.AsyncClient",
        side_effect=lambda **kw: real_async_client(transport=_SlowTransport(), **kw),
    ):
        results = await asyncio.gather(*(_call(i) for i in range(100)))

    assert len(results) == 100
    for r in results:
        assert r["ok"] is True, f"Concurrent desktop_api failure: {r}"


@pytest.mark.asyncio
async def test_multi_profile_rate_limit_isolation_and_shared_hermes_tools_sync(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Profile A quotas never leak to Profile B, and hermes_tools quotas appear for matching token."""
    import httpx

    def _profile_a_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"data": [], "meta": {"result_count": 0}},
            headers={
                "x-rate-limit-limit": "180",
                "x-rate-limit-remaining": "142",
                "x-rate-limit-reset": "1800000100",
            },
        )

    real_async_client = httpx.AsyncClient
    monkeypatch.setenv("X_BEARER_TOKEN", "profile_a_token_1111")
    with patch(
        "x_search.client.httpx.AsyncClient",
        side_effect=lambda **kw: real_async_client(
            transport=httpx.MockTransport(_profile_a_handler), **kw
        ),
    ):
        await desktop_api.run_search({"mode": "recent", "query": "profile a"})

    status_a = await desktop_api.get_status()
    assert status_a["rate_limits"]["search"]["tracked"] is True
    assert status_a["rate_limits"]["search"]["remaining"] == 142

    # Switch to Profile B — Profile A's quotas must not appear
    monkeypatch.setenv("X_BEARER_TOKEN", "profile_b_token_2222")
    status_b = await desktop_api.get_status()
    assert status_b["rate_limits"]["search"]["tracked"] is False
    assert status_b["rate_limits"]["search"]["remaining"] is None

    rl_b_single = await desktop_api.get_rate_limits("search")
    assert rl_b_single["ok"] is True
    assert rl_b_single["tracked"] is False
    assert rl_b_single["remaining"] is None

    rl_b_all = await desktop_api.get_rate_limits(None)
    assert rl_b_all["ok"] is True
    assert all(entry["tracked"] is False for entry in rl_b_all["rate_limits"].values())

    # Shared rate limits recorded by hermes_tools for Profile B appear in desktop_api.get_status()
    def _profile_b_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"data": [], "meta": {"result_count": 0}},
            headers={
                "x-rate-limit-limit": "180",
                "x-rate-limit-remaining": "99",
                "x-rate-limit-reset": "1800000200",
            },
        )

    with patch(
        "x_search.client.httpx.AsyncClient",
        side_effect=lambda **kw: real_async_client(
            transport=httpx.MockTransport(_profile_b_handler), **kw
        ),
    ):
        tool_out = json.loads(hermes_tools.search_recent_posts({"query": "profile b"}))
    assert tool_out["scope"] == "recent"

    status_b_after = await desktop_api.get_status()
    assert status_b_after["rate_limits"]["search"]["tracked"] is True
    assert status_b_after["rate_limits"]["search"]["remaining"] == 99

    # Switching back to Profile A still sees Profile A's original quota (142), not Profile B's (99)
    monkeypatch.setenv("X_BEARER_TOKEN", "profile_a_token_1111")
    status_a_again = await desktop_api.get_status()
    assert status_a_again["rate_limits"]["search"]["remaining"] == 142


@pytest.mark.asyncio
async def test_save_credentials_preserves_configured_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """save_credentials() calls reset_clients() without wiping configured defaults."""
    saved_calls: list[tuple[str, str]] = []
    fake_cli = types.ModuleType("hermes_cli")
    fake_cfg = types.ModuleType("hermes_cli.config")
    fake_cfg.save_env_value_secure = lambda k, v: saved_calls.append((k, v))  # type: ignore[attr-defined]
    fake_cli.config = fake_cfg  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "hermes_cli", fake_cli)
    monkeypatch.setitem(sys.modules, "hermes_cli.config", fake_cfg)

    hermes_tools.configure_defaults(default_max_results=50, default_sort_order="relevancy")
    assert hermes_tools._get_default_max_results() == 50
    assert hermes_tools._get_default_sort_order() == "relevancy"

    res = await desktop_api.save_credentials(
        {"bearer_token": "tok_preserve_defaults_9999", "verify": False}
    )
    assert res["ok"] is True
    assert res["verified"] is False
    assert saved_calls == [("X_BEARER_TOKEN", "tok_preserve_defaults_9999")]
    assert hermes_tools._get_default_max_results() == 50
    assert hermes_tools._get_default_sort_order() == "relevancy"


@pytest.mark.asyncio
async def test_save_credentials_verify_false_and_validation_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify save_credentials(verify=False), empty/whitespace token rejection, and invalid verify."""
    saved_calls: list[tuple[str, str]] = []
    fake_cli = types.ModuleType("hermes_cli")
    fake_cfg = types.ModuleType("hermes_cli.config")
    fake_cfg.save_env_value_secure = lambda k, v: saved_calls.append((k, v))  # type: ignore[attr-defined]
    fake_cli.config = fake_cfg  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "hermes_cli", fake_cli)
    monkeypatch.setitem(sys.modules, "hermes_cli.config", fake_cfg)

    bad_body = await desktop_api.save_credentials("not-a-dict")  # type: ignore[arg-type]
    assert bad_body["ok"] is False
    assert bad_body["code"] == "invalid_arguments"

    for bad_token in ("", "   ", "\t\n", None, 12345):
        err = await desktop_api.save_credentials({"bearer_token": bad_token})
        assert err["ok"] is False
        assert err["code"] == "validation_error"

    for bad_verify in ("true", "false", 1, 0, []):
        err = await desktop_api.save_credentials(
            {"bearer_token": "valid_tok_1234", "verify": bad_verify}
        )
        assert err["ok"] is False
        assert err["code"] == "invalid_arguments"

    assert saved_calls == []

    # verify=False must skip any network probe
    with patch("x_search.client.httpx.AsyncClient") as mock_http:
        ok_res = await desktop_api.save_credentials(
            {"bearer_token": "  unverified_tok_5678  ", "verify": False}
        )
    mock_http.assert_not_called()
    assert ok_res["ok"] is True
    assert ok_res["configured"] is True
    assert ok_res["verified"] is False
    assert ok_res["latency_ms"] is None
    assert ok_res["rate_limit"] is None
    assert ok_res["masked_token"] == "unve••••5678"
    assert saved_calls == [("X_BEARER_TOKEN", "unverified_tok_5678")]


@pytest.mark.asyncio
async def test_test_connection_stored_token_unconfigured_and_double_auth_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify test_connection() with stored token, missing credentials, and double-auth failure."""
    import httpx

    real_async_client = httpx.AsyncClient

    # 1. Stored token with body=None and body={}
    def _ok_counts(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"data": [], "meta": {"total_tweet_count": 3}},
            headers={"x-rate-limit-limit": "300", "x-rate-limit-remaining": "298"},
        )

    with patch(
        "x_search.client.httpx.AsyncClient",
        side_effect=lambda **kw: real_async_client(transport=httpx.MockTransport(_ok_counts), **kw),
    ):
        res_none = await desktop_api.test_connection(None)
        res_empty = await desktop_api.test_connection({})

    assert res_none["ok"] is True
    assert res_none["reachable"] is True
    assert res_none["masked_token"] == "desk••••oken"
    assert res_empty["ok"] is True
    assert res_empty["reachable"] is True
    assert res_empty["masked_token"] == "desk••••oken"

    # 2. Non-dict body
    bad_body = await desktop_api.test_connection("bad")  # type: ignore[arg-type]
    assert bad_body["ok"] is False
    assert bad_body["code"] == "invalid_arguments"

    # 3. Double-auth failure (counts -> 403, fallback search_recent -> 401)
    def _double_auth_fail(request: httpx.Request) -> httpx.Response:
        if "/tweets/counts/" in request.url.path:
            return httpx.Response(403, json={"title": "Forbidden"})
        return httpx.Response(401, json={"title": "Unauthorized"})

    with patch(
        "x_search.client.httpx.AsyncClient",
        side_effect=lambda **kw: real_async_client(
            transport=httpx.MockTransport(_double_auth_fail), **kw
        ),
    ):
        auth_err = await desktop_api.test_connection({"bearer_token": "bad_tok_0000"})
    assert auth_err["ok"] is False
    assert auth_err["code"] == "auth_error"

    # 4. Unconfigured stored token
    monkeypatch.delenv("X_BEARER_TOKEN", raising=False)
    monkeypatch.delenv("TWITTER_BEARER_TOKEN", raising=False)
    unconf = await desktop_api.test_connection(None)
    assert unconf["ok"] is False
    assert unconf["code"] == "missing_credentials"


@pytest.mark.asyncio
async def test_get_rate_limits_all_specific_and_unknown_endpoint() -> None:
    """Verify get_rate_limits(None) returns all 4 endpoints, plus specific and unknown endpoints."""
    mock_client = AsyncMock(spec=XClient)
    mock_client.bearer_token = "desktop_test_token"

    def _status_for(ep: str, fallback_to_last: bool = False) -> RateLimitStatus:
        if ep == "tweets":
            return RateLimitStatus(limit=300, remaining=250)
        return RateLimitStatus()

    mock_client.get_rate_limit_status = MagicMock(side_effect=_status_for)

    with patch("x_search.desktop_api._get_async_client", return_value=mock_client):
        all_res = await desktop_api.get_rate_limits(None)
        specific_res = await desktop_api.get_rate_limits("tweets")
        unknown_res = await desktop_api.get_rate_limits("nonexistent_endpoint")

    assert all_res["ok"] is True
    assert set(all_res["rate_limits"].keys()) == {"search", "search_all", "tweets", "counts"}
    assert all_res["rate_limits"]["tweets"]["tracked"] is True
    assert all_res["rate_limits"]["tweets"]["remaining"] == 250
    assert all_res["rate_limits"]["search"]["tracked"] is False

    assert specific_res["ok"] is True
    assert specific_res["endpoint"] == "tweets"
    assert specific_res["tracked"] is True
    assert specific_res["remaining"] == 250

    assert unknown_res["ok"] is True
    assert unknown_res["endpoint"] == "nonexistent_endpoint"
    assert unknown_res["tracked"] is False
    assert unknown_res["limit"] is None
    assert unknown_res["remaining"] is None


@pytest.mark.asyncio
async def test_update_logging_validation_and_partial_updates() -> None:
    """Verify update_logging() rejects invalid values and supports partial updates."""
    logging_state.apply_logging_config(log_level="INFO", log_requests=True)

    bad_body = await desktop_api.update_logging("bad")  # type: ignore[arg-type]
    assert bad_body["ok"] is False
    assert bad_body["code"] == "invalid_arguments"

    for bad_level in ("TRACE", "VERBOSE", "", 123):
        err = await desktop_api.update_logging({"log_level": bad_level})
        assert err["ok"] is False
        assert err["code"] == "validation_error"

    for bad_req in ("true", "false", 1, 0):
        err = await desktop_api.update_logging({"log_requests": bad_req})
        assert err["ok"] is False
        assert err["code"] == "invalid_arguments"

    # Partial update: only log_level changes, log_requests stays True
    part1 = await desktop_api.update_logging({"log_level": "warning"})
    assert part1 == {"ok": True, "log_level": "WARNING", "log_requests": True}

    # Partial update: only log_requests changes, log_level stays WARNING
    part2 = await desktop_api.update_logging({"log_requests": False})
    assert part2 == {"ok": True, "log_level": "WARNING", "log_requests": False}

    logging_state.apply_logging_config(log_level="INFO", log_requests=True)


@pytest.mark.asyncio
async def test_run_counts_bool_coercion_next_token_and_missing_query() -> None:
    """Verify run_counts() full_archive bool coercion, next_token forwarding, and missing query."""
    bad_body = await desktop_api.run_counts("bad")  # type: ignore[arg-type]
    assert bad_body["ok"] is False
    assert bad_body["code"] == "invalid_arguments"

    for bad_bool in ("true", "false", 1, 0):
        err = await desktop_api.run_counts({"query": "hermes", "full_archive": bad_bool})
        assert err["ok"] is False
        assert err["code"] == "invalid_arguments"

    for bad_query in (None, "", "   ", 123):
        err = await desktop_api.run_counts({"query": bad_query})
        assert err["ok"] is False
        assert err["code"] == "validation_error"

    mock_client = AsyncMock(spec=XClient)
    mock_client.get_counts.return_value = PostCountsResponse(
        total_count=42,
        granularity="day",
        buckets=[],
        next_token="next_tok_2",
    )

    with patch("x_search.desktop_api._get_async_client", return_value=mock_client):
        res = await desktop_api.run_counts(
            {
                "query": "hermes",
                "granularity": "day",
                "full_archive": True,
                "next_token": "page_tok_1",
            }
        )

    assert res["ok"] is True
    assert res["scope"] == "full_archive"
    assert res["next_token"] == "next_tok_2"
    mock_client.get_counts.assert_awaited_once_with(
        query="hermes",
        granularity="day",
        start_time=None,
        end_time=None,
        full_archive=True,
        next_token="page_tok_1",
    )


@pytest.mark.asyncio
async def test_run_get_post_missing_or_empty_post_id_or_url() -> None:
    """Verify run_get_post() rejects non-dict bodies and missing/empty post_id_or_url."""
    bad_body = await desktop_api.run_get_post("bad")  # type: ignore[arg-type]
    assert bad_body["ok"] is False
    assert bad_body["code"] == "invalid_arguments"

    for bad_id in (None, "", "   ", 42):
        err = await desktop_api.run_get_post({"post_id_or_url": bad_id})
        assert err["ok"] is False
        assert err["code"] == "validation_error"


@pytest.mark.asyncio
async def test_dashboard_plugin_api_route_handler_invocation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify every mounted FastAPI route handler in dashboard/plugin_api.py delegates cleanly."""
    handlers: dict[tuple[str, str], Any] = {}

    class _CapturingAPIRouter:
        def get(self, path: str) -> Any:
            def _dec(fn: Any) -> Any:
                handlers[("GET", path)] = fn
                return fn

            return _dec

        def post(self, path: str) -> Any:
            def _dec(fn: Any) -> Any:
                handlers[("POST", path)] = fn
                return fn

            return _dec

    fake_fastapi = types.ModuleType("fastapi")
    fake_fastapi.APIRouter = _CapturingAPIRouter  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "fastapi", fake_fastapi)

    api_path = REPO_ROOT / "dashboard" / "plugin_api.py"
    spec = importlib.util.spec_from_file_location("x_search_dashboard_plugin_api_invoke", api_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, mod)
    spec.loader.exec_module(mod)

    mock_status = AsyncMock(return_value={"ok": True, "route": "status"})
    mock_search = AsyncMock(return_value={"ok": True, "route": "search"})
    mock_counts = AsyncMock(return_value={"ok": True, "route": "counts"})
    mock_post = AsyncMock(return_value={"ok": True, "route": "post"})
    mock_rl = AsyncMock(return_value={"ok": True, "route": "rate-limits"})
    mock_creds = AsyncMock(return_value={"ok": True, "route": "credentials"})
    mock_test_conn = AsyncMock(return_value={"ok": True, "route": "test-connection"})
    mock_logs = AsyncMock(return_value={"ok": True, "route": "logs"})
    mock_clear_logs = AsyncMock(return_value={"ok": True, "route": "logs-clear"})
    mock_logging = AsyncMock(return_value={"ok": True, "route": "logging"})

    monkeypatch.setattr(mod, "get_status", mock_status)
    monkeypatch.setattr(mod, "run_search", mock_search)
    monkeypatch.setattr(mod, "run_counts", mock_counts)
    monkeypatch.setattr(mod, "run_get_post", mock_post)
    monkeypatch.setattr(mod, "get_rate_limits", mock_rl)
    monkeypatch.setattr(mod, "save_credentials", mock_creds)
    monkeypatch.setattr(mod, "test_connection", mock_test_conn)
    monkeypatch.setattr(mod, "get_logs", mock_logs)
    monkeypatch.setattr(mod, "clear_logs", mock_clear_logs)
    monkeypatch.setattr(mod, "update_logging", mock_logging)

    assert await handlers[("GET", "/status")]() == {"ok": True, "route": "status"}
    mock_status.assert_awaited_once_with()

    assert await handlers[("POST", "/search")](
        mod.SearchRequest(query="hermes", max_results=20)
    ) == {"ok": True, "route": "search"}
    mock_search.assert_awaited_once_with({"query": "hermes", "max_results": 20})

    assert await handlers[("POST", "/counts")](
        mod.CountsRequest(query="hermes", full_archive=True, next_token="nt1")
    ) == {"ok": True, "route": "counts"}
    mock_counts.assert_awaited_once_with(
        {"query": "hermes", "full_archive": True, "next_token": "nt1"}
    )

    assert await handlers[("POST", "/post")](mod.PostRequest(post_id_or_url="12345")) == {
        "ok": True,
        "route": "post",
    }
    mock_post.assert_awaited_once_with({"post_id_or_url": "12345"})

    assert await handlers[("GET", "/rate-limits")](endpoint="search") == {
        "ok": True,
        "route": "rate-limits",
    }
    mock_rl.assert_awaited_once_with("search")

    assert await handlers[("POST", "/credentials")](
        mod.CredentialsRequest(bearer_token="tok", verify=False)
    ) == {"ok": True, "route": "credentials"}
    mock_creds.assert_awaited_once_with({"bearer_token": "tok", "verify": False})

    assert await handlers[("POST", "/test-connection")](None) == {
        "ok": True,
        "route": "test-connection",
    }
    assert await handlers[("POST", "/test-connection")](
        mod.TestConnectionRequest(bearer_token="cand")
    ) == {"ok": True, "route": "test-connection"}
    assert mock_test_conn.await_args_list[0].args == (None,)
    assert mock_test_conn.await_args_list[1].args == ({"bearer_token": "cand"},)

    assert await handlers[("GET", "/logs")](level="WARNING", limit=25) == {
        "ok": True,
        "route": "logs",
    }
    mock_logs.assert_awaited_once_with(level="WARNING", limit=25)

    assert await handlers[("POST", "/logs/clear")]() == {"ok": True, "route": "logs-clear"}
    mock_clear_logs.assert_awaited_once_with()

    assert await handlers[("POST", "/logging")](mod.LoggingRequest(log_level="DEBUG")) == {
        "ok": True,
        "route": "logging",
    }
    mock_logging.assert_awaited_once_with({"log_level": "DEBUG"})


@pytest.mark.parametrize(
    ("bad_snippet", "expected_label"),
    [
        ("import React from 'react'\n", "default import"),
        ("import * as ReactNS from 'react'\n", "namespace import"),
        ("const hacked = eval('1 + 1')\n", "eval("),
        ("const fn = new Function('return 1')\n", "new Function"),
        ("const x = window.hermesDesktop\n", "window.hermesDesktop"),
    ],
)
def test_build_desktop_plugin_rejects_forbidden_constructs(
    tmp_path: Path,
    bad_snippet: str,
    expected_label: str,
) -> None:
    """Verify scripts/build_desktop_plugin.mjs fails when forbidden constructs appear in source."""
    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("node is not installed")

    tmp_scripts = tmp_path / "scripts"
    tmp_scripts.mkdir()
    tmp_build = tmp_scripts / "build_desktop_plugin.mjs"
    shutil.copy2(REPO_ROOT / "scripts" / "build_desktop_plugin.mjs", tmp_build)
    shutil.copytree(REPO_ROOT / "desktop-src", tmp_path / "desktop-src")

    target_module = tmp_path / "desktop-src" / "config.js"
    original = target_module.read_text(encoding="utf-8")
    target_module.write_text(f"{bad_snippet}\n{original}", encoding="utf-8")

    proc = subprocess.run(
        [node_bin, str(tmp_build), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0, f"Bundler unexpectedly accepted: {bad_snippet!r}"
    assert "Disallowed" in proc.stderr
    assert expected_label in proc.stderr


def test_desktop_plugin_replaces_gateway_restart_with_instructions() -> None:
    """Verify desktop plugin never restarts the shared gateway and fails closed on logging save."""
    bundle = (REPO_ROOT / "desktop" / "plugin.js").read_text(encoding="utf-8")
    assert "host.restartGateway" not in bundle
    assert "restartGateway" not in bundle
    assert "Restart Gateway" not in bundle
    assert "hermes gateway restart" in bundle
    assert "CopyButton" in bundle

    settings_src = (REPO_ROOT / "desktop-src" / "views" / "settings-logs-tab.js").read_text(
        encoding="utf-8"
    )
    persist_idx = settings_src.index("await persistPluginSettings(")
    rest_idx = settings_src.index("await ctx.rest('/logging'")
    assert persist_idx < rest_idx
    assert "setLogLevel(prevLevel)" in settings_src
    assert "setLogRequests(prevRequests)" in settings_src


def test_logging_state_isolated_by_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    """Activity logs, log_level, log_requests, and clear_log_entries stay isolated per profile."""
    import logging

    active_home = {"value": "/tmp/hermes-profile-alpha"}
    active_secrets = {"/tmp/hermes-profile-alpha": "alpha_tok_123456"}
    fake_agent = types.ModuleType("agent")
    fake_secret_scope = types.ModuleType("agent.secret_scope")
    fake_secret_scope.current_secret_scope_home = lambda: active_home["value"]  # type: ignore[attr-defined]
    fake_secret_scope.get_secret = (  # type: ignore[attr-defined]
        lambda name: active_secrets.get(active_home["value"]) if name == "X_BEARER_TOKEN" else None
    )
    fake_agent.secret_scope = fake_secret_scope  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "agent", fake_agent)
    monkeypatch.setitem(sys.modules, "agent.secret_scope", fake_secret_scope)

    logging_state.reset_all_state()
    logging_state.apply_logging_config(log_level="DEBUG", log_requests=True)
    logging.getLogger("x_search.test").debug("alpha debug event")
    logging_state.record_activity("INFO", "alpha search token=alpha_tok_123456")

    # Switch to Profile B with stricter level and request logging disabled
    active_home["value"] = "/tmp/hermes-profile-beta"
    logging_state.apply_logging_config(log_level="WARNING", log_requests=False)
    assert logging_state.get_log_entries() == []
    logging_state.record_activity("INFO", "beta suppressed info")
    logging_state.record_activity("WARNING", "beta warning event")

    beta_entries = logging_state.get_log_entries()
    assert len(beta_entries) == 1
    assert "beta warning event" in beta_entries[0]["message"]
    assert all("alpha" not in e["message"] for e in beta_entries)

    # Clearing Profile B must not clear Profile A
    logging_state.clear_log_entries()
    assert logging_state.get_log_entries() == []

    active_home["value"] = "/tmp/hermes-profile-alpha"
    assert logging_state.get_logging_config() == {"log_level": "DEBUG", "log_requests": True}
    alpha_entries = logging_state.get_log_entries()
    alpha_text = "\n".join(e["message"] for e in alpha_entries)
    assert "alpha debug event" in alpha_text
    assert "alpha_tok_123456" not in alpha_text
    assert "[REDACTED]" in alpha_text
    assert "beta" not in alpha_text


@pytest.mark.asyncio
async def test_save_credentials_fails_closed_when_persistence_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """save_credentials must fail closed instead of writing X_BEARER_TOKEN to os.environ."""
    monkeypatch.delenv("X_BEARER_TOKEN", raising=False)

    # 1. Missing hermes_cli.config.save_env_value_secure
    fake_cli = types.ModuleType("hermes_cli")
    fake_cfg = types.ModuleType("hermes_cli.config")
    fake_cli.config = fake_cfg  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "hermes_cli", fake_cli)
    monkeypatch.setitem(sys.modules, "hermes_cli.config", fake_cfg)

    res_missing = await desktop_api.save_credentials(
        {"bearer_token": "should_not_leak_to_env_123", "verify": False}
    )
    assert res_missing["ok"] is False
    assert res_missing["code"] == "persistence_unavailable"
    assert "X_BEARER_TOKEN" not in os.environ

    # 2. save_env_value_secure returns success=False
    fake_cfg.save_env_value_secure = lambda _k, _v: {"success": False, "error": "read-only"}  # type: ignore[attr-defined]
    res_rejected = await desktop_api.save_credentials(
        {"bearer_token": "should_not_leak_to_env_456", "verify": False}
    )
    assert res_rejected["ok"] is False
    assert res_rejected["code"] == "persistence_unavailable"
    assert "read-only" in res_rejected["error"]
    assert "X_BEARER_TOKEN" not in os.environ


def test_desktop_recent_queries_isolated_across_profiles_and_connections_a_b_a(
    tmp_path: Path,
) -> None:
    """Execute the built desktop/plugin.js runtime for A -> B -> A profile and connection switches.

    Verifies:
    - Legacy shared `recentQueries` storage key is discarded on register/mount and never read.
    - Recent searches are isolated by (connectionId, profile).
    - Switching scopes clears query/results/filters/errors and drops stale in-flight responses.
    - Roundtrip A -> B -> remote(A) -> A restores only A's searches and clearing A leaves B intact.
    """
    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("node is not installed")

    bundle_src = (REPO_ROOT / "desktop" / "plugin.js").read_text(encoding="utf-8")
    assert "STORAGE_RECENT_KEY" in bundle_src
    assert "discardLegacyRecentQueries" in bundle_src
    assert "recentQueriesStorageKey" in bundle_src

    # Strip external ESM imports from the built bundle and evaluate with a minimal deterministic
    # React + @hermes/plugin-sdk harness so we exercise the exact shipped desktop/plugin.js code.
    bundle_body = re.sub(
        r"^import\s*\{[\s\S]*?\}\s*from\s*['\"][^'\"]+['\"]\s*;?\s*$",
        "",
        bundle_src,
        flags=re.MULTILINE,
    )
    bundle_body = re.sub(r"\bexport\s+default\b", "const pluginDefault =", bundle_body)

    harness_js = tmp_path / "verify_a_b_a.mjs"
    harness_js.write_text(
        """
import assert from 'node:assert/strict'

function createAtom(initial) {
  let value = initial
  const listeners = new Set()
  return {
    get: () => value,
    set: (next) => {
      value = next
      for (const fn of listeners) fn(value)
    },
    listen: (fn) => {
      listeners.add(fn)
      return () => listeners.delete(fn)
    },
  }
}

let activationEpoch = 1
const gatewayActivationEpoch = () => activationEpoch
const $connectionId = createAtom('local')
const $profile = createAtom('alpha')
const $gatewayProfile = createAtom('alpha')

const host = {
  state: {
    connectionId: $connectionId,
    profile: $profile,
    gatewayProfile: $gatewayProfile,
  },
  notify: () => {},
  notifyError: () => {},
  navigate: () => {},
  composer: { insertText: async () => false, focus: () => {} },
  newChat: () => {},
}

const atom = createAtom
const useValue = (a) => a.get()
const haptic = () => {}
const compactNumber = (n) => String(n)
const errorPageText = () => ''
const fmtDateTime = { format: (d) => d.toISOString() }
const isSubmitEnter = () => true
const pluginSettingsHref = (id) => `/settings/${id}`
const relativeTime = () => 'now'
const useQuery = () => ({ data: null, error: null })
const useQueryClient = () => ({ invalidateQueries: async () => {}, setQueryData: () => {} })
const noop = () => null
const Badge = noop, Button = noop, Codicon = noop, CopyButton = noop, EmptyState = noop
const ErrorState = noop, Input = noop, ListRow = noop, LogView = noop, Popover = noop
const PopoverContent = noop, PopoverTrigger = noop, ScrollArea = noop, SearchField = noop
const SegmentedControl = noop, Separator = noop, Skeleton = noop, StatusDot = noop
const Tip = noop, ToggleRow = noop
const KEYBINDS_AREA = 'keybinds', PALETTE_AREA = 'palette', PANES_AREA = 'panes'
const STATUSBAR_AREAS = { right: 'status.right' }, TITLEBAR_AREAS = { right: 'title.right' }
const jsx = (type, props, key) => ({ type, props, key })
const jsxs = jsx

// Minimal deterministic React hook runtime for mounted hook verification
let hookIdx = 0
const hooks = []
const pendingEffects = []

function useState(init) {
  const idx = hookIdx++
  if (!(idx in hooks)) {
    hooks[idx] = typeof init === 'function' ? init() : init
  }
  const setState = (val) => {
    hooks[idx] = typeof val === 'function' ? val(hooks[idx]) : val
  }
  return [hooks[idx], setState]
}
function useRef(init) {
  const idx = hookIdx++
  if (!(idx in hooks)) hooks[idx] = { current: init }
  return hooks[idx]
}
function useCallback(fn) { return fn }
function useMemo(fn) { return fn() }
function useEffect(fn, deps) {
  const idx = hookIdx++
  const prev = hooks[idx]
  const changed = !prev || !deps || deps.some((d, i) => !Object.is(d, prev.deps[i]))
  if (changed) {
    hooks[idx] = { deps }
    pendingEffects.push(fn)
  }
}

"""
        + bundle_body
        + """

// 1. Pre-populate legacy shared storage key and verify register() discards it
const backing = new Map([['recentQueries', ['legacy-leaked-query']]])
const storage = {
  get: (k, def) => (backing.has(k) ? backing.get(k) : def),
  set: (k, v) => { backing.set(k, v) },
  remove: (k) => { backing.delete(k) },
}

let deferredResolve = null
const restCalls = []
const ctx = {
  storage,
  registerMany: () => {},
  registerSettingsPage: () => {},
  onDispose: () => {},
  onEvent: () => () => {},
  os: { openExternal: async () => true, writeClipboard: async () => {} },
  rest: async (path, opts) => {
    restCalls.push({ path, body: opts?.body, conn: $connectionId.get(), profile: $profile.get() })
    if (opts?.body?.query === 'alpha-inflight') {
      return await new Promise((resolve) => { deferredResolve = resolve })
    }
    return {
      ok: true,
      scope: 'recent',
      posts: [{ id: `post-${opts?.body?.query}`, text: `Result for ${opts?.body?.query}` }],
      result_count: 1,
      next_token: null,
    }
  },
}

pluginDefault.register(ctx)
assert.equal(backing.has('recentQueries'), false, 'register() must discard legacy shared key')

function renderHook() {
  hookIdx = 0
  let api = useXSearch(ctx)
  while (pendingEffects.length > 0) {
    const eff = pendingEffects.shift()
    eff()
    hookIdx = 0
    api = useXSearch(ctx)
  }
  return api
}

function switchScope(conn, prof) {
  $connectionId.set(conn)
  $profile.set(prof)
  activationEpoch += 1
  return renderHook()
}

// 2. Profile A (local::alpha): no legacy history, run distinct search A
let state = renderHook()
assert.deepEqual(state.recentQueries, [])
state.setQuery('alpha-search-1')
state.setSearchScope('full_archive')
state.setShowFilters(true)
state = renderHook()
await state.executeQuery({ kind: 'search' })
state = renderHook()
assert.deepEqual(state.recentQueries, ['alpha-search-1'])
assert.equal(state.result.posts[0].id, 'post-alpha-search-1')
assert.equal(backing.has('recentQueries'), false, 'legacy shared key must never be rewritten')
assert.deepEqual(backing.get('recentQueries:local::alpha'), ['alpha-search-1'])

// Start a slow in-flight search on Profile A, then switch to Profile B before it resolves
const inflightPromise = state.executeQuery({ kind: 'search', overrideQuery: 'alpha-inflight' })
state = renderHook()
assert.equal(state.loading, true)

// 3. Switch A -> B (local::beta): pane clears immediately & A's history is invisible
state = switchScope('local', 'beta')
assert.equal(state.query, '')
assert.equal(state.result, null)
assert.equal(state.resultKind, null)
assert.equal(state.errorMsg, null)
assert.equal(state.loading, false)
assert.equal(state.searchScope, 'recent')
assert.equal(state.showFilters, false)
assert.deepEqual(state.recentQueries, [])

// Late resolution from Profile A must NOT pollute Profile B's pane
deferredResolve({
  ok: true,
  scope: 'recent',
  posts: [{ id: 'post-alpha-inflight', text: 'Stale A result' }],
  result_count: 1,
})
await inflightPromise
state = renderHook()
assert.equal(state.result, null, 'stale Profile A response must be ignored on Profile B')
assert.deepEqual(state.recentQueries, [])

// Run distinct search on Profile B
await state.executeQuery({ kind: 'search', overrideQuery: 'beta-search-1' })
state = renderHook()
assert.deepEqual(state.recentQueries, ['beta-search-1'])
assert.equal(state.result.posts[0].id, 'post-beta-search-1')
assert.deepEqual(backing.get('recentQueries:local::beta'), ['beta-search-1'])

// 4. Switch to SAME profile name ('alpha') on a DIFFERENT connection ('homelab')
state = switchScope('homelab', 'alpha')
assert.equal(state.query, '')
assert.equal(state.result, null)
assert.deepEqual(state.recentQueries, [], 'same profile name on another connection must be isolated')
await state.executeQuery({ kind: 'search', overrideQuery: 'homelab-alpha-1' })
state = renderHook()
assert.deepEqual(state.recentQueries, ['homelab-alpha-1'])
assert.deepEqual(backing.get('recentQueries:homelab::alpha'), ['homelab-alpha-1'])

// 5. Switch back B/homelab -> A (local::alpha): pane clears and ONLY A's history returns
state = switchScope('local', 'alpha')
assert.equal(state.query, '')
assert.equal(state.result, null)
assert.equal(state.errorMsg, null)
assert.deepEqual(state.recentQueries, ['alpha-inflight', 'alpha-search-1'])

// 6. Clearing A's recent queries must not affect B or homelab::alpha
state.clearRecentQueries()
state = renderHook()
assert.deepEqual(state.recentQueries, [])
assert.equal(backing.has('recentQueries:local::alpha'), false)
assert.deepEqual(backing.get('recentQueries:local::beta'), ['beta-search-1'])
assert.deepEqual(backing.get('recentQueries:homelab::alpha'), ['homelab-alpha-1'])

// 7. Transition-frame isolation: switch to non-empty beta, then switch to gamma and search
// BEFORE useEffect flushes — gamma must NEVER inherit beta's React state
state = switchScope('local', 'beta')
assert.deepEqual(state.recentQueries, ['beta-search-1'])
$connectionId.set('local')
$profile.set('gamma')
activationEpoch += 1
hookIdx = 0
const preEffectState = useXSearch(ctx) // intentionally before flushing pendingEffects
assert.deepEqual(preEffectState.recentQueries, [])
await preEffectState.executeQuery({ kind: 'search', overrideQuery: 'gamma-early' })
assert.deepEqual(backing.get('recentQueries:local::gamma'), ['gamma-early'])
assert.equal(backing.has('recentQueries'), false)
state = renderHook()
assert.deepEqual(state.recentQueries, ['gamma-early'])

// 8. Delimiter collision safety: ('a:b', 'c') !== ('a', 'b:c')
assert.notEqual(recentQueriesStorageKey('a:b', 'c'), recentQueriesStorageKey('a', 'b:c'))

console.log('A_B_A_DESKTOP_ISOLATION_OK')
""",
        encoding="utf-8",
    )

    proc = subprocess.run(
        [node_bin, str(harness_js)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, (
        f"Node harness failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )
    assert "A_B_A_DESKTOP_ISOLATION_OK" in proc.stdout


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_token",
    [
        "cand_secret_999\rX-Evil: 1",
        "cand_secret_999\nX-Evil: 1",
        "cand_secret_999\r\n",
        "cand_secret_999\x00tail",
        "cand_secret_999\x7ftail",
        "cand_secret_999\ttail",
        "cand_secret_999 tail",
        "cand_secret_999é",
        "\r\n",
        "\t",
        "   ",
    ],
)
async def test_candidate_token_calls_reject_malformed_tokens_without_saving_or_http(
    bad_token: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    saved_calls: list[tuple[str, str]] = []
    fake_cli = types.ModuleType("hermes_cli")
    fake_cfg = types.ModuleType("hermes_cli.config")
    fake_cfg.save_env_value_secure = lambda k, v: saved_calls.append((k, v))  # type: ignore[attr-defined]
    fake_cli.config = fake_cfg  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "hermes_cli", fake_cli)
    monkeypatch.setitem(sys.modules, "hermes_cli.config", fake_cfg)

    caplog.set_level(logging.DEBUG, logger="x_search")
    logging_state.clear_log_entries()
    logging_state.apply_logging_config(log_level="DEBUG", log_requests=True)

    with patch("x_search.client.httpx.AsyncClient") as mock_http:
        save_verified = await desktop_api.save_credentials(
            {"bearer_token": bad_token, "verify": True}
        )
        save_unverified = await desktop_api.save_credentials(
            {"bearer_token": bad_token, "verify": False}
        )
        test_res = await desktop_api.test_connection({"bearer_token": bad_token})

    mock_http.assert_not_called()
    assert saved_calls == []

    for res in (save_verified, save_unverified, test_res):
        assert res["ok"] is False
        assert res["code"] == "validation_error"
        serialized = json.dumps(res)
        assert "cand_secret_999" not in serialized
        assert "X-Evil" not in serialized

    ring_text = "\n".join(e["message"] for e in logging_state.get_log_entries())
    assert "cand_secret_999" not in caplog.text
    assert "X-Evil" not in caplog.text
    assert "cand_secret_999" not in ring_text
    assert "X-Evil" not in ring_text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_scoped_token",
    [
        "scoped_secret_777\r\nX-Evil: 1",
        "scoped_secret_777\r\n",
        "scoped_secret_777\x00tail",
        "scoped_secret_777\ttail",
        "scoped_secret_777 tail",
        "scoped_secret_777é",
    ],
)
async def test_scoped_calls_reject_malformed_stored_secret_without_http_or_leak(
    bad_scoped_token: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    store = _install_secret_scope(monkeypatch, env_backed=False)
    store["X_BEARER_TOKEN"] = bad_scoped_token

    caplog.set_level(logging.DEBUG, logger="x_search")
    logging_state.clear_log_entries()
    logging_state.apply_logging_config(log_level="DEBUG", log_requests=True)

    with patch("x_search.client.httpx.AsyncClient") as mock_http:
        search_res = await desktop_api.run_search({"mode": "recent", "query": "hermes"})
        counts_res = await desktop_api.run_counts({"query": "hermes"})
        post_res = await desktop_api.run_get_post({"post_id_or_url": "1840000000000000001"})
        conn_none = await desktop_api.test_connection(None)
        conn_empty = await desktop_api.test_connection({})
        rl_res = await desktop_api.get_rate_limits("search")
        status_res = await desktop_api.get_status()

    mock_http.assert_not_called()

    for res in (search_res, counts_res, post_res, conn_none, conn_empty, rl_res):
        assert res["ok"] is False
        assert res["code"] == "invalid_credentials"
        serialized = json.dumps(res)
        assert "scoped_secret_777" not in serialized
        assert "X-Evil" not in serialized

    assert status_res["ok"] is True
    assert status_res["masked_token"] == "••••••••"
    assert "scoped_secret_777" not in json.dumps(status_res)

    ring_text = "\n".join(e["message"] for e in logging_state.get_log_entries())
    assert "scoped_secret_777" not in caplog.text
    assert "X-Evil" not in caplog.text
    assert "scoped_secret_777" not in ring_text
    assert "X-Evil" not in ring_text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "exc_cls",
    [
        "LocalProtocolError",
        "ProtocolError",
        "RequestError",
    ],
)
async def test_desktop_api_transport_error_never_leaks_header_or_token(
    exc_cls: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    import httpx

    raw_leaking_msg = "Illegal header value b'Bearer secret_tok_123\\r\\n'"
    error_type = getattr(httpx, exc_cls)

    def _boom_handler(request: httpx.Request) -> httpx.Response:
        raise error_type(raw_leaking_msg, request=request)

    caplog.set_level(logging.DEBUG, logger="x_search")
    logging_state.clear_log_entries()
    logging_state.apply_logging_config(log_level="DEBUG", log_requests=True)

    real_async_client = httpx.AsyncClient
    with (
        patch.object(XClient, "_calculate_backoff", return_value=0.0),
        patch(
            "x_search.client.httpx.AsyncClient",
            side_effect=lambda **kw: real_async_client(
                transport=httpx.MockTransport(_boom_handler), **kw
            ),
        ),
    ):
        cand_res = await desktop_api.test_connection({"bearer_token": "valid_cand_tok_123"})
        scoped_res = await desktop_api.run_search({"mode": "recent", "query": "hermes"})

    for res in (cand_res, scoped_res):
        assert res["ok"] is False
        assert res["code"] == "api_error"
        assert exc_cls in res["error"]
        serialized = json.dumps(res)
        assert "secret_tok_123" not in serialized
        assert "Illegal header value" not in serialized
        assert "Bearer secret" not in serialized

    ring_text = "\n".join(e["message"] for e in logging_state.get_log_entries())
    assert "secret_tok_123" not in caplog.text
    assert "Illegal header value" not in caplog.text
    assert "secret_tok_123" not in ring_text
    assert "Illegal header value" not in ring_text


@pytest.mark.asyncio
async def test_save_credentials_unexpected_persistence_error_never_leaks_candidate_token(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    fake_cli = types.ModuleType("hermes_cli")
    fake_cfg = types.ModuleType("hermes_cli.config")

    def _boom_save(_k: str, v: str) -> None:
        raise RuntimeError(f"write failed for value={v}")

    fake_cfg.save_env_value_secure = _boom_save  # type: ignore[attr-defined]
    fake_cli.config = fake_cfg  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "hermes_cli", fake_cli)
    monkeypatch.setitem(sys.modules, "hermes_cli.config", fake_cfg)

    caplog.set_level(logging.DEBUG, logger="x_search")
    logging_state.clear_log_entries()
    logging_state.apply_logging_config(log_level="DEBUG", log_requests=True)

    res = await desktop_api.save_credentials(
        {"bearer_token": "brand_new_candidate_secret_999", "verify": False}
    )
    assert res["ok"] is False
    assert res["code"] == "unexpected_error"
    assert "brand_new_candidate_secret_999" not in json.dumps(res)
    assert "brand_new_candidate_secret_999" not in caplog.text
    ring_text = "\n".join(e["message"] for e in logging_state.get_log_entries())
    assert "brand_new_candidate_secret_999" not in ring_text
