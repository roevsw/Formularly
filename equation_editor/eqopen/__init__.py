"""Opening Formularly equation objects on every desktop and web host.

The package generates the per-system registration artifacts, signs and
verifies ``formularly://`` open tokens, elects a single running instance over
named pipes or Unix sockets, and exposes the local HTTP endpoints that load an
equation into the editor panel or a separate window.
"""
from __future__ import annotations

__version__ = "0.4.1.0"

from .links import (  # noqa: F401
    ALT_TEXT_PREFIX,
    MARKER_PREFIX,
    SCHEME,
    OpenLink,
    alt_text,
    build_id_link,
    build_protocol_url,
    build_web_url,
    extract_equation_ids,
    extract_links,
    marker,
    parse_link,
    parse_token_or_link,
)
from .settings import OpenSettings, SettingsError, SettingsStore, config_dir, runtime_dir  # noqa: F401
from .tokens import OpenToken, TokenCodec, TokenError, load_or_create_key  # noqa: F401

__all__ = [
    "__version__", "SCHEME", "OpenLink", "OpenToken", "OpenSettings",
    "SettingsStore", "SettingsError", "TokenCodec", "TokenError",
    "load_or_create_key", "config_dir", "runtime_dir",
    "parse_link", "parse_token_or_link", "build_protocol_url", "build_web_url",
    "build_id_link", "alt_text", "marker", "extract_equation_ids", "extract_links",
    "ALT_TEXT_PREFIX", "MARKER_PREFIX",
]
