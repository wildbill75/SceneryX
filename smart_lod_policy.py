"""
Smart LOD safety policy: may SceneryX write TLOD / OLOD into this MSFS executable's memory?

Smart LOD writes at addresses found by reverse engineering, so every MSFS update can move them.
Besides the plausibility check in flight_memory_engine, this policy lets the publisher switch the
feature off remotely, per simulator and per MSFS version, through the release manifest
(version.json on Updates/patches), without shipping a new SceneryX build:

    "smart_lod": {
        "disabled": false,                      # true = off for everybody
        "2024": {"allowed": ["1.5.12.0"],       # optional whitelist: only these versions
                 "blocked": ["1.6.3.0"]},       # optional blocklist
        "2020": {"blocked": []}
    }

No policy (offline, older manifest) = previous behaviour: the plausibility check alone decides.
Pure functions: tested in tests/test_smart_lod_policy.py.
"""

from __future__ import annotations

import threading
from typing import Any, Dict, Optional, Tuple

_LOCK = threading.Lock()
_POLICY: Dict[str, Any] = {}


def set_remote_policy(manifest: Any) -> None:
    """Stores the `smart_lod` block of the release manifest (ignored if malformed)."""
    block = manifest.get("smart_lod") if isinstance(manifest, dict) else None
    with _LOCK:
        _POLICY.clear()
        if isinstance(block, dict):
            _POLICY.update(block)


def get_remote_policy() -> Dict[str, Any]:
    with _LOCK:
        return dict(_POLICY)


def _norm(v: Any) -> str:
    return ".".join(str(int(p)) for p in str(v).strip().split(".") if p.strip().isdigit())


def decide(sim_key: str, exe_version: Optional[str], policy: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    """
    Returns (writes_allowed, reason). `sim_key` is "2020" or "2024"; `exe_version` like "1.5.12.0"
    or None when Windows does not let us read it.
    """
    pol = get_remote_policy() if policy is None else policy
    if not pol:
        return True, ""
    if pol.get("disabled") is True:
        return False, "Smart LOD is temporarily disabled by SceneryX for all MSFS versions."
    sim = pol.get(str(sim_key)) or {}
    if not isinstance(sim, dict):
        return True, ""
    ver = _norm(exe_version) if exe_version else ""
    blocked = {_norm(v) for v in (sim.get("blocked") or [])}
    allowed = {_norm(v) for v in (sim.get("allowed") or [])}
    label = f"MSFS {sim_key} {exe_version}" if exe_version else f"this MSFS {sim_key} version"
    if ver and ver in blocked:
        return False, f"Smart LOD is not available on {label} yet (read-only until SceneryX supports it)."
    if allowed:
        if not ver:
            return False, f"Smart LOD could not read the MSFS {sim_key} version, so it stays read-only."
        if ver not in allowed:
            return False, f"Smart LOD is not validated on {label} yet (read-only until SceneryX supports it)."
    return True, ""
