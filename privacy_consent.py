"""
SceneryX privacy consent (GDPR): nothing leaves the PC for the leaderboard or crash reports unless
the user explicitly opted in.

Choices live in %APPDATA%\\SceneryX\\settings.json:
    leaderboard_sharing       bool  share career stats on the global leaderboard (Supabase)
    auto_send_crash_reports   bool  send crash reports automatically to support
    privacy_consent_version   int   version of the consent screen the user answered

A choice only counts when ``privacy_consent_version`` >= CONSENT_VERSION: values written by older
versions (which defaulted to True without asking) are ignored until the user answers the consent
screen. Read straight from disk with no heavy import, so the local server, the bug reporter and the
tests can all use it.

SCENERYX_OFFLINE=1 in the environment blocks every opt-in network send (tests, offline debugging).
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict

CONSENT_VERSION = 1
CONSENT_KEYS = ("leaderboard_sharing", "auto_send_crash_reports")


def _settings_path() -> str:
    appdata = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, "SceneryX", "settings.json")


def _load_settings() -> Dict[str, Any]:
    path = _settings_path()
    for candidate in (path, path + ".bak"):
        try:
            with open(candidate, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            continue
    return {}


def network_sends_blocked() -> bool:
    return str(os.environ.get("SCENERYX_OFFLINE", "")).strip().lower() in ("1", "true", "yes")


def has_answered(settings: Dict[str, Any] = None) -> bool:
    st = _load_settings() if settings is None else settings
    try:
        return int(st.get("privacy_consent_version") or 0) >= CONSENT_VERSION
    except (TypeError, ValueError):
        return False


def is_allowed(key: str, settings: Dict[str, Any] = None) -> bool:
    """True only if the user explicitly opted in to `key` on the current consent screen."""
    if network_sends_blocked():
        return False
    st = _load_settings() if settings is None else settings
    return has_answered(st) and st.get(key) is True


def leaderboard_allowed(settings: Dict[str, Any] = None) -> bool:
    return is_allowed("leaderboard_sharing", settings)


def crash_reports_allowed(settings: Dict[str, Any] = None) -> bool:
    return is_allowed("auto_send_crash_reports", settings)


def summary(settings: Dict[str, Any] = None) -> Dict[str, Any]:
    """State for the UI: what was answered and the effective choices (False when unanswered)."""
    st = _load_settings() if settings is None else settings
    answered = has_answered(st)
    return {
        "answered": answered,
        "consent_version": CONSENT_VERSION,
        "leaderboard_sharing": answered and st.get("leaderboard_sharing") is True,
        "auto_send_crash_reports": answered and st.get("auto_send_crash_reports") is True,
        "network_sends_blocked": network_sends_blocked(),
    }


def consent_settings_patch(leaderboard_sharing: bool, auto_send_crash_reports: bool) -> Dict[str, Any]:
    """The settings.json keys to save when the user answers the consent screen or changes a toggle."""
    return {
        "leaderboard_sharing": bool(leaderboard_sharing),
        "auto_send_crash_reports": bool(auto_send_crash_reports),
        "privacy_consent_version": CONSENT_VERSION,
    }
