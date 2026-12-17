"""
Scenery X 2.0 | Mini-Batch 16A: Flight Benchmark & Telemetry Analysis Engine.

Provides:
1. 5-Phase Operational Flight Segmentation (live samples & retroactive CSVs):
   - GATE_APRON        : Gate / Apron (Origin)
   - TAXI_OUT          : Taxi Out
   - TAKEOFF_CLIMB     : Takeoff & Climb (50 ft <= AGL < 10,000 ft)
   - CRUISE            : Cruise (>= 10,000 ft or cruise plateau on short hops)
   - APPROACH_LANDING  : Approach, Landing & Taxi In (Destination)
2. FPS-Cap & Frame-Gen / VR-Reprojection Aware Bottleneck Detector:
   - Recognizes LOCKED AT TARGET CAP (Nominal Frame Pacing) with ZERO false frame time alarms
   - Accurately flags:
       * VRAM_SATURATION          (Rig VRAM peak >= 92%, critical >= 95%)
       * TRUE_CPU_MAINTHREAD      (Uncapped / below-cap native CPU mainthread bottleneck)
       * SMART_LOD_FG_MISMATCH    (Smart LOD satisfied only by FG FPS while base FPS / VRAM stressed)
       * STREAMING_IO_STUTTER     (base_fps p5 drops coinciding with > 800 Mbps streaming bursts)
3. Scenery X Airport Database & <= 35 NM Proximity Bleed Correlator:
   - Enriches Origin & Destination with installed package metadata (package_name, vendor, source_type, disk_size_mb)
   - Detects all enabled custom airport & metro city/landmark packages within <= 35 NM of DEP and ARR.
"""

from __future__ import annotations

import csv
import json
import math
import os
import re
import sqlite3
import statistics
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

try:
    import telemetry_radar
except Exception:
    telemetry_radar = None


SCHEMA_VERSION = "16B.1"

# Standard operational phase ordering
PHASE_ORDER = (
    "GATE_APRON",
    "TAXI_OUT",
    "TAKEOFF_CLIMB",
    "CRUISE",
    "APPROACH_LANDING",
)

# Metro-area landmark keywords for catching nearby non-airport city/bridge/landmark packs
_METRO_KEYWORDS_BY_ICAO_PREFIX_OR_CITY = {
    "new york": ("nyc", "newyork", "new-york", "new_york", "manhattan", "brooklyn", "hudson", "statue-of-liberty", "liberty"),
    "newark": ("nyc", "newyork", "new-york", "new_york", "manhattan", "hudson", "newark"),
    "paris": ("paris", "eiffel", "seine", "ile-de-france"),
    "london": ("london", "thames", "heathrow-city", "orl-london", "orb-london"),
    "tokyo": ("tokyo", "haneda-city", "shinjuku", "yokohama"),
    "los angeles": ("los-angeles", "losangeles", "socal", "hollywood"),
    "chicago": ("chicago", "midway-city"),
    "miami": ("miami", "miami-city", "south-florida"),
    "dubai": ("dubai", "burj", "palm-jumeirah"),
    "frankfurt": ("frankfurt", "mainhattan"),
    "sydney": ("sydney", "harbour"),
    "hong kong": ("hong-kong", "hongkong", "kowloon", "victoria-harbour"),
    "singapore": ("singapore", "marina-bay"),
    "las vegas": ("las-vegas", "lasvegas", "vegas"),
    "seattle": ("seattle", "puget"),
    "san francisco": ("san-francisco", "sanfrancisco", "bay-area", "golden-gate"),
    "toronto": ("toronto", "cn-tower"),
    "rome": ("rome", "roma"),
    "athens": ("athens", "acropolis"),
    "budapest": ("budapest", "danube"),
    "vienna": ("vienna", "wien"),
}


def _safe_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    if val is None or val == "":
        return default
    try:
        v = float(val)
        return v if math.isfinite(v) else default
    except Exception:
        return default


def _safe_int(val: Any, default: Optional[int] = None) -> Optional[int]:
    fv = _safe_float(val, None)
    return int(round(fv)) if fv is not None else default


def _haversine_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r_nm = 3440.065
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r_nm * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _percentile(vals: List[float], pct: float) -> Optional[float]:
    if not vals:
        return None
    s = sorted(vals)
    if len(s) == 1:
        return round(s[0], 1)
    pos = (max(0.0, min(100.0, pct)) / 100.0) * (len(s) - 1)
    lo = int(math.floor(pos))
    hi = min(len(s) - 1, lo + 1)
    frac = pos - lo
    return round(s[lo] + (s[hi] - s[lo]) * frac, 1)


def _low_pct_avg(vals: List[float], pct: float = 5.0) -> Optional[float]:
    """Mean of lowest `pct`% samples (e.g. 5% Low FPS stutter metric)."""
    if not vals:
        return None
    s = sorted(vals)
    k = max(1, int(math.ceil(len(s) * (pct / 100.0))))
    return round(sum(s[:k]) / k, 1)


def parse_size_str_to_mb(size_str: Any) -> float:
    """Converts Scenery X size strings ('329.1 MB', '1.08 GB', '1012 KB', 'Streamed') into MB."""
    if isinstance(size_str, (int, float)):
        return round(max(0.0, float(size_str)), 2)
    txt = str(size_str or "").strip().upper()
    if not txt or "STREAM" in txt or txt in ("N/A", "--", "DEFAULT"):
        return 0.0
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*(TB|GB|MB|KB|B)\b", txt)
    if not m:
        return 0.0
    val = float(m.group(1))
    unit = m.group(2)
    if unit == "TB":
        return round(val * 1024.0 * 1024.0, 2)
    if unit == "GB":
        return round(val * 1024.0, 2)
    if unit == "MB":
        return round(val, 2)
    if unit == "KB":
        return round(val / 1024.0, 2)
    return round(val / (1024.0 * 1024.0), 3)


def normalize_sample_dict(raw: Dict[str, Any], idx: int = 0) -> Dict[str, Any]:
    """Normalizes both in-memory tracker samples and CSV DictReader rows to a canonical schema."""
    el = _safe_float(raw.get("elapsed_sec") if raw.get("elapsed_sec") is not None else raw.get("elapsed"), idx * 0.5)
    if el is None:
        el = idx * 0.5
    disp_fps = _safe_float(raw.get("displayed_fps") if raw.get("displayed_fps") is not None else raw.get("disp_fps"), None)
    base_fps = _safe_float(raw.get("base_fps"), None)
    mt_ms = _safe_float(raw.get("main_thread_ms") if raw.get("main_thread_ms") is not None else raw.get("mt_ms"), None)
    agl_ft = _safe_float(raw.get("agl_ft") if raw.get("agl_ft") is not None else raw.get("agl"), None)
    fpm = _safe_float(raw.get("fpm"), 0.0)
    gs_kts = _safe_float(
        raw.get("ground_speed_kts")
        if raw.get("ground_speed_kts") is not None
        else (raw.get("groundspeed_kts") if raw.get("groundspeed_kts") is not None else raw.get("gs_kts")),
        None,
    )
    tlod = _safe_float(raw.get("tlod"), None)
    olod = _safe_float(raw.get("olod"), None)
    vram_used = _safe_float(raw.get("vram_used_mb") if raw.get("vram_used_mb") is not None else raw.get("vram_used"), 0.0) or 0.0
    vram_total = _safe_float(raw.get("vram_total_mb") if raw.get("vram_total_mb") is not None else raw.get("vram_total"), 0.0) or 0.0
    vram_pct = _safe_float(raw.get("vram_pct"), None)
    if vram_pct is None and vram_total > 0 and vram_used > 0:
        vram_pct = round((vram_used / vram_total) * 100.0, 1)
    msfs_vram = _safe_float(raw.get("msfs_vram_mb") if raw.get("msfs_vram_mb") is not None else raw.get("msfs_vram"), 0.0) or 0.0
    io_mbps = _safe_float(raw.get("cache_read_mbps") if raw.get("cache_read_mbps") is not None else raw.get("io_stream_mbps"), 0.0) or 0.0
    gpu_util = _safe_float(raw.get("gpu_util_pct") if raw.get("gpu_util_pct") is not None else raw.get("gpu_util"), None)
    cpu_util = _safe_float(raw.get("msfs_cpu_pct") if raw.get("msfs_cpu_pct") is not None else raw.get("cpu_util"), None)
    is_vr = bool(_safe_int(raw.get("is_vr"), 0))
    is_paused = bool(_safe_int(raw.get("is_paused"), 0))
    fg_mode = str(raw.get("fg_mode") or "").strip()
    mode_col = str(raw.get("mode") or "").strip()
    lat = _safe_float(raw.get("lat") if raw.get("lat") is not None else raw.get("latitude"), None)
    lon = _safe_float(raw.get("lon") if raw.get("lon") is not None else raw.get("longitude"), None)

    return {
        "idx": idx,
        "elapsed_sec": float(el),
        "time_str": str(raw.get("time_str") or ""),
        "mode": mode_col,
        "displayed_fps": disp_fps,
        "base_fps": base_fps,
        "main_thread_ms": mt_ms,
        "tlod": tlod,
        "olod": olod,
        "agl_ft": agl_ft,
        "fpm": fpm,
        "gs_kts": gs_kts,
        "lat": lat,
        "lon": lon,
        "vram_used_mb": vram_used,
        "vram_total_mb": vram_total,
        "vram_pct": vram_pct,
        "msfs_vram_mb": msfs_vram,
        "io_stream_mbps": io_mbps,
        "gpu_util_pct": gpu_util,
        "cpu_util_pct": cpu_util,
        "fg_mode": fg_mode,
        "is_vr": is_vr,
        "is_paused": is_paused,
    }


def _is_missing_icao(code: Any) -> bool:
    s = str(code or "").strip().upper()
    return (not s) or len(s) != 4 or s in ("UNKNOWN", "UNK", "DEP", "ARR", "NONE", "NULL", "N/A")


def _parse_local_timestamp_str(ts_str: str) -> Optional[float]:
    txt = str(ts_str or "").strip()
    if not txt:
        return None
    for fmt in ("%Y-%m-%d_%H-%M-%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(txt[:19], fmt).timestamp()
        except Exception:
            pass
    m = re.search(r"(\d{4}-\d{2}-\d{2})[_ T](\d{2})[-:](\d{2})[-:](\d{2})", txt)
    if m:
        try:
            return datetime.strptime(f"{m.group(1)} {m.group(2)}:{m.group(3)}:{m.group(4)}", "%Y-%m-%d %H:%M:%S").timestamp()
        except Exception:
            pass
    return None


def _lookup_nearest_airport_12nm(lat: float, lon: float, max_nm: float = 12.0) -> Optional[str]:
    if lat is None or lon is None or (abs(lat) < 0.01 and abs(lon) < 0.01):
        return None
    # Fast read-only check against installed_airports.json + airports.json without triggering SimConnect side effects
    best_ic = None
    best_d = float(max_nm)
    for ap in _load_installed_airports_db():
        alat = _safe_float(ap.get("lat"), None)
        alon = _safe_float(ap.get("lon"), None)
        if alat is None or alon is None:
            continue
        d = _haversine_nm(lat, lon, alat, alon)
        if d <= best_d:
            best_d = d
            best_ic = str(ap.get("icao") or "").strip().upper()
    if best_ic and not _is_missing_icao(best_ic):
        return best_ic
    # Check global airports.json database (19,980+ airports) directly
    for cand_path in (
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "airports.json"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "airports.json"),
        os.path.join(_get_sceneryx_appdata_dir(), "airports.json"),
    ):
        if not os.path.isfile(cand_path):
            continue
        try:
            with open(cand_path, "r", encoding="utf-8", errors="ignore") as f:
                raw = json.load(f)
            entries = raw.values() if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
            for ap in entries:
                if not isinstance(ap, dict):
                    continue
                alat = _safe_float(ap.get("lat") if ap.get("lat") is not None else ap.get("latitude"), None)
                alon = _safe_float(ap.get("lon") if ap.get("lon") is not None else ap.get("longitude"), None)
                if alat is None or alon is None:
                    continue
                d = _haversine_nm(lat, lon, alat, alon)
                if d <= best_d:
                    best_d = d
                    best_ic = str(ap.get("icao") or ap.get("ident") or "").strip().upper()
            if best_ic and not _is_missing_icao(best_ic):
                return best_ic
        except Exception:
            pass
    # Final fallback if flight_perf_tracker is already loaded in-process
    import sys as _sys
    if "flight_perf_tracker" in _sys.modules:
        try:
            _fpt = _sys.modules["flight_perf_tracker"]
            icao, _name, _dist_nm = _fpt.find_nearest_airport(lat, lon, max_dist_nm=max_nm)
            if icao and not _is_missing_icao(icao):
                return str(icao).strip().upper()
        except Exception:
            pass
    return best_ic if best_ic and not _is_missing_icao(best_ic) else None


def resolve_missing_route_icaos(
    dep: Any = "",
    arr: Any = "",
    samples: Optional[List[Dict[str, Any]]] = None,
    csv_path: Optional[str] = None,
    session_info: Optional[Dict[str, Any]] = None,
    logbook_db_path: Optional[str] = None,
    allow_live_dispatch: Optional[bool] = None,
) -> Tuple[str, str, str]:
    """
    Mini-Batch 16E STEP A | Strict 4-tier fallback chain to eliminate `UNKNOWN -> LFBD`:
      1. Active leg in DISPATCH / session_info (live sessions or explicitly matching endpoints)
      2. Loaded SimBrief OFP origin / destination
      3. Nearest airport spatial lookup (<= 12 NM) from first/last recorded GPS coordinates
      4. PILOT HUB SQLite logbook (`logbook.db` `flights` table) matched within +-20 min of CSV timestamps
    Returns `(resolved_dep, resolved_arr, source_tag)`.
    """
    si = session_info or {}
    dep_u = "" if _is_missing_icao(dep) else str(dep).strip().upper()
    arr_u = "" if _is_missing_icao(arr) else str(arr).strip().upper()
    if dep_u and arr_u:
        return dep_u, arr_u, "existing"

    sources: List[str] = []

    # Determine whether this is a live / recent recording (safe to query live DISPATCH / SimBrief)
    if allow_live_dispatch is None:
        if csv_path and os.path.isfile(csv_path):
            try:
                allow_live_dispatch = (time.time() - os.path.getmtime(csv_path)) <= 1800.0
            except Exception:
                allow_live_dispatch = False
        else:
            allow_live_dispatch = True

    # Tier 1: session_info & active DISPATCH rotation
    for k in ("dep", "cur_dep", "dispatch_dep", "simbrief_dep", "origin_icao"):
        if not dep_u and not _is_missing_icao(si.get(k)):
            dep_u = str(si.get(k)).strip().upper()
            sources.append(f"session:{k}")
    for k in ("arr", "cur_arr", "dispatch_arr", "simbrief_arr", "dest_icao"):
        if not arr_u and not _is_missing_icao(si.get(k)):
            arr_u = str(si.get(k)).strip().upper()
            sources.append(f"session:{k}")

    if (not dep_u or not arr_u) and allow_live_dispatch:
        try:
            import flight_remote_server as _frs
            if hasattr(_frs, "get_dispatch_rotation_telemetry_snapshot"):
                rot = _frs.get_dispatch_rotation_telemetry_snapshot()
                if isinstance(rot, dict) and rot.get("has_rotation"):
                    legs = rot.get("legs") or []
                    act_i = int(rot.get("active_flight_leg_index") or 0)
                    cand_legs = []
                    if 0 <= act_i < len(legs):
                        cand_legs.append(legs[act_i])
                    cand_legs.extend(lg for idx, lg in enumerate(legs) if idx != act_i)
                    for lg in cand_legs:
                        if not isinstance(lg, dict):
                            continue
                        ld = str(lg.get("dep_icao") or "").strip().upper()
                        la = str(lg.get("arr_icao") or "").strip().upper()
                        if _is_missing_icao(ld) and _is_missing_icao(la):
                            continue
                        # Match known endpoint if one is known, else take active leg
                        if (arr_u and la == arr_u and not _is_missing_icao(ld)) or (not arr_u and not dep_u and not _is_missing_icao(ld)):
                            if not dep_u and not _is_missing_icao(ld):
                                dep_u = ld
                                sources.append("dispatch")
                        if (dep_u and ld == dep_u and not _is_missing_icao(la)) or (not arr_u and dep_u == ld and not _is_missing_icao(la)):
                            if not arr_u and not _is_missing_icao(la):
                                arr_u = la
                                sources.append("dispatch")
                        if dep_u and arr_u:
                            break
        except Exception:
            pass

    # Tier 2: Active SimBrief OFP (for live / recent sessions)
    if (not dep_u or not arr_u) and allow_live_dispatch:
        try:
            import flight_perf_tracker as _fpt
            sb = _fpt.get_simbrief_flight_plan()
            if isinstance(sb, dict):
                sb_d = str((sb.get("origin") or {}).get("icao_code") or sb.get("orig") or "").strip().upper()
                sb_a = str((sb.get("destination") or {}).get("icao_code") or sb.get("dest") or "").strip().upper()
                if not dep_u and not _is_missing_icao(sb_d) and (not arr_u or sb_a == arr_u):
                    dep_u = sb_d
                    sources.append("simbrief")
                if not arr_u and not _is_missing_icao(sb_a) and (not dep_u or sb_d == dep_u):
                    arr_u = sb_a
                    sources.append("simbrief")
        except Exception:
            pass

    # Tier 3: Nearest airport spatial lookup (<= 12 NM) from first/last recorded GPS
    if not dep_u or not arr_u:
        start_pt = si.get("first_ground_gps") or si.get("first_valid_gps")
        end_pt = si.get("last_ground_gps") or si.get("last_valid_gps")
        if samples:
            if not start_pt:
                for s in samples:
                    slat = _safe_float(s.get("lat") if s.get("lat") is not None else s.get("latitude"), None)
                    slon = _safe_float(s.get("lon") if s.get("lon") is not None else s.get("longitude"), None)
                    if slat is not None and slon is not None and (abs(slat) > 0.01 or abs(slon) > 0.01):
                        start_pt = (slat, slon)
                        break
            if not end_pt:
                for s in reversed(samples):
                    slat = _safe_float(s.get("lat") if s.get("lat") is not None else s.get("latitude"), None)
                    slon = _safe_float(s.get("lon") if s.get("lon") is not None else s.get("longitude"), None)
                    agl = _safe_float(s.get("agl_ft") if s.get("agl_ft") is not None else s.get("agl"), None)
                    if slat is not None and slon is not None and (abs(slat) > 0.01 or abs(slon) > 0.01):
                        if agl is None or agl < 120.0:
                            end_pt = (slat, slon)
                            break
        if not dep_u and isinstance(start_pt, (list, tuple)) and len(start_pt) >= 2:
            near_d = _lookup_nearest_airport_12nm(float(start_pt[0]), float(start_pt[1]), max_nm=12.0)
            if near_d:
                dep_u = near_d
                sources.append("gps_12nm")
        if not arr_u and isinstance(end_pt, (list, tuple)) and len(end_pt) >= 2:
            near_a = _lookup_nearest_airport_12nm(float(end_pt[0]), float(end_pt[1]), max_nm=12.0)
            if near_a and near_a != dep_u:
                arr_u = near_a
                sources.append("gps_12nm")

    # Tier 4: PILOT HUB SQLite logbook (`logbook.db` `flights` table) timestamp + endpoint match
    if not dep_u or not arr_u:
        ldb = logbook_db_path or os.path.join(_get_sceneryx_appdata_dir(), "logbook.db")
        if ldb and os.path.isfile(ldb):
            ref_end_ts_list: List[float] = []
            start_ts = _parse_local_timestamp_str(str(si.get("start_time") or ""))
            if csv_path:
                if start_ts is None:
                    start_ts = _parse_local_timestamp_str(os.path.basename(csv_path))
                if os.path.isfile(csv_path):
                    try:
                        ref_end_ts_list.append(os.path.getmtime(csv_path))
                    except Exception:
                        pass
            if start_ts is not None:
                dur_s = 0.0
                if samples:
                    try:
                        dur_s = max(float(s.get("elapsed_sec") or s.get("elapsed") or 0.0) for s in samples)
                    except Exception:
                        dur_s = 0.0
                ref_end_ts_list.append(start_ts + dur_s)
                ref_end_ts_list.append(start_ts)
            if not ref_end_ts_list and allow_live_dispatch:
                ref_end_ts_list.append(time.time())

            ac_hint = re.sub(r"[^a-z0-9]", "", str(si.get("aircraft") or si.get("aircraft_model") or "").lower())
            if ref_end_ts_list:
                try:
                    conn = sqlite3.connect(f"file:{ldb}?mode=ro", uri=True, timeout=2.0)
                    rows = conn.execute(
                        "SELECT dep_icao, arr_icao, aircraft_title, aircraft_icao, completed_unix_ts, actual_block_min "
                        "FROM flights WHERE completed_unix_ts IS NOT NULL"
                    ).fetchall()
                    conn.close()
                    best_match = None
                    best_score = 1e12
                    for r_dep, r_arr, r_ac_title, r_ac_icao, r_ts, r_blk in rows:
                        rd = str(r_dep or "").strip().upper()
                        ra = str(r_arr or "").strip().upper()
                        if _is_missing_icao(rd) or _is_missing_icao(ra):
                            continue
                        if arr_u and ra != arr_u:
                            continue
                        if dep_u and rd != dep_u:
                            continue
                        try:
                            r_ts_f = float(r_ts)
                        except Exception:
                            continue
                        min_dt = min(abs(r_ts_f - rt) for rt in ref_end_ts_list)
                        # Match within +-20 min (1200s) of flight end or start
                        if min_dt > 1200.0:
                            continue
                        # Bonus preference if aircraft title/icao matches
                        r_ac_norm = re.sub(r"[^a-z0-9]", "", f"{r_ac_title or ''} {r_ac_icao or ''}".lower())
                        ac_penalty = 0.0
                        if ac_hint and r_ac_norm and (ac_hint[:6] not in r_ac_norm and r_ac_norm[:6] not in ac_hint):
                            ac_penalty = 300.0
                        score = min_dt + ac_penalty
                        if score < best_score:
                            best_score = score
                            best_match = (rd, ra)
                    if best_match:
                        if not dep_u:
                            dep_u = best_match[0]
                            sources.append("logbook_db")
                        if not arr_u:
                            arr_u = best_match[1]
                            sources.append("logbook_db")
                except Exception:
                    pass

    return dep_u or "UNKNOWN", arr_u or "UNKNOWN", "+".join(dict.fromkeys(sources)) or "unresolved"


def load_csv_samples_for_analysis(csv_path: str) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Loads a benchmark CSV (full resolution) and extracts filename/header metadata."""
    samples: List[Dict[str, Any]] = []
    meta: Dict[str, Any] = {
        "csv_path": csv_path,
        "dep": "",
        "arr": "",
        "aircraft": "",
        "mode_str": "",
        "has_vr": False,
        "has_groundspeed_col": False,
    }
    if not csv_path or not os.path.isfile(csv_path):
        return samples, meta

    # Parse Report_<DEP>_<ARR>_<AIRCRAFT>_<YYYY-MM-DD>_... filename conventions
    bn = os.path.basename(csv_path)
    stem = os.path.splitext(bn)[0]
    m_fn = re.match(r"^Report_(?:HWI_)?([A-Z0-9]{3,4})_([A-Z0-9]{3,4})_(.+?)_\d{4}-\d{2}-\d{2}", stem, re.I)
    if m_fn:
        meta["dep"] = m_fn.group(1).upper()
        meta["arr"] = m_fn.group(2).upper()
        meta["aircraft"] = m_fn.group(3).replace("_", "-")

    with open(csv_path, "r", encoding="utf-8", errors="ignore") as f:
        reader = csv.DictReader(f)
        fieldnames = [str(c or "").strip().lower() for c in (reader.fieldnames or [])]
        meta["has_groundspeed_col"] = any(c in fieldnames for c in ("ground_speed_kts", "groundspeed_kts", "gs_kts"))
        for idx, row in enumerate(reader):
            if not row:
                continue
            s = normalize_sample_dict(row, idx=idx)
            if s["is_paused"]:
                continue
            if not meta["mode_str"] and s["mode"]:
                meta["mode_str"] = s["mode"]
            if s["is_vr"]:
                meta["has_vr"] = True
            samples.append(s)

    return samples, meta


def extract_profile_frame_pacing_context(
    samples: List[Dict[str, Any]],
    session_info: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Extracts active FPS cap (`max_fps_cap`), Frame Generation / OFXR multiplier (`frame_gen_multiplier`),
    VR state, and Smart LOD configuration from `session_info` + observed telemetry samples.
    """
    si = session_info or {}
    gp = si.get("graphics_profile") if isinstance(si.get("graphics_profile"), dict) else {}
    sl = si.get("smart_lod") if isinstance(si.get("smart_lod"), dict) else {}
    sl_cfg = sl.get("config") if isinstance(sl.get("config"), dict) else {}

    is_vr = bool(
        si.get("has_vr")
        or si.get("is_vr")
        or gp.get("is_vr")
        or sl.get("is_vr")
        or any(bool(s.get("is_vr")) for s in samples)
    )

    max_fps_cap: Optional[float] = None
    cap_source = "uncapped"
    profile_fg_mult = 1
    profile_fg_label = ""

    # 1. Explicit graphics_profile.settings lookup (authoritative)
    settings_list = gp.get("settings") if isinstance(gp.get("settings"), list) else []
    for item in settings_list:
        if not isinstance(item, dict):
            continue
        k = str(item.get("key") or "").strip().lower()
        val_str = str(item.get("value") or "").strip()
        raw_str = str(item.get("raw_value") or "").strip()
        if k in ("max_frame_rate", "max_fps", "fps_cap", "frame_rate_limit", "max_frame_rate_vr", "max_frame_rate_2d"):
            num = _safe_float(raw_str, None)
            if num is None:
                m = re.search(r"(\d+(?:\.\d+)?)", val_str)
                if m:
                    num = float(m.group(1))
            if num is not None and 15.0 <= num <= 240.0:
                max_fps_cap = round(num, 1)
                cap_source = f"profile:{k}"
        elif k in ("ofxr_frame_gen", "frame_generation", "dlss_frame_gen", "fg_mode"):
            m_fg = re.search(r"(\d+)\s*x", f"{raw_str} {val_str}", re.I)
            if m_fg:
                mult = int(m_fg.group(1))
                if mult > profile_fg_mult:
                    profile_fg_mult = mult
                    profile_fg_label = f"OFXR {mult}X" if "ofxr" in k else f"FG {mult}X"

    # 2. Explicit session_info override or graphics profile name heuristic (e.g. "VR OFXR_X3_90hz_30fps")
    if max_fps_cap is None and si.get("max_fps_cap") is not None:
        num = _safe_float(si.get("max_fps_cap"), None)
        if num is not None and 15.0 <= num <= 240.0:
            max_fps_cap = round(num, 1)
            cap_source = "session_info"

    prof_name = str(gp.get("name") or gp.get("id") or sl.get("nominal_profile") or "").strip()
    if max_fps_cap is None and prof_name:
        m_cap = re.search(r"(\d{2,3})\s*fps", prof_name, re.I)
        if m_cap:
            num = float(m_cap.group(1))
            if 15.0 <= num <= 240.0:
                max_fps_cap = round(num, 1)
                cap_source = "profile_name"

    if profile_fg_mult == 1 and prof_name:
        m_ofxr = re.search(r"ofxr[_\s-]*x?(\d+)", prof_name, re.I)
        if m_ofxr:
            profile_fg_mult = max(1, int(m_ofxr.group(1)))
            if profile_fg_mult >= 2:
                profile_fg_label = f"OFXR {profile_fg_mult}X"

    # 3. Observed CSV fg_mode & displayed/base ratio
    fg_counts: Dict[str, int] = {}
    base_vals = [float(s["base_fps"]) for s in samples if s.get("base_fps") is not None and float(s["base_fps"]) > 0]
    disp_vals = [float(s["displayed_fps"]) for s in samples if s.get("displayed_fps") is not None and float(s["displayed_fps"]) > 0]
    for s in samples:
        fm = str(s.get("fg_mode") or "").strip()
        if fm and fm.upper() not in ("NATIVE", "NONE", "OFF", "1X"):
            fg_counts[fm] = fg_counts.get(fm, 0) + 1

    obs_fg_mult = 1
    obs_fg_label = ""
    if fg_counts:
        obs_fg_label = max(fg_counts.items(), key=lambda kv: kv[1])[0]
        m_x = re.search(r"(\d+)\s*x", obs_fg_label, re.I)
        obs_fg_mult = int(m_x.group(1)) if m_x else 2
    if base_vals and disp_vals and len(base_vals) == len(disp_vals):
        avg_b = sum(base_vals) / len(base_vals)
        avg_d = sum(disp_vals) / len(disp_vals)
        if avg_b > 0 and avg_d >= avg_b * 1.45:
            obs_fg_mult = max(obs_fg_mult, int(round(avg_d / avg_b)))

    # 4. Inferred cap fallback when UserCfg.opt cap is OFF/0 (e.g., OpenXR / Pimax Play / RivaTuner / NVCP cap)
    #    First check tight hard-cap lock (>= 80% within +-1.2 FPS of standard cap)
    if max_fps_cap is None and len(base_vals) >= 15:
        for cand in (30.0, 36.0, 40.0, 45.0, 60.0, 72.0):
            near = sum(1 for v in base_vals if abs(v - cand) <= 1.2)
            above = sum(1 for v in base_vals if v > cand + 1.5)
            if (near / len(base_vals)) >= 0.80 and (above / len(base_vals)) <= 0.03:
                max_fps_cap = cand
                cap_source = "inferred_cap_lock"
                break

    #    Mini-Batch 16E STEP B: Smart VR Baseline Detection (30 / 36 / 45 FPS) when VR cap is external/OFF
    #    Prevents false-red frame time alarms on smooth ~30-34 FPS VR sessions!
    if max_fps_cap is None and is_vr:
        if len(base_vals) >= 10:
            air_vals = [
                float(s["base_fps"]) for s in samples
                if s.get("base_fps") is not None and float(s["base_fps"]) > 0
                and s.get("agl_ft") is not None and float(s["agl_ft"]) >= 2500.0
            ]
            ref_vals = air_vals if len(air_vals) >= 10 else base_vals
            plateau_med = float(statistics.median(ref_vals))
            p80_ref = float(_percentile(ref_vals, 80.0) or plateau_med)
            if plateau_med <= 35.5 and p80_ref <= 38.5:
                max_fps_cap = 30.0
                cap_source = "inferred_vr_30fps"
            elif plateau_med <= 41.5 and p80_ref <= 44.5:
                max_fps_cap = 36.0
                cap_source = "inferred_vr_36fps"
            elif plateau_med <= 50.0 and p80_ref <= 55.0:
                max_fps_cap = 45.0
                cap_source = "inferred_vr_45fps"
            else:
                max_fps_cap = 45.0
                cap_source = "vr_default_45fps"
        else:
            max_fps_cap = 30.0
            cap_source = "vr_default_30fps"

    # Smart LOD target FPS extraction
    sl_enabled = bool(sl.get("enabled") or si.get("autofps_active"))
    sl_mode = str(sl.get("mode") or sl_cfg.get("mode") or "IFR").strip().upper()
    sl_safe_ro = bool((sl.get("memory") or {}).get("safe_read_only")) if isinstance(sl.get("memory"), dict) else False
    sl_target_fps: Optional[float] = None
    if sl_cfg:
        # Note: Smart LOD in IFR mode uses ifr_target_fps; in VR, vr_target_fps may also be set
        if sl_mode == "VFR" and sl_cfg.get("vfr_target_fps") is not None:
            sl_target_fps = _safe_float(sl_cfg.get("vfr_target_fps"), None)
        elif sl_cfg.get("ifr_target_fps") is not None:
            sl_target_fps = _safe_float(sl_cfg.get("ifr_target_fps"), None)
        if is_vr and sl_cfg.get("vr_target_fps") is not None:
            # Record both vr_target_fps and mode target for mismatch auditing
            vr_tfps = _safe_float(sl_cfg.get("vr_target_fps"), None)
            if sl_target_fps is None:
                sl_target_fps = vr_tfps
    else:
        vr_tfps = None

    effective_fg_mult = max(1, profile_fg_mult, obs_fg_mult)
    if profile_fg_label and obs_fg_label and profile_fg_label.upper() not in obs_fg_label.upper():
        fg_display_label = f"{profile_fg_label} / {obs_fg_label}"
    else:
        fg_display_label = profile_fg_label or obs_fg_label or (f"FG ({effective_fg_mult}X)" if effective_fg_mult >= 2 else "Native (1X)")

    target_fps = float(max_fps_cap) if (max_fps_cap and max_fps_cap > 0) else (30.0 if is_vr else 60.0)
    target_frame_budget_ms = round(1000.0 / target_fps, 2)

    return {
        "is_vr": is_vr,
        "profile_name": prof_name or ("VR Profile" if is_vr else "2D Profile"),
        "max_fps_cap": max_fps_cap,
        "cap_source": cap_source,
        "target_fps": target_fps,
        "target_frame_budget_ms": target_frame_budget_ms,
        "frame_gen_multiplier": effective_fg_mult,
        "profile_fg_multiplier": profile_fg_mult,
        "observed_fg_multiplier": obs_fg_mult,
        "frame_gen_label": fg_display_label,
        "ofxr_running": bool(sl.get("ofxr_running")),
        "smart_lod_enabled": sl_enabled,
        "smart_lod_mode": sl_mode,
        "smart_lod_target_fps": sl_target_fps,
        "smart_lod_vr_target_fps": _safe_float(sl_cfg.get("vr_target_fps"), None) if sl_cfg else None,
        "smart_lod_safe_read_only": sl_safe_ro,
    }


def _evaluate_bottlenecks_for_slice(
    slice_samples: List[Dict[str, Any]],
    ctx: Dict[str, Any],
    phase_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Runs FPS-cap & Frame-Gen aware bottleneck classification on a set of samples
    (either a single operational phase or the entire flight).
    """
    if not slice_samples:
        return {
            "cap_locked": False,
            "frame_pacing_verdict": "NO_DATA",
            "frame_pacing_label": "No telemetry samples",
            "health_status": "NO_DATA",
            "bottleneck_codes": [],
            "findings": [],
        }

    base_vals = [float(s["base_fps"]) for s in slice_samples if s.get("base_fps") is not None and float(s["base_fps"]) > 0]
    disp_vals = [float(s["displayed_fps"]) for s in slice_samples if s.get("displayed_fps") is not None and float(s["displayed_fps"]) > 0]
    mt_vals = [float(s["main_thread_ms"]) for s in slice_samples if s.get("main_thread_ms") is not None and float(s["main_thread_ms"]) > 0]
    gpu_vals = [float(s["gpu_util_pct"]) for s in slice_samples if s.get("gpu_util_pct") is not None]
    vram_used_vals = [float(s["vram_used_mb"]) for s in slice_samples if s.get("vram_used_mb") is not None and float(s["vram_used_mb"]) > 0]
    vram_tot_vals = [float(s["vram_total_mb"]) for s in slice_samples if s.get("vram_total_mb") is not None and float(s["vram_total_mb"]) > 0]
    vram_pct_vals = [float(s["vram_pct"]) for s in slice_samples if s.get("vram_pct") is not None and float(s["vram_pct"]) > 0]
    tlod_vals = [float(s["tlod"]) for s in slice_samples if s.get("tlod") is not None]
    olod_vals = [float(s["olod"]) for s in slice_samples if s.get("olod") is not None]
    io_vals = [float(s["io_stream_mbps"]) for s in slice_samples if s.get("io_stream_mbps") is not None]

    base_fps_avg = round(sum(base_vals) / len(base_vals), 1) if base_vals else None
    base_fps_p5 = _low_pct_avg(base_vals, 5.0)
    disp_fps_avg = round(sum(disp_vals) / len(disp_vals), 1) if disp_vals else None
    mt_avg = round(sum(mt_vals) / len(mt_vals), 1) if mt_vals else None
    mt_p95 = _percentile(mt_vals, 95.0)
    gpu_avg = round(sum(gpu_vals) / len(gpu_vals), 1) if gpu_vals else None
    vram_peak_mb = round(max(vram_used_vals), 1) if vram_used_vals else None
    vram_total_mb = round(max(vram_tot_vals), 1) if vram_tot_vals else None
    vram_pct_peak = round(max(vram_pct_vals), 1) if vram_pct_vals else (
        round((vram_peak_mb / vram_total_mb) * 100.0, 1) if (vram_peak_mb and vram_total_mb) else None
    )
    tlod_avg = round(sum(tlod_vals) / len(tlod_vals), 1) if tlod_vals else None
    olod_avg = round(sum(olod_vals) / len(olod_vals), 1) if olod_vals else None
    io_peak = round(max(io_vals), 1) if io_vals else 0.0

    max_cap = ctx.get("max_fps_cap")
    target_fps = float(ctx.get("target_fps") or max_cap or (30.0 if ctx.get("is_vr") else 60.0))
    budget_ms = float(ctx.get("target_frame_budget_ms") or round(1000.0 / target_fps, 2))
    fg_mult = int(ctx.get("frame_gen_multiplier") or 1)
    is_vr = bool(ctx.get("is_vr"))

    # --- 1. FPS-CAP LOCK CHECK (ZERO FALSE MAINTHREAD ALARMS!) ---
    cap_locked = False
    if max_cap and budget_ms and base_fps_avg is not None and mt_avg is not None:
        if base_fps_avg >= (target_fps * 0.95) and mt_avg <= (budget_ms + 2.0):
            cap_locked = True

    if cap_locked:
        frame_pacing_verdict = "LOCKED_AT_TARGET_CAP"
        frame_pacing_label = (
            f"LOCKED AT TARGET CAP (Nominal Frame Pacing) | "
            f"{base_fps_avg:.1f} / {int(round(target_fps))} Base FPS ({mt_avg:.1f} ms vs {budget_ms:.1f} ms budget)"
        )
    else:
        frame_pacing_verdict = "NOMINAL_UNCAPPED"
        frame_pacing_label = (
            f"Nominal Frame Pacing | {base_fps_avg:.1f} Base FPS ({mt_avg:.1f} ms avg)"
            if (base_fps_avg is not None and mt_avg is not None)
            else "Nominal Frame Pacing"
        )

    findings: List[Dict[str, Any]] = []
    codes: List[str] = []

    # --- 2. VRAM SATURATION / PAGING RISK (>= 92% high, >= 95% critical) ---
    if vram_pct_peak is not None and vram_pct_peak >= 92.0:
        sev = "CRITICAL" if vram_pct_peak >= 95.0 else "HIGH"
        codes.append("VRAM_SATURATION")
        peak_gb_dec = round((vram_peak_mb or 0.0) / 1000.0, 1)
        tot_gb_gib = round((vram_total_mb or 16384.0) / 1024.0, 1)
        vr_ctx = " in VR (high risk of PCIe spillover stutters & compositor reprojection hitches at the gate)" if is_vr else " (high risk of PCIe RAM paging stutters)"
        findings.append({
            "code": "VRAM_SATURATION",
            "title": "VRAM SATURATION / PAGING RISK",
            "severity": sev,
            "priority": 1 if sev == "CRITICAL" else 2,
            "phase_id": phase_id,
            "metric_summary": f"{vram_pct_peak:.1f}% Rig VRAM ({peak_gb_dec:.1f} GB / {tot_gb_gib:.1f} GB, {int(round(vram_peak_mb or 0)):,} MB)",
            "detail": (
                f"GPU Rig VRAM peaked at {vram_pct_peak:.1f}% ({peak_gb_dec:.1f} GB / {tot_gb_gib:.1f} GB){vr_ctx}. "
                "Reducing ground scenery footprint via Scenery Isolation or lowering ground OLOD/TLOD is strongly advised."
            ),
        })

    # --- 3. CPU-BOUND: HIGH FRAME TIME WITH GPU HEADROOM (STRICTLY CALIBRATED AGAINST target_fps / budget_ms!) ---
    if not cap_locked and base_fps_avg is not None and mt_avg is not None:
        is_true_cpu_bottleneck = False
        is_cpu_stressed = False
        if max_cap and budget_ms:
            if base_fps_avg < (target_fps * 0.82) and (
                mt_avg > (budget_ms + 3.0) or (mt_p95 is not None and mt_p95 > (budget_ms + 12.0))
            ):
                is_true_cpu_bottleneck = True
            elif base_fps_avg < (target_fps * 0.95) and (
                mt_avg > (budget_ms + 3.0) or (mt_p95 is not None and mt_p95 > (budget_ms + 10.0))
            ) and (gpu_avg is None or gpu_avg < 94.0):
                is_cpu_stressed = True
        else:
            uncapped_floor = 30.0 if is_vr else 40.0
            if base_fps_avg < (uncapped_floor * 0.82) and mt_avg > 28.0 and (gpu_avg is None or gpu_avg < 92.0):
                is_true_cpu_bottleneck = True
            elif base_fps_avg < (uncapped_floor * 0.95) and mt_avg > 32.0 and (gpu_avg is None or gpu_avg < 92.0):
                is_cpu_stressed = True

        if is_true_cpu_bottleneck:
            codes.append("TRUE_CPU_MAINTHREAD")
            frame_pacing_verdict = "TRUE_CPU_MAINTHREAD_BOTTLENECK"
            frame_pacing_label = f"CPU-BOUND: HIGH FRAME TIME WITH GPU HEADROOM ({mt_avg:.1f} ms avg / {mt_p95 or mt_avg:.1f} ms p95)"
            findings.append({
                "code": "TRUE_CPU_MAINTHREAD",
                "title": "CPU-BOUND: HIGH FRAME TIME WITH GPU HEADROOM",
                "severity": "CRITICAL" if (mt_p95 is not None and mt_p95 >= 50.0) else "HIGH",
                "priority": 2,
                "phase_id": phase_id,
                "metric_summary": f"{base_fps_avg:.1f} Base FPS, {mt_avg:.1f} ms avg / {mt_p95 or mt_avg:.1f} ms p95",
                "detail": (
                    f"Native simulation throughput fell below target ({base_fps_avg:.1f} Base FPS, frame time {mt_avg:.1f} ms avg, "
                    f"p95 {mt_p95 or mt_avg:.1f} ms) with GPU headroom remaining ({gpu_avg if gpu_avg is not None else '--'}% GPU)."
                ),
            })
        elif is_cpu_stressed:
            codes.append("CPU_MAINTHREAD_STRESS")
            frame_pacing_verdict = "CPU_MAINTHREAD_STRESS"
            frame_pacing_label = f"High frame time, likely CPU-bound ({base_fps_avg:.1f} Base FPS / {mt_avg:.1f} ms avg)"
            findings.append({
                "code": "CPU_MAINTHREAD_STRESS",
                "title": "HIGH FRAME TIME (LIKELY CPU-BOUND)",
                "severity": "HIGH",
                "priority": 2,
                "phase_id": phase_id,
                "metric_summary": f"{base_fps_avg:.1f} Base FPS, {mt_avg:.1f} ms avg / {mt_p95 or mt_avg:.1f} ms p95",
                "detail": (
                    f"Native framerate dipped below the {int(round(target_fps))} FPS target ({base_fps_avg:.1f} Base FPS, "
                    f"frame time {mt_avg:.1f} ms avg vs {budget_ms:.1f} ms budget)."
                ),
            })

    # --- 4. SMART LOD / FRAME-GEN MISMATCH ---
    sl_enabled = bool(ctx.get("smart_lod_enabled"))
    sl_target = ctx.get("smart_lod_target_fps")
    is_ground_phase = phase_id in (None, "GATE_APRON", "TAXI_OUT", "APPROACH_LANDING")
    if sl_enabled and fg_mult >= 2 and disp_fps_avg is not None and base_fps_avg is not None and is_ground_phase:
        fg_masks_base = bool(
            sl_target is not None
            and disp_fps_avg >= sl_target
            and base_fps_avg <= (sl_target * 0.85)
        )
        vram_needed_lower_lod = bool(
            vram_pct_peak is not None
            and vram_pct_peak >= 92.0
            and ((tlod_avg is not None and tlod_avg >= 95.0) or (olod_avg is not None and olod_avg >= 95.0))
        )
        if fg_masks_base and (vram_needed_lower_lod or (max_cap is not None and base_fps_avg <= max_cap + 0.5)):
            codes.append("SMART_LOD_FG_MISMATCH")
            ro_note = " (Smart LOD was also in Safe Read-Only mode)" if ctx.get("smart_lod_safe_read_only") else ""
            findings.append({
                "code": "SMART_LOD_FG_MISMATCH",
                "title": "SMART LOD / FRAME-GEN MISMATCH",
                "severity": "MEDIUM",
                "priority": 3,
                "phase_id": phase_id,
                "metric_summary": (
                    f"{disp_fps_avg:.0f} FG FPS vs {int(round(sl_target))} Target "
                    f"(Base {base_fps_avg:.1f} FPS, TLOD {int(round(tlod_avg or 0))} / OLOD {int(round(olod_avg or 0))})"
                ),
                "detail": (
                    f"Smart LOD target ({int(round(sl_target))} FPS) was satisfied only by Frame-Gen multiplied FPS "
                    f"({disp_fps_avg:.0f} FPS via {ctx.get('frame_gen_label')}), while native Base FPS stayed at {base_fps_avg:.1f} FPS "
                    f"and VRAM reached {vram_pct_peak or 0:.1f}% with ground TLOD {int(round(tlod_avg or 0))} / OLOD {int(round(olod_avg or 0))}{ro_note}."
                ),
            })

    # --- 5. STREAMING / DISK I/O STUTTER (16E: NEVER fire on healthy fast NVMe SSD reads!) ---
    # Fast local NVMe bursts (> 800 Mbps, e.g. 6,000 Mbps) while Base FPS stays >= 95% of target and 5% low >= 68% of target are BENIGN.
    io_phase_degraded = bool(
        base_fps_avg is not None
        and (
            base_fps_avg < (target_fps * 0.95)
            or (base_fps_p5 is not None and base_fps_p5 < (target_fps * 0.68))
        )
    )
    if io_peak > 800.0 and base_fps_avg is not None and io_phase_degraded:
        burst_drops = 0
        for i, s in enumerate(slice_samples):
            if float(s.get("io_stream_mbps") or 0.0) > 800.0:
                win = slice_samples[max(0, i - 1):min(len(slice_samples), i + 3)]
                for w in win:
                    wb = w.get("base_fps")
                    wm = w.get("main_thread_ms")
                    if (wb is not None and float(wb) < (target_fps * 0.82)) or (
                        wm is not None and float(wm) > (budget_ms + 8.0)
                    ):
                        burst_drops += 1
                        break
        p5_drop = (base_fps_p5 is not None and base_fps_p5 < (target_fps * 0.68))
        if burst_drops > 0 and p5_drop:
            codes.append("STREAMING_IO_STUTTER")
            findings.append({
                "code": "STREAMING_IO_STUTTER",
                "title": "STREAMING / DISK I/O STUTTER",
                "severity": "MEDIUM",
                "priority": 4,
                "phase_id": phase_id,
                "metric_summary": f"Peak {io_peak:,.1f} Mbps, Base 5% Low {base_fps_p5:.1f} FPS",
                "detail": (
                    f"High asset streaming burst ({io_peak:,.1f} Mbps) coincided with severe frame-rate dips below target "
                    f"(5% Low {base_fps_p5:.1f} FPS vs {int(round(target_fps))} FPS target)."
                ),
            })

    # Determine phase health status strictly calibrated against target_fps & VRAM
    if (
        any(f["severity"] == "CRITICAL" for f in findings)
        or "TRUE_CPU_MAINTHREAD" in codes
        or (base_fps_avg is not None and base_fps_avg < (target_fps * 0.82))
        or (base_fps_p5 is not None and base_fps_p5 < (target_fps * 0.62))
        or (vram_pct_peak is not None and vram_pct_peak >= 94.0)
    ):
        health_status = "BOTTLENECK"
    elif (
        "CPU_MAINTHREAD_STRESS" in codes
        or "VRAM_SATURATION" in codes
        or (base_fps_avg is not None and base_fps_avg < (target_fps * 0.95))
        or (vram_pct_peak is not None and vram_pct_peak >= 88.0)
        or findings
    ):
        health_status = "STRESSED"
    else:
        health_status = "OPTIMAL"

    findings.sort(key=lambda f: (f.get("priority", 99), f.get("code", "")))
    return {
        "cap_locked": cap_locked,
        "frame_pacing_verdict": frame_pacing_verdict,
        "frame_pacing_label": frame_pacing_label,
        "health_status": health_status,
        "bottleneck_codes": codes,
        "findings": findings,
    }


def segment_flight_phases(
    raw_samples: List[Dict[str, Any]],
    session_info: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Slices flight recording samples (live or retroactive CSV) into 5 operational phases:
      1. GATE_APRON        (Gate / Apron Origin)
      2. TAXI_OUT          (Taxi Out)
      3. TAKEOFF_CLIMB     (Takeoff & Climb: 50 ft <= AGL < 10,000 ft)
      4. CRUISE            (Cruise: AGL >= 10,000 ft or short-hop cruise plateau)
      5. APPROACH_LANDING  (Approach, Landing & Taxi In Destination)
    """
    si = session_info or {}
    samples = [
        normalize_sample_dict(s, idx=i)
        for i, s in enumerate(raw_samples or [])
        if not bool(_safe_int(s.get("is_paused"), 0))
    ]
    ctx = extract_profile_frame_pacing_context(samples, si)

    dep = str(si.get("dep") or si.get("cur_dep") or "").strip().upper()
    arr = str(si.get("arr") or si.get("cur_arr") or "").strip().upper()

    buckets: Dict[str, List[Dict[str, Any]]] = {pid: [] for pid in PHASE_ORDER}

    if samples:
        # Detect airborne indices (AGL >= 50 ft)
        airborne_idxs = [
            i for i, s in enumerate(samples)
            if s["agl_ft"] is not None and s["agl_ft"] >= 50.0
        ]
        has_gs = any(s["gs_kts"] is not None and s["gs_kts"] >= 4.0 for s in samples)

        if not airborne_idxs:
            # Ground-only session (e.g., gate prep, pushback, or taxi test)
            if has_gs:
                moving_started = False
                for s in samples:
                    if not moving_started and s["gs_kts"] is not None and s["gs_kts"] >= 4.0:
                        moving_started = True
                    if moving_started:
                        buckets["TAXI_OUT"].append(s)
                    else:
                        buckets["GATE_APRON"].append(s)
            else:
                # Stationary legacy CSV with constant ground AGL (< 50 ft): entire session is GATE / APRON (ORIGIN)
                buckets["GATE_APRON"].extend(samples)
        else:
            idx_liftoff = airborne_idxs[0]
            idx_touchdown = airborne_idxs[-1]

            # 1 & 2. Pre-liftoff ground samples -> GATE_APRON vs TAXI_OUT
            pre_ground = samples[:idx_liftoff]
            if pre_ground:
                if has_gs:
                    taxi_started = False
                    for s in pre_ground:
                        if not taxi_started and s["gs_kts"] is not None and s["gs_kts"] >= 4.0:
                            taxi_started = True
                        if taxi_started:
                            buckets["TAXI_OUT"].append(s)
                        else:
                            buckets["GATE_APRON"].append(s)
                else:
                    pre_dur = max(0.0, pre_ground[-1]["elapsed_sec"] - pre_ground[0]["elapsed_sec"])
                    if pre_dur <= 25.0 or len(pre_ground) <= 8:
                        # Short runway lineup right before takeoff roll
                        buckets["TAXI_OUT"].extend(pre_ground)
                    else:
                        # Heuristic split on legacy CSV without GS:
                        # Reserve final min(300s, 40% of ground prep) before liftoff as TAXI_OUT, earlier as GATE_APRON
                        taxi_window_s = min(300.0, max(20.0, pre_dur * 0.40))
                        split_el = pre_ground[-1]["elapsed_sec"] - taxi_window_s
                        for s in pre_ground:
                            if s["elapsed_sec"] < split_el:
                                buckets["GATE_APRON"].append(s)
                            else:
                                buckets["TAXI_OUT"].append(s)

            # 3, 4 & 5. Airborne + post-touchdown samples
            air_slice = samples[idx_liftoff:idx_touchdown + 1]
            max_agl = max((s["agl_ft"] or 0.0) for s in air_slice) if air_slice else 0.0

            # Identify cruise span
            cruise_rel_idxs: List[int] = []
            if max_agl >= 10000.0:
                cruise_rel_idxs = [
                    ri for ri, s in enumerate(air_slice)
                    if s["agl_ft"] is not None and s["agl_ft"] >= 10000.0
                ]
            elif max_agl >= 2500.0:
                plateau_floor = max_agl * 0.85
                cruise_rel_idxs = [
                    ri for ri, s in enumerate(air_slice)
                    if (s["agl_ft"] or 0.0) >= plateau_floor and abs(s["fpm"] or 0.0) < 500.0
                ]

            if cruise_rel_idxs:
                c_start = idx_liftoff + cruise_rel_idxs[0]
                c_end = idx_liftoff + cruise_rel_idxs[-1]
                for i in range(idx_liftoff, len(samples)):
                    s = samples[i]
                    if i < c_start:
                        buckets["TAKEOFF_CLIMB"].append(s)
                    elif i <= c_end:
                        if s["agl_ft"] is not None and s["agl_ft"] < 10000.0 and max_agl >= 10000.0:
                            # Brief dip inside cruise bounds: assign by side of midpoint
                            if i < (c_start + c_end) // 2:
                                buckets["TAKEOFF_CLIMB"].append(s)
                            else:
                                buckets["APPROACH_LANDING"].append(s)
                        else:
                            buckets["CRUISE"].append(s)
                    else:
                        buckets["APPROACH_LANDING"].append(s)
            else:
                # Short traffic pattern / no cruise plateau: split at peak AGL into Climb vs Approach/Landing
                peak_rel = max(range(len(air_slice)), key=lambda ri: air_slice[ri]["agl_ft"] or 0.0)
                idx_peak = idx_liftoff + peak_rel
                for i in range(idx_liftoff, len(samples)):
                    if i <= idx_peak:
                        buckets["TAKEOFF_CLIMB"].append(samples[i])
                    else:
                        buckets["APPROACH_LANDING"].append(samples[i])

    # Build phase summary records
    label_map = {
        "GATE_APRON": f"GATE / APRON ({dep})" if dep else "GATE / APRON (ORIGIN)",
        "TAXI_OUT": f"TAXI OUT ({dep})" if dep else "TAXI OUT",
        "TAKEOFF_CLIMB": "TAKEOFF & CLIMB",
        "CRUISE": "CRUISE",
        "APPROACH_LANDING": f"APPROACH, LANDING & TAXI IN ({arr})" if arr else "APPROACH, LANDING & TAXI IN (DEST)",
    }

    phases_out: List[Dict[str, Any]] = []
    for pid in PHASE_ORDER:
        ps = buckets[pid]
        if not ps:
            phases_out.append({
                "phase_id": pid,
                "label": label_map[pid],
                "present": False,
                "sample_count": 0,
                "start_elapsed_s": None,
                "end_elapsed_s": None,
                "duration_s": 0.0,
                "base_fps_avg": None,
                "base_fps_p5": None,
                "displayed_fps_avg": None,
                "mainthread_ms_avg": None,
                "mainthread_ms_p95": None,
                "vram_rig_peak_mb": None,
                "vram_rig_total_mb": None,
                "vram_pct_peak": None,
                "msfs_vram_peak_mb": None,
                "tlod_avg": None,
                "olod_avg": None,
                "io_stream_peak_mbps": None,
                "gpu_util_avg": None,
                "cap_locked": False,
                "frame_pacing_verdict": "NO_DATA",
                "health_status": "NO_DATA",
                "bottleneck_codes": [],
                "findings": [],
            })
            continue

        start_el = round(ps[0]["elapsed_sec"], 1)
        end_el = round(ps[-1]["elapsed_sec"], 1)
        dur_s = round(max(0.5 if len(ps) == 1 else 0.0, end_el - start_el), 1)
        base_v = [s["base_fps"] for s in ps if s["base_fps"] is not None and s["base_fps"] > 0]
        disp_v = [s["displayed_fps"] for s in ps if s["displayed_fps"] is not None and s["displayed_fps"] > 0]
        mt_v = [s["main_thread_ms"] for s in ps if s["main_thread_ms"] is not None and s["main_thread_ms"] > 0]
        vram_u = [s["vram_used_mb"] for s in ps if s["vram_used_mb"] > 0]
        vram_t = [s["vram_total_mb"] for s in ps if s["vram_total_mb"] > 0]
        vram_p = [s["vram_pct"] for s in ps if s["vram_pct"] is not None and s["vram_pct"] > 0]
        msfs_vr = [s["msfs_vram_mb"] for s in ps if s["msfs_vram_mb"] > 0]
        tlod_v = [s["tlod"] for s in ps if s["tlod"] is not None]
        olod_v = [s["olod"] for s in ps if s["olod"] is not None]
        io_v = [s["io_stream_mbps"] for s in ps if s["io_stream_mbps"] is not None]
        gpu_v = [s["gpu_util_pct"] for s in ps if s["gpu_util_pct"] is not None]

        diag = _evaluate_bottlenecks_for_slice(ps, ctx, phase_id=pid)

        phases_out.append({
            "phase_id": pid,
            "label": label_map[pid],
            "present": True,
            "sample_count": len(ps),
            "start_elapsed_s": start_el,
            "end_elapsed_s": end_el,
            "duration_s": dur_s,
            "base_fps_avg": round(sum(base_v) / len(base_v), 1) if base_v else None,
            "base_fps_p5": _low_pct_avg(base_v, 5.0),
            "displayed_fps_avg": round(sum(disp_v) / len(disp_v), 1) if disp_v else None,
            "mainthread_ms_avg": round(sum(mt_v) / len(mt_v), 1) if mt_v else None,
            "mainthread_ms_p95": _percentile(mt_v, 95.0),
            "vram_rig_peak_mb": round(max(vram_u), 1) if vram_u else None,
            "vram_rig_total_mb": round(max(vram_t), 1) if vram_t else None,
            "vram_pct_peak": round(max(vram_p), 1) if vram_p else None,
            "msfs_vram_peak_mb": round(max(msfs_vr), 1) if msfs_vr else None,
            "tlod_avg": round(sum(tlod_v) / len(tlod_v), 1) if tlod_v else None,
            "olod_avg": round(sum(olod_v) / len(olod_v), 1) if olod_v else None,
            "io_stream_peak_mbps": round(max(io_v), 1) if io_v else 0.0,
            "gpu_util_avg": round(sum(gpu_v) / len(gpu_v), 1) if gpu_v else None,
            "cap_locked": diag["cap_locked"],
            "frame_pacing_verdict": diag["frame_pacing_verdict"],
            "health_status": diag["health_status"],
            "bottleneck_codes": diag["bottleneck_codes"],
            "findings": diag["findings"],
        })

    overall_diag = _evaluate_bottlenecks_for_slice(samples, ctx, phase_id=None)

    return {
        "pacing_context": ctx,
        "phases": phases_out,
        "present_phase_count": sum(1 for p in phases_out if p["present"]),
        "overall": overall_diag,
        "total_samples": len(samples),
    }


# ============================================================================
# STEP B | SCENERY X AIRPORT DATABASE & <= 35 NM PROXIMITY BLEED CORRELATION
# ============================================================================

_AIRPORTS_DB_CACHE: Dict[str, Any] = {"mtime": 0.0, "airports": []}
_FOLDER_SIZES_CACHE: Dict[str, Any] = {"mtime": 0.0, "sizes_by_folder": {}}


def _get_sceneryx_appdata_dir() -> str:
    return os.path.join(os.environ.get("APPDATA", ""), "SceneryX")


def _load_installed_airports_db(airports_data: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    if isinstance(airports_data, list):
        return airports_data
    db_path = os.path.join(_get_sceneryx_appdata_dir(), "installed_airports.json")
    if not os.path.isfile(db_path):
        return []
    try:
        mt = os.path.getmtime(db_path)
        if _AIRPORTS_DB_CACHE["mtime"] == mt and _AIRPORTS_DB_CACHE["airports"]:
            return _AIRPORTS_DB_CACHE["airports"]
        with open(db_path, "r", encoding="utf-8", errors="ignore") as f:
            raw = json.load(f)
        arr = raw if isinstance(raw, list) else (raw.get("airports") if isinstance(raw, dict) else [])
        arr = [a for a in (arr or []) if isinstance(a, dict) and a.get("icao")]
        _AIRPORTS_DB_CACHE["mtime"] = mt
        _AIRPORTS_DB_CACHE["airports"] = arr
        return arr
    except Exception:
        return []


def _load_folder_sizes_map(folder_sizes: Optional[Dict[str, Any]] = None) -> Dict[str, Tuple[float, str, bool]]:
    """Returns dict mapping lowercase folder basename (without .disabled) -> (size_mb, size_str, is_disabled)."""
    if isinstance(folder_sizes, dict):
        raw = folder_sizes
    else:
        fs_path = os.path.join(_get_sceneryx_appdata_dir(), "folder_sizes.json")
        if not os.path.isfile(fs_path):
            return {}
        try:
            mt = os.path.getmtime(fs_path)
            if _FOLDER_SIZES_CACHE["mtime"] == mt and _FOLDER_SIZES_CACHE["sizes_by_folder"]:
                return _FOLDER_SIZES_CACHE["sizes_by_folder"]
            with open(fs_path, "r", encoding="utf-8", errors="ignore") as f:
                raw = json.load(f)
        except Exception:
            return {}

    out: Dict[str, Tuple[float, str, bool]] = {}
    if isinstance(raw, dict):
        for full_path, info in raw.items():
            bn = os.path.basename(str(full_path)).strip()
            is_dis = bn.lower().endswith(".disabled")
            clean = bn[:-9].lower() if is_dis else bn.lower()
            sz_str = str(info.get("size_str") or "") if isinstance(info, dict) else str(info or "")
            sz_mb = parse_size_str_to_mb(sz_str)
            # Prefer non-disabled entry if both exist
            if clean not in out or (out[clean][2] and not is_dis):
                out[clean] = (sz_mb, sz_str or (f"{sz_mb:.1f} MB" if sz_mb > 0 else "Unknown"), is_dis)
    if folder_sizes is None:
        fs_path = os.path.join(_get_sceneryx_appdata_dir(), "folder_sizes.json")
        try:
            _FOLDER_SIZES_CACHE["mtime"] = os.path.getmtime(fs_path)
            _FOLDER_SIZES_CACHE["sizes_by_folder"] = out
        except Exception:
            pass
    return out


def _classify_airport_source_type(ap: Dict[str, Any]) -> str:
    if ap.get("is_default"):
        return "DEFAULT"
    pt = str(ap.get("pricing_type") or "").strip().lower()
    pkg = str(ap.get("package_name") or "").strip().lower()
    if ap.get("is_payware") or "payware" in pt:
        return "PAYWARE"
    if ap.get("is_asobo_official") or "asobo" in pt or "handcraft" in pt or pkg.startswith("fs24-asobo-airport") or pkg.startswith("asobo-airport"):
        return "ASOBO_HANDCRAFTED"
    if "freeware" in pt or "flightsim.to" in pt:
        return "FREEWARE"
    if pt == "default" or pkg.startswith("msfs-default-") or not pkg:
        return "DEFAULT"
    return "FREEWARE"


def _extract_airport_scenery_meta(
    ap: Optional[Dict[str, Any]],
    fallback_icao: str,
    folder_sizes_map: Dict[str, Tuple[float, str, bool]],
) -> Dict[str, Any]:
    ic = str((ap.get("icao") if ap else "") or fallback_icao or "").strip().upper()
    if not ap:
        return {
            "icao": ic,
            "name": ic,
            "city": "",
            "lat": None,
            "lon": None,
            "package_name": "",
            "vendor": "Unknown",
            "source_type": "DEFAULT",
            "disk_size_mb": 0.0,
            "size_label": "Unknown",
            "is_disabled": False,
        }

    src_type = _classify_airport_source_type(ap)
    pkg = str(ap.get("package_name") or "").strip()
    all_srcs = ap.get("all_sources") if isinstance(ap.get("all_sources"), list) else []
    primary_src = all_srcs[0] if all_srcs and isinstance(all_srcs[0], dict) else {}

    vendor = (
        str(ap.get("vendor") or "").strip()
        or str(ap.get("manifest_creator") or "").strip()
        or str(primary_src.get("vendor") or "").strip()
        or str(primary_src.get("manifest_creator") or "").strip()
    )
    if not vendor:
        if src_type == "ASOBO_HANDCRAFTED":
            vendor = "Asobo Studio"
        elif src_type == "DEFAULT":
            vendor = "Microsoft / Asobo"
        else:
            vendor = "Community Creator"

    size_str = str(ap.get("size_str") or primary_src.get("size_str") or "").strip()
    size_mb = parse_size_str_to_mb(size_str)
    if size_mb <= 0.0 and pkg:
        f_entry = folder_sizes_map.get(pkg.lower())
        if f_entry:
            size_mb = f_entry[0]
            if not size_str:
                size_str = f_entry[1]
    if not size_str:
        size_str = "Streamed" if src_type == "ASOBO_HANDCRAFTED" else (f"{size_mb:.1f} MB" if size_mb > 0 else "Default")

    return {
        "icao": ic,
        "name": str(ap.get("name") or ic),
        "city": str(ap.get("city") or ""),
        "lat": _safe_float(ap.get("lat"), None),
        "lon": _safe_float(ap.get("lon"), None),
        "package_name": pkg,
        "vendor": vendor,
        "source_type": src_type,
        "disk_size_mb": round(size_mb, 2),
        "size_label": size_str,
        "is_disabled": bool(ap.get("is_disabled", False)),
    }


def _detect_isolation_status(session_info: Optional[Dict[str, Any]] = None) -> Tuple[bool, str, Optional[set]]:
    """Determines whether Scenery Isolation was enabled during this session ('DIRECT' / 'CORRIDOR' / 'ALL_ACTIVE')."""
    si = session_info or {}
    mode_txt = f"{si.get('mode_str') or ''} {si.get('mode_display') or ''}".upper()
    if "BASELINE" in mode_txt or "ALL SCENERIES ACTIVE" in mode_txt or "ALL ACTIVE" in mode_txt:
        return False, "ALL_ACTIVE", None

    is_corr = bool(si.get("is_corridor"))
    dis_cnt = _safe_int(si.get("disabled_count"), 0) or 0
    fm = si.get("flight_mode") if isinstance(si.get("flight_mode"), dict) else {}
    if fm.get("active"):
        scope = str(fm.get("scope_mode") or fm.get("profile") or "CORRIDOR").strip().upper()
        iso_mode = "DIRECT" if "DIRECT" in scope else "CORRIDOR"
        kept = {str(x).strip().upper() for x in (fm.get("icaos") or []) if x}
        return True, iso_mode, (kept if kept else None)

    if is_corr or dis_cnt > 0 or "ISOLATED" in mode_txt or "CORRIDOR" in mode_txt or "OPTIMIZED" in mode_txt:
        iso_mode = "DIRECT" if "DIRECT" in mode_txt else "CORRIDOR"
        return True, iso_mode, None

    return False, "ALL_ACTIVE", None


def correlate_route_scenery_database(
    dep_icao: str,
    arr_icao: str,
    session_info: Optional[Dict[str, Any]] = None,
    radius_nm: float = 35.0,
    airports_data: Optional[List[Dict[str, Any]]] = None,
    folder_sizes: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Cross-references Scenery X's internal airport & folder-size databases for `dep_icao` and `arr_icao`:
    - Returns installed scenery metadata for Origin & Destination
    - Detects all enabled custom (PAYWARE / FREEWARE / ASOBO_HANDCRAFTED) airports & metro city/landmark
      packages within `<= radius_nm` (default 35 NM) of DEP and ARR.
    """
    dep_u = str(dep_icao or "").strip().upper()
    arr_u = str(arr_icao or "").strip().upper()
    aps = _load_installed_airports_db(airports_data)
    f_sizes = _load_folder_sizes_map(folder_sizes)

    by_icao: Dict[str, Dict[str, Any]] = {}
    for a in aps:
        ic = str(a.get("icao") or "").strip().upper()
        if ic:
            by_icao[ic] = a

    dep_ap = by_icao.get(dep_u)
    arr_ap = by_icao.get(arr_u)

    origin_meta = _extract_airport_scenery_meta(dep_ap, dep_u, f_sizes)
    dest_meta = _extract_airport_scenery_meta(arr_ap, arr_u, f_sizes)
    iso_enabled, iso_mode, iso_kept_set = _detect_isolation_status(session_info)

    if iso_enabled and iso_kept_set is None and iso_mode == "DIRECT":
        direct_kept = {x for x in (dep_u, arr_u) if x}
        for alt_key in ("altn", "alternate", "alt_icao"):
            av = str((session_info or {}).get(alt_key) or "").strip().upper()
            if av:
                direct_kept.add(av)
        if direct_kept:
            iso_kept_set = direct_kept

    # Gather nearby custom airports within <= radius_nm of DEP and ARR
    nearby_by_key: Dict[str, Dict[str, Any]] = {}
    origin_nearby: List[Dict[str, Any]] = []
    dest_nearby: List[Dict[str, Any]] = []
    matched_pkg_names = {
        str(origin_meta.get("package_name") or "").lower(),
        str(dest_meta.get("package_name") or "").lower(),
    }

    for a in aps:
        ic = str(a.get("icao") or "").strip().upper()
        if not ic:
            continue
        src_type = _classify_airport_source_type(a)
        if src_type == "DEFAULT":
            continue
        a_lat = _safe_float(a.get("lat"), None)
        a_lon = _safe_float(a.get("lon"), None)
        if a_lat is None or a_lon is None:
            continue

        # Determine whether this package was enabled during the recorded session
        if iso_enabled and iso_kept_set is not None:
            was_enabled = ic in iso_kept_set
        elif iso_enabled:
            was_enabled = not bool(a.get("is_disabled", False))
        else:
            # In Baseline / All Active mode, check installed custom sceneries (even if user later isolated them)
            was_enabled = True

        if not was_enabled:
            continue

        meta = None
        # Track per-endpoint proximity separately
        d_dep = None
        if origin_meta["lat"] is not None and origin_meta["lon"] is not None and ic != dep_u:
            d_val = _haversine_nm(origin_meta["lat"], origin_meta["lon"], a_lat, a_lon)
            if d_val <= radius_nm:
                d_dep = round(d_val, 1)
                meta = meta or _extract_airport_scenery_meta(a, ic, f_sizes)
                origin_nearby.append({
                    "icao": ic,
                    "name": meta["name"],
                    "package_name": meta["package_name"],
                    "vendor": meta["vendor"],
                    "source_type": meta["source_type"],
                    "distance_nm": d_dep,
                    "near_endpoint": dep_u or "ORIGIN",
                    "disk_size_mb": meta["disk_size_mb"],
                    "size_label": meta["size_label"],
                    "is_city_landmark": False,
                })

        d_arr = None
        if arr_u and arr_u != dep_u and dest_meta["lat"] is not None and dest_meta["lon"] is not None and ic != arr_u:
            d_val = _haversine_nm(dest_meta["lat"], dest_meta["lon"], a_lat, a_lon)
            if d_val <= radius_nm:
                d_arr = round(d_val, 1)
                meta = meta or _extract_airport_scenery_meta(a, ic, f_sizes)
                dest_nearby.append({
                    "icao": ic,
                    "name": meta["name"],
                    "package_name": meta["package_name"],
                    "vendor": meta["vendor"],
                    "source_type": meta["source_type"],
                    "distance_nm": d_arr,
                    "near_endpoint": arr_u,
                    "disk_size_mb": meta["disk_size_mb"],
                    "size_label": meta["size_label"],
                    "is_city_landmark": False,
                })

        # Combined union list: never list DEP itself as bleeding into DEP;
        # keep ARR if ARR physically overlaps DEP within <= 35 NM (e.g. KJFK 18.1 NM from KEWR)!
        if ic == dep_u:
            continue
        if d_dep is not None or (d_arr is not None and ic != arr_u):
            best_dist = d_dep if (d_dep is not None and (d_arr is None or d_dep <= d_arr)) else d_arr
            best_ref = (dep_u or "ORIGIN") if (d_dep is not None and (d_arr is None or d_dep <= d_arr)) else arr_u
            meta = meta or _extract_airport_scenery_meta(a, ic, f_sizes)
            if meta["package_name"]:
                matched_pkg_names.add(meta["package_name"].lower())
            nearby_by_key[f"APT:{ic}"] = {
                "icao": ic,
                "name": meta["name"],
                "package_name": meta["package_name"],
                "vendor": meta["vendor"],
                "source_type": meta["source_type"],
                "distance_nm": best_dist,
                "near_endpoint": best_ref,
                "disk_size_mb": meta["disk_size_mb"],
                "size_label": meta["size_label"],
                "is_city_landmark": False,
            }

    origin_nearby.sort(key=lambda x: (x["distance_nm"], x["icao"]))
    dest_nearby.sort(key=lambda x: (x["distance_nm"], x["icao"]))

    # Also detect non-airport metro city / landmark packages in Community folder_sizes matching origin/dest city
    metro_kws = set()
    for m_obj in (origin_meta, dest_meta):
        city_l = str(m_obj.get("city") or "").strip().lower()
        name_l = str(m_obj.get("name") or "").strip().lower()
        for city_key, kws in _METRO_KEYWORDS_BY_ICAO_PREFIX_OR_CITY.items():
            if city_key in city_l or city_key in name_l:
                metro_kws.update(kws)

    if metro_kws and not iso_enabled:
        for clean_pkg, (sz_mb, sz_str, is_dis) in f_sizes.items():
            if clean_pkg in matched_pkg_names:
                continue
            if any(kw in clean_pkg for kw in metro_kws):
                # Avoid false match with unrelated airports already in DB
                if "airport" in clean_pkg and not any(lm in clean_pkg for lm in ("city", "landmark", "bridge", "manhattan", "nyc", "newyork")):
                    continue
                nearby_by_key[f"CITY:{clean_pkg}"] = {
                    "icao": "CITY",
                    "name": clean_pkg.replace("-", " ").title(),
                    "package_name": clean_pkg,
                    "vendor": "Community / Landmark",
                    "source_type": "CITY_LANDMARK",
                    "distance_nm": 0.0,
                    "near_endpoint": dep_u or arr_u,
                    "disk_size_mb": round(sz_mb, 2),
                    "size_label": sz_str,
                    "is_city_landmark": True,
                }

    nearby_list = sorted(
        nearby_by_key.values(),
        key=lambda x: (x["is_city_landmark"], x["distance_nm"], -(x["disk_size_mb"] or 0.0), x["icao"]),
    )
    nearby_icaos = [x["icao"] for x in nearby_list if not x["is_city_landmark"]]
    total_mb = round(sum(float(x.get("disk_size_mb") or 0.0) for x in nearby_list), 2)
    total_gb = round(total_mb / 1024.0, 2)

    if nearby_list:
        parts = []
        for x in nearby_list[:6]:
            tag = x["icao"] if not x["is_city_landmark"] else x["package_name"]
            dist_txt = f" ({x['distance_nm']:.1f} NM from {x['near_endpoint']})" if not x["is_city_landmark"] else " (Metro Landmark)"
            parts.append(f"{tag}{dist_txt} [{x['source_type']}, {x['size_label']}]")
        iso_note = (
            "while Scenery Isolation was OFF (All Active)"
            if not iso_enabled
            else f"under {iso_mode} isolation"
        )
        bleed_summary = (
            f"{len(nearby_list)} active nearby custom scenery package(s) within {int(round(radius_nm))} NM "
            f"({', '.join(parts)}; {total_gb:.2f} GB disk footprint) loaded concurrently {iso_note}."
        )
    else:
        bleed_summary = (
            f"No additional custom airport or city packages active within {int(round(radius_nm))} NM of "
            f"{dep_u or 'Origin'}{f' / {arr_u}' if arr_u else ''}."
        )

    return {
        "radius_nm": radius_nm,
        "isolation_enabled": iso_enabled,
        "isolation_mode": iso_mode,
        "origin": {**origin_meta, "nearby_packages": origin_nearby},
        "destination": {**dest_meta, "nearby_packages": dest_nearby},
        "nearby_active_icaos": nearby_icaos,
        "nearby_active_packages": nearby_list,
        "nearby_active_count": len(nearby_list),
        "nearby_active_total_mb": total_mb,
        "nearby_active_total_gb": total_gb,
        "bleed_summary": bleed_summary,
    }


# ============================================================================
# STEP B (16B) | SURGICAL 1-TO-3 VERDICT SYNTHESIZER & HISTORICAL A/B ENGINE
# ============================================================================

def _format_disk_size_gb_or_label(disk_mb: Optional[float], fallback_label: str = "") -> str:
    if disk_mb is not None and disk_mb >= 1024.0:
        return f"{disk_mb / 1024.0:.2f} GB"
    if disk_mb is not None and disk_mb > 0.0:
        return f"{disk_mb:.1f} MB"
    return fallback_label or "Streamed / Default"


def _pick_suspect_ramp_mod(active_heavy_mods: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not active_heavy_mods:
        return None
    priority_order = (
        "apron_life",
        "gsx_world",
        "fsltl_traffic_base",
        "aig_ai_traffic",
        "justflight_traffic",
        "global_ship_traffic",
        "global_tree_season_mod",
    )
    by_key: Dict[str, List[Dict[str, Any]]] = {}
    for m in active_heavy_mods:
        if isinstance(m, dict):
            mk = str(m.get("mod_key") or "").strip().lower()
            by_key.setdefault(mk, []).append(m)
    for k in priority_order:
        if k in by_key:
            # Prefer non-EFB packages for gsx_world
            cands = by_key[k]
            if k == "gsx_world":
                non_efb = [c for c in cands if "efb" not in str(c.get("folder_name") or "").lower()]
                if non_efb:
                    return non_efb[0]
            return cands[0]
    return active_heavy_mods[0] if isinstance(active_heavy_mods[0], dict) else None


def _summarize_ramp_suspects_text(
    active_heavy_mods: List[Dict[str, Any]],
    external_companions: List[Dict[str, Any]],
) -> str:
    parts: List[str] = []
    seen_labels = set()
    for m in active_heavy_mods or []:
        if not isinstance(m, dict):
            continue
        mk = str(m.get("mod_key") or "")
        fn = str(m.get("folder_name") or "")
        if mk == "gsx_world" and "efb" in fn.lower():
            continue
        disp = str(m.get("display_name") or fn or mk)
        tag = f"{disp} ({fn})" if fn else disp
        if disp not in seen_labels:
            seen_labels.add(disp)
            parts.append(tag)
        if len(parts) >= 3:
            break

    for c in external_companions or []:
        if not isinstance(c, dict):
            continue
        cpu_p = float(c.get("gate_taxi_cpu_pct_peak") or c.get("cpu_pct_peak") or c.get("cpu_pct_avg") or 0.0)
        ram_p = float(c.get("ram_mb_peak") or c.get("ram_mb_avg") or 0.0)
        if cpu_p >= 1.0 or ram_p >= 250.0 or c.get("key") in ("gsx_couatl", "fenix_systems", "beyond_atc", "fsltl_injector", "aig_traffic"):
            parts.append(f"{c.get('display_name', c.get('key'))} ({cpu_p:.1f}% CPU, {ram_p:.0f} MB RAM)")
        if len(parts) >= 5:
            break
    return ", ".join(parts)


_CLEAN_MOD_BRAND_MAP = {
    "apron_life": "Apron Life",
    "gsx_world": "GSX Pro",
    "fsltl_traffic_base": "FSLTL Traffic",
    "aig_ai_traffic": "AIG Traffic",
    "justflight_traffic": "FS Traffic",
    "global_ship_traffic": "Global Ship Traffic",
    "global_tree_season_mod": "Seasons Mod",
}

_CLEAN_COMPANION_NAME_MAP = {
    "pimax_client": "Pimax Play",
    "fenix_systems": "Fenix Systems",
    "gsx_couatl": "GSX Pro (Couatl)",
    "say_intentions": "SayIntentions.AI",
    "beyond_atc": "BeyondATC",
    "fsltl_injector": "FSLTL Injector",
    "aig_traffic": "AIG Traffic",
    "vpilot": "vPilot",
    "fs2crew": "FS2Crew",
    "simapppro": "SimAppPro",
    "openxr_tools": "OpenXR Toolkit",
}


def deduplicate_community_mods_clean(active_heavy_mods: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """
    Mini-Batch 16E STEP C: Consolidates multi-package Community suites into ONE clean brand entry
    with ZERO raw folder slugs in parentheses:
      - fsdreamteam-gsx-efb + fsdreamteam-gsx-pro + fsdreamteam-gsx-world-of-jetways -> ONE 'GSX Pro'
      - GAIST_v7... + seafront-livingworld-vessels... -> ONE 'Global Ship Traffic'
      - apronlife-jetway-helper -> 'Apron Life'
      - fsltl-traffic-base -> 'FSLTL Traffic'
    """
    grouped: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for m in active_heavy_mods or []:
        if not isinstance(m, dict):
            continue
        mk = str(m.get("mod_key") or "").strip().lower()
        fn = str(m.get("folder_name") or "").strip()
        raw_disp = str(m.get("display_name") or fn or mk or "Community Mod").strip()
        # Strip any parenthetical slug or slash variants
        if mk in _CLEAN_MOD_BRAND_MAP:
            clean_name = _CLEAN_MOD_BRAND_MAP[mk]
        else:
            fn_l = fn.lower()
            if "gsx" in fn_l:
                mk = "gsx_world"
                clean_name = "GSX Pro"
            elif "apronlife" in fn_l or "apron-life" in fn_l or "apron_life" in fn_l:
                mk = "apron_life"
                clean_name = "Apron Life"
            elif "fsltl" in fn_l:
                mk = "fsltl_traffic_base"
                clean_name = "FSLTL Traffic"
            elif "gaist" in fn_l or "seafront" in fn_l or "ship" in fn_l or "vessel" in fn_l:
                mk = "global_ship_traffic"
                clean_name = "Global Ship Traffic"
            else:
                clean_name = re.sub(r"\s*\([^)]*\)\s*", "", raw_disp).split("/")[0].strip() or raw_disp

        gkey = clean_name.lower()
        if gkey not in grouped:
            grouped[gkey] = {
                "mod_key": mk or gkey,
                "clean_name": clean_name,
                "category": str(m.get("category") or ""),
                "package_count": 0,
                "folders": [],
                "is_apron_life": (mk == "apron_life"),
            }
            order.append(gkey)
        entry = grouped[gkey]
        entry["package_count"] += 1
        if fn and fn not in entry["folders"]:
            entry["folders"].append(fn)
    return [grouped[k] for k in order]


def format_clean_companions(external_companions: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Returns deduplicated, concise external companion app summaries."""
    out: List[Dict[str, Any]] = []
    seen = set()
    for c in external_companions or []:
        if not isinstance(c, dict):
            continue
        ck = str(c.get("key") or "").strip().lower()
        raw_name = str(c.get("display_name") or ck or "Companion").strip()
        clean_name = _CLEAN_COMPANION_NAME_MAP.get(ck, raw_name.split("/")[0].strip())
        if clean_name.lower() in seen:
            continue
        seen.add(clean_name.lower())
        cpu_p = float(c.get("gate_taxi_cpu_pct_peak") or c.get("cpu_pct_peak") or c.get("cpu_pct_avg") or 0.0)
        ram_mb = float(c.get("ram_mb_peak") or c.get("ram_mb_avg") or 0.0)
        ram_str = f"{ram_mb / 1024.0:.1f} GB" if ram_mb >= 1024.0 else f"{ram_mb:.0f} MB"
        out.append({
            "key": ck,
            "clean_name": clean_name,
            "cpu_pct_peak": round(cpu_p, 1),
            "ram_mb_peak": round(ram_mb, 1),
            "ram_label": ram_str,
        })
    return out


def _join_clean_list(items: List[str]) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} and {items[1]}"
    return f"{', '.join(items[:-1])}, and {items[-1]}"


def synthesize_flight_verdicts(
    seg: Dict[str, Any],
    scenery_corr: Dict[str, Any],
    external_companions: Optional[List[Dict[str, Any]]] = None,
    active_heavy_mods: Optional[List[Dict[str, Any]]] = None,
    session_info: Optional[Dict[str, Any]] = None,
    csv_path: Optional[str] = None,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    16B + 16E Surgical Verdict Synthesizer:
    Produces 1 to 2 razor-sharp, flight-specific Verdict Objects with zero generic filler:
      1A. Terminal Gate / Apron Collapse vs Airborne Recovery (+ SQLite Historical A/B Delta)
      1B. Approach / Landing & Taxi In frame time Drop vs Cruise (16E Arrival Priority!)
      2.  VRAM Spillover & Unisolated Neighbor Pattern (or Texture Step-Down if already Isolated)
      3.  Secondary High-Signal Diagnostic (Smart LOD / FG Mismatch or verified Streaming I/O Stutter)
      4.  Healthy / Nominal Confirmation (1 single green card when all phases OPTIMAL & VRAM < 88%)
    """
    si = session_info or {}
    ctx = seg.get("pacing_context") or {}
    overall = seg.get("overall") or {}
    phases_list = seg.get("phases") or []
    phases_by_id = {p["phase_id"]: p for p in phases_list if isinstance(p, dict)}
    present_phases = [p for p in phases_list if isinstance(p, dict) and p.get("present")]

    companions = list(external_companions or [])
    heavy_mods = list(active_heavy_mods or [])
    clean_mods = deduplicate_community_mods_clean(heavy_mods)
    clean_mod_names = [m["clean_name"] for m in clean_mods]
    has_apron_life = any(m["is_apron_life"] for m in clean_mods)
    verdicts: List[Dict[str, Any]] = []

    origin = scenery_corr.get("origin") or {}
    dest = scenery_corr.get("destination") or {}
    dep_icao = str(origin.get("icao") or si.get("dep") or "").strip().upper()
    arr_icao = str(dest.get("icao") or si.get("arr") or "").strip().upper()
    dep_src_type = str(origin.get("source_type") or "DEFAULT").strip().upper()
    arr_src_type = str(dest.get("source_type") or "DEFAULT").strip().upper()
    dep_pkg = str(origin.get("package_name") or "").strip()
    dep_is_payware = dep_src_type == "PAYWARE"
    dep_size_txt = _format_disk_size_gb_or_label(origin.get("disk_size_mb"), str(origin.get("size_label") or ""))
    dep_desc = f"{dep_icao or 'Origin'} ({dep_pkg or origin.get('source_type', 'Default')}, {dep_size_txt})"

    def _clean_airport_tag(icao: str, src_type: str, fallback: str) -> str:
        ic = icao if (icao and not _is_missing_icao(icao)) else fallback
        st = src_type.upper()
        if st == "PAYWARE":
            return f"{ic} Payware"
        if st == "FREEWARE":
            return f"{ic} Freeware"
        if st == "ASOBO_HANDCRAFTED":
            return f"{ic} Asobo"
        return ic

    dep_tag = _clean_airport_tag(dep_icao, dep_src_type, "Origin")
    arr_tag = _clean_airport_tag(arr_icao, arr_src_type, "Destination")

    target_fps = float(ctx.get("target_fps") or ctx.get("max_fps_cap") or (30.0 if ctx.get("is_vr") else 60.0))
    target_ms = float(ctx.get("target_frame_budget_ms") or round(1000.0 / target_fps, 1))

    gate_p = phases_by_id.get("GATE_APRON") if (phases_by_id.get("GATE_APRON") or {}).get("present") else None
    taxi_p = phases_by_id.get("TAXI_OUT") if (phases_by_id.get("TAXI_OUT") or {}).get("present") else None
    climb_p = phases_by_id.get("TAKEOFF_CLIMB") if (phases_by_id.get("TAKEOFF_CLIMB") or {}).get("present") else None
    cruise_p = phases_by_id.get("CRUISE") if (phases_by_id.get("CRUISE") or {}).get("present") else None
    app_p = phases_by_id.get("APPROACH_LANDING") if (phases_by_id.get("APPROACH_LANDING") or {}).get("present") else None

    ground_p = gate_p or taxi_p
    air_p = cruise_p or climb_p

    # --- PATTERN 1A: TERMINAL GATE / APRON COLLAPSE VS AIRBORNE RECOVERY (+ HISTORICAL A/B) ---
    gate_collapse_triggered = False
    gate_degrad_pct = 0.0
    gate_mt_deficit = 0.0
    if ground_p is not None:
        g_fps = ground_p.get("base_fps_avg")
        g_mt = ground_p.get("mainthread_ms_avg")
        g_codes = set(ground_p.get("bottleneck_codes") or [])
        g_cap_locked = bool(ground_p.get("cap_locked"))

        if air_p is not None and g_fps and g_mt and air_p.get("base_fps_avg") and air_p.get("mainthread_ms_avg"):
            a_fps = float(air_p["base_fps_avg"])
            a_mt = float(air_p["mainthread_ms_avg"])
            fps_drop_pct = ((a_fps - float(g_fps)) / a_fps) * 100.0 if a_fps > 0 else 0.0
            mt_rise_pct = ((float(g_mt) - a_mt) / a_mt) * 100.0 if a_mt > 0 else 0.0
            gate_degrad_pct = round(max(fps_drop_pct, mt_rise_pct), 1)
            gate_mt_deficit = max(0.0, float(g_mt) - a_mt)
            if (fps_drop_pct >= 20.0 or mt_rise_pct >= 20.0) and not g_cap_locked:
                gate_collapse_triggered = True
        elif not g_cap_locked and (
            "TRUE_CPU_MAINTHREAD" in g_codes
            or (g_mt is not None and float(g_mt) >= 36.0 and (ground_p.get("gpu_util_avg") is None or float(ground_p["gpu_util_avg"]) < 92.0))
        ):
            gate_collapse_triggered = True
            gate_mt_deficit = max(0.0, float(g_mt or 0.0) - target_ms)

    gate_verdict: Optional[Dict[str, Any]] = None
    if gate_collapse_triggered and ground_p is not None:
        g_fps = float(ground_p.get("base_fps_avg") or 0.0)
        g_mt = float(ground_p.get("mainthread_ms_avg") or 0.0)
        g_p95 = float(ground_p.get("mainthread_ms_p95") or g_mt)
        g_olod = ground_p.get("olod_avg")
        g_tlod = ground_p.get("tlod_avg")
        olod_int = int(round(g_olod)) if g_olod is not None else 100
        target_olod = 50 if olod_int > 65 else max(25, olod_int - 25)

        suspect_mod = _pick_suspect_ramp_mod(heavy_mods)
        suspect_folder = suspect_mod.get("folder_name") if suspect_mod else None
        suspect_name = suspect_mod.get("display_name") if suspect_mod else None
        suspect_key = suspect_mod.get("mod_key") if suspect_mod else None
        suspect_clean_name = _CLEAN_MOD_BRAND_MAP.get(str(suspect_key or "").lower(), (suspect_name or "").split("/")[0].strip()) if suspect_mod else None

        # Historical A/B Delta Query against SQLite telemetry_runs
        ab_result = None
        ab_sentence = ""
        if telemetry_radar is not None and suspect_key:
            ab_result = telemetry_radar.query_historical_ab_for_mod(
                mod_key=suspect_key,
                dep_is_payware=True if dep_is_payware else None,
                dep_icao=dep_icao or None,
                vr_active=bool(ctx.get("is_vr")),
                exclude_csv_path=csv_path,
                current_run_gate_mt_ms=g_mt,
                current_run_gate_fps=g_fps,
                current_run_has_mod=True,
                db_path=db_path,
            )
            if not ab_result.get("has_comparative_ab") and dep_is_payware:
                ab_result = telemetry_radar.query_historical_ab_for_mod(
                    mod_key=suspect_key,
                    dep_is_payware=True,
                    dep_icao=None,
                    vr_active=None,
                    exclude_csv_path=csv_path,
                    current_run_gate_mt_ms=g_mt,
                    current_run_gate_fps=g_fps,
                    current_run_has_mod=True,
                    db_path=db_path,
                )
            if not ab_result.get("has_comparative_ab"):
                ab_result = telemetry_radar.query_historical_ab_for_mod(
                    mod_key=suspect_key,
                    dep_is_payware=None,
                    dep_icao=None,
                    vr_active=None,
                    exclude_csv_path=csv_path,
                    current_run_gate_mt_ms=g_mt,
                    current_run_gate_fps=g_fps,
                    current_run_has_mod=True,
                    db_path=db_path,
                )

            if ab_result and ab_result.get("has_comparative_ab") and ab_result.get("delta_gate_mt_ms") is not None:
                d_mt = float(ab_result["delta_gate_mt_ms"])
                w_mt = float(ab_result["with_mod_gate_mt_ms"])
                wo_mt = float(ab_result["without_mod_gate_mt_ms"])
                n_runs = int(ab_result["total_comparative_runs"])
                scope_lbl = "Payware hub" if ab_result.get("scope") == "payware_hubs" else "airport"
                sign = "+" if d_mt >= 0 else ""
                ab_sentence = (
                    f" Historical A/B ({n_runs} {scope_lbl} runs): Gate frame time averaged "
                    f"{sign}{d_mt:.1f} ms higher ({w_mt:.1f} ms vs {wo_mt:.1f} ms) across flights with {suspect_name} enabled."
                )

        ramp_txt = _summarize_ramp_suspects_text(heavy_mods, companions)
        if air_p is not None and air_p.get("base_fps_avg") and air_p.get("mainthread_ms_avg"):
            air_lbl = air_p.get("label", "AIRBORNE")
            phase_cmp = (
                f"{ground_p['label']} degraded by {gate_degrad_pct:.1f}% vs {air_lbl} "
                f"({g_fps:.1f} Base FPS / {g_mt:.1f} ms avg, {g_p95:.1f} ms p95 at gate vs "
                f"{float(air_p['base_fps_avg']):.1f} Base FPS / {float(air_p['mainthread_ms_avg']):.1f} ms airborne)"
            )
            headline = f"TERMINAL GATE MAINTHREAD COLLAPSE VS AIRBORNE RECOVERY ({dep_icao or 'ORIGIN'})"
        else:
            phase_cmp = (
                f"{ground_p['label']} suffered frame time saturation "
                f"({g_fps:.1f} Base FPS / {g_mt:.1f} ms avg, {g_p95:.1f} ms p95)"
            )
            headline = f"TERMINAL GATE CPU MAINTHREAD BOTTLENECK ({dep_icao or 'ORIGIN'})"

        lod_clause = f"OLOD={olod_int}" + (f", TLOD={int(round(g_tlod))}" if g_tlod is not None else "")
        ramp_clause = f" Active ramp/companion load: {ramp_txt}." if ramp_txt else ""
        evidence = f"{dep_desc} with {lod_clause}: {phase_cmp}.{ramp_clause}{ab_sentence}"

        if suspect_folder and ab_result and ab_result.get("has_comparative_ab") and (ab_result.get("delta_gate_mt_ms") or 0.0) >= 2.0:
            solution = (
                f"Disable '{suspect_folder}' ({suspect_name}) before dense Payware hub departures "
                f"(proven +{float(ab_result['delta_gate_mt_ms']):.1f} ms Gate frame time cost) and lower Ground OLOD from {olod_int} to {target_olod}."
            )
            brief_fix = (
                f"Disable {suspect_clean_name} at dense hubs (proven +{float(ab_result['delta_gate_mt_ms']):.1f} ms cost) "
                f"and lower Ground OLOD from {olod_int} to {target_olod}."
            )
        elif suspect_folder:
            solution = (
                f"Run a 1-flight A/B disable test on '{suspect_folder}' ({suspect_name}) to isolate ramp SimObject frame time cost, "
                f"and lower Ground OLOD from {olod_int} to {target_olod}."
            )
            brief_fix = (
                f"Lower Ground OLOD from {olod_int} to {target_olod}, or disable {suspect_clean_name} for 1 A/B test flight."
            )
        else:
            solution = (
                f"Lower Ground OLOD from {olod_int} to {target_olod} and trim AI/ground vehicle density at {dep_icao or 'dense hubs'} "
                "to recover frame time budget before takeoff."
            )
            brief_fix = f"Lower Ground OLOD from {olod_int} to {target_olod} to recover gate frame time headroom."

        top_mods_brief = [n for n in clean_mod_names if n in ("Apron Life", "FSLTL Traffic", "GSX Pro", "AIG Traffic", "FS Traffic")][:2]
        mods_brief_str = f" with OLOD {olod_int} and {_join_clean_list(top_mods_brief)} active" if top_mods_brief else f" with OLOD {olod_int}"
        delta_txt = f"+{gate_mt_deficit:.1f} ms above cruise" if air_p is not None and gate_mt_deficit >= 1.0 else f"{g_mt:.1f} ms vs {target_ms:.1f} ms target"
        brief_ab = (
            f" (Historical A/B: +{float(ab_result['delta_gate_mt_ms']):.1f} ms with {suspect_clean_name})"
            if (ab_result and ab_result.get("has_comparative_ab") and ab_result.get("delta_gate_mt_ms") is not None)
            else ""
        )

        gate_verdict = {
            "code": "GATE_COLLAPSE_VS_AIRBORNE",
            "severity": "CRITICAL" if (g_mt >= 42.0 or gate_degrad_pct >= 30.0) else "HIGH",
            "phase_badge": ground_p["label"],
            "headline": headline,
            "measured_evidence": evidence,
            "concrete_solution": solution,
            "brief_title": f"GATE / APRON ({dep_tag}) | Frame Time Spike ({g_fps:.1f} FPS / {g_mt:.1f} ms)",
            "brief_cause": f"Frame time rose {delta_txt} at departure{mods_brief_str}{brief_ab}.",
            "brief_fix": brief_fix,
            "suspect_mod_folder": suspect_folder,
            "historical_ab": ab_result,
            "_rank_deficit": gate_mt_deficit + (10.0 if g_mt >= 42.0 else 0.0),
        }

    # --- PATTERN 1B (16E): APPROACH / LANDING & TAXI IN CPU MAINTHREAD DROP ---
    arrival_verdict: Optional[Dict[str, Any]] = None
    if app_p is not None and not bool(app_p.get("cap_locked")):
        ap_fps = app_p.get("base_fps_avg")
        ap_mt = app_p.get("mainthread_ms_avg")
        ap_health = str(app_p.get("health_status") or "").upper()
        ap_gpu = app_p.get("gpu_util_avg")
        if ap_fps is not None and ap_mt is not None and ap_health in ("STRESSED", "BOTTLENECK"):
            ap_fps_f = float(ap_fps)
            ap_mt_f = float(ap_mt)
            ref_air = cruise_p or climb_p
            ref_mt = float(ref_air["mainthread_ms_avg"]) if (ref_air and ref_air.get("mainthread_ms_avg")) else target_ms
            ref_fps = float(ref_air["base_fps_avg"]) if (ref_air and ref_air.get("base_fps_avg")) else target_fps
            delta_mt = round(ap_mt_f - ref_mt, 1)
            fps_drop_pct = ((ref_fps - ap_fps_f) / ref_fps) * 100.0 if ref_fps > 0 else 0.0
            below_target = ap_fps_f < (target_fps * 0.95) and ap_mt_f > (target_ms + 2.0)
            if below_target and (delta_mt >= 2.0 or fps_drop_pct >= 10.0 or ap_fps_f < target_fps * 0.88) and (ap_gpu is None or float(ap_gpu) < 95.0):
                ap_olod = app_p.get("olod_avg")
                olod_int = int(round(ap_olod)) if ap_olod is not None else 100
                target_olod = 60 if olod_int >= 80 else max(30, olod_int - 20)
                suspect_names = [n for n in clean_mod_names if n in ("Apron Life", "FSLTL Traffic", "AIG Traffic", "FS Traffic", "GSX Pro")][:2]
                mods_tail = f", {_join_clean_list(suspect_names)} active" if suspect_names else ""
                if ref_air is not None and delta_mt >= 1.5:
                    cause_line = f"Frame time rose +{delta_mt:.1f} ms above cruise on arrival with OLOD {olod_int}{mods_tail}."
                else:
                    cause_line = f"Frame time reached {ap_mt_f:.1f} ms (vs {target_ms:.1f} ms target) on arrival with OLOD {olod_int}{mods_tail}."

                if has_apron_life:
                    fix_line = f"Lower Smart LOD Ground/Approach OLOD from {olod_int} to {target_olod}, or disable Apron Life for 1 A/B test flight."
                elif suspect_names:
                    fix_line = f"Lower Smart LOD Ground/Approach OLOD from {olod_int} to {target_olod} or trim {suspect_names[0]} density on arrival."
                else:
                    fix_line = f"Lower Smart LOD Ground/Approach OLOD from {olod_int} to {target_olod} to hold {int(round(target_fps))} FPS through landing and taxi-in."

                arr_title = f"APPROACH / TAXI IN ({arr_tag}) | Frame Time Spike ({ap_fps_f:.1f} FPS / {ap_mt_f:.1f} ms)"
                arr_sev = "CRITICAL" if (ap_fps_f < target_fps * 0.82 or ap_mt_f >= 45.0) else "HIGH"
                apron_folder = next((m.get("folder_name") for m in heavy_mods if isinstance(m, dict) and m.get("mod_key") == "apron_life"), None)
                arrival_verdict = {
                    "code": "ARRIVAL_CPU_MAINTHREAD_DROP",
                    "severity": arr_sev,
                    "phase_badge": f"APPROACH / TAXI IN ({arr_icao})" if not _is_missing_icao(arr_icao) else "APPROACH / TAXI IN",
                    "headline": arr_title,
                    "measured_evidence": cause_line,
                    "concrete_solution": fix_line,
                    "brief_title": arr_title,
                    "brief_cause": cause_line,
                    "brief_fix": fix_line,
                    "suspect_mod_folder": apron_folder,
                    "historical_ab": None,
                    "_rank_deficit": max(delta_mt, ap_mt_f - target_ms) + (10.0 if arr_sev == "CRITICAL" else 0.0),
                }

    # Prioritize worst CPU phase drop first (Arrival vs Gate)
    cpu_phase_verdicts = [v for v in (gate_verdict, arrival_verdict) if v is not None]
    cpu_phase_verdicts.sort(key=lambda v: float(v.get("_rank_deficit") or 0.0), reverse=True)
    for cv in cpu_phase_verdicts:
        cv.pop("_rank_deficit", None)
        verdicts.append(cv)

    # --- PATTERN 2: VRAM SPILLOVER & UNISOLATED NEIGHBOR PATTERN ---
    worst_vram_phase = max(
        (p for p in present_phases if p.get("vram_pct_peak") is not None),
        key=lambda p: float(p.get("vram_pct_peak") or 0.0),
        default=None,
    )
    peak_vram_pct = float(worst_vram_phase["vram_pct_peak"]) if worst_vram_phase else 0.0
    peak_vram_mb = float(worst_vram_phase.get("vram_rig_peak_mb") or 0.0) if worst_vram_phase else 0.0
    tot_vram_mb = float(worst_vram_phase.get("vram_rig_total_mb") or 16384.0) if worst_vram_phase else 16384.0
    peak_vram_gb = round(peak_vram_mb / 1000.0, 1)
    tot_vram_gb = round(tot_vram_mb / 1024.0, 1)

    iso_enabled = bool(scenery_corr.get("isolation_enabled"))
    nearby_pkgs = scenery_corr.get("nearby_active_packages") or []
    nearby_cnt = int(scenery_corr.get("nearby_active_count") or 0)
    is_vr = bool(ctx.get("is_vr"))

    vram_triggers = peak_vram_pct >= 92.0 or (is_vr and peak_vram_pct >= 88.0 and nearby_cnt > 0 and not iso_enabled)
    if vram_triggers and worst_vram_phase is not None:
        vram_sev = "CRITICAL" if peak_vram_pct >= 95.0 else "HIGH"
        nearby_items = []
        nearby_short = []
        for npkg in nearby_pkgs[:5]:
            tag = npkg["icao"] if not npkg.get("is_city_landmark") else npkg["package_name"]
            if not npkg.get("is_city_landmark"):
                nearby_items.append(f"{tag} ({npkg['distance_nm']:.1f} NM from {npkg['near_endpoint']}, {npkg['size_label']})")
                nearby_short.append(tag)
            else:
                nearby_items.append(f"{tag} (Metro Landmark, {npkg['size_label']})")
                nearby_short.append(tag)

        if not iso_enabled:
            v_code = "VRAM_SPILLOVER_UNISOLATED"
            v_headline = f"VRAM SPILLOVER RISK ({peak_vram_pct:.1f}%) WITH SCENERY ISOLATION OFF"
            nearby_clause = (
                f" Active nearby sceneries within 35 NM: {', '.join(nearby_items)} "
                f"({scenery_corr.get('nearby_active_total_gb', 0.0):.2f} GB disk footprint)."
                if nearby_items else " All installed airport sceneries remained active in MSFS."
            )
            v_evidence = (
                f"Rig VRAM peaked at {peak_vram_gb:.1f} GB / {tot_vram_gb:.1f} GB ({peak_vram_pct:.1f}%, {int(round(peak_vram_mb)):,} MB) "
                f"during {worst_vram_phase['label']}.{nearby_clause}"
            )
            v_solution = (
                "Activate Scenery X Route / Corridor Scenery Isolation (or Direct Isolation for dense metro hubs) "
                "before your next flight to unload out-of-route airports"
                + (" and lower Ground OLOD / TLOD while parked in VR." if peak_vram_pct >= 94.0 else ".")
            )
            v_brief_title = f"VRAM PRESSURE ({peak_vram_pct:.0f}% Peak) | Scenery Isolation OFF"
            v_brief_cause = (
                f"GPU VRAM hit {peak_vram_gb:.1f} / {tot_vram_gb:.0f} GB with {', '.join(nearby_short[:3])} loaded nearby within 35 NM."
                if nearby_short else
                f"GPU VRAM hit {peak_vram_gb:.1f} / {tot_vram_gb:.0f} GB during {worst_vram_phase['label']} with full scenery library active."
            )
            v_brief_fix = "Enable Scenery X Route Isolation before launching MSFS to unload out-of-route payware airports."
        else:
            v_code = "VRAM_SPILLOVER_ISOLATED"
            v_headline = f"VRAM SPILLOVER RISK ({peak_vram_pct:.1f}%) UNDER {scenery_corr.get('isolation_mode', 'ISOLATED')} ISOLATION"
            nearby_clause = (
                f" Remaining active in-route/nearby packs within 35 NM: {', '.join(nearby_items)}."
                if nearby_items else ""
            )
            v_evidence = (
                f"Rig VRAM still reached {peak_vram_gb:.1f} GB / {tot_vram_gb:.1f} GB ({peak_vram_pct:.1f}%) "
                f"during {worst_vram_phase['label']} despite active {scenery_corr.get('isolation_mode', 'ROUTE')} isolation.{nearby_clause}"
            )
            v_solution = (
                "Step down MSFS Texture Resolution by one tier (e.g. Ultra -> High or High -> Medium), "
                "trim Off-Screen Terrain Pre-Caching or Ground OLOD, and check heavy 4K AI liveries."
            )
            v_brief_title = f"VRAM PRESSURE ({peak_vram_pct:.0f}% Peak) | Exceeds GPU Headroom"
            v_brief_cause = f"GPU VRAM reached {peak_vram_gb:.1f} / {tot_vram_gb:.0f} GB during {worst_vram_phase['label']} even with Route Isolation enabled."
            v_brief_fix = "Drop MSFS Texture Resolution by one step (Ultra -> High) or reduce Off-Screen Terrain Pre-Caching."

        verdicts.append({
            "code": v_code,
            "severity": vram_sev,
            "phase_badge": worst_vram_phase["label"],
            "headline": v_headline,
            "measured_evidence": v_evidence,
            "concrete_solution": v_solution,
            "brief_title": v_brief_title,
            "brief_cause": v_brief_cause,
            "brief_fix": v_brief_fix,
            "suspect_mod_folder": None,
            "historical_ab": None,
        })

    # --- PATTERN 3: SECONDARY HIGH-SIGNAL DIAGNOSTICS (MAX 2 VERDICTS TOTAL!) ---
    overall_findings = overall.get("findings") or []
    if len(verdicts) < 2:
        sl_f = next((f for f in overall_findings if f.get("code") == "SMART_LOD_FG_MISMATCH"), None)
        if sl_f is not None:
            sl_target = ctx.get("smart_lod_target_fps")
            ro_clause = "Disable Safe Read-Only (or enable active LOD writing)" if ctx.get("smart_lod_safe_read_only") else "Calibrate Smart LOD"
            verdicts.append({
                "code": "SMART_LOD_FG_MISMATCH",
                "severity": "MEDIUM",
                "phase_badge": (worst_vram_phase["label"] if worst_vram_phase else "GROUND"),
                "headline": "SMART LOD TARGET MASKED BY FRAME GENERATION",
                "measured_evidence": sl_f["detail"],
                "concrete_solution": (
                    f"{ro_clause} to track native Base FPS (e.g. target {int(round(target_fps))} Base FPS "
                    f"instead of {int(round(sl_target or 45))} FG FPS) and allow Ground TLOD/OLOD relief when VRAM >= 90%."
                ),
                "brief_title": "SMART LOD | Frame-Gen Target Mismatch",
                "brief_cause": f"Smart LOD targeted {int(round(sl_target or 45))} FPS which was met only via Frame Generation while native FPS stayed at {int(round(target_fps))} FPS.",
                "brief_fix": f"Set Smart LOD target to native Base FPS ({int(round(target_fps))} FPS) so ground OLOD/TLOD steps down under load.",
                "suspect_mod_folder": None,
                "historical_ab": None,
            })

    # Only emit STREAMING_IO_STUTTER if an individual phase genuinely suffered I/O frame drops below target!
    if len(verdicts) < 2:
        io_phases = [p for p in present_phases if "STREAMING_IO_STUTTER" in (p.get("bottleneck_codes") or [])]
        if io_phases:
            io_phase = max(io_phases, key=lambda p: float(p.get("io_stream_peak_mbps") or 0.0))
            io_f = next((f for f in (io_phase.get("findings") or []) if f.get("code") == "STREAMING_IO_STUTTER"), None)
            io_mbps = float(io_phase.get("io_stream_peak_mbps") or 0.0)
            io_p5 = float(io_phase.get("base_fps_p5") or 0.0)
            verdicts.append({
                "code": "STREAMING_IO_STUTTER",
                "severity": "MEDIUM",
                "phase_badge": io_phase["label"],
                "headline": "ROLLING CACHE / SCENERY STREAMING I/O HITCHES",
                "measured_evidence": io_f["detail"] if io_f else f"Streaming burst ({io_mbps:,.0f} Mbps) coincided with {io_p5:.1f} FPS 5% lows.",
                "concrete_solution": (
                    "Move the MSFS Rolling Cache to a dedicated NVMe SSD (>= 32 GB) and keep Scenery Isolation enabled "
                    "to reduce concurrent texture streaming spikes during approach transitions."
                ),
                "brief_title": f"{io_phase['label']} | Streaming I/O Stutters ({io_p5:.1f} FPS low)",
                "brief_cause": f"Scenery streaming spikes ({io_mbps:,.0f} Mbps) dropped 5% low frames to {io_p5:.1f} FPS during {io_phase['label']}.",
                "brief_fix": "Place the MSFS Rolling Cache on a dedicated NVMe SSD (>= 32 GB) and enable Scenery Isolation.",
                "suspect_mod_folder": None,
                "historical_ab": None,
            })

    # --- PATTERN 4: HEALTHY / NOMINAL FLIGHT CONFIRMATION (SINGLE CLEAN GREEN VERDICT) ---
    if not verdicts:
        n_pres = len(present_phases)
        fg_lbl = ctx.get("frame_gen_label") or "Native (1X)"
        pacing_lbl = overall.get("frame_pacing_label") or "Nominal Frame Pacing"
        if peak_vram_pct < 88.0:
            verdicts.append({
                "code": "HEALTHY_LOCKED_NOMINAL",
                "severity": "OPTIMAL",
                "phase_badge": "ALL PHASES",
                "headline": "RIG LOCKED ON TARGET ACROSS ALL PHASES",
                "measured_evidence": (
                    f"All {n_pres} flown phase(s) sustained {pacing_lbl} ({fg_lbl}) with peak Rig VRAM contained at "
                    f"{peak_vram_pct:.1f}% ({peak_vram_gb:.1f} GB / {tot_vram_gb:.1f} GB) and zero CPU/IO bottlenecks."
                ),
                "concrete_solution": (
                    "No tuning changes required. Your active graphics profile, LOD envelope, and scenery footprint "
                    "are cleanly balanced across every flown phase."
                ),
                "brief_title": "FLIGHT LOCKED ON TARGET | NO ACTION NEEDED",
                "brief_cause": f"All {n_pres} flown phases stayed on target ({int(round(target_fps))} FPS) with peak VRAM at {peak_vram_pct:.0f}%.",
                "brief_fix": "No changes needed: active graphics profile and LOD settings are cleanly balanced.",
                "suspect_mod_folder": None,
                "historical_ab": None,
            })
        else:
            verdicts.append({
                "code": "VRAM_WARM_HEADROOM_NOMINAL",
                "severity": "MEDIUM",
                "phase_badge": worst_vram_phase["label"] if worst_vram_phase else "ALL PHASES",
                "headline": f"NOMINAL FRAME PACING WITH ELEVATED VRAM ({peak_vram_pct:.1f}%)",
                "measured_evidence": (
                    f"Frame pacing stayed nominal ({pacing_lbl}) across {n_pres} flown phase(s), "
                    f"while Rig VRAM peaked in the 88-92% warm zone ({peak_vram_gb:.1f} GB / {tot_vram_gb:.1f} GB)."
                ),
                "concrete_solution": (
                    "Monitor VRAM at heavier hubs or enable Scenery X Route Isolation if planning approaches into dense metro regions."
                ),
                "brief_title": f"ON TARGET | ELEVATED VRAM HEADROOM ({peak_vram_pct:.0f}% Peak)",
                "brief_cause": f"Frame pacing stayed locked at {int(round(target_fps))} FPS across all phases while GPU VRAM reached {peak_vram_gb:.1f} / {tot_vram_gb:.0f} GB.",
                "brief_fix": "Enable Route Scenery Isolation before flying into heavier metro hubs to preserve VRAM margin.",
                "suspect_mod_folder": None,
                "historical_ab": None,
            })

    return verdicts[:2]


def analyze_flight_benchmark(
    samples: List[Dict[str, Any]],
    session_info: Optional[Dict[str, Any]] = None,
    csv_path: Optional[str] = None,
    airports_data: Optional[List[Dict[str, Any]]] = None,
    folder_sizes: Optional[Dict[str, Any]] = None,
    radius_nm: float = 35.0,
    external_companions: Optional[List[Dict[str, Any]]] = None,
    active_heavy_mods: Optional[List[Dict[str, Any]]] = None,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Master 16A + 16B analysis entry point combining:
    - 5-Phase Flight Segmentation
    - FPS-Cap & Frame-Gen / VR-Reprojection Aware Bottleneck Diagnostics
    - Scenery X Airport DB & <= 35 NM Nearby Scenery Bleed Correlation
    - Companion .exe & Community Heavy Mod Footprint Integration
    - Surgical 1-to-3 Verdict Synthesizer with SQLite Historical A/B Correlation
    """
    si = dict(session_info or {})
    loaded_samples = samples
    if (not loaded_samples) and csv_path and os.path.isfile(csv_path):
        loaded_samples, csv_meta = load_csv_samples_for_analysis(csv_path)
        for k in ("dep", "arr", "aircraft", "mode_str", "has_vr"):
            if not si.get(k) and csv_meta.get(k):
                si[k] = csv_meta[k]

    # Auto-hydrate companion processes & heavy mods from Report_..._meta.json sidecar if not passed explicitly
    meta_sidecar: Dict[str, Any] = {}
    if csv_path and telemetry_radar is not None:
        meta_sidecar = telemetry_radar.load_report_meta_sidecar(csv_path)

    eff_companions = (
        list(external_companions)
        if external_companions is not None
        else list(si.get("external_companions") or meta_sidecar.get("external_companions") or [])
    )
    eff_heavy_mods = (
        list(active_heavy_mods)
        if active_heavy_mods is not None
        else list(si.get("active_heavy_community_mods") or meta_sidecar.get("active_heavy_community_mods") or [])
    )

    # Mini-Batch 16E STEP A: 4-tier fallback resolver so UNKNOWN origin/dest is healed BEFORE segmentation & scenery DB lookup
    raw_dep = str(si.get("dep") or si.get("cur_dep") or "").strip().upper()
    raw_arr = str(si.get("arr") or si.get("cur_arr") or "").strip().upper()
    if _is_missing_icao(raw_dep) or _is_missing_icao(raw_arr):
        res_dep, res_arr, res_src = resolve_missing_route_icaos(
            dep=raw_dep,
            arr=raw_arr,
            samples=loaded_samples,
            csv_path=csv_path,
            session_info=si,
        )
        if not _is_missing_icao(res_dep):
            si["dep"] = res_dep
            si["route_resolution_source"] = res_src
        if not _is_missing_icao(res_arr):
            si["arr"] = res_arr
            si["route_resolution_source"] = res_src

    seg = segment_flight_phases(loaded_samples or [], si)
    dep_icao = str(si.get("dep") or si.get("cur_dep") or "").strip().upper()
    arr_icao = str(si.get("arr") or si.get("cur_arr") or "").strip().upper()
    scenery_corr = correlate_route_scenery_database(
        dep_icao=dep_icao,
        arr_icao=arr_icao,
        session_info=si,
        radius_nm=radius_nm,
        airports_data=airports_data,
        folder_sizes=folder_sizes,
    )

    # Enrich #1 VRAM finding with exact nearby unisolated scenery context when applicable
    overall = seg["overall"]
    enriched_findings = [dict(f) for f in overall.get("findings", [])]
    if scenery_corr["nearby_active_count"] > 0 and not scenery_corr["isolation_enabled"]:
        vram_finding = next((f for f in enriched_findings if f["code"] == "VRAM_SATURATION"), None)
        if vram_finding is not None:
            vram_finding["nearby_scenery_bleed"] = scenery_corr["nearby_active_icaos"]
            vram_finding["detail"] = (
                vram_finding["detail"]
                + f" Compounded by {scenery_corr['bleed_summary']}"
            )
            vram_finding["priority"] = 0  # Guarantee #1 finding when VRAM >= 92% + unisolated nearby bleed!
        else:
            enriched_findings.append({
                "code": "NEARBY_UNISOLATED_SCENERY_BLEED",
                "title": "UNISOLATED NEARBY SCENERY FOOTPRINT (<= 35 NM)",
                "severity": "INFO",
                "priority": 5,
                "phase_id": None,
                "metric_summary": (
                    f"{scenery_corr['nearby_active_count']} nearby pack(s) "
                    f"({', '.join(scenery_corr['nearby_active_icaos']) or 'City/Landmark'})"
                ),
                "detail": scenery_corr["bleed_summary"],
            })

    enriched_findings.sort(key=lambda f: (f.get("priority", 99), f.get("code", "")))
    primary_finding = enriched_findings[0] if enriched_findings else None

    verdicts = synthesize_flight_verdicts(
        seg=seg,
        scenery_corr=scenery_corr,
        external_companions=eff_companions,
        active_heavy_mods=eff_heavy_mods,
        session_info=si,
        csv_path=csv_path,
        db_path=db_path,
    )

    return {
        "schema_version": SCHEMA_VERSION,
        "route": {"dep": dep_icao, "arr": arr_icao, "aircraft": str(si.get("aircraft") or "")},
        "pacing_context": seg["pacing_context"],
        "frame_pacing_verdict": overall["frame_pacing_verdict"],
        "frame_pacing_label": overall["frame_pacing_label"],
        "cap_locked": overall["cap_locked"],
        "overall_health_status": overall["health_status"],
        "bottleneck_codes": overall["bottleneck_codes"],
        "primary_finding": primary_finding,
        "findings": enriched_findings,
        "verdicts": verdicts,
        "external_companions": eff_companions,
        "active_heavy_community_mods": eff_heavy_mods,
        "clean_companions": format_clean_companions(eff_companions),
        "clean_community_mods": deduplicate_community_mods_clean(eff_heavy_mods),
        "phases": seg["phases"],
        "present_phase_count": seg["present_phase_count"],
        "total_samples": seg["total_samples"],
        "scenery_correlation": scenery_corr,
    }


def analyze_benchmark_csv_file(
    csv_path: str,
    companion_json_path: Optional[str] = None,
    airports_data: Optional[List[Dict[str, Any]]] = None,
    folder_sizes: Optional[Dict[str, Any]] = None,
    external_companions: Optional[List[Dict[str, Any]]] = None,
    active_heavy_mods: Optional[List[Dict[str, Any]]] = None,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Convenience entry point to retroactively analyze any saved benchmark CSV (+ optional companion .json & _meta.json)."""
    samples, csv_meta = load_csv_samples_for_analysis(csv_path)
    session_info: Dict[str, Any] = dict(csv_meta)

    j_path = companion_json_path
    if j_path is None and csv_path:
        cand = os.path.splitext(csv_path)[0] + ".json"
        if os.path.isfile(cand):
            j_path = cand
    if j_path and os.path.isfile(j_path):
        try:
            with open(j_path, "r", encoding="utf-8", errors="ignore") as f:
                j_data = json.load(f)
            if isinstance(j_data, dict) and isinstance(j_data.get("session_info"), dict):
                merged = dict(csv_meta)
                merged.update(j_data["session_info"])
                session_info = merged
        except Exception:
            pass

    return analyze_flight_benchmark(
        samples=samples,
        session_info=session_info,
        csv_path=csv_path,
        airports_data=airports_data,
        folder_sizes=folder_sizes,
        external_companions=external_companions,
        active_heavy_mods=active_heavy_mods,
        db_path=db_path,
    )
