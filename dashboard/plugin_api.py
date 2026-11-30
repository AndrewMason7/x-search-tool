"""FastAPI router mounted under /api/plugins/x-search/ for Hermes Desktop."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter

_SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if _SRC_DIR.is_dir() and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from x_search.desktop_api import (  # noqa: E402
    clear_logs,
    get_logs,
    get_rate_limits,
    get_status,
    run_counts,
    run_get_post,
    run_search,
    save_credentials,
    test_connection,
    update_logging,
)

router = APIRouter()


@router.get("/status")
async def status_route() -> dict[str, Any]:
    return await get_status()


@router.post("/search")
async def search_route(body: dict[str, Any]) -> dict[str, Any]:
    return await run_search(body)


@router.post("/counts")
async def counts_route(body: dict[str, Any]) -> dict[str, Any]:
    return await run_counts(body)


@router.post("/post")
async def post_route(body: dict[str, Any]) -> dict[str, Any]:
    return await run_get_post(body)


@router.get("/rate-limits")
async def rate_limits_route(endpoint: str | None = None) -> dict[str, Any]:
    return await get_rate_limits(endpoint)


@router.post("/credentials")
async def credentials_route(body: dict[str, Any]) -> dict[str, Any]:
    return await save_credentials(body)


@router.post("/test-connection")
async def test_connection_route(body: dict[str, Any] | None = None) -> dict[str, Any]:
    return await test_connection(body)


@router.get("/logs")
async def logs_route(level: str | None = None, limit: int = 100) -> dict[str, Any]:
    return await get_logs(level=level, limit=limit)


@router.post("/logs/clear")
async def clear_logs_route() -> dict[str, Any]:
    return await clear_logs()


@router.post("/logging")
async def logging_route(body: dict[str, Any]) -> dict[str, Any]:
    return await update_logging(body)
