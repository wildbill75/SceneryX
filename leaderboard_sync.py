"""
SceneryX 2.0 — Real Community Leaderboard via Supabase (Mini-Batch 15U)
=======================================================================
1-row-per-pilot global standings backed by Supabase REST (`public.leaderboard_pilots`),
with persistent local UUIDv4 (`pilot_id`), strict 5s network timeout, background async sync
on Gate IN / Callsign Save / manual SYNC, and graceful offline cache fallback.
"""

from __future__ import annotations

import sx_log
import json
import os
import hashlib
import re
import secrets
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import privacy_consent

SUPABASE_REST_URL = "https://gfpubgzndmxrnkcifzji.supabase.co/rest/v1/leaderboard_pilots"
SUPABASE_API_KEY = "sb_publishable_ftwzmjsPGXXJmxNoCKDKig_IJiyGUUZ"
HTTP_TIMEOUT_SEC = 5.0

_PROFILE_LOCK = threading.RLock()
_CACHE_LOCK = threading.RLock()
_SYNC_INFLIGHT_LOCK = threading.Lock()
_SYNC_INFLIGHT = False

_BLOCKED_CALLSIGN_TOKENS = frozenset({
    "admin", "moderator", "sceneryx_official", "fuck", "shit", "cunt", "nigger", "faggot", "nazi", "hitler"
})

CATEGORY_ALIASES = {
    "career_points": "career_points",
    "highest_points": "career_points",
    "points": "career_points",
    "best_rotations": "best_rotations",
    "rotations": "best_rotations",
    "smoothest_landings": "smoothest_landings",
    "landings": "smoothest_landings",
    "strongest_crosswinds": "strongest_crosswinds",
    "crosswind": "strongest_crosswinds",
    "crosswinds": "strongest_crosswinds",
}


def _get_appdata_dir() -> str:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, "SceneryX")


def get_leaderboard_profile_path(profile_path: Optional[str] = None) -> str:
    if profile_path:
        return os.path.abspath(profile_path)
    return os.path.join(_get_appdata_dir(), "leaderboard_profile.json")


def get_leaderboard_cache_path(cache_path: Optional[str] = None) -> str:
    if cache_path:
        return os.path.abspath(cache_path)
    return os.path.join(_get_appdata_dir(), "leaderboard_cache.json")


def normalize_category(category: Optional[str]) -> str:
    raw = str(category or "career_points").strip().lower()
    return CATEGORY_ALIASES.get(raw, "career_points")


def _is_valid_uuid(val: Any) -> bool:
    try:
        parsed = uuid.UUID(str(val or "").strip())
        return bool(parsed)
    except Exception:
        return False


def sanitize_callsign(raw_callsign: Any) -> str:
    """
    Sanitizes pilot callsign to [2..24] chars (A-Z, a-z, 0-9, '_', '-', space -> '_').
    Returns '' if empty, < 2 chars after cleanup, or contains blocked profanity.
    """
    s = str(raw_callsign or "").strip()
    if not s:
        return ""
    s = re.sub(r"\s+", "_", s)
    s = re.sub(r"[^A-Za-z0-9_-]", "", s)
    s = re.sub(r"[_-]{2,}", "_", s).strip("_-")
    if len(s) > 24:
        s = s[:24].rstrip("_-")
    if len(s) < 2:
        return ""
    low = s.lower()
    for bad in _BLOCKED_CALLSIGN_TOKENS:
        if bad in low:
            return ""
    return s


def _atomic_write_json(path: str, payload: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    os.replace(tmp_path, path)


def _read_legacy_community_handle() -> str:
    try:
        c_path = os.path.join(_get_appdata_dir(), "community_profile.json")
        if os.path.isfile(c_path):
            with open(c_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return sanitize_callsign(data.get("pilot_handle") or "")
    except Exception:
        pass
    return ""


def _sync_legacy_community_handle(callsign: str) -> None:
    """Best-effort mirror into community_profile.json so Flight Report cards share the same callsign."""
    try:
        c_path = os.path.join(_get_appdata_dir(), "community_profile.json")
        data: Dict[str, Any] = {}
        if os.path.isfile(c_path):
            with open(c_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                data = loaded
        data["pilot_handle"] = callsign[:20] if callsign else ""
        _atomic_write_json(c_path, data)
    except Exception:
        pass


def _load_identity_full(profile_path: Optional[str] = None) -> Dict[str, Any]:
    """
    Loads or initializes persistent local pilot identity (`pilot_id` UUIDv4 + `callsign`).
    Generates UUIDv4 strictly ONCE on first run and reuses it forever so each pilot owns
    strictly 1 row in `public.leaderboard_pilots`.
    """
    path = get_leaderboard_profile_path(profile_path)
    with _PROFILE_LOCK:
        data: Dict[str, Any] = {}
        changed = False
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    data = loaded
            except Exception:
                data = {}

        pid = str(data.get("pilot_id") or "").strip()
        if not _is_valid_uuid(pid):
            pid = str(uuid.uuid4())
            data["pilot_id"] = pid
            changed = True

        tok = str(data.get("delete_token") or "").strip()
        if not re.fullmatch(r"[0-9a-f]{64}", tok):
            # Secret that proves this PC owns its leaderboard row (only its SHA-256 is ever sent).
            tok = secrets.token_hex(32)
            data["delete_token"] = tok
            changed = True

        cs = sanitize_callsign(data.get("callsign") or "")
        if not cs and profile_path is None:
            legacy_cs = _read_legacy_community_handle()
            if legacy_cs:
                cs = legacy_cs
                data["callsign"] = cs
                changed = True

        data.setdefault("callsign", cs)
        data.setdefault("last_sync_utc", "")
        data.setdefault("last_sync_status", "NEVER_SYNCED")

        if changed or not os.path.isfile(path):
            try:
                _atomic_write_json(path, data)
            except Exception:
                pass

        return {
            "pilot_id": pid,
            "delete_token": tok,
            "callsign": sanitize_callsign(data.get("callsign") or ""),
            "pilot_handle": sanitize_callsign(data.get("callsign") or ""),
            "last_sync_utc": str(data.get("last_sync_utc") or ""),
            "last_sync_status": str(data.get("last_sync_status") or "NEVER_SYNCED"),
        }


def load_local_identity(profile_path: Optional[str] = None) -> Dict[str, Any]:
    """Public view of the local identity (the delete token never leaves this module)."""
    ident = _load_identity_full(profile_path=profile_path)
    ident.pop("delete_token", None)
    return ident


def _delete_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def get_or_create_pilot_id(profile_path: Optional[str] = None) -> str:
    return load_local_identity(profile_path=profile_path)["pilot_id"]


def save_local_callsign(
    raw_callsign: Any,
    profile_path: Optional[str] = None,
    mirror_legacy: bool = True,
) -> Dict[str, Any]:
    """Validates (2..24 chars) and atomically persists the pilot's callsign."""
    path = get_leaderboard_profile_path(profile_path)
    raw_str = str(raw_callsign or "").strip()
    clean = sanitize_callsign(raw_str)
    if raw_str and not clean:
        return {
            "status": "error",
            "error": "Callsign must be 2-24 characters (letters, numbers, _ or -).",
            "profile": load_local_identity(profile_path=path),
        }

    with _PROFILE_LOCK:
        ident = _load_identity_full(profile_path=path)
        payload = {
            "pilot_id": ident["pilot_id"],
            "delete_token": ident["delete_token"],
            "callsign": clean,
            "last_sync_utc": ident["last_sync_utc"],
            "last_sync_status": ident["last_sync_status"],
        }
        _atomic_write_json(path, payload)

    if mirror_legacy and profile_path is None:
        _sync_legacy_community_handle(clean)

    updated_ident = load_local_identity(profile_path=path)
    return {
        "status": "ok",
        "profile": updated_ident,
        "cloud_configured": True,
    }


def _update_sync_metadata(status_str: str, sync_utc: str = "", profile_path: Optional[str] = None) -> None:
    path = get_leaderboard_profile_path(profile_path)
    with _PROFILE_LOCK:
        ident = _load_identity_full(profile_path=path)
        payload = {
            "pilot_id": ident["pilot_id"],
            "delete_token": ident["delete_token"],
            "callsign": ident["callsign"],
            "last_sync_utc": sync_utc or ident["last_sync_utc"],
            "last_sync_status": str(status_str or "SYNCED"),
        }
        try:
            _atomic_write_json(path, payload)
        except Exception:
            pass


def compute_local_pilot_profile(
    db_path: Optional[str] = None,
    profile_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Aggregates the pilot's single global leaderboard row directly from local SQLite
    (`logbook_db` + `flight_points_engine`), guaranteed 100% consistent with PILOT HUB.
    """
    import logbook_db
    import flight_points_engine

    ident = load_local_identity(profile_path=profile_path)
    callsign = ident["callsign"] or "PILOT"

    kpis = logbook_db.get_logbook_kpis(db_path=db_path) or {}
    career = flight_points_engine.get_career_summary(db_path=db_path) or {}
    flights = logbook_db.list_flights(limit=5000, db_path=db_path) or []
    rotations = logbook_db.list_rotations(limit=1000, db_path=db_path) or {}

    try:
        flight_pts_map, rot_pts_map = flight_points_engine._load_flight_points_map(db_path=db_path)
    except Exception:
        flight_pts_map, rot_pts_map = {}, {}

    total_flights = max(0, int(kpis.get("total_flights") or len(flights)))
    completed_rotations = max(0, int(kpis.get("complete_rotations") or 0))
    career_points = max(0, int(round(float(career.get("total_points") or 0))))

    # Resumed legs whose landing nobody watched stay in the local logbook but are not sent to the ranking.
    excluded = [fl for fl in flights if isinstance(fl, dict) and fl.get("leaderboard_excluded")]
    excluded_rot_ids = {str(fl.get("rotation_id") or "").strip() for fl in excluded}
    excluded_rot_ids.discard("")
    if excluded:
        total_flights = max(0, total_flights - len(excluded))
        for fl in excluded:
            fid = int(fl.get("id") or 0)
            fp_rec = flight_pts_map.get(fid) if fid in flight_pts_map else None
            pts = fp_rec.get("flight_points") if isinstance(fp_rec, dict) else fl.get("flight_points")
            career_points = max(0, career_points - int(round(float(pts or 0))))

    avg_foqa = career.get("avg_foqa_pct")
    if avg_foqa is None:
        avg_foqa = kpis.get("avg_leg_score")
    avg_grade_pct = max(0, min(100, int(round(float(avg_foqa))))) if avg_foqa is not None else 0

    # Softest valid negative touchdown (-1200 <= fpm <= -10), preferring in-TDZ landings
    best_td_in_tdz: Optional[float] = None
    best_td_any: Optional[float] = None
    max_xwind: Optional[float] = None

    flights_by_rot: Dict[str, List[Dict[str, Any]]] = {}
    for fl in flights:
        if not isinstance(fl, dict):
            continue
        rid = str(fl.get("rotation_id") or "").strip()
        if rid:
            flights_by_rot.setdefault(rid, []).append(fl)

        raw_fpm = fl.get("touchdown_fpm")
        if raw_fpm is not None:
            try:
                fpm_val = float(raw_fpm)
                # Normalize positive magnitudes cleanly only if negative recorded; schema expects negative fpm
                if -1200.0 <= fpm_val <= -10.0:
                    tdz_u = str(fl.get("tdz_class") or "").strip().upper()
                    if best_td_any is None or fpm_val > best_td_any:
                        best_td_any = fpm_val
                    if tdz_u not in ("SHORT_LANDING", "LONG_LANDING"):
                        if best_td_in_tdz is None or fpm_val > best_td_in_tdz:
                            best_td_in_tdz = fpm_val
            except (TypeError, ValueError):
                pass

        raw_xw = fl.get("max_crosswind_kt")
        if raw_xw is not None and not fl.get("diverted"):
            try:
                xw_val = float(raw_xw)
                if xw_val > 0.0 and (max_xwind is None or xw_val > max_xwind):
                    max_xwind = xw_val
            except (TypeError, ValueError):
                pass

    chosen_td = best_td_in_tdz if best_td_in_tdz is not None else best_td_any
    best_touchdown_fpm = int(round(chosen_td)) if chosen_td is not None else None
    max_crosswind_kt = int(round(max_xwind)) if max_xwind is not None else None

    # Best multi-leg rotation by total rotation points (with crisp '→' route chain)
    best_rot_pts = 0
    best_rot_route: Optional[str] = None
    for rid, fl_list in flights_by_rot.items():
        if rid in excluded_rot_ids:
            continue
        rmeta = rotations.get(rid) or {}
        planned = max(len(fl_list), int(rmeta.get("planned_legs") or (fl_list[0].get("planned_legs") if fl_list else 1) or 1))
        if planned <= 1 and len(fl_list) <= 1:
            continue
        fl_sorted = sorted(fl_list, key=lambda x: (int(x.get("leg_index") or 0), int(x.get("id") or 0)))
        r_pts = 0
        if rid in rot_pts_map and isinstance(rot_pts_map[rid], dict):
            r_pts = int(round(float(rot_pts_map[rid].get("rotation_total_points") or 0)))
        if r_pts <= 0:
            for fl in fl_sorted:
                fid = int(fl.get("id") or 0)
                fp_rec = flight_pts_map.get(fid) if fid in flight_pts_map else None
                if isinstance(fp_rec, dict):
                    r_pts += int(round(float(fp_rec.get("flight_points") or 0)))
                else:
                    r_pts += int(round(float(fl.get("flight_points") or 0)))
        if r_pts > best_rot_pts:
            best_rot_pts = r_pts
            # Build route strictly from actually flown legs so ended rotations never advertise unflown stops
            flown_icaos: List[str] = []
            for idx_l, leg in enumerate(fl_sorted):
                d = str(leg.get("dep_icao") or "").strip().upper()
                a = str(leg.get("arr_icao") or "").strip().upper()
                if idx_l == 0 and d:
                    flown_icaos.append(d)
                elif d and (not flown_icaos or flown_icaos[-1] != d):
                    flown_icaos.append(d)
                if a:
                    flown_icaos.append(a)
            raw_chain = " \u2192 ".join(flown_icaos)
            if not raw_chain:
                raw_chain = re.sub(r"\s*->\s*", " \u2192 ", str(rmeta.get("route_chain") or "").strip())
            best_rot_route = raw_chain or None

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "pilot_id": ident["pilot_id"],
        "callsign": callsign,
        "career_points": career_points,
        "total_flights": total_flights,
        "completed_rotations": completed_rotations,
        "avg_grade_pct": avg_grade_pct,
        "best_touchdown_fpm": best_touchdown_fpm,
        "max_crosswind_kt": max_crosswind_kt,
        "best_rotation_pts": best_rot_pts,
        "best_rotation_route": best_rot_route,
        "updated_at": now_iso,
    }


def _supabase_http_json(
    method: str,
    url: str,
    payload: Optional[Dict[str, Any]] = None,
    extra_headers: Optional[Dict[str, str]] = None,
    timeout: float = HTTP_TIMEOUT_SEC,
) -> Tuple[int, Any]:
    headers = {
        "apikey": SUPABASE_API_KEY,
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "SceneryX/2.0.0",
    }
    if extra_headers:
        headers.update(extra_headers)
    data_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method.upper())
    with urllib.request.urlopen(req, timeout=float(timeout)) as resp:
        status = int(getattr(resp, "status", 200))
        raw = resp.read().decode("utf-8", errors="replace").strip()
        parsed = json.loads(raw) if raw else []
        return status, parsed


def _load_cache(cache_path: Optional[str] = None) -> Dict[str, Any]:
    path = get_leaderboard_cache_path(cache_path)
    with _CACHE_LOCK:
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
    return {"categories": {}, "updated_at": ""}


def _save_cache_category(category: str, rows: List[Dict[str, Any]], cache_path: Optional[str] = None) -> None:
    path = get_leaderboard_cache_path(cache_path)
    with _CACHE_LOCK:
        cache = _load_cache(path)
        cats = cache.get("categories")
        if not isinstance(cats, dict):
            cats = {}
            cache["categories"] = cats
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        cats[category] = {"rows": rows, "fetched_at": now_iso}
        cache["updated_at"] = now_iso
        try:
            _atomic_write_json(path, cache)
        except Exception:
            pass


def _score_to_grade_letter(pct: Optional[int]) -> str:
    if pct is None:
        return ""
    try:
        v = float(pct)
    except (TypeError, ValueError):
        return ""
    if v <= 0:
        return ""
    if v >= 95:
        return "S"
    if v >= 88:
        return "A"
    if v >= 78:
        return "B"
    if v >= 65:
        return "C"
    return "D"


def _decorate_rows(
    rows: List[Dict[str, Any]],
    local_pilot_id: str,
    category: str,
) -> Tuple[List[Dict[str, Any]], Optional[int]]:
    out: List[Dict[str, Any]] = []
    self_rank: Optional[int] = None
    for idx, r in enumerate(rows, 1):
        if not isinstance(r, dict):
            continue
        pid = str(r.get("pilot_id") or "").strip()
        is_self = bool(local_pilot_id and pid == local_pilot_id)
        if is_self and self_rank is None:
            self_rank = idx
        avg_pct = int(round(float(r.get("avg_grade_pct") or 0))) if r.get("avg_grade_pct") is not None else 0
        route_clean = re.sub(r"\s*->\s*", " \u2192 ", str(r.get("best_rotation_route") or "").strip())
        out.append({
            "rank": idx,
            "pilot_id": pid,
            "callsign": str(r.get("callsign") or "PILOT").strip(),
            "career_points": int(round(float(r.get("career_points") or 0))),
            "total_flights": int(round(float(r.get("total_flights") or 0))),
            "completed_rotations": int(round(float(r.get("completed_rotations") or 0))),
            "avg_grade_pct": avg_pct,
            "avg_grade_letter": _score_to_grade_letter(avg_pct),
            "best_touchdown_fpm": int(round(float(r["best_touchdown_fpm"]))) if r.get("best_touchdown_fpm") is not None else None,
            "max_crosswind_kt": int(round(float(r["max_crosswind_kt"]))) if r.get("max_crosswind_kt") is not None else None,
            "best_rotation_pts": int(round(float(r.get("best_rotation_pts") or 0))),
            "best_rotation_route": route_clean or None,
            "updated_at": str(r.get("updated_at") or ""),
            "is_self": is_self,
            "category": category,
        })
    return out, self_rank


def _build_supabase_query_url(category: str, limit: int = 50) -> str:
    lim = max(1, min(100, int(limit or 50)))
    cat = normalize_category(category)
    if cat == "best_rotations":
        qs = f"select=*&best_rotation_pts=gt.0&order=best_rotation_pts.desc,career_points.desc&limit={lim}"
    elif cat == "smoothest_landings":
        qs = f"select=*&best_touchdown_fpm=lt.0&order=best_touchdown_fpm.desc,career_points.desc&limit={lim}"
    elif cat == "strongest_crosswinds":
        qs = f"select=*&max_crosswind_kt=gt.0&order=max_crosswind_kt.desc,career_points.desc&limit={lim}"
    else:
        qs = f"select=*&order=career_points.desc,total_flights.desc&limit={lim}"
    return f"{SUPABASE_REST_URL}?{qs}"


def _sort_and_filter_local_rows(rows: List[Dict[str, Any]], category: str, limit: int = 50) -> List[Dict[str, Any]]:
    cat = normalize_category(category)
    if cat == "best_rotations":
        filt = [r for r in rows if int(r.get("best_rotation_pts") or 0) > 0]
        filt.sort(key=lambda r: (-int(r.get("best_rotation_pts") or 0), -int(r.get("career_points") or 0)))
    elif cat == "smoothest_landings":
        filt = [r for r in rows if r.get("best_touchdown_fpm") is not None and int(r["best_touchdown_fpm"]) < 0]
        filt.sort(key=lambda r: (-int(r["best_touchdown_fpm"]), -int(r.get("career_points") or 0)))
    elif cat == "strongest_crosswinds":
        filt = [r for r in rows if r.get("max_crosswind_kt") is not None and int(r["max_crosswind_kt"]) > 0]
        filt.sort(key=lambda r: (-int(r["max_crosswind_kt"]), -int(r.get("career_points") or 0)))
    else:
        filt = list(rows)
        filt.sort(key=lambda r: (-int(r.get("career_points") or 0), -int(r.get("total_flights") or 0)))
    return filt[: max(1, min(100, int(limit or 50)))]


def sync_leaderboard_profile(
    db_path: Optional[str] = None,
    profile_path: Optional[str] = None,
    cache_path: Optional[str] = None,
    timeout: float = HTTP_TIMEOUT_SEC,
) -> Dict[str, Any]:
    """
    Upserts the pilot's single row to Supabase (`POST .../leaderboard_pilots?on_conflict=pilot_id`)
    and refreshes the local standings cache. Strict 5s timeout — never raises on offline networks.
    """
    local_prof = compute_local_pilot_profile(db_path=db_path, profile_path=profile_path)
    if not privacy_consent.leaderboard_allowed():
        # GDPR: nothing is sent unless the pilot opted in to the global leaderboard.
        return {
            "status": "disabled",
            "synced": False,
            "error": "Leaderboard sharing is off (Settings > Privacy).",
            "profile": local_prof,
        }
    upsert_url = f"{SUPABASE_REST_URL}?on_conflict=pilot_id"
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    # Ownership proof for the "Delete My Leaderboard Data" button: only the SHA-256 of the local
    # secret is stored server-side; a database trigger keeps the first value (see docs/supabase_leaderboard_delete.sql).
    full_ident = _load_identity_full(profile_path=profile_path)
    payload = dict(local_prof)
    payload["delete_token_hash"] = _delete_token_hash(full_ident["delete_token"])
    try:
        try:
            status, resp_data = _supabase_http_json(
                "POST",
                upsert_url,
                payload=payload,
                extra_headers={"Prefer": "resolution=merge-duplicates,return=representation"},
                timeout=timeout,
            )
        except urllib.error.HTTPError as he:
            if he.code != 400:
                raise
            # Database not migrated yet (no delete_token_hash column): sync as before.
            status, resp_data = _supabase_http_json(
                "POST",
                upsert_url,
                payload=local_prof,
                extra_headers={"Prefer": "resolution=merge-duplicates,return=representation"},
                timeout=timeout,
            )
        if status in (200, 201, 204):
            _update_sync_metadata("SYNCED", sync_utc=now_iso, profile_path=profile_path)
            # Refresh cached default career_points standings best-effort
            try:
                _, fresh_rows = _supabase_http_json("GET", _build_supabase_query_url("career_points", 50), timeout=timeout)
                if isinstance(fresh_rows, list):
                    _save_cache_category("career_points", fresh_rows, cache_path=cache_path)
            except Exception:
                pass
            return {
                "status": "ok",
                "synced": True,
                "http_status": status,
                "synced_at": now_iso,
                "profile": local_prof,
                "remote_row": resp_data[0] if isinstance(resp_data, list) and resp_data else resp_data,
            }
        _update_sync_metadata("ERROR", profile_path=profile_path)
        return {
            "status": "error",
            "synced": False,
            "http_status": status,
            "error": f"Unexpected HTTP {status}",
            "profile": local_prof,
        }
    except Exception as e:
        _update_sync_metadata("OFFLINE", profile_path=profile_path)
        return {
            "status": "offline",
            "synced": False,
            "error": str(e),
            "profile": local_prof,
        }


def sync_leaderboard_profile_async(
    db_path: Optional[str] = None,
    profile_path: Optional[str] = None,
    cache_path: Optional[str] = None,
    force: bool = False,
) -> bool:
    """Fires a non-blocking daemon thread to upsert the pilot's profile to Supabase (only if opted in)."""
    global _SYNC_INFLIGHT
    if not privacy_consent.leaderboard_allowed():
        return False
    with _SYNC_INFLIGHT_LOCK:
        if _SYNC_INFLIGHT and not force:
            return False
        _SYNC_INFLIGHT = True

    def _worker():
        global _SYNC_INFLIGHT
        try:
            sync_leaderboard_profile(db_path=db_path, profile_path=profile_path, cache_path=cache_path)
        except Exception as e:
            print(f"[LeaderboardSync] Async sync notice: {e}")
        finally:
            with _SYNC_INFLIGHT_LOCK:
                _SYNC_INFLIGHT = False

    t = threading.Thread(target=_worker, name="SceneryX-LeaderboardSync", daemon=True)
    t.start()
    return True


_CAREER_WIPE_TABLES = (
    "flights",
    "rotations_log",
    "rotations",
    "badges",
    "achievements",
    "pilot_badges",
    "visited_airports",
    "career_points",
)


def reset_pilot_logbook(
    db_path: Optional[str] = None,
    appdata_dir: Optional[str] = None,
    profile_path: Optional[str] = None,
    cache_path: Optional[str] = None,
    sync_supabase: bool = True,
    sync_async: bool = True,
    clear_runtime_rotation: bool = True,
) -> Dict[str, Any]:
    """
    Mini-Batch 15W — Strictly surgical Pilot Logbook reset:
      1. Wipes ONLY career/logbook tables inside `logbook.db` (`flights`, `rotations_log`,
         and any optional career/badge tables if present) inside a single SQLite transaction
         while keeping table schemas & `schema_migrations` 100% intact, followed by VACUUM.
      2. Clears active/held dispatch rotation state (`last_dispatch_selection.json`,
         `saved_rotation_hold.json`, `active_rotation.json`), resets `scenery_visits.json`
         to an empty visits map, and clears `leaderboard_cache.json`.
      3. Preserves 100% untouched: scenery DB (`installed_airports.json`, `library_snapshot.json`,
         `custom_prices.json`), hangar (`hangar_cache.json`, `simbrief_saved_airframes.json`),
         settings (`settings.json`, `gsx_audit.json`, `smart_lod_config.json`), AND the pilot's
         persistent `pilot_id` UUIDv4 + `callsign` in `leaderboard_profile.json`.
      4. Triggers Supabase zero-sync so the pilot's single row in `public.leaderboard_pilots`
         is cleanly reset to 0 points / 0 flights / null records.
    """
    import sqlite3
    import logbook_db

    target_appdata = os.path.abspath(appdata_dir) if appdata_dir else _get_appdata_dir()
    target_db = os.path.abspath(db_path) if db_path else os.path.join(target_appdata, "logbook.db")
    target_profile = get_leaderboard_profile_path(profile_path) if profile_path else os.path.join(target_appdata, "leaderboard_profile.json")
    target_cache = get_leaderboard_cache_path(cache_path) if cache_path else os.path.join(target_appdata, "leaderboard_cache.json")

    # 0. Safety copy of the whole logbook before anything is wiped (restorable from logbook_backups\)
    backup_info = None
    try:
        import logbook_backup
        backup_info = logbook_backup.backup_logbook(
            db_path=target_db,
            backup_dir=os.path.join(os.path.dirname(target_db), "logbook_backups"),
            reason="before-reset",
        )
    except Exception as e:
        print(f"[LogbookReset] Backup before reset failed: {e}")
        return {"ok": False, "status": "error",
                "message": f"Reset cancelled: the logbook could not be backed up first ({e})."}

    # 1. Preserve persistent pilot_id & callsign before any cache wipe
    ident = load_local_identity(profile_path=target_profile)

    # 2. Clear in-memory runtime rotation state cleanly WITHOUT writing any ended row to logbook.db
    if clear_runtime_rotation:
        try:
            import flight_remote_server
            lock = getattr(flight_remote_server, "_DISPATCH_ROTATION_LOCK", None)
            reset_fn = getattr(flight_remote_server, "_reset_rotation_state_unlocked", None)
            if lock is not None and callable(reset_fn):
                with lock:
                    reset_fn()
            elif callable(reset_fn):
                reset_fn()
            refresh_fn = getattr(flight_remote_server, "_request_immediate_telemetry_snapshot_refresh", None)
            if callable(refresh_fn):
                refresh_fn(run_inline_if_no_poller=True)
        except Exception as e:
            print(f"[LogbookReset] Runtime rotation clear notice: {e}")

    # 3. Wipe career tables inside logbook.db (schema & schema_migrations preserved!)
    wiped_tables: List[str] = []
    os.makedirs(os.path.dirname(target_db), exist_ok=True)
    if not os.path.isfile(target_db):
        logbook_db.init_db(db_path=target_db)

    lb_lock = getattr(logbook_db, "_LOGBOOK_LOCK", None)
    if lb_lock is None:
        lb_lock = threading.RLock()

    with lb_lock:
        conn = sqlite3.connect(target_db, timeout=15.0)
        try:
            existing_tables = {
                str(r[0])
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                if r and r[0]
            }
            # Safety net: keep a consistent copy of the logbook before wiping it (last 5 kept).
            try:
                _bak_path = f"{target_db}.bak_reset_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
                _bak_conn = sqlite3.connect(_bak_path)
                try:
                    conn.backup(_bak_conn)
                finally:
                    _bak_conn.close()
                _old_baks = sorted(
                    f for f in os.listdir(os.path.dirname(target_db))
                    if f.startswith(os.path.basename(target_db) + ".bak_reset_")
                )
                for _old in _old_baks[:-5]:
                    try:
                        os.remove(os.path.join(os.path.dirname(target_db), _old))
                    except Exception as _sx_err:
                        sx_log.swallowed("leaderboard_sync.reset_pilot_logbook", _sx_err)
            except Exception as _bak_err:
                print(f"[LogbookReset] Backup before reset failed (continuing): {_bak_err}")
            conn.execute("BEGIN IMMEDIATE")
            try:
                for tbl in _CAREER_WIPE_TABLES:
                    if tbl in existing_tables:
                        conn.execute(f'DELETE FROM "{tbl}"')
                        wiped_tables.append(tbl)
                if "sqlite_sequence" in existing_tables and wiped_tables:
                    placeholders = ",".join("?" for _ in wiped_tables)
                    conn.execute(f"DELETE FROM sqlite_sequence WHERE name IN ({placeholders})", wiped_tables)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            try:
                conn.execute("VACUUM")
            except Exception:
                pass
        finally:
            conn.close()

    # 4. Surgically remove ONLY career/dispatch transient files & reset scenery_visits.json
    removed_files: List[str] = []
    transient_paths = [
        os.path.join(target_appdata, "last_dispatch_selection.json"),
        os.path.join(target_appdata, "saved_rotation_hold.json"),
        os.path.join(target_appdata, "active_rotation.json"),
        target_cache,
    ]
    with _CACHE_LOCK:
        for fpath in transient_paths:
            try:
                if fpath and os.path.isfile(fpath):
                    os.remove(fpath)
                    removed_files.append(os.path.basename(fpath))
            except Exception as e:
                print(f"[LogbookReset] Could not remove {fpath}: {e}")

    visits_path = os.path.join(target_appdata, "scenery_visits.json")
    if appdata_dir is None or os.path.isfile(visits_path):
        try:
            now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            _atomic_write_json(visits_path, {
                "version": "2.0.0",
                "updated_at": now_iso,
                "visits": {},
            })
            removed_files.append("scenery_visits.json(reset)")
        except Exception as e:
            print(f"[LogbookReset] Could not reset scenery_visits.json: {e}")

    try:
        logbook_db.invalidate_analytics_caches()
    except Exception:
        pass

    # 5. Compute fresh zeroed profile (career_points=0, total_flights=0, nulls) & sync to Supabase
    reset_profile = compute_local_pilot_profile(db_path=target_db, profile_path=target_profile)
    sync_result = None
    if sync_supabase:
        if sync_async:
            sync_leaderboard_profile_async(
                db_path=target_db,
                profile_path=target_profile,
                cache_path=target_cache,
                force=True,
            )
        else:
            sync_result = sync_leaderboard_profile(
                db_path=target_db,
                profile_path=target_profile,
                cache_path=target_cache,
            )

    return {
        "ok": True,
        "status": "ok",
        "message": "Pilot logbook reset successfully.",
        "wiped_tables": wiped_tables,
        "removed_files": removed_files,
        "preserved_pilot_id": ident["pilot_id"],
        "preserved_callsign": ident["callsign"],
        "reset_profile": reset_profile,
        "supabase_sync_triggered": bool(sync_supabase) and privacy_consent.leaderboard_allowed(),
        "backup": backup_info,
        "sync_result": sync_result,
    }


SUPABASE_DELETE_RPC_URL = SUPABASE_REST_URL.rsplit("/", 1)[0] + "/rpc/delete_leaderboard_pilot"


def delete_leaderboard_profile(
    profile_path: Optional[str] = None,
    cache_path: Optional[str] = None,
    timeout: float = HTTP_TIMEOUT_SEC,
) -> Dict[str, Any]:
    """
    Right to erasure: asks Supabase to delete this PC's leaderboard row through the
    delete_leaderboard_pilot() function, which only deletes a row when the secret matches the hash
    stored with it (nobody else can delete it, and nothing can be mass-deleted).
    On success the pilot gets a new random pilot_id and secret locally.
    """
    ident = _load_identity_full(profile_path=profile_path)
    pid = ident["pilot_id"]
    try:
        status, resp = _supabase_http_json(
            "POST", SUPABASE_DELETE_RPC_URL,
            payload={"p_pilot_id": pid, "p_token": ident["delete_token"]},
            timeout=timeout,
        )
    except urllib.error.HTTPError as e:
        return {"status": "error", "deleted": False, "http_status": e.code,
                "error": f"The leaderboard server refused the deletion (HTTP {e.code})."}
    except Exception as e:
        return {"status": "offline", "deleted": False,
                "error": f"Could not reach the leaderboard server: {e}"}

    if not (status == 200 and resp is True):
        return {"status": "not_found", "deleted": False, "http_status": status,
                "error": "No leaderboard entry could be deleted for this PC (none found, or it was created before this version)."}

    path = get_leaderboard_profile_path(profile_path)
    with _PROFILE_LOCK:
        payload = {
            "pilot_id": str(uuid.uuid4()),
            "delete_token": secrets.token_hex(32),
            "callsign": ident["callsign"],
            "last_sync_utc": "",
            "last_sync_status": "DELETED",
        }
        _atomic_write_json(path, payload)
    try:
        cpath = get_leaderboard_cache_path(cache_path)
        if os.path.isfile(cpath):
            os.remove(cpath)
    except Exception as _sx_err:
        sx_log.swallowed("leaderboard_sync.delete_leaderboard_profile", _sx_err)
    return {"status": "ok", "deleted": True, "deleted_pilot_id": pid}


def get_community_leaderboard(
    category: str = "career_points",
    limit: int = 50,
    db_path: Optional[str] = None,
    profile_path: Optional[str] = None,
    cache_path: Optional[str] = None,
    timeout: float = HTTP_TIMEOUT_SEC,
) -> Dict[str, Any]:
    """
    Fetches global 1-row-per-pilot standings from Supabase for `category` (top `limit`),
    caching results locally and falling back gracefully to cached/local standings when offline.
    """
    cat = normalize_category(category)
    lim = max(1, min(100, int(limit or 50)))
    local_prof = compute_local_pilot_profile(db_path=db_path, profile_path=profile_path)
    ident = load_local_identity(profile_path=profile_path)
    local_pid = local_prof["pilot_id"]

    career_summary = None
    try:
        import flight_points_engine
        career_summary = flight_points_engine.get_career_summary(db_path=db_path)
    except Exception:
        career_summary = None

    # 1. Try live Supabase REST fetch (strict 5s timeout)
    try:
        status, raw_rows = _supabase_http_json(
            "GET",
            _build_supabase_query_url(cat, lim),
            timeout=timeout,
        )
        if status == 200 and isinstance(raw_rows, list):
            _save_cache_category(cat, raw_rows, cache_path=cache_path)
            entries, self_rank = _decorate_rows(raw_rows, local_pid, cat)
            return {
                "status": "ok",
                "mode": "SUPABASE_LIVE",
                "offline": False,
                "category": cat,
                "pilot_id": local_pid,
                "profile": ident,
                "local_profile": local_prof,
                "entries": entries,
                "total_pilots": len(entries),
                "self_rank": self_rank,
                "synced_at": ident.get("last_sync_utc") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "career_summary": career_summary,
            }
    except Exception as e:
        offline_err = str(e)
    else:
        offline_err = "Unexpected response from leaderboard service"

    # 2. Graceful offline fallback -> local cache (merged with fresh local pilot row) or local-only row
    cache = _load_cache(cache_path=cache_path)
    cached_cat = (cache.get("categories") or {}).get(cat) or {}
    cached_rows = cached_cat.get("rows") if isinstance(cached_cat.get("rows"), list) else None
    if not cached_rows:
        # Fallback to career_points cache re-sorted for requested category if available
        cp_cat = (cache.get("categories") or {}).get("career_points") or {}
        if isinstance(cp_cat.get("rows"), list) and cp_cat["rows"]:
            cached_rows = list(cp_cat["rows"])

    if cached_rows:
        merged: Dict[str, Dict[str, Any]] = {}
        for r in cached_rows:
            if isinstance(r, dict) and r.get("pilot_id"):
                merged[str(r["pilot_id"])] = dict(r)
        if local_prof["total_flights"] > 0 or local_pid in merged:
            merged[local_pid] = dict(local_prof)
        sorted_rows = _sort_and_filter_local_rows(list(merged.values()), cat, lim)
        entries, self_rank = _decorate_rows(sorted_rows, local_pid, cat)
        return {
            "status": "ok",
            "mode": "OFFLINE_CACHE",
            "offline": True,
            "offline_notice": "Offline — showing cached standings",
            "offline_error": offline_err,
            "category": cat,
            "pilot_id": local_pid,
            "profile": ident,
            "local_profile": local_prof,
            "entries": entries,
            "total_pilots": len(entries),
            "self_rank": self_rank,
            "synced_at": str(cached_cat.get("fetched_at") or cache.get("updated_at") or ident.get("last_sync_utc") or ""),
            "career_summary": career_summary,
        }

    # 3. Pure local offline fallback (first launch offline before any cache exists)
    local_only_rows = _sort_and_filter_local_rows([local_prof] if local_prof["total_flights"] > 0 else [], cat, lim)
    entries, self_rank = _decorate_rows(local_only_rows, local_pid, cat)
    return {
        "status": "ok",
        "mode": "OFFLINE_LOCAL",
        "offline": True,
        "offline_notice": "Offline — showing local profile only",
        "offline_error": offline_err,
        "category": cat,
        "pilot_id": local_pid,
        "profile": ident,
        "local_profile": local_prof,
        "entries": entries,
        "total_pilots": len(entries),
        "self_rank": self_rank,
        "synced_at": ident.get("last_sync_utc") or "",
        "career_summary": career_summary,
    }
