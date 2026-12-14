"""
SceneryX - Local API request guard (v2.0.3 security hardening).

Pure, dependency-free policy used by flight_remote_server.RemoteApiHandler to decide whether
a request reaching the local REST server (loopback only) may be served.

Threat model: the server listens on 127.0.0.1 / ::1, but any web page open in the user's
browser can still send requests to it. Browsers always label such requests with an `Origin`
and/or `Sec-Fetch-Site` header, and DNS rebinding changes the `Host` header. The in-game
panel and the Python side do not need a secret; the desktop window proves itself with a
per-process random token (header `X-SceneryX-Token`).

Policy (evaluate_request):
  1. `Host` must be a loopback name (blocks DNS rebinding and LAN access by name).
  2. A valid token authorises everything.
  3. DESTRUCTIVE routes (logbook reset/delete, dispatch discard) always require the token.
  4. MUTATING routes (POST/DELETE, plus the GET routes that change state) are refused when the
     request comes from a foreign web page (foreign/`null` Origin, or `Sec-Fetch-Site: cross-site`).
  5. READ routes are refused for foreign web pages too (a `null` Origin is tolerated),
     except static assets (badges, logos, panel files).

Set the environment variable SCENERYX_LOCAL_API_RELAXED=1 to skip rules 2-5 (support escape hatch);
the Host rule always applies.
"""

from __future__ import annotations

import hmac
import os
import secrets
from typing import Mapping, Optional, Tuple
from urllib.parse import urlsplit

TOKEN_HEADER = "X-SceneryX-Token"

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

# Routes (after stripping an optional leading "/api") that wipe user data, for any HTTP method.
DESTRUCTIVE_PATHS = frozenset({
    "/pilot_hub/reset_logbook",
    "/dispatch/persistence/clear",
    "/dispatch/discard",
    "/rotation/discard_hold",
})

# GET routes that change state (kept as GET for backward compatibility with the in-game panel).
MUTATING_GET_PATHS = frozenset({
    "/smart_lod/set_lod",
    "/smart_lod/reset_override",
    "/smart_lod/reset_to_profile",
    "/smart_lod/toggle",
    "/smart_lod/cloud_recovery",
    "/dispatch/sync_sim_clock",
    "/dispatch/ready_now",
    "/rotation/ready_now",
    "/dispatch/pause",
    "/rotation/pause",
    "/dispatch/hold",
    "/dispatch/resume",
    "/rotation/resume",
    "/rotation/reposition_saved_stand",
    "/dispatch/set_sim_clock",
    "/dispatch/generate_leg_ofp",
    "/dispatch/next_leg_ofp",
})

# Static, non-sensitive resources loaded by <img>/<script> tags (no way to attach a token).
STATIC_PREFIXES = (
    "/assets/badges/",
    "/api/pilot_hub/badge_asset/",
    "/api/airline_logo/",
    "/airline_logo/",
    "/panel",
    "/preview",
    "/in_game_panel/",
)
STATIC_EXACT = frozenset({"/status", "/api/status"})

_LOCAL_API_TOKEN = secrets.token_urlsafe(32)


def get_local_api_token() -> str:
    """Per-process secret handed to the desktop window through the pywebview bridge."""
    return _LOCAL_API_TOKEN


def is_relaxed() -> bool:
    return str(os.environ.get("SCENERYX_LOCAL_API_RELAXED", "")).strip().lower() in ("1", "true", "yes")


def host_is_loopback(host_header: Optional[str]) -> bool:
    """True when the Host header is absent (HTTP/1.0 client) or names a loopback address."""
    if host_header is None:
        return True
    raw = str(host_header).strip()
    if not raw:
        return True
    try:
        hostname = urlsplit("//" + raw).hostname
    except ValueError:
        return False
    return (hostname or "").lower() in LOOPBACK_HOSTS


def is_allowed_origin(origin: Optional[str]) -> bool:
    """Origins of our own pages: loopback http(s) pages and the MSFS Coherent GT scheme."""
    if not origin:
        return False
    low = str(origin).strip().lower()
    if low.startswith("coui:") or low.startswith("coherent:"):
        return True
    try:
        parts = urlsplit(low)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and (parts.hostname or "") in LOOPBACK_HOSTS


def normalize_path(path: str) -> str:
    p = str(path or "").split("?", 1)[0].rstrip("/") or "/"
    if p.startswith("/api/") or p == "/api":
        p = p[4:] or "/"
    return p


def token_is_valid(supplied: Optional[str]) -> bool:
    if not supplied:
        return False
    return hmac.compare_digest(str(supplied).encode("utf-8"), _LOCAL_API_TOKEN.encode("utf-8"))


def _get(headers: Mapping[str, str], name: str) -> Optional[str]:
    try:
        val = headers.get(name)
    except Exception:
        val = None
    if val is None:
        try:
            val = headers.get(name.lower())
        except Exception:
            val = None
    return val


def evaluate_request(method: str, raw_path: str, headers: Mapping[str, str]) -> Tuple[bool, str]:
    """Returns (allowed, reason). `reason` is a short machine-readable tag when denied."""
    method_u = str(method or "GET").upper()

    if not host_is_loopback(_get(headers, "Host")):
        return False, "bad_host"
    if method_u == "OPTIONS":
        return True, "preflight"
    if is_relaxed():
        return True, "relaxed"
    if token_is_valid(_get(headers, TOKEN_HEADER)):
        return True, "token"

    full_path = str(raw_path or "").split("?", 1)[0]
    norm = normalize_path(raw_path)

    is_static = (
        method_u in ("GET", "HEAD")
        and (full_path in STATIC_EXACT or any(full_path.startswith(pfx) for pfx in STATIC_PREFIXES))
    )
    if is_static:
        return True, "static"

    if method_u == "DELETE" or norm in DESTRUCTIVE_PATHS:
        return False, "token_required"

    origin = _get(headers, "Origin")
    sec_fetch_site = str(_get(headers, "Sec-Fetch-Site") or "").strip().lower()
    mutating = method_u in ("POST", "PUT", "PATCH") or (method_u == "GET" and norm in MUTATING_GET_PATHS)

    if mutating:
        if origin is not None and not is_allowed_origin(origin):
            return False, "foreign_origin"
        if origin is None and sec_fetch_site in ("cross-site", "same-site"):
            return False, "cross_site"
        return True, "ok"

    # Read-only route
    if origin is not None and origin.strip().lower() != "null" and not is_allowed_origin(origin):
        return False, "foreign_origin"
    if origin is None and sec_fetch_site == "cross-site":
        return False, "cross_site"
    return True, "ok"


def cors_allow_origin(origin: Optional[str]) -> str:
    """Value for Access-Control-Allow-Origin: echo the caller's Origin (checked per request), else '*'."""
    if origin:
        return str(origin)
    return "*"
