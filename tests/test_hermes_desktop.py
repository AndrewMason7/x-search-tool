"""Unit and contract tests for Hermes Desktop Plugin SDK support."""

from __future__ import annotations

import importlib.util
import json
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

from x_search import desktop_api, logging_state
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


@pytest.fixture(autouse=True)
async def _reset_desktop(monkeypatch: pytest.MonkeyPatch) -> Any:
    await desktop_api.reset_desktop_client()
    monkeypatch.setenv("X_BEARER_TOKEN", "desktop_test_token")
    yield
    await desktop_api.reset_desktop_client()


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
    """Verify dashboard/plugin_api.py registers all 5 expected routes on FastAPI APIRouter."""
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
    assert "LogView" in source
    assert "Switch" in source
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
    css_candidates = list(
        Path("/Users/andrew/.hermes/hermes-agent/apps/desktop/dist-webapp/assets").glob(
            "main-*.css"
        )
    )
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
