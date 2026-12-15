"""Hermes Agent directory-plugin entry point for x-search-tool."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_PLUGIN_ROOT = Path(__file__).resolve().parent
_SRC_DIR = _PLUGIN_ROOT / "src"
if _SRC_DIR.is_dir() and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from x_search.hermes_plugin import register as _register  # noqa: E402


def register(ctx: Any) -> None:
    """Called by Hermes Agent when loading x-search as a directory plugin."""
    _register(ctx, plugin_dir=_PLUGIN_ROOT)
