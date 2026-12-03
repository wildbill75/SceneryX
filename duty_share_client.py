"""
SceneryX 2.0 — Duty Card Export & Zero-Account Opt-In Community Client
======================================================================
Strictly isolated module (Mini-Batch 12F):
  - Step A: Native Duty Card PNG validation, atomic save to Downloads/SceneryX,
            and Windows CF_DIB clipboard copy (PyWebView-safe, zero console flash).
  - Step B: Opt-in community profile (%APPDATA%\\SceneryX\\community_profile.json),
            HMAC-SHA256 integrity-signed compact submissions, offline local outbox,
            and seamless LOCAL_PREVIEW personal benchmark fallback.

ZERO side effects on OOOI, FOQA scoring, hangar scanner, dispatch, or VR panel.
Default community opt-in is strictly False (0 outbound network calls until opted in).
"""

from __future__ import annotations

import base64
import ctypes
import io
import os
import re
import subprocess
from typing import Any, Dict, Optional, Tuple

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_DUTY_CARD_PNG_BYTES = 12 * 1024 * 1024  # 12 MB safety cap


def decode_and_validate_png_base64(png_base64: str) -> bytes:
    """Decodes a base64 PNG data URL (or raw base64) and validates the 8-byte PNG header."""
    raw_str = str(png_base64 or "").strip()
    if not raw_str:
        raise ValueError("Empty PNG payload")
    if raw_str.startswith("data:"):
        comma_idx = raw_str.find(",")
        if comma_idx < 0:
            raise ValueError("Malformed data URL")
        raw_str = raw_str[comma_idx + 1:].strip()
    try:
        raw_bytes = base64.b64decode(raw_str, validate=True)
    except Exception:
        # Tolerate whitespace/newlines inside base64 payload
        cleaned = re.sub(r"\s+", "", raw_str)
        raw_bytes = base64.b64decode(cleaned)
    if len(raw_bytes) < 64:
        raise ValueError("PNG payload too small")
    if len(raw_bytes) > MAX_DUTY_CARD_PNG_BYTES:
        raise ValueError("PNG payload exceeds size limit")
    if not raw_bytes.startswith(PNG_MAGIC):
        raise ValueError("Invalid PNG signature")
    return raw_bytes


def _sanitize_png_filename(filename_hint: str) -> str:
    base = os.path.basename(str(filename_hint or "").strip())
    if base.lower().endswith(".png"):
        base = base[:-4]
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._-")
    if not clean:
        clean = "SceneryX_Duty_Card"
    if len(clean) > 96:
        clean = clean[:96].rstrip("._-")
    return f"{clean}.png"


def get_default_duty_cards_dir() -> str:
    downloads_dir = os.path.join(os.path.expanduser("~"), "Downloads", "SceneryX")
    return downloads_dir


def save_duty_card_png(
    png_base64: str,
    filename_hint: str = "",
    target_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Validates and writes a Duty Card PNG atomically to Downloads/SceneryX (or target_dir)."""
    raw_bytes = decode_and_validate_png_base64(png_base64)
    out_dir = os.path.abspath(target_dir) if target_dir else get_default_duty_cards_dir()
    os.makedirs(out_dir, exist_ok=True)

    fname = _sanitize_png_filename(filename_hint)
    out_path = os.path.join(out_dir, fname)

    # Atomic write via temporary file
    tmp_path = out_path + ".tmp"
    with open(tmp_path, "wb") as f:
        f.write(raw_bytes)
    os.replace(tmp_path, out_path)

    return {
        "status": "ok",
        "path": out_path,
        "directory": out_dir,
        "filename": fname,
        "bytes": len(raw_bytes),
    }


def _set_windows_clipboard_dib(dib_bytes: bytes) -> bool:
    """Places CF_DIB bytes directly onto the Windows clipboard (in-process, zero console flash)."""
    try:
        import win32clipboard  # type: ignore

        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32clipboard.CF_DIB, dib_bytes)
        finally:
            win32clipboard.CloseClipboard()
        return True
    except Exception:
        pass

    # Pure ctypes fallback (requires zero pywin32 dependency)
    if os.name != "nt":
        return False
    CF_DIB = 8
    GMEM_MOVEABLE = 0x0002
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p

    if not user32.OpenClipboard(None):
        return False
    h_mem = None
    try:
        user32.EmptyClipboard()
        size = len(dib_bytes)
        h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
        if not h_mem:
            return False
        ptr = kernel32.GlobalLock(h_mem)
        if not ptr:
            kernel32.GlobalFree(h_mem)
            h_mem = None
            return False
        try:
            ctypes.memmove(ptr, dib_bytes, size)
        finally:
            kernel32.GlobalUnlock(h_mem)
        if not user32.SetClipboardData(CF_DIB, h_mem):
            kernel32.GlobalFree(h_mem)
            h_mem = None
            return False
        # Ownership of h_mem transferred to Windows clipboard
        h_mem = None
        return True
    finally:
        user32.CloseClipboard()


def copy_duty_card_png_to_clipboard(png_base64: str) -> Dict[str, Any]:
    """Converts a validated Duty Card PNG to Windows CF_DIB and copies it directly to clipboard."""
    raw_bytes = decode_and_validate_png_base64(png_base64)
    from PIL import Image  # Already bundled via --collect-all=PIL

    with Image.open(io.BytesIO(raw_bytes)) as img:
        rgb_img = img.convert("RGB")
        bmp_buf = io.BytesIO()
        rgb_img.save(bmp_buf, format="BMP")
        dib_bytes = bmp_buf.getvalue()[14:]  # Strip 14-byte BITMAPFILEHEADER -> pure CF_DIB

    ok = _set_windows_clipboard_dib(dib_bytes)
    if not ok:
        return {"status": "error", "copied": False, "message": "Unable to open Windows clipboard"}
    return {"status": "ok", "copied": True, "bytes": len(raw_bytes)}


def reveal_duty_card_file(file_path: str) -> Dict[str, Any]:
    """Opens Windows Explorer selecting the saved Duty Card PNG."""
    p = os.path.abspath(str(file_path or "").strip())
    if not p or not os.path.isfile(p):
        return {"status": "error", "opened": False, "message": "File not found"}
    try:
        if os.name == "nt":
            subprocess.Popen(["explorer", "/select,", p])
            return {"status": "ok", "opened": True, "path": p}
        return {"status": "error", "opened": False, "message": "Unsupported OS"}
    except Exception as e:
        return {"status": "error", "opened": False, "message": str(e)}


# ============================================================================
# STEP B — ZERO-ACCOUNT OPT-IN WEEKLY LEADERBOARD & COMMUNITY PROFILE CLIENT
# ============================================================================
import hashlib
import hmac
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from typing import List

DEFAULT_LEADERBOARD_API_URL = ""
APP_VERSION_COMMUNITY = "2.0.0"
_COMMUNITY_LOCK = threading.RLock()
_LEADERBOARD_CACHE_TTL_SEC = 60.0
_LEADERBOARD_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}


def invalidate_leaderboard_cache() -> None:
    """Immediately clears in-memory weekly leaderboard cache (called on Gate IN / logbook mutations)."""
    with _COMMUNITY_LOCK:
        _LEADERBOARD_CACHE.clear()

# HMAC signing key for tamper-evident client integrity hashes (filters casual curl spoofing)
_SCX_INTEGRITY_KEY = b"SceneryX::PRO::2.0::FOQA::CommunityIntegrity::v1"

# Minimal lightweight profanity / reserved tokens filter for public handles
_BLOCKED_HANDLE_TOKENS = frozenset({
    "admin", "moderator", "sceneryx_official", "fuck", "shit", "cunt", "nigger", "faggot", "nazi", "hitler"
})


def _get_sceneryx_appdata_dir() -> str:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, "SceneryX")


def get_community_profile_path(profile_path: Optional[str] = None) -> str:
    if profile_path:
        return os.path.abspath(profile_path)
    return os.path.join(_get_sceneryx_appdata_dir(), "community_profile.json")


def get_community_outbox_path(outbox_path: Optional[str] = None) -> str:
    if outbox_path:
        return os.path.abspath(outbox_path)
    return os.path.join(_get_sceneryx_appdata_dir(), "community_outbox.json")


def get_current_iso_week(now_utc: Optional[datetime] = None) -> str:
    dt = now_utc if isinstance(now_utc, datetime) else datetime.now(timezone.utc)
    iso_y, iso_w, _ = dt.isocalendar()
    return f"{iso_y:04d}-W{iso_w:02d}"


def sanitize_pilot_handle(raw_handle: Any) -> str:
    """
    Sanitizes a public pilot handle:
      - Trims whitespace, collapses spaces into '_'
      - Strips non-alphanumeric chars (keeps A-Z, a-z, 0-9, '_', '-')
      - Enforces length bounds [3..20] (returns '' if < 3 chars after cleanup)
      - Rejects basic profanity / reserved admin tokens
    """
    s = str(raw_handle or "").strip()
    if not s:
        return ""
    s = re.sub(r"\s+", "_", s)
    s = re.sub(r"[^A-Za-z0-9_-]", "", s)
    s = re.sub(r"[_-]{2,}", "_", s).strip("_-")
    if len(s) > 20:
        s = s[:20].rstrip("_-")
    if len(s) < 3:
        return ""
    low = s.lower()
    for bad in _BLOCKED_HANDLE_TOKENS:
        if bad in low:
            return ""
    return s


def _sanitize_endpoint_url(raw_url: Any) -> str:
    u = str(raw_url or "").strip()
    if not u:
        return ""
    parsed = urllib.parse.urlparse(u)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return ""
    return u


def _default_community_profile() -> Dict[str, Any]:
    return {
        "opt_in_enabled": False,
        "pilot_handle": "",
        "pilot_anon_id": "",
        "leaderboard_endpoint_url": DEFAULT_LEADERBOARD_API_URL,
        "last_sync_utc": "",
        "last_sync_status": "OPTED_OUT",
    }


def load_community_profile(profile_path: Optional[str] = None) -> Dict[str, Any]:
    """Reads persistent community_profile.json safely. Strictly defaults to opt_in_enabled=False."""
    path = get_community_profile_path(profile_path)
    prof = _default_community_profile()
    with _COMMUNITY_LOCK:
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    prof["opt_in_enabled"] = bool(data.get("opt_in_enabled", False))
                    prof["pilot_handle"] = sanitize_pilot_handle(data.get("pilot_handle", ""))
                    raw_id = str(data.get("pilot_anon_id") or "").strip()
                    if raw_id.startswith("scx_u_") and len(raw_id) >= 12:
                        prof["pilot_anon_id"] = raw_id[:48]
                    prof["leaderboard_endpoint_url"] = _sanitize_endpoint_url(
                        data.get("leaderboard_endpoint_url", DEFAULT_LEADERBOARD_API_URL)
                    )
                    prof["last_sync_utc"] = str(data.get("last_sync_utc") or "")
                    prof["last_sync_status"] = str(data.get("last_sync_status") or ("READY" if prof["opt_in_enabled"] else "OPTED_OUT"))
            except Exception:
                pass
    return prof


def get_effective_leaderboard_url(profile: Optional[Dict[str, Any]] = None) -> str:
    env_url = _sanitize_endpoint_url(os.environ.get("SCENERYX_LEADERBOARD_URL", ""))
    if env_url:
        return env_url
    if isinstance(profile, dict):
        p_url = _sanitize_endpoint_url(profile.get("leaderboard_endpoint_url", ""))
        if p_url:
            return p_url
    return _sanitize_endpoint_url(DEFAULT_LEADERBOARD_API_URL)


def save_community_profile(
    updates: Dict[str, Any],
    profile_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Updates and atomically persists community_profile.json. Creates anonymous UUID once on opt-in."""
    path = get_community_profile_path(profile_path)
    upd = updates if isinstance(updates, dict) else {}
    with _COMMUNITY_LOCK:
        prof = load_community_profile(path)

        if "pilot_handle" in upd:
            raw_h = str(upd.get("pilot_handle") or "").strip()
            clean_h = sanitize_pilot_handle(raw_h)
            if raw_h and not clean_h:
                return {
                    "status": "error",
                    "error": "Handle must be 3-20 alphanumeric characters (letters, numbers, _ or -).",
                    "profile": prof,
                }
            prof["pilot_handle"] = clean_h

        if "leaderboard_endpoint_url" in upd:
            raw_u = str(upd.get("leaderboard_endpoint_url") or "").strip()
            prof["leaderboard_endpoint_url"] = _sanitize_endpoint_url(raw_u)

        if "opt_in_enabled" in upd:
            want_opt = bool(upd.get("opt_in_enabled"))
            if want_opt and not prof["pilot_handle"]:
                return {
                    "status": "error",
                    "error": "Set a valid Pilot Handle (3-20 chars) before enabling weekly board sharing.",
                    "profile": prof,
                }
            prof["opt_in_enabled"] = want_opt
            if want_opt and not prof["pilot_anon_id"]:
                prof["pilot_anon_id"] = f"scx_u_{uuid.uuid4().hex[:24]}"
            if not want_opt:
                prof["last_sync_status"] = "OPTED_OUT"
            elif prof["last_sync_status"] == "OPTED_OUT":
                prof["last_sync_status"] = "READY"

        if "last_sync_utc" in upd:
            prof["last_sync_utc"] = str(upd.get("last_sync_utc") or "")
        if "last_sync_status" in upd:
            prof["last_sync_status"] = str(upd.get("last_sync_status") or "")

        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(prof, f, indent=2, ensure_ascii=True)
        os.replace(tmp, path)
        _LEADERBOARD_CACHE.clear()

        return {
            "status": "ok",
            "profile": prof,
            "cloud_configured": bool(get_effective_leaderboard_url(prof)),
        }


def compute_submission_integrity_hash(payload: Dict[str, Any]) -> str:
    """Deterministic HMAC-SHA256 digest over canonical leaderboard submission fields."""
    fields = (
        "iso_week", "pilot_anon_id", "pilot_handle", "submission_type", "route_chain",
        "completed_legs", "planned_legs", "duty_score", "duty_grade", "airmanship_score",
        "cabin_comfort_score", "best_touchdown_fpm", "max_crosswind_kt", "aircraft_icao",
        "airline_icao", "block_minutes", "distance_nm", "app_version", "timestamp_utc",
    )
    parts = [f"{k}={'' if payload.get(k) is None else payload.get(k)}" for k in fields]
    canonical = "|".join(parts).encode("utf-8")
    return hmac.new(_SCX_INTEGRITY_KEY, canonical, hashlib.sha256).hexdigest()


def build_submission_payload(
    profile: Dict[str, Any],
    record: Dict[str, Any],
    now_utc: Optional[datetime] = None,
) -> Optional[Dict[str, Any]]:
    """
    Constructs a compact (< 1 KB), HMAC-signed submission dict for an eligible flight/rotation.
    Returns None if opted out, handle missing, sim rate exceeded, duration < 15 min, or score missing.
    """
    if not isinstance(profile, dict) or not profile.get("opt_in_enabled"):
        return None
    handle = sanitize_pilot_handle(profile.get("pilot_handle", ""))
    anon_id = str(profile.get("pilot_anon_id") or "").strip()
    if not handle or not anon_id:
        return None
    if not isinstance(record, dict):
        return None
    if bool(record.get("sim_rate_exceeded", False)):
        return None

    blk_min = int(round(float(record.get("block_minutes") or record.get("actual_block_min") or record.get("airborne_min") or 0)))
    if blk_min < 15:
        return None

    raw_score = record.get("duty_score") if record.get("duty_score") is not None else record.get("leg_score")
    if raw_score is None:
        return None
    duty_score = round(float(raw_score), 1)
    duty_grade = str(record.get("duty_grade") or record.get("leg_grade") or "").strip().upper()
    if not duty_grade:
        duty_grade = "S" if duty_score >= 95 else ("A" if duty_score >= 88 else ("B" if duty_score >= 78 else ("C" if duty_score >= 65 else "D")))

    dt = now_utc if isinstance(now_utc, datetime) else datetime.now(timezone.utc)
    iso_week = str(record.get("iso_week") or get_current_iso_week(dt))
    ts_utc = str(record.get("timestamp_utc") or dt.strftime("%Y-%m-%dT%H:%M:%SZ"))

    planned = max(1, int(record.get("planned_legs") or 1))
    completed = max(1, int(record.get("completed_legs") or 1))
    sub_type = str(record.get("submission_type") or ("ROTATION" if planned > 1 and completed >= 2 else "SINGLE_LEG")).upper()

    air_sc = round(float(record["airmanship_score"]), 1) if record.get("airmanship_score") is not None else None
    cab_sc = round(float(record["cabin_comfort_score"]), 1) if record.get("cabin_comfort_score") is not None else None
    td_fpm = round(float(record["best_touchdown_fpm"])) if record.get("best_touchdown_fpm") is not None else (
        round(float(record["touchdown_fpm"])) if record.get("touchdown_fpm") is not None else None
    )
    max_xw = round(float(record["max_crosswind_kt"]), 1) if record.get("max_crosswind_kt") is not None else None

    payload: Dict[str, Any] = {
        "iso_week": iso_week,
        "pilot_handle": handle,
        "pilot_anon_id": anon_id,
        "submission_type": sub_type,
        "route_chain": str(record.get("route_chain") or "")[:96],
        "completed_legs": completed,
        "planned_legs": planned,
        "duty_score": duty_score,
        "duty_grade": duty_grade,
        "airmanship_score": air_sc,
        "cabin_comfort_score": cab_sc,
        "best_touchdown_fpm": td_fpm,
        "max_crosswind_kt": max_xw,
        "aircraft_icao": str(record.get("aircraft_icao") or "").strip().upper()[:8],
        "airline_icao": str(record.get("airline_icao") or "").strip().upper()[:6],
        "block_minutes": blk_min,
        "distance_nm": int(round(float(record.get("distance_nm") or 0))),
        "app_version": APP_VERSION_COMMUNITY,
        "timestamp_utc": ts_utc,
    }
    payload["integrity_hash"] = compute_submission_integrity_hash(payload)
    return payload


def _append_local_outbox(payload: Dict[str, Any], sync_state: str, outbox_path: Optional[str] = None) -> int:
    path = get_community_outbox_path(outbox_path)
    with _COMMUNITY_LOCK:
        items: List[Dict[str, Any]] = []
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, list):
                    items = loaded
            except Exception:
                items = []
        dedup_key = f"{payload.get('iso_week')}|{payload.get('submission_type')}|{payload.get('route_chain')}"
        items = [x for x in items if x.get("_key") != dedup_key]
        entry = dict(payload)
        entry["_key"] = dedup_key
        entry["_queue_status"] = sync_state
        items.append(entry)
        items = items[-50:]  # Keep outbox bounded
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(items, f, indent=2, ensure_ascii=True)
        os.replace(tmp, path)
        return len(items)


def submit_duty_score(
    payload: Dict[str, Any],
    profile: Optional[Dict[str, Any]] = None,
    profile_path: Optional[str] = None,
    outbox_path: Optional[str] = None,
    timeout_sec: float = 3.0,
) -> Dict[str, Any]:
    """
    Submits a compact HMAC-signed payload to the remote leaderboard endpoint if configured.
    Strictly enforces <= 3.0s timeout and gracefully queues locally (LOCAL_ONLY / OFFLINE_QUEUED)
    with zero uncaught exceptions or UI popups.
    """
    prof = profile if isinstance(profile, dict) else load_community_profile(profile_path)
    if not prof.get("opt_in_enabled"):
        return {"status": "OPTED_OUT", "queued_local": False}

    raw_bytes = json.dumps(payload, ensure_ascii=True).encode("utf-8")
    endpoint = get_effective_leaderboard_url(prof)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if not endpoint:
        q_len = _append_local_outbox(payload, "LOCAL_ONLY", outbox_path=outbox_path)
        save_community_profile({"last_sync_utc": now_iso, "last_sync_status": "LOCAL_ONLY"}, profile_path=profile_path)
        return {
            "status": "LOCAL_ONLY",
            "queued_local": True,
            "outbox_count": q_len,
            "payload_bytes": len(raw_bytes),
            "integrity_hash": payload.get("integrity_hash", ""),
        }

    req = urllib.request.Request(
        endpoint,
        data=raw_bytes,
        headers={
            "Content-Type": "application/json",
            "User-Agent": f"SceneryX/{APP_VERSION_COMMUNITY}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=max(0.5, min(3.0, float(timeout_sec)))) as resp:
            code = getattr(resp, "status", 200)
            if 200 <= code < 300:
                save_community_profile({"last_sync_utc": now_iso, "last_sync_status": "SYNCED"}, profile_path=profile_path)
                _LEADERBOARD_CACHE.clear()
                return {
                    "status": "SYNCED",
                    "queued_local": False,
                    "http_status": code,
                    "payload_bytes": len(raw_bytes),
                }
            raise urllib.error.HTTPError(endpoint, code, f"HTTP {code}", {}, None)
    except Exception as e:
        q_len = _append_local_outbox(payload, "OFFLINE_QUEUED", outbox_path=outbox_path)
        save_community_profile({"last_sync_utc": now_iso, "last_sync_status": "OFFLINE_QUEUED"}, profile_path=profile_path)
        return {
            "status": "OFFLINE_QUEUED",
            "queued_local": True,
            "outbox_count": q_len,
            "payload_bytes": len(raw_bytes),
            "error": str(e),
        }


def maybe_enqueue_gate_in_submission_async(
    flight_entry: Dict[str, Any],
    duty_summary: Optional[Dict[str, Any]] = None,
    db_path: Optional[str] = None,
    profile_path: Optional[str] = None,
    outbox_path: Optional[str] = None,
) -> bool:
    """
    Non-blocking Gate IN hook:
      - Returns False immediately (<0.1ms, 0 threads, 0 network calls) if opted out!
      - Only spawns a daemon thread when opt_in_enabled == True AND flight/rotation is eligible.
    """
    try:
        prof = load_community_profile(profile_path)
        if not prof.get("opt_in_enabled"):
            return False

        planned = max(1, int(flight_entry.get("planned_legs") or 1))
        is_rot_complete = (
            isinstance(duty_summary, dict)
            and str(duty_summary.get("duty_status") or "").upper() == "COMPLETE"
            and int(duty_summary.get("completed_legs") or 0) >= 2
        )

        # For multi-leg rotations, wait until full duty completion before submitting the rotation summary
        if planned > 1 and not is_rot_complete:
            return False

        foqa_det = flight_entry.get("foqa_details_json")
        sim_rate_exc = bool(isinstance(foqa_det, dict) and foqa_det.get("sim_rate_exceeded"))

        if is_rot_complete and isinstance(duty_summary, dict):
            rot_id = str(flight_entry.get("rotation_id") or "")
            rec = _build_rotation_record_from_db(rot_id, duty_summary, flight_entry, db_path=db_path)
            rec["sim_rate_exceeded"] = sim_rate_exc
        else:
            rec = {
                "submission_type": "SINGLE_LEG",
                "route_chain": f"{flight_entry.get('dep_icao', '')} -> {flight_entry.get('arr_icao', '')}",
                "completed_legs": 1,
                "planned_legs": 1,
                "duty_score": flight_entry.get("leg_score"),
                "duty_grade": flight_entry.get("leg_grade"),
                "airmanship_score": flight_entry.get("airmanship_score"),
                "cabin_comfort_score": flight_entry.get("cabin_comfort_score"),
                "best_touchdown_fpm": flight_entry.get("touchdown_fpm"),
                "max_crosswind_kt": flight_entry.get("max_crosswind_kt"),
                "aircraft_icao": flight_entry.get("aircraft_icao"),
                "airline_icao": flight_entry.get("airline_icao"),
                "block_minutes": flight_entry.get("actual_block_min") or flight_entry.get("airborne_min") or 0,
                "distance_nm": flight_entry.get("distance_nm") or 0,
                "sim_rate_exceeded": sim_rate_exc,
            }

        payload = build_submission_payload(prof, rec)
        if not payload:
            return False

        def _bg_worker():
            try:
                submit_duty_score(payload, profile=prof, profile_path=profile_path, outbox_path=outbox_path, timeout_sec=3.0)
            except Exception:
                pass

        t = threading.Thread(target=_bg_worker, name="scx-community-submit", daemon=True)
        t.start()
        return True
    except Exception:
        return False


def _build_rotation_record_from_db(
    rot_id: str,
    duty_summary: Dict[str, Any],
    fallback_entry: Dict[str, Any],
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    import logbook_db

    flights = [f for f in logbook_db.list_flights(limit=500, db_path=db_path) if str(f.get("rotation_id") or "") == rot_id]
    flights.sort(key=lambda x: int(x.get("leg_index") or 0))
    if not flights:
        flights = [fallback_entry]

    chain_icaos: List[str] = []
    for idx, fl in enumerate(flights):
        d = str(fl.get("dep_icao") or "").upper()
        a = str(fl.get("arr_icao") or "").upper()
        if idx == 0 and d:
            chain_icaos.append(d)
        elif d and (not chain_icaos or chain_icaos[-1] != d):
            chain_icaos.append(d)
        if a:
            chain_icaos.append(a)
    route_chain = " -> ".join(chain_icaos)

    air_vals = [float(f["airmanship_score"]) for f in flights if f.get("airmanship_score") is not None]
    cab_vals = [float(f["cabin_comfort_score"]) for f in flights if f.get("cabin_comfort_score") is not None]
    td_vals = [float(f["touchdown_fpm"]) for f in flights if f.get("touchdown_fpm") is not None]
    xw_vals = [float(f["max_crosswind_kt"]) for f in flights if f.get("max_crosswind_kt") is not None]

    best_td = min(td_vals, key=lambda v: abs(v)) if td_vals else None
    max_xw = max(xw_vals) if xw_vals else None
    tot_blk = sum(int(f.get("actual_block_min") or f.get("airborne_min") or 0) for f in flights)
    tot_dist = sum(float(f.get("distance_nm") or 0.0) for f in flights)

    return {
        "submission_type": "ROTATION",
        "route_chain": route_chain,
        "completed_legs": int(duty_summary.get("completed_legs") or len(flights)),
        "planned_legs": int(duty_summary.get("planned_legs") or max(len(flights), int(flights[0].get("planned_legs") or 1))),
        "duty_score": duty_summary.get("duty_score"),
        "duty_grade": duty_summary.get("duty_grade"),
        "airmanship_score": round(sum(air_vals) / len(air_vals), 1) if air_vals else None,
        "cabin_comfort_score": round(sum(cab_vals) / len(cab_vals), 1) if cab_vals else None,
        "best_touchdown_fpm": round(best_td) if best_td is not None else None,
        "max_crosswind_kt": round(max_xw, 1) if max_xw is not None else None,
        "aircraft_icao": flights[0].get("aircraft_icao") or fallback_entry.get("aircraft_icao") or "",
        "airline_icao": flights[0].get("airline_icao") or fallback_entry.get("airline_icao") or "",
        "block_minutes": tot_blk,
        "distance_nm": round(tot_dist),
    }


def _iso_week_of_timestamp(iso_str: str) -> str:
    s = str(iso_str or "").strip()
    if len(s) >= 10:
        try:
            dt = datetime.strptime(s[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
            return get_current_iso_week(dt)
        except Exception:
            pass
    return ""


def _build_local_benchmark_entries(
    category: str,
    week: str,
    profile: Dict[str, Any],
    db_path: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    import logbook_db

    flights = logbook_db.list_flights(limit=500, db_path=db_path)
    rotations = logbook_db.list_rotations(db_path=db_path)
    handle = profile.get("pilot_handle") or "YOU (LOCAL)"
    anon_id = profile.get("pilot_anon_id") or "local"
    cur_week = get_current_iso_week(now_utc)
    filter_week = cur_week if str(week or "current").lower() == "current" else str(week or "")

    cat = str(category or "rotations").strip().lower()
    entries: List[Dict[str, Any]] = []

    if cat == "rotations":
        # Group flights by rotation_id for multi-leg duties
        by_rot: Dict[str, List[Dict[str, Any]]] = {}
        singles: List[Dict[str, Any]] = []
        for f in flights:
            rid = str(f.get("rotation_id") or "").strip()
            meta = rotations.get(rid) if rid else None
            planned = int((meta or {}).get("planned_legs") or f.get("planned_legs") or 1)
            if rid and planned > 1:
                by_rot.setdefault(rid, []).append(f)
            else:
                singles.append(f)

        for rid, grp in by_rot.items():
            grp.sort(key=lambda x: int(x.get("leg_index") or 0))
            meta = rotations.get(rid) or {}
            d_score = meta.get("duty_score") if meta.get("duty_score") is not None else grp[0].get("rotation_duty_score")
            if d_score is None:
                sc_list = [float(x["leg_score"]) for x in grp if x.get("leg_score") is not None]
                d_score = round(sum(sc_list) / len(sc_list), 1) if sc_list else None
            d_grade = str(meta.get("duty_grade") or grp[0].get("rotation_duty_grade") or "").upper()
            if not d_grade and d_score is not None:
                d_grade = "S" if d_score >= 95 else ("A" if d_score >= 88 else ("B" if d_score >= 78 else ("C" if d_score >= 65 else "D")))
            td_vals = [float(x["touchdown_fpm"]) for x in grp if x.get("touchdown_fpm") is not None]
            cl_vals = [float(x["centerline_m"]) for x in grp if x.get("centerline_m") is not None]
            xw_vals = [float(x["max_crosswind_kt"]) for x in grp if x.get("max_crosswind_kt") is not None]
            blk = sum(int(x.get("actual_block_min") or x.get("airborne_min") or 0) for x in grp)
            dist = round(sum(float(x.get("distance_nm") or 0.0) for x in grp))
            chain = str(meta.get("route_chain") or " -> ".join([str(grp[0].get("dep_icao") or "").upper()] + [str(x.get("arr_icao") or "").upper() for x in grp]))
            iso = str(grp[-1].get("completed_utc_iso") or "")
            comp = int(meta.get("completed_legs") or len(grp))
            plan = max(comp, int(meta.get("planned_legs") or grp[0].get("planned_legs") or comp))
            best_td = round(min(td_vals, key=lambda v: abs(v))) if td_vals else None
            avg_cl = round(sum(cl_vals) / len(cl_vals), 1) if cl_vals else None
            metric_str = (
                f"{best_td} fpm · {avg_cl}m CL" if (best_td is not None and avg_cl is not None)
                else (f"{best_td} fpm" if best_td is not None else f"{blk // 60}h{blk % 60:02d} · {dist} NM")
            )
            entries.append({
                "pilot_handle": handle,
                "pilot_anon_id": anon_id,
                "is_self": True,
                "submission_type": "ROTATION",
                "rotation_id": rid,
                "flight_id": grp[0].get("id"),
                "route_chain": chain,
                "completed_legs": comp,
                "planned_legs": plan,
                "duty_status": str(meta.get("duty_status") or ("COMPLETE" if comp >= plan else "INCOMPLETE")).upper(),
                "aircraft_icao": str(grp[0].get("aircraft_icao") or "").upper(),
                "airline_icao": str(grp[0].get("airline_icao") or "").upper(),
                "airline_name": str(grp[0].get("airline_name") or grp[0].get("airline_icao") or "Charter"),
                "key_metric": metric_str,
                "duty_score": round(float(d_score), 1) if d_score is not None else None,
                "duty_grade": d_grade,
                "block_minutes": blk,
                "distance_nm": dist,
                "best_touchdown_fpm": best_td,
                "max_crosswind_kt": round(max(xw_vals), 1) if xw_vals else None,
                "iso_week": _iso_week_of_timestamp(iso),
                "completed_utc_iso": iso,
                "scope_tag": "THIS WEEK" if _iso_week_of_timestamp(iso) == filter_week else "ALL-TIME",
            })

        # Also include standalone flights so users with single-leg history see personal benchmarks
        for f in singles:
            sc = round(float(f["leg_score"]), 1) if f.get("leg_score") is not None else None
            gr = str(f.get("leg_grade") or "").upper()
            if not gr and sc is not None:
                gr = "S" if sc >= 95 else ("A" if sc >= 88 else ("B" if sc >= 78 else ("C" if sc >= 65 else "D")))
            td = round(float(f["touchdown_fpm"])) if f.get("touchdown_fpm") is not None else None
            cl = round(float(f["centerline_m"]), 1) if f.get("centerline_m") is not None else None
            blk = int(f.get("actual_block_min") or f.get("airborne_min") or 0)
            dist = round(float(f.get("distance_nm") or 0.0))
            metric_str = (
                f"{td} fpm · {cl}m CL" if (td is not None and cl is not None)
                else (f"{td} fpm" if td is not None else f"{blk // 60}h{blk % 60:02d} · {dist} NM")
            )
            iso = str(f.get("completed_utc_iso") or "")
            entries.append({
                "pilot_handle": handle,
                "pilot_anon_id": anon_id,
                "is_self": True,
                "submission_type": "SINGLE_LEG",
                "rotation_id": str(f.get("rotation_id") or ""),
                "flight_id": f.get("id"),
                "route_chain": f"{str(f.get('dep_icao') or '').upper()} -> {str(f.get('arr_icao') or '').upper()}",
                "completed_legs": 1,
                "planned_legs": 1,
                "duty_status": "COMPLETE",
                "aircraft_icao": str(f.get("aircraft_icao") or "").upper(),
                "airline_icao": str(f.get("airline_icao") or "").upper(),
                "airline_name": str(f.get("airline_name") or f.get("airline_icao") or "Charter"),
                "key_metric": metric_str,
                "duty_score": sc,
                "duty_grade": gr,
                "block_minutes": blk,
                "distance_nm": dist,
                "best_touchdown_fpm": td,
                "max_crosswind_kt": round(float(f["max_crosswind_kt"]), 1) if f.get("max_crosswind_kt") is not None else None,
                "iso_week": _iso_week_of_timestamp(iso),
                "completed_utc_iso": iso,
                "scope_tag": "THIS WEEK" if _iso_week_of_timestamp(iso) == filter_week else "ALL-TIME",
            })

        # Multi-leg complete duties ranked first, then highest score, then legs & block time
        entries.sort(key=lambda e: (
            0 if (e["submission_type"] == "ROTATION" and e["duty_status"] == "COMPLETE") else 1,
            -(e["duty_score"] if e["duty_score"] is not None else -1.0),
            -e["completed_legs"],
            -e["block_minutes"],
        ))

    elif cat == "landings":
        for f in flights:
            if f.get("touchdown_fpm") is None:
                continue
            fpm = round(float(f["touchdown_fpm"]))
            if not (25 <= abs(fpm) <= 800):
                continue
            tdz_c = str(f.get("tdz_class") or "").strip().upper()
            if tdz_c in ("SHORT_LANDING", "LONG_LANDING"):
                continue
            cl = round(float(f["centerline_m"]), 1) if f.get("centerline_m") is not None else None
            sc = round(float(f["leg_score"]), 1) if f.get("leg_score") is not None else None
            gr = str(f.get("leg_grade") or "").upper()
            iso = str(f.get("completed_utc_iso") or "")
            metric_parts = [f"{fpm} fpm"]
            if cl is not None:
                metric_parts.append(f"{cl} m center")
            if tdz_c == "OPTIMAL_TDZ":
                metric_parts.append("In TDZ")
            metric_str = " · ".join(metric_parts)
            entries.append({
                "pilot_handle": handle,
                "pilot_anon_id": anon_id,
                "is_self": True,
                "submission_type": "SINGLE_LEG",
                "rotation_id": str(f.get("rotation_id") or ""),
                "flight_id": f.get("id"),
                "route_chain": f"{str(f.get('dep_icao') or '').upper()} -> {str(f.get('arr_icao') or '').upper()}",
                "completed_legs": 1,
                "planned_legs": int(f.get("planned_legs") or 1),
                "duty_status": "COMPLETE",
                "aircraft_icao": str(f.get("aircraft_icao") or "").upper(),
                "airline_icao": str(f.get("airline_icao") or "").upper(),
                "airline_name": str(f.get("airline_name") or f.get("airline_icao") or "Charter"),
                "key_metric": metric_str,
                "duty_score": sc,
                "duty_grade": gr,
                "best_touchdown_fpm": fpm,
                "centerline_m": cl,
                "tdz_class": tdz_c,
                "iso_week": _iso_week_of_timestamp(iso),
                "completed_utc_iso": iso,
                "scope_tag": "THIS WEEK" if _iso_week_of_timestamp(iso) == filter_week else "ALL-TIME",
            })
        entries.sort(key=lambda e: (
            abs(e.get("best_touchdown_fpm") or 9999),
            e.get("centerline_m") if e.get("centerline_m") is not None else 99.0,
        ))

    elif cat == "crosswind":
        for f in flights:
            if f.get("max_crosswind_kt") is None or f.get("diverted"):
                continue
            xw = round(float(f["max_crosswind_kt"]), 1)
            if xw <= 0.0:
                continue
            td = round(float(f["touchdown_fpm"])) if f.get("touchdown_fpm") is not None else None
            sc = round(float(f["leg_score"]), 1) if f.get("leg_score") is not None else None
            gr = str(f.get("leg_grade") or "").upper()
            iso = str(f.get("completed_utc_iso") or "")
            metric_str = f"XWIND {xw:.0f}KT" + (f" · {td} fpm" if td is not None else "")
            entries.append({
                "pilot_handle": handle,
                "pilot_anon_id": anon_id,
                "is_self": True,
                "submission_type": "SINGLE_LEG",
                "rotation_id": str(f.get("rotation_id") or ""),
                "flight_id": f.get("id"),
                "route_chain": f"{str(f.get('dep_icao') or '').upper()} -> {str(f.get('arr_icao') or '').upper()}",
                "completed_legs": 1,
                "planned_legs": int(f.get("planned_legs") or 1),
                "duty_status": "COMPLETE",
                "aircraft_icao": str(f.get("aircraft_icao") or "").upper(),
                "airline_icao": str(f.get("airline_icao") or "").upper(),
                "airline_name": str(f.get("airline_name") or f.get("airline_icao") or "Charter"),
                "key_metric": metric_str,
                "duty_score": sc,
                "duty_grade": gr,
                "max_crosswind_kt": xw,
                "best_touchdown_fpm": td,
                "iso_week": _iso_week_of_timestamp(iso),
                "completed_utc_iso": iso,
                "scope_tag": "THIS WEEK" if _iso_week_of_timestamp(iso) == filter_week else "ALL-TIME",
            })
        entries.sort(key=lambda e: (
            -(e.get("max_crosswind_kt") or 0.0),
            -(e.get("duty_score") if e.get("duty_score") is not None else -1.0),
        ))

    ranked: List[Dict[str, Any]] = []
    for idx, item in enumerate(entries[:50], start=1):
        row = dict(item)
        row["rank"] = idx
        ranked.append(row)
    return ranked


def get_weekly_leaderboard(
    week: str = "current",
    category: str = "rotations",
    profile_path: Optional[str] = None,
    db_path: Optional[str] = None,
    timeout_sec: float = 2.5,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Fetches the weekly leaderboard:
      - If leaderboard_endpoint_url is configured & reachable (<= 2.5s timeout, 60s cache): returns CLOUD_LIVE Top 50.
      - Otherwise (empty URL or offline/timeout): returns seamless LOCAL_PREVIEW personal benchmark mode in < 50ms.
    """
    cat = str(category or "rotations").strip().lower()
    if cat not in ("rotations", "landings", "crosswind"):
        cat = "rotations"
    cur_week = get_current_iso_week(now_utc)
    target_week = cur_week if str(week or "current").strip().lower() in ("", "current") else str(week).strip()

    prof = load_community_profile(profile_path)
    endpoint = get_effective_leaderboard_url(prof)

    if endpoint:
        cache_key = f"{endpoint}|{target_week}|{cat}"
        now_ts = time.time()
        with _COMMUNITY_LOCK:
            cached = _LEADERBOARD_CACHE.get(cache_key)
            if cached and (now_ts - cached[0]) < _LEADERBOARD_CACHE_TTL_SEC:
                out = dict(cached[1])
                out["profile"] = prof
                return out

        sep = "&" if "?" in endpoint else "?"
        url = f"{endpoint}{sep}week={urllib.parse.quote(target_week)}&category={urllib.parse.quote(cat)}"
        req = urllib.request.Request(
            url,
            headers={"Accept": "application/json", "User-Agent": f"SceneryX/{APP_VERSION_COMMUNITY}"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=max(0.4, min(2.5, float(timeout_sec)))) as resp:
                if 200 <= getattr(resp, "status", 200) < 300:
                    remote_data = json.loads(resp.read().decode("utf-8"))
                    raw_entries = remote_data.get("entries") if isinstance(remote_data, dict) else (remote_data if isinstance(remote_data, list) else [])
                    anon_id = prof.get("pilot_anon_id") or ""
                    norm_entries = []
                    user_rank = None
                    for idx, item in enumerate((raw_entries or [])[:50], start=1):
                        if not isinstance(item, dict):
                            continue
                        r = dict(item)
                        r["rank"] = int(r.get("rank") or idx)
                        is_self = bool(anon_id and str(r.get("pilot_anon_id") or "") == anon_id)
                        r["is_self"] = is_self
                        if is_self and user_rank is None:
                            user_rank = r["rank"]
                        norm_entries.append(r)
                    result = {
                        "status": "ok",
                        "mode": "CLOUD_LIVE",
                        "mode_banner": "COMMUNITY WEEKLY LEADERBOARD LIVE",
                        "iso_week": target_week,
                        "category": cat,
                        "entries": norm_entries,
                        "user_rank": user_rank,
                        "profile": prof,
                        "cloud_configured": True,
                    }
                    with _COMMUNITY_LOCK:
                        _LEADERBOARD_CACHE[cache_key] = (now_ts, dict(result))
                    return result
        except Exception:
            # Graceful zero-crash fallback to LOCAL_PREVIEW
            pass

    local_entries = _build_local_benchmark_entries(cat, target_week, prof, db_path=db_path, now_utc=now_utc)
    return {
        "status": "ok",
        "mode": "LOCAL_PREVIEW",
        "mode_banner": "PERSONAL BENCHMARK MODE (COMMUNITY CLOUD COMING SOON)",
        "iso_week": target_week,
        "category": cat,
        "entries": local_entries,
        "user_rank": 1 if local_entries else None,
        "profile": prof,
        "cloud_configured": bool(endpoint),
    }


def sync_best_this_week(
    profile_path: Optional[str] = None,
    db_path: Optional[str] = None,
    outbox_path: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Manual 'Sync My Best This Week' action from Pilot Hub -> Community."""
    prof = load_community_profile(profile_path)
    if not prof.get("opt_in_enabled"):
        return {"status": "OPTED_OUT", "message": "Enable opt-in sharing first to sync your weekly best."}

    cur_week = get_current_iso_week(now_utc)
    entries = _build_local_benchmark_entries("rotations", cur_week, prof, db_path=db_path, now_utc=now_utc)
    # Prefer flights from current week with a FOQA score; fall back to best all-time FOQA flight if current week empty
    eligible = [
        e for e in entries
        if e.get("duty_score") is not None and int(e.get("block_minutes") or 0) >= 15 and e.get("iso_week") == cur_week
    ]
    if not eligible:
        eligible = [e for e in entries if e.get("duty_score") is not None and int(e.get("block_minutes") or 0) >= 15]
    if not eligible:
        return {"status": "NO_ELIGIBLE_FLIGHTS", "message": "No completed FOQA flights (>= 15 min) available to sync yet."}

    best = eligible[0]
    payload = build_submission_payload(prof, best, now_utc=now_utc)
    if not payload:
        return {"status": "NO_ELIGIBLE_FLIGHTS", "message": "Flight did not meet leaderboard eligibility criteria."}

    res = submit_duty_score(payload, profile=prof, profile_path=profile_path, outbox_path=outbox_path, timeout_sec=3.0)
    res["synced_route"] = best.get("route_chain", "")
    res["synced_score"] = best.get("duty_score")
    return res
