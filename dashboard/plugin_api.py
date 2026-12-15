"""FastAPI router mounted under /api/plugins/x-search/ for Hermes Desktop."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

try:
    from fastapi import Query
except ImportError:  # pragma: no cover - minimal stub in unit tests

    def Query(default: Any = None, **_kwargs: Any) -> Any:  # type: ignore[no-redef]
        return default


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


class _BasePluginRequest(BaseModel):
    model_config = ConfigDict(extra="allow", arbitrary_types_allowed=True)


class SearchRequest(_BasePluginRequest):
    query: Any = None
    mode: Any = None
    max_results: Any = None
    sort_order: Any = None
    next_token: Any = None
    start_time: Any = None
    end_time: Any = None


class CountsRequest(_BasePluginRequest):
    query: Any = None
    granularity: Any = None
    start_time: Any = None
    end_time: Any = None
    full_archive: Any = None
    next_token: Any = None


class PostRequest(_BasePluginRequest):
    post_id_or_url: Any = None


class CredentialsRequest(_BasePluginRequest):
    bearer_token: Any = None
    verify: Any = None


class TestConnectionRequest(_BasePluginRequest):
    bearer_token: Any = None


class LoggingRequest(_BasePluginRequest):
    log_level: Any = None
    log_requests: Any = None


@router.get("/status")
async def status_route() -> dict[str, Any]:
    return await get_status()


@router.post("/search")
async def search_route(body: SearchRequest) -> dict[str, Any]:
    return await run_search(body.model_dump(exclude_unset=True))


@router.post("/counts")
async def counts_route(body: CountsRequest) -> dict[str, Any]:
    return await run_counts(body.model_dump(exclude_unset=True))


@router.post("/post")
async def post_route(body: PostRequest) -> dict[str, Any]:
    return await run_get_post(body.model_dump(exclude_unset=True))


@router.get("/rate-limits")
async def rate_limits_route(endpoint: str | None = None) -> dict[str, Any]:
    return await get_rate_limits(endpoint)


@router.post("/credentials")
async def credentials_route(body: CredentialsRequest) -> dict[str, Any]:
    return await save_credentials(body.model_dump(exclude_unset=True))


@router.post("/test-connection")
async def test_connection_route(
    body: TestConnectionRequest | None = None,
) -> dict[str, Any]:
    return await test_connection(body.model_dump(exclude_unset=True) if body is not None else None)


@router.get("/logs")
async def logs_route(
    level: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
) -> dict[str, Any]:
    return await get_logs(level=level, limit=limit)


@router.post("/logs/clear")
async def clear_logs_route() -> dict[str, Any]:
    return await clear_logs()


@router.post("/logging")
async def logging_route(body: LoggingRequest) -> dict[str, Any]:
    return await update_logging(body.model_dump(exclude_unset=True))
