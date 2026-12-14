#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SceneryX 2.0 — Passive FOQA Telemetry Capture Engine (Mini-Batch 12C)
=====================================================================
Pure backend physical telemetry capture with zero UI or SQLite side effects:
  - Step A: High-rate sub-1000ft touchdown capture + WGS84 ENU runway vector
            projection (centerline offset in meters + TDZ distance & %).
  - Step B: 1000 ft RA stabilized approach gate + smart go-around state machine.
  - Step C: Turbulence-debounced airmanship envelope monitors, passive cabin
            comfort smoothness, and live final-approach physical weather sensors.

Design Invariants:
  - 100% frozen whenever MSFS is paused (is_paused / zulu_clock_frozen).
  - All debounce timers accumulate in simulated seconds (delta_sim_sec).
  - Never monitors Seatbelt signs and never penalizes cruise weather vertical G.
  - Graceful fallback when runway threshold coordinates are absent (never invents
    fake centerline penalties from an airport reference center point).
"""

from collections import deque
import json
import math
import os
import statistics
import sys
import threading
from typing import Any, Dict, List, Optional, Tuple


# Steep-approach airports where glidepath angles up to 5.8 deg are standard SOP
STEEP_APPROACH_ICAOS = frozenset({
    "EGLC",  # London City (5.5 deg)
    "LSZS",  # Samedan / St. Moritz
    "LFLJ",  # Courchevel
    "LSZB",  # Bern
    "LOWI",  # Innsbruck
    "LPMA",  # Madeira
    "VQPR",  # Paro
    "LSGS",  # Sion
    "LSZA",  # Lugano
})

# Widebody aircraft ICAO prefixes / exact types (exempt up to 275 kt in climb below FL100)
WIDEBODY_PREFIXES = (
    "A33", "A34", "A35", "A38",
    "B74", "B76", "B77", "B78",
    "MD11", "DC10", "L101", "IL96",
)

# Aircraft-family fallback speed limits (kt / Mach) used alongside native MSFS SimVars
# (VLE = gear extended limit, VFE_INIT = initial flaps limit, VFE_FULL = full flaps limit)
FAMILY_ENVELOPE_LIMITS: Dict[str, Dict[str, float]] = {
    "A320":      {"vmo": 350.0, "mmo": 0.82, "vle": 280.0, "vfe_full": 177.0, "vfe_mid": 200.0, "vfe_init": 230.0},
    "WIDEBODY":  {"vmo": 340.0, "mmo": 0.88, "vle": 270.0, "vfe_full": 185.0, "vfe_mid": 215.0, "vfe_init": 245.0},
    "B737":      {"vmo": 340.0, "mmo": 0.82, "vle": 270.0, "vfe_full": 175.0, "vfe_mid": 200.0, "vfe_init": 250.0},
    "REGIONAL":  {"vmo": 325.0, "mmo": 0.82, "vle": 250.0, "vfe_full": 175.0, "vfe_mid": 200.0, "vfe_init": 230.0},
    "TURBOPROP": {"vmo": 255.0, "mmo": 0.55, "vle": 185.0, "vfe_full": 150.0, "vfe_mid": 165.0, "vfe_init": 185.0},
    "DEFAULT":   {"vmo": 350.0, "mmo": 0.84, "vle": 275.0, "vfe_full": 180.0, "vfe_mid": 205.0, "vfe_init": 240.0},
}

_RUNWAY_DB_LOCK = threading.Lock()
_RUNWAY_DB_CACHE: Optional[Dict[str, List[Dict[str, Any]]]] = None
_RUNWAY_THRESHOLDS_CACHE: Optional[Dict[str, List[Dict[str, Any]]]] = None

EARTH_RADIUS_M = 6371000.0
FT_TO_M = 0.3048
LBS_TO_KG = 0.45359237
GRAVITY_FPS2 = 32.174


def is_widebody_aircraft(aircraft_icao: str = "", aircraft_title: str = "") -> bool:
    code = str(aircraft_icao or "").strip().upper()
    title = str(aircraft_title or "").strip().upper()
    for pfx in WIDEBODY_PREFIXES:
        if code.startswith(pfx):
            return True
    for kw in ("A330", "A340", "A350", "A380", "747", "767", "777", "787", "MD-11", "MD11"):
        if kw in title:
            return True
    return False


def classify_aircraft_family(aircraft_icao: str = "", aircraft_title: str = "") -> str:
    code = str(aircraft_icao or "").strip().upper()
    title = str(aircraft_title or "").strip().upper()
    if is_widebody_aircraft(code, title):
        return "WIDEBODY"
    if code.startswith(("A31", "A32", "A20", "A21")) or any(k in title for k in ("A318", "A319", "A320", "A321", "FENIX")):
        return "A320"
    if code.startswith(("B73", "B38", "B39", "B37")) or "737" in title:
        return "B737"
    if code.startswith(("AT4", "AT7", "DH8", "DHC", "SF3", "JS4", "B19", "PC12", "TBM", "C208")) or any(k in title for k in ("ATR", "DASH", "Q400", "TBM", "CARAVAN")):
        return "TURBOPROP"
    if code.startswith(("CRJ", "E17", "E19", "E75", "E90", "BCS", "A22", "F70", "F10", "RJ", "B46")):
        return "REGIONAL"
    return "DEFAULT"


def get_aircraft_clearance_limits(aircraft_icao: str = "", aircraft_title: str = "") -> Dict[str, Any]:
    """
    Returns realistic airframe-specific pitch & bank ground-clearance limits (degrees):
      - tail_compressed_deg: aft fuselage contact pitch with main gear compressed (on_ground=True)
      - tail_extended_deg:   aft fuselage contact pitch with oleos extended at liftoff (wheel AGL < 3 ft)
      - wingtip_bank_deg:    wingtip / engine nacelle scrape bank angle at touchdown
      - profile_key:         canonical matched aircraft profile identifier
    Based on published FCTM / airport-planning geometry for common MSFS airliners.
    """
    code = str(aircraft_icao or "").strip().upper()
    title = str(aircraft_title or "").strip().upper()

    def _mk(key: str, comp: float, ext: float, bank: float) -> Dict[str, Any]:
        return {
            "profile_key": key,
            "tail_compressed_deg": float(comp),
            "tail_extended_deg": float(ext),
            "wingtip_bank_deg": float(bank),
        }

    # --- Airbus A320 family (check stretched A321 first, then A318/A319, then A320) ---
    if code.startswith(("A321", "A21N")) or "A321" in title or "321NEO" in title:
        return _mk("A321", 9.7, 11.3, 10.0)
    if code.startswith(("A318", "A319", "A19N")) or "A318" in title or "A319" in title:
        return _mk("A319", 13.8, 15.5, 11.5)
    if code.startswith(("A320", "A20N")) or "A320" in title or "320NEO" in title:
        return _mk("A320", 11.7, 13.4, 10.0)

    # --- Boeing 737 family (check stretched -900/MAX9/10 first, then -800/MAX8, then -600/-700) ---
    if code.startswith(("B739", "B39M", "B3XM")) or any(k in title for k in ("737-900", "737-9", "739", "MAX 9", "MAX9", "MAX 10", "MAX10")):
        return _mk("B739", 10.0, 11.5, 9.5)
    if code.startswith(("B738", "B38M")) or any(k in title for k in ("737-800", "737-8", "738", "MAX 8", "MAX8")):
        return _mk("B738", 11.0, 12.5, 9.5)
    if code.startswith(("B736", "B737", "B37M")) or any(k in title for k in ("737-600", "737-700", "737-7", "736", "737-500", "MAX 7", "MAX7")):
        return _mk("B737", 14.5, 16.2, 10.0)
    if code.startswith(("B73", "B37", "B38", "B39")) or "737" in title:
        return _mk("B737_GEN", 11.5, 13.0, 9.5)

    # --- Airbus Widebodies ---
    if code.startswith("A35K") or "A350-1000" in title or "350-1000" in title:
        return _mk("A35K", 10.3, 11.8, 10.5)
    if code.startswith(("A35", "A359")) or "A350" in title:
        return _mk("A359", 12.0, 13.5, 10.5)
    if code.startswith(("A333", "A339")) or any(k in title for k in ("A330-300", "A330-900", "330-300", "330-900")):
        return _mk("A333", 11.4, 12.9, 10.0)
    if code.startswith(("A33", "A332", "A338")) or "A330" in title:
        return _mk("A332", 12.8, 14.3, 10.0)
    if code.startswith("A346") or "A340-600" in title or "340-600" in title:
        return _mk("A346", 10.2, 11.6, 10.0)
    if code.startswith("A34") or "A340" in title:
        return _mk("A340", 11.5, 13.0, 10.0)
    if code.startswith("A38") or "A380" in title:
        return _mk("A388", 11.8, 13.3, 10.0)
    if code.startswith(("A30", "A310")) or "A300" in title or "A310" in title:
        return _mk("A300", 12.5, 14.0, 10.5)

    # --- Boeing Widebodies & 757 ---
    if code.startswith(("B77W", "B773", "B779")) or any(k in title for k in ("777-300", "777W", "777-9")):
        return _mk("B77W", 10.2, 11.6, 10.0)
    if code.startswith("B77") or "777" in title:
        return _mk("B772", 12.2, 13.7, 10.0)
    if code.startswith("B78X") or "787-10" in title:
        return _mk("B78X", 9.8, 11.2, 10.0)
    if code.startswith("B789") or "787-9" in title:
        return _mk("B789", 10.6, 12.1, 10.0)
    if code.startswith("B78") or "787" in title:
        return _mk("B788", 12.0, 13.5, 10.0)
    if code.startswith("B748") or "747-8" in title:
        return _mk("B748", 10.8, 12.2, 9.5)
    if code.startswith("B74") or "747" in title:
        return _mk("B744", 11.5, 13.0, 9.5)
    if code.startswith("B753") or "757-300" in title:
        return _mk("B753", 10.0, 11.5, 10.5)
    if code.startswith("B75") or "757" in title:
        return _mk("B752", 12.5, 14.0, 10.5)
    if code.startswith(("B763", "B764")) or "767-300" in title or "767-400" in title:
        return _mk("B763", 11.2, 12.7, 10.0)
    if code.startswith("B76") or "767" in title:
        return _mk("B762", 12.8, 14.3, 10.0)

    # --- McDonnell Douglas ---
    if code.startswith(("MD11", "MD8", "MD9", "B712")) or any(k in title for k in ("MD-11", "MD11", "MD-8", "MD8", "717")):
        return _mk("MD", 10.8, 12.3, 11.0)

    # --- Regional Jets ---
    if code.startswith(("CRJ9", "CRJX")) or "CRJ900" in title or "CRJ-900" in title or "CRJ1000" in title:
        return _mk("CRJ9", 10.5, 12.0, 11.5)
    fam = classify_aircraft_family(code, title)
    if fam == "REGIONAL":
        return _mk("REGIONAL", 12.2, 13.8, 11.5)
    if fam == "TURBOPROP":
        return _mk("TURBOPROP", 13.0, 14.8, 12.0)
    if fam == "A320":
        return _mk("A320", 11.7, 13.4, 10.0)
    if fam == "WIDEBODY":
        return _mk("WIDEBODY", 11.5, 13.0, 10.0)
    return _mk("DEFAULT", 11.5, 13.2, 10.5)


def normalize_pct_0_100(raw_val: Optional[float]) -> Optional[float]:
    """Normalizes SimConnect percent values that may arrive as 0..1 or 0..100."""
    if raw_val is None:
        return None
    try:
        v = float(raw_val)
    except Exception:
        return None
    if math.isnan(v) or math.isinf(v):
        return None
    if 0.0 < v <= 1.05:
        v *= 100.0
    return max(0.0, min(100.0, v))


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp * 0.5) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl * 0.5) ** 2
    return 2.0 * EARTH_RADIUS_M * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def haversine_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    return haversine_m(lat1, lon1, lat2, lon2) / 1852.0


def latlon_to_local_enu_m(lat: float, lon: float, ref_lat: float, ref_lon: float) -> Tuple[float, float]:
    """Local tangent-plane East/North offset in meters relative to (ref_lat, ref_lon)."""
    ref_lat_r = math.radians(ref_lat)
    d_north = math.radians(lat - ref_lat) * EARTH_RADIUS_M
    d_east = math.radians(lon - ref_lon) * EARTH_RADIUS_M * math.cos(ref_lat_r)
    return d_east, d_north


def true_bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    e, n = latlon_to_local_enu_m(lat2, lon2, lat1, lon1)
    brg = math.degrees(math.atan2(e, n))
    return (brg + 360.0) % 360.0


def angular_diff_deg(a: float, b: float) -> float:
    """Signed minimal difference (a - b) in [-180, +180]."""
    d = ((a - b) + 180.0) % 360.0 - 180.0
    return d


def _get_resource_path(filename: str) -> str:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(base_dir, filename),
    ]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.insert(0, os.path.join(meipass, filename))
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(os.path.join(appdata, "SceneryX", filename))
    for p in candidates:
        if os.path.isfile(p):
            return p
    return candidates[0]


def _load_runway_dbs_locked():
    global _RUNWAY_DB_CACHE, _RUNWAY_THRESHOLDS_CACHE
    if _RUNWAY_DB_CACHE is None:
        _RUNWAY_DB_CACHE = {}
        try:
            rwy_path = _get_resource_path("airport_runways.json")
            if os.path.isfile(rwy_path):
                with open(rwy_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    _RUNWAY_DB_CACHE = data
        except Exception:
            _RUNWAY_DB_CACHE = {}
    if _RUNWAY_THRESHOLDS_CACHE is None:
        _RUNWAY_THRESHOLDS_CACHE = {}
        try:
            thr_path = _get_resource_path("airport_runway_thresholds.json")
            if os.path.isfile(thr_path):
                with open(thr_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    _RUNWAY_THRESHOLDS_CACHE = data
        except Exception:
            _RUNWAY_THRESHOLDS_CACHE = {}


def lookup_airport_runways(
    icao: str,
    runway_db_override: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """
    Read-only lookup of runway definitions for an ICAO airport.
    Accepts explicit override list (e.g. unit tests or enriched threshold records)
    and merges optional airport_runway_thresholds.json with airport_runways.json.
    """
    if isinstance(runway_db_override, list):
        return list(runway_db_override)
    code = str(icao or "").strip().upper()
    if not code:
        return []
    with _RUNWAY_DB_LOCK:
        _load_runway_dbs_locked()
        if _RUNWAY_THRESHOLDS_CACHE and code in _RUNWAY_THRESHOLDS_CACHE:
            entries = _RUNWAY_THRESHOLDS_CACHE.get(code)
            if isinstance(entries, list) and entries:
                return list(entries)
        entries = (_RUNWAY_DB_CACHE or {}).get(code)
        return list(entries) if isinstance(entries, list) else []


def find_nearest_runways_within_nm(
    td_lat: Optional[float],
    td_lon: Optional[float],
    max_nm: float = 5.0,
) -> Tuple[Optional[str], List[Dict[str, Any]]]:
    """
    Fallback lookup for diversions or unsynced arr_icao: finds the nearest airport
    in airport_runway_thresholds.json whose runway threshold lies within max_nm
    (default 5 NM = 9,260 m) of (td_lat, td_lon). Runs in <2 ms via lat/lon bbox pre-filter.
    """
    if td_lat is None or td_lon is None:
        return None, []
    try:
        lat0, lon0 = float(td_lat), float(td_lon)
    except Exception:
        return None, []
    if not (math.isfinite(lat0) and math.isfinite(lon0)) or (abs(lat0) < 1e-4 and abs(lon0) < 1e-4):
        return None, []

    max_dist_m = max(500.0, float(max_nm) * 1852.0)
    dlat_deg = (max_dist_m / 111000.0) + 0.05
    cos_lat = max(0.15, math.cos(math.radians(lat0)))
    dlon_deg = dlat_deg / cos_lat

    with _RUNWAY_DB_LOCK:
        _load_runway_dbs_locked()
        db = _RUNWAY_THRESHOLDS_CACHE or {}
        best_icao = None
        best_dist_m = float("inf")
        best_rwys: List[Dict[str, Any]] = []
        for icao_k, rwys in db.items():
            if not isinstance(rwys, list) or not rwys:
                continue
            r0 = rwys[0]
            if not isinstance(r0, dict):
                continue
            la = r0.get("le_lat")
            lo = r0.get("le_lon")
            if la is None or lo is None:
                continue
            if abs(float(la) - lat0) > dlat_deg or abs(float(lo) - lon0) > dlon_deg:
                continue
            d_m = haversine_m(lat0, lon0, float(la), float(lo))
            if d_m <= max_dist_m and d_m < best_dist_m:
                best_dist_m = d_m
                best_icao = icao_k
                best_rwys = list(rwys)
        return best_icao, best_rwys


def get_runway_thresholds_diagnostic(icaos: Tuple[str, ...] = ("LSGG", "LFPO", "KJFK")) -> Dict[str, Any]:
    """Read-only health snapshot verifying bundled runway threshold data at runtime."""
    thr_path = _get_resource_path("airport_runway_thresholds.json")
    with _RUNWAY_DB_LOCK:
        _load_runway_dbs_locked()
        total_airports = len(_RUNWAY_THRESHOLDS_CACHE or {})
    samples = {}
    for ic in icaos:
        code = str(ic or "").strip().upper()
        entries = lookup_airport_runways(code)
        valid_cnt = sum(1 for e in entries if _extract_runway_endpoints(e) is not None)
        samples[code] = valid_cnt
    return {
        "thresholds_file_found": os.path.isfile(thr_path),
        "thresholds_path": thr_path,
        "thresholds_airports_count": total_airports,
        "frozen_meipass": bool(getattr(sys, "_MEIPASS", None)),
        "samples": samples,
    }


def _extract_runway_endpoints(rwy: Dict[str, Any]) -> Optional[Tuple[str, float, float, Optional[float], str, float, float, Optional[float], float]]:
    """
    Extracts (ident_a, lat_a, lon_a, elev_a_ft, ident_b, lat_b, lon_b, elev_b_ft, length_m)
    from a runway record if valid threshold coordinates exist; otherwise returns None.
    """
    if not isinstance(rwy, dict):
        return None

    lat_a = rwy.get("le_lat") if rwy.get("le_lat") is not None else rwy.get("lat_a")
    lon_a = rwy.get("le_lon") if rwy.get("le_lon") is not None else rwy.get("lon_a")
    lat_b = rwy.get("he_lat") if rwy.get("he_lat") is not None else rwy.get("lat_b")
    lon_b = rwy.get("he_lon") if rwy.get("he_lon") is not None else rwy.get("lon_b")

    if lat_a is None and isinstance(rwy.get("threshold_a"), dict):
        lat_a = rwy["threshold_a"].get("lat")
        lon_a = rwy["threshold_a"].get("lon")
    if lat_b is None and isinstance(rwy.get("threshold_b"), dict):
        lat_b = rwy["threshold_b"].get("lat")
        lon_b = rwy["threshold_b"].get("lon")

    if lat_a is None or lon_a is None or lat_b is None or lon_b is None:
        return None
    try:
        la, loa, lb, lob = float(lat_a), float(lon_a), float(lat_b), float(lon_b)
    except Exception:
        return None
    if not all(math.isfinite(x) for x in (la, loa, lb, lob)):
        return None

    geom_len_m = haversine_m(la, loa, lb, lob)
    if geom_len_m < 150.0:
        return None

    raw_id = str(rwy.get("id") or rwy.get("ident") or "").strip()
    parts = [p.strip() for p in raw_id.split("/") if p.strip()]
    ident_a = str(rwy.get("le_ident") or (parts[0] if len(parts) >= 1 else "RWY_A")).strip()
    ident_b = str(rwy.get("he_ident") or (parts[1] if len(parts) >= 2 else "RWY_B")).strip()

    elev_a = rwy.get("le_elev_ft") if rwy.get("le_elev_ft") is not None else rwy.get("elev_a_ft")
    elev_b = rwy.get("he_elev_ft") if rwy.get("he_elev_ft") is not None else rwy.get("elev_b_ft")
    try:
        ea = float(elev_a) if elev_a is not None else None
    except Exception:
        ea = None
    try:
        eb = float(elev_b) if elev_b is not None else None
    except Exception:
        eb = None

    length_m = geom_len_m
    if rwy.get("length_m"):
        try:
            cand_l = float(rwy["length_m"])
            if cand_l >= 150.0 and abs(cand_l - geom_len_m) / geom_len_m <= 0.15:
                length_m = cand_l
        except Exception:
            pass

    return ident_a, la, loa, ea, ident_b, lb, lob, eb, length_m


def classify_tdz(tdz_distance_m: float, runway_length_m: float) -> Tuple[str, float, bool]:
    """
    Classifies touchdown zone using global percentage-first discipline with
    displaced-threshold and short/long runway safeguards.
    Returns (tdz_class, tdz_pct, long_landing_go_around_missed).
    """
    rwy_len = max(150.0, float(runway_length_m))
    tdz_pct = (float(tdz_distance_m) / rwy_len) * 100.0

    if tdz_distance_m < 50.0 or tdz_pct < 1.5:
        return "SHORT_LANDING", round(tdz_pct, 1), False

    # Long landing (go-around missed): >38% AND >950m, OR >42% on short runways (<2000m)
    if (tdz_pct > 38.0 and tdz_distance_m > 950.0) or (rwy_len < 2000.0 and tdz_pct > 42.0):
        return "LONG_LANDING", round(tdz_pct, 1), True

    # Deep landing: 33% < tdz_pct <= 38%, OR >820m on very long runways (>=3200m), OR >950m while <=38%
    if tdz_pct > 33.0 or tdz_distance_m > 950.0 or (rwy_len >= 3200.0 and tdz_distance_m > 820.0):
        return "DEEP_LANDING", round(tdz_pct, 1), False

    return "OPTIMAL_TDZ", round(tdz_pct, 1), False


def match_active_approach_runway(
    ac_lat: float,
    ac_lon: float,
    ac_hdg_true: float,
    runways: List[Dict[str, Any]],
    max_heading_diff_deg: float = 40.0,
    max_lateral_m: float = 600.0,
) -> Optional[Dict[str, Any]]:
    """
    Finds the best-matching runway direction (Threshold_Landing -> Threshold_Opposite)
    whose true bearing matches ac_hdg_true within +-max_heading_diff_deg and minimizes
    lateral distance from runway centerline. Returns None if no runway has threshold coords.
    """
    best = None
    best_score = float("inf")

    for rwy in (runways or []):
        ep = _extract_runway_endpoints(rwy)
        if ep is None:
            continue
        id_a, la, loa, ea, id_b, lb, lob, eb, rwy_len_m = ep
        candidates = (
            (id_a, la, loa, ea, lb, lob),
            (id_b, lb, lob, eb, la, loa),
        )
        for ident, t_lat, t_lon, t_elev, opp_lat, opp_lon in candidates:
            brg = true_bearing_deg(t_lat, t_lon, opp_lat, opp_lon)
            hdg_diff = abs(angular_diff_deg(ac_hdg_true, brg))
            if hdg_diff > max_heading_diff_deg:
                continue

            # ENU axis vector u from landing threshold -> opposite threshold
            ax_e, ax_n = latlon_to_local_enu_m(opp_lat, opp_lon, t_lat, t_lon)
            ax_len = math.hypot(ax_e, ax_n)
            if ax_len < 150.0:
                continue
            ux, uy = ax_e / ax_len, ax_n / ax_len

            # Aircraft vector relative to landing threshold
            pe, pn = latlon_to_local_enu_m(ac_lat, ac_lon, t_lat, t_lon)
            along_m = pe * ux + pn * uy
            # Right-hand perpendicular relative to runway direction:
            # right unit vector = (uy, -ux) in (East, North)
            cross_signed_m = pe * uy - pn * ux
            cross_abs_m = abs(cross_signed_m)

            if cross_abs_m > max_lateral_m:
                continue
            # Exclude runways far behind or wildly past aircraft
            if along_m < -28000.0 or along_m > rwy_len_m + 1500.0:
                continue

            score = cross_abs_m + hdg_diff * 2.5
            if score < best_score:
                best_score = score
                best = {
                    "runway_ident": ident,
                    "threshold_lat": t_lat,
                    "threshold_lon": t_lon,
                    "threshold_elev_ft": t_elev,
                    "opposite_lat": opp_lat,
                    "opposite_lon": opp_lon,
                    "runway_bearing_true": round(brg, 1),
                    "runway_length_m": round(rwy_len_m, 1),
                    "along_m": along_m,
                    "cross_signed_m": cross_signed_m,
                    "cross_abs_m": cross_abs_m,
                }
    return best


def signed_angular_diff_deg(angle_deg: float, ref_deg: float) -> float:
    """Signed angular difference (angle - ref) normalized to (-180, +180]. Positive = right of ref."""
    return ((float(angle_deg) - float(ref_deg) + 180.0) % 360.0) - 180.0


def format_zulu_hhmm(zulu_sec: Optional[float]) -> Optional[str]:
    if zulu_sec is None:
        return None
    try:
        sec = int(round(float(zulu_sec))) % 86400
        hh = sec // 3600
        mm = (sec % 3600) // 60
        return f"{hh:02d}:{mm:02d}Z"
    except Exception:
        return None


def format_flaps_label(flaps_pct: Optional[float], family: str = "DEFAULT", aircraft_icao: str = "", aircraft_title: str = "") -> Optional[str]:
    """Maps normalized trailing-edge flaps percentage (0..100) to readable detent label."""
    if flaps_pct is None:
        return None
    try:
        p = float(flaps_pct)
    except Exception:
        return None
    if p < 2.0:
        return "UP"
    if p >= 96.0:
        return "FULL"
    code = str(aircraft_icao or "").strip().upper()
    title = str(aircraft_title or "").strip().upper()
    is_airbus = (family == "A320") or code.startswith(("A30", "A31", "A32", "A33", "A34", "A35", "A38", "A20", "A21")) or any(
        k in title for k in ("AIRBUS", "FENIX", "A318", "A319", "A320", "A321", "A330", "A340", "A350", "A380")
    )
    is_boeing = (family == "B737") or code.startswith(("B73", "B38", "B39", "B74", "B75", "B76", "B77", "B78")) or any(
        k in title for k in ("BOEING", "PMDG", "737", "747", "757", "767", "777", "787")
    )
    if is_airbus:
        if p >= 68.0:
            return "CONF 3"
        if p >= 42.0:
            return "CONF 2"
        if p >= 18.0:
            return "CONF 1+F"
        return "CONF 1"
    if is_boeing:
        if p >= 72.0:
            return "FLAPS 30"
        if p >= 55.0:
            return "FLAPS 25"
        if p >= 35.0:
            return "FLAPS 15"
        if p >= 15.0:
            return "FLAPS 5"
        return "FLAPS 1"
    return f"{int(round(p))}%"


def project_touchdown_onto_runway(
    td_lat: Optional[float],
    td_lon: Optional[float],
    td_hdg_true: Optional[float],
    runways: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Projects touchdown coordinates onto the active runway vector.
    Returns graceful fallback (runway_geometry_available=False) when no threshold
    coordinates exist for the destination airport.
    """
    fallback = {
        "runway_geometry_available": False,
        "matched_runway_ident": None,
        "matched_runway_length_m": None,
        "runway_bearing_true": None,
        "centerline_offset_m": None,
        "centerline_signed_m": None,
        "centerline_side": None,
        "alignment_deg": None,
        "tdz_distance_m": None,
        "tdz_pct": None,
        "tdz_class": None,
        "long_landing_go_around_missed": False,
    }
    if td_lat is None or td_lon is None or td_hdg_true is None or not runways:
        return fallback

    matched = match_active_approach_runway(
        float(td_lat), float(td_lon), float(td_hdg_true),
        runways,
        max_heading_diff_deg=40.0,
        max_lateral_m=250.0,
    )
    if not matched:
        return fallback

    along_m = float(matched["along_m"])
    rwy_len_m = float(matched["runway_length_m"])
    # Sanity check: touchdown must be reasonably near the matched runway envelope
    if along_m < -300.0 or along_m > rwy_len_m + 300.0:
        return fallback

    cross_signed_m = float(matched["cross_signed_m"])
    cross_abs_m = abs(cross_signed_m)
    if cross_abs_m < 0.25:
        side = "C"
    else:
        side = "R" if cross_signed_m > 0.0 else "L"

    rwy_brg = float(matched["runway_bearing_true"])
    align_deg = round(signed_angular_diff_deg(float(td_hdg_true), rwy_brg), 1)
    tdz_class, tdz_pct, long_ga_missed = classify_tdz(along_m, rwy_len_m)
    return {
        "runway_geometry_available": True,
        "matched_runway_ident": matched["runway_ident"],
        "matched_runway_length_m": round(rwy_len_m, 1),
        "runway_bearing_true": round(rwy_brg, 1),
        "threshold_lat": matched["threshold_lat"],
        "threshold_lon": matched["threshold_lon"],
        "opposite_lat": matched["opposite_lat"],
        "opposite_lon": matched["opposite_lon"],
        "threshold_elev_ft": matched.get("threshold_elev_ft"),
        "centerline_offset_m": round(cross_abs_m, 2),
        "centerline_signed_m": round(cross_signed_m, 2),
        "centerline_side": side,
        "alignment_deg": align_deg,
        "tdz_distance_m": round(along_m, 1),
        "tdz_pct": tdz_pct,
        "tdz_class": tdz_class,
        "long_landing_go_around_missed": bool(long_ga_missed),
    }


class FoqaFlightMonitor:
    """
    Passive per-leg FOQA telemetry state machine (Steps A, B, C).
    Consumes normalized telemetry samples (1 Hz in cruise, 15-20 Hz below 1100 ft RA)
    and maintains pause/SimRate-immune accumulators and touchdown capture.
    """

    def __init__(self):
        self._lock = threading.RLock()
        self.reset()

    def reset(
        self,
        arr_icao: str = "",
        aircraft_icao: str = "",
        aircraft_title: str = "",
        dest_lat: Optional[float] = None,
        dest_lon: Optional[float] = None,
        dest_elev_ft: Optional[float] = None,
        runways_override: Optional[List[Dict[str, Any]]] = None,
    ):
        with self._lock:
            self.arr_icao = str(arr_icao or "").strip().upper()
            self.aircraft_icao = str(aircraft_icao or "").strip().upper()
            self.aircraft_title = str(aircraft_title or "").strip()
            self.is_widebody = is_widebody_aircraft(self.aircraft_icao, self.aircraft_title)
            self.family = classify_aircraft_family(self.aircraft_icao, self.aircraft_title)
            self.clearance_limits = get_aircraft_clearance_limits(self.aircraft_icao, self.aircraft_title)
            self.is_steep_airport = self.arr_icao in STEEP_APPROACH_ICAOS
            self.dest_lat = float(dest_lat) if dest_lat is not None else None
            self.dest_lon = float(dest_lon) if dest_lon is not None else None
            self.dest_elev_ft = float(dest_elev_ft) if dest_elev_ft is not None else None
            self.runways = lookup_airport_runways(self.arr_icao, runway_db_override=runways_override)

            # Sim-time clock & flight-phase flags
            self.sim_time_sec: float = 0.0
            self.airborne_sim_sec: float = 0.0
            self.max_radio_alt_ft: float = 0.0
            self.has_been_airborne: bool = False
            self.prev_on_ground: Optional[bool] = None
            self.phase: str = "GROUND"  # GROUND | CLIMB_CRUISE | FINAL_APPROACH | ROLLOUT | COMPLETED

            # High-rate pre-impact ring buffer (last ~600ms of airborne samples)
            self._pre_impact_buf: deque = deque(maxlen=40)
            self._td_impact_sim_t: Optional[float] = None
            self._td_ground_elapsed_sec: float = 0.0
            self._td_min_gs_after_td_kt: Optional[float] = None
            self._td_settled: bool = False

            # Step A: Touchdown & Geometry metrics
            self.touchdown_captured: bool = False
            self.touchdown_fpm: Optional[float] = None
            self.touchdown_g: Optional[float] = None
            self.touchdown_ias_kt: Optional[float] = None
            self.touchdown_lat: Optional[float] = None
            self.touchdown_lon: Optional[float] = None
            self.touchdown_heading_true: Optional[float] = None
            self.touchdown_bank_deg: Optional[float] = None
            self.touchdown_pitch_deg: Optional[float] = None
            # Mini-Batch 15V + v2.0.1: Calibrated simulated structural incident telemetry
            self._ground_ra_offset_ft: Optional[float] = None
            self._to_ts_accum_sec: float = 0.0
            self._to_ts_ticks: int = 0
            self.takeoff_max_pitch_low_agl_deg: Optional[float] = None
            self.takeoff_max_pitch_on_ground_deg: Optional[float] = None
            self.tail_strike_detected: bool = False
            self.tail_strike_phase: str = ""
            self.tail_strike_pitch_deg: Optional[float] = None
            self.tail_strike_limit_deg: Optional[float] = None
            self.wingtip_scrape_detected: bool = False
            self.wingtip_limit_deg: Optional[float] = None
            self.rollout_max_centerline_m: Optional[float] = None
            self.rollout_max_cl_gs_kt: Optional[float] = None
            self.runway_excursion_detected: bool = False
            self.runway_geometry: Dict[str, Any] = {
                "runway_geometry_available": False,
                "matched_runway_ident": None,
                "matched_runway_length_m": None,
                "centerline_offset_m": None,
                "centerline_side": None,
                "tdz_distance_m": None,
                "tdz_pct": None,
                "tdz_class": None,
                "long_landing_go_around_missed": False,
            }

            # Step B: 1000 ft RA Stabilized Approach Gate, Airborne Go-Around & Balked Landing (Touch & Go)
            self.approach_gate_armed: bool = False
            self.approach_gate_entered: bool = False
            self.ias_at_1000ft: Optional[float] = None
            self._approach_min_ra_ft: Optional[float] = None
            self._stab_timers: Dict[str, float] = {
                "GEAR_NOT_DOWN": 0.0,
                "FLAPS_NOT_LANDING": 0.0,
                "GLIDEPATH_DEV": 0.0,
                "HIGH_SINK_RATE": 0.0,
                "FAST_APPROACH": 0.0,
                "EXCESSIVE_BANK": 0.0,
            }
            self.unstabilized: bool = False
            self.unstabilized_reasons: List[str] = []
            self.unstabilized_forced_landing: bool = False
            self.glidepath_deviation: bool = False
            self.airborne_go_arounds: int = 0
            self.go_around_count: int = 0
            self.good_decision_go_around: bool = False
            self.good_ga_unstable_or_wx: bool = False
            self.balked_landings: List[Dict[str, Any]] = []
            self._ga_climb_sec: float = 0.0
            self._balked_climb_sec: float = 0.0

            # Step C1: Airmanship Envelope Monitors (continuous simulated-second debouncers)
            self._env_timers: Dict[str, float] = {
                "speed_250": 0.0,
                "vmo": 0.0,
                "flap": 0.0,
                "gear": 0.0,
                "gear_climb": 0.0,
            }
            self.speed_250_below_10k_violated: bool = False
            self.max_ias_below_10k_kt: float = 0.0
            self.vmo_overspeed_violated: bool = False
            self.max_overspeed_kt: float = 0.0
            self.flap_overspeed_violated: bool = False
            self.gear_overspeed_violated: bool = False
            self.gear_forgotten_climb: bool = False

            # Step C2: Passive Cabin Comfort Sensors (zero seatbelts, zero cruise vertical G)
            self._comfort_timers: Dict[str, float] = {
                "bank": 0.0,
                "pitch": 0.0,
                "braking": 0.0,
            }
            self.max_abs_bank_deg: float = 0.0
            self.bank_comfort_exceeded: bool = False
            self.max_pitch_up_deg: float = 0.0
            self.min_pitch_down_deg: float = 0.0
            self.pitch_comfort_exceeded: bool = False
            self.max_braking_decel_g: float = 0.0
            self.harsh_braking_exceeded: bool = False

            # Step C3: Live Final Weather Challenge Sensor (<= 1000 ft RA -> TD, 90s rolling window)
            self._final_wx_samples: deque = deque()
            self.final_max_crosswind_kt: float = 0.0
            self.final_mean_crosswind_kt: float = 0.0
            self.final_tailwind_kt: float = 0.0
            self.final_gust_spread_kt: float = 0.0
            self.final_min_visibility_m: Optional[float] = None
            self.final_low_ceiling_imc: bool = False
            self.final_precip_active: bool = False
            self.weather_tags: List[str] = []

            # Fuel at Gate IN
            self.last_fuel_kg: Optional[float] = None
            self.gate_in_fuel_kg: Optional[float] = None

            # Whole-flight & Landing-window FPS ring buffer (2 Hz, non-decimated, pause-immune)
            self._fps_ring: deque = deque(maxlen=480)
            self._fps_whole_sum: float = 0.0
            self._fps_whole_count: int = 0
            self._fps_landing_frozen: Optional[Dict[str, Any]] = None

            # High-Precision Landing & Approach Telemetry (v2.0.3)
            self._init_landing_analysis_state()

    def _init_landing_analysis_state(self):
        """Initializes or re-arms all high-precision landing/approach telemetry buffers."""
        self.touchdown_zulu_str: Optional[str] = None
        self.touchdown_weight_t: Optional[float] = None
        self.touchdown_oat_c: Optional[float] = None
        self.touchdown_gs_kt: Optional[float] = None
        self.touchdown_flaps_pct: Optional[float] = None
        self.touchdown_flaps_label: Optional[str] = None
        self.touchdown_alignment_deg: Optional[float] = None
        self.touchdown_wind_dir_deg: Optional[float] = None
        self.touchdown_wind_kt: Optional[float] = None
        self.touchdown_headwind_kt: Optional[float] = None
        self.touchdown_crosswind_kt: Optional[float] = None
        self.touchdown_crosswind_side: str = ""

        # -75 s .. +15 s profile buffer (10 Hz internal -> ~210 decimated pts)
        self._landing_profile_buf: deque = deque(maxlen=1100)
        self._landing_profile_last_t: float = -999.0
        self._landing_profile_frozen: Optional[List[Dict[str, Any]]] = None

        # Flare (50 ft wheel AGL -> touchdown)
        self._flare_entry: Optional[Dict[str, Any]] = None
        self._prev_wheel_agl_ft: Optional[float] = None
        self.flare_duration_s: Optional[float] = None
        self.flare_distance_m: Optional[float] = None

        # Short bounces (< 100 ft post-TD; requires real upward rebound VS >= +80 fpm & height gain)
        self._bounce_active: bool = False
        self._bounce_start_t: Optional[float] = None
        self._bounce_start_agl_ft: float = 0.0
        self._bounce_peak_agl_ft: float = 0.0
        self._bounce_peak_vs_fpm: float = -9999.0
        self.bounce_count: int = 0
        self.bounce_max_agl_ft: Optional[float] = None

        # Rollout 2D polyline & 30 kt metrics & ground spoilers
        self._td_rwy_ref: Optional[Dict[str, Any]] = None
        self._rollout_last_t: float = -999.0
        self._rollout_last_along_m: Optional[float] = None
        self._rollout_prev_gs_kt: Optional[float] = None
        self._rollout_prev_along_m: Optional[float] = None
        self._rollout_prev_t: Optional[float] = None
        self.rollout_path: List[List[float]] = []
        self.rollout_30kt_captured: bool = False
        self.rollout_to_30kt_s: Optional[float] = None
        self.rollout_to_30kt_dist_m: Optional[float] = None
        self.rollout_avg_decel_g: Optional[float] = None
        self.runway_remaining_at_30kt_m: Optional[float] = None

        self._pre_td_spoilers_pct: Optional[float] = None
        self.spoilers_deploy_delay_s: Optional[float] = None

        # Approach gates (1,000 ft & 500 ft), threshold crossing, median speed, max descent, LOC/GS, AP/ATHR
        self.gate_1000ft: Optional[Dict[str, Any]] = None
        self.gate_500ft: Optional[Dict[str, Any]] = None
        self._approach_speed_samples: List[float] = []
        self._approach_speed_last_t: float = -999.0
        self.approach_median_ias_kt: Optional[float] = None
        self.highest_descent_fpm: Optional[float] = None
        self.highest_descent_alt_ft: Optional[float] = None
        self._prev_thr_probe: Optional[Dict[str, Any]] = None
        self.threshold_crossing_ft: Optional[float] = None
        self.threshold_crossing_ias_kt: Optional[float] = None

        self._ap_seen_on: bool = False
        self._prev_ap_on: Optional[bool] = None
        self.ap_off_agl_ft: Optional[float] = None
        self._athr_seen_on: bool = False
        self._prev_athr_on: Optional[bool] = None
        self.athr_off_agl_ft: Optional[float] = None

        self.max_loc_dev: Optional[Dict[str, Any]] = None
        self.max_gs_dev: Optional[Dict[str, Any]] = None
        self._ils_loc_seen: bool = False
        self._ils_gs_seen: bool = False

    def set_context(
        self,
        arr_icao: str = "",
        aircraft_icao: str = "",
        aircraft_title: str = "",
        dest_lat: Optional[float] = None,
        dest_lon: Optional[float] = None,
        dest_elev_ft: Optional[float] = None,
        runways_override: Optional[List[Dict[str, Any]]] = None,
    ):
        """Updates destination / aircraft metadata without wiping in-flight accumulators."""
        with self._lock:
            new_arr = str(arr_icao or "").strip().upper()
            if new_arr and new_arr != self.arr_icao:
                self.arr_icao = new_arr
                self.is_steep_airport = new_arr in STEEP_APPROACH_ICAOS
                self.runways = lookup_airport_runways(new_arr, runway_db_override=runways_override)
            elif isinstance(runways_override, list):
                self.runways = list(runways_override)
            if aircraft_icao:
                self.aircraft_icao = str(aircraft_icao).strip().upper()
            if aircraft_title:
                self.aircraft_title = str(aircraft_title).strip()
            self.is_widebody = is_widebody_aircraft(self.aircraft_icao, self.aircraft_title)
            self.family = classify_aircraft_family(self.aircraft_icao, self.aircraft_title)
            self.clearance_limits = get_aircraft_clearance_limits(self.aircraft_icao, self.aircraft_title)
            if dest_lat is not None:
                self.dest_lat = float(dest_lat)
            if dest_lon is not None:
                self.dest_lon = float(dest_lon)
            if dest_elev_ft is not None:
                self.dest_elev_ft = float(dest_elev_ft)

    def should_use_high_rate(
        self,
        on_ground: Optional[bool],
        radio_alt_ft: Optional[float],
        gs_kt: Optional[float],
        is_paused: bool = False,
    ) -> bool:
        """
        Determines whether the adaptive SimConnect sampler should run at 15-20 Hz
        (sub-1500 ft RA airborne or post-touchdown rollout >= 25 kt) vs 1 Hz.
        """
        if is_paused:
            return False
        ra = float(radio_alt_ft) if radio_alt_ft is not None else 99999.0
        gs = float(gs_kt) if gs_kt is not None else 0.0
        if on_ground is False and ra <= 1500.0:
            return True
        if on_ground is True and gs >= 60.0:
            return True
        if on_ground is True and self.has_been_airborne and gs >= 25.0:
            return True
        return False

    def _reset_approach_gate_for_next_circuit(self, reset_rollout_braking: bool = True):
        self.approach_gate_armed = False
        self.approach_gate_entered = False
        self.ias_at_1000ft = None
        self._approach_min_ra_ft = None
        for k in self._stab_timers:
            self._stab_timers[k] = 0.0
        self.unstabilized = False
        self.unstabilized_reasons = []
        self.unstabilized_forced_landing = False
        self.glidepath_deviation = False
        self._ga_climb_sec = 0.0
        self._balked_climb_sec = 0.0
        # Completely re-arm touchdown sensors for next approach / full-stop attempt
        self.touchdown_captured = False
        self.touchdown_fpm = None
        self.touchdown_g = None
        self.touchdown_ias_kt = None
        self.touchdown_lat = None
        self.touchdown_lon = None
        self.touchdown_heading_true = None
        self.touchdown_bank_deg = None
        self.touchdown_pitch_deg = None
        self.rollout_max_centerline_m = None
        self.rollout_max_cl_gs_kt = None
        self.runway_excursion_detected = False
        self._td_impact_sim_t = None
        self._td_ground_elapsed_sec = 0.0
        self._td_min_gs_after_td_kt = None
        self._td_settled = False
        self.runway_geometry = {
            "runway_geometry_available": False,
            "matched_runway_ident": None,
            "matched_runway_length_m": None,
            "centerline_offset_m": None,
            "centerline_side": None,
            "tdz_distance_m": None,
            "tdz_pct": None,
            "tdz_class": None,
            "long_landing_go_around_missed": False,
        }
        if reset_rollout_braking:
            self.max_braking_decel_g = 0.0
            self.harsh_braking_exceeded = False
            self._comfort_timers["braking"] = 0.0
        self._pre_impact_buf.clear()
        self._final_wx_samples.clear()
        self._fps_landing_frozen = None
        self._init_landing_analysis_state()

    def _project_onto_td_runway(self, lat: Optional[float], lon: Optional[float]) -> Optional[Tuple[float, float]]:
        """Projects (lat, lon) onto the locked touchdown runway geometry -> (along_m, cross_signed_m)."""
        ref = self._td_rwy_ref
        if not ref or lat is None or lon is None:
            return None
        try:
            t_lat = float(ref["threshold_lat"])
            t_lon = float(ref["threshold_lon"])
            ux = float(ref["ux"])
            uy = float(ref["uy"])
            pe, pn = latlon_to_local_enu_m(float(lat), float(lon), t_lat, t_lon)
            along_m = pe * ux + pn * uy
            cross_signed_m = pe * uy - pn * ux
            return along_m, cross_signed_m
        except Exception:
            return None

    def _build_decimated_landing_profile(self) -> Optional[List[Dict[str, Any]]]:
        """Builds compact [-75 s, +15 s] series (~210 pts) from internal 10 Hz buffer."""
        if self._landing_profile_frozen is not None:
            return self._landing_profile_frozen
        if self._td_impact_sim_t is None or not self._landing_profile_buf:
            return None
        td_t = float(self._td_impact_sim_t)
        raw = [
            p for p in self._landing_profile_buf
            if -76.0 <= (p["t"] - td_t) <= 16.0
        ]
        if len(raw) < 3:
            return None
        out: List[Dict[str, Any]] = []
        last_kept_t = -999.0
        for p in raw:
            t_rel = p["t"] - td_t
            if t_rel < -75.2 or t_rel > 15.2:
                continue
            min_step = 0.20 if (-15.0 <= t_rel <= 15.2) else 1.00
            if abs(t_rel) < 0.08 or (t_rel - last_kept_t) >= min_step:
                out.append({
                    "t": round(t_rel, 2),
                    "ra": round(float(p["ra"]), 1),
                    "vs": round(float(p["vs"]), 0),
                })
                last_kept_t = t_rel
        return out if len(out) >= 3 else None

    def ingest_fps_tick(
        self,
        disp_fps: Optional[float],
        base_fps: Optional[float],
        is_paused: bool = False,
    ):
        """Records a 2 Hz FPS sample aligned to FOQA sim_time_sec for [-150 s, +50 s] landing telemetry."""
        if is_paused:
            return
        fps_val = disp_fps if (disp_fps is not None and float(disp_fps) > 0.0) else base_fps
        if fps_val is None:
            return
        try:
            f = float(fps_val)
            bf = float(base_fps) if (base_fps is not None and float(base_fps) > 0.0) else f
        except Exception:
            return
        if f <= 0.0 or f > 400.0:
            return
        with self._lock:
            self._fps_whole_sum += f
            self._fps_whole_count += 1
            self._fps_ring.append({
                "t": self.sim_time_sec,
                "fps": round(f, 1),
                "base_fps": round(bf, 1),
            })
            if (
                self.touchdown_captured
                and self._td_impact_sim_t is not None
                and self._fps_landing_frozen is None
                and (self.sim_time_sec - self._td_impact_sim_t) >= 50.5
            ):
                self._fps_landing_frozen = self._build_landing_fps_summary()

    def _build_landing_fps_summary(self) -> Optional[Dict[str, Any]]:
        """Computes [-150 s, +50 s] landing FPS breakdown (approach avg/min, TD, rollout avg, whole flight, dips < 20)."""
        if self._fps_landing_frozen is not None:
            return self._fps_landing_frozen
        if self._td_impact_sim_t is None or not self._fps_ring:
            return None
        td_t = float(self._td_impact_sim_t)
        win = [
            p for p in self._fps_ring
            if -151.0 <= (p["t"] - td_t) <= 51.0
        ]
        if len(win) < 4:
            return None

        app_pts = [p["fps"] for p in win if (p["t"] - td_t) < -1.0]
        td_pts = [p["fps"] for p in win if -1.5 <= (p["t"] - td_t) <= 1.5]
        roll_pts = [p["fps"] for p in win if (p["t"] - td_t) > 1.0]
        if not td_pts:
            closest = min(win, key=lambda p: abs(p["t"] - td_t))
            td_pts = [closest["fps"]]

        # Compute time spent below 20 FPS inside the [-150 s, +50 s] window
        dips_sec = 0.0
        win_total_sec = 0.0
        for idx in range(len(win)):
            dt_i = 0.5
            if idx > 0:
                dt_i = max(0.1, min(2.0, win[idx]["t"] - win[idx - 1]["t"]))
            win_total_sec += dt_i
            if win[idx]["fps"] < 20.0:
                dips_sec += dt_i

        # Decimate series cleanly to ~1 Hz (~160-200 pts max) for lightweight JSON & crisp sparkline
        series: List[Dict[str, Any]] = []
        last_s_t = -999.0
        for p in win:
            tr = p["t"] - td_t
            if abs(tr) < 0.6 or (tr - last_s_t) >= 0.95:
                series.append({"t": round(tr, 1), "fps": round(p["fps"], 1)})
                last_s_t = tr

        whole_avg = round(self._fps_whole_sum / self._fps_whole_count, 1) if self._fps_whole_count > 0 else round(sum(p["fps"] for p in win) / len(win), 1)
        return {
            "approach_avg_fps": round(sum(app_pts) / len(app_pts), 1) if app_pts else round(td_pts[0], 1),
            "approach_min_fps": round(min(app_pts), 0) if app_pts else round(min(td_pts), 0),
            "touchdown_fps": round(sum(td_pts) / len(td_pts), 1),
            "rollout_avg_fps": round(sum(roll_pts) / len(roll_pts), 1) if roll_pts else None,
            "whole_flight_fps": whole_avg,
            "dips_under_20_sec": round(dips_sec, 0),
            "window_total_sec": round(win_total_sec, 0),
            "series": series,
        }

    def _update_final_weather_summary(self):
        samples = list(self._final_wx_samples)
        if not samples:
            return

        xwinds = [abs(s["wind_x"]) for s in samples if s["wind_x"] is not None]
        if xwinds:
            self.final_max_crosswind_kt = round(max(xwinds), 1)
            self.final_mean_crosswind_kt = round(sum(xwinds) / len(xwinds), 1)

        # Tailwind at touchdown / short final (<= 200 ft RA): positive wind_z = tailwind
        short_tw = [max(0.0, s["wind_z"]) for s in samples if s["wind_z"] is not None and s["ra"] <= 200.0]
        if short_tw:
            self.final_tailwind_kt = round(max(short_tw), 1)
        else:
            all_tw = [max(0.0, s["wind_z"]) for s in samples if s["wind_z"] is not None]
            if all_tw:
                self.final_tailwind_kt = round(max(all_tw), 1)

        # Rolling 5.0s gust / shear spread below 500 ft RA
        max_gust = self.final_gust_spread_kt
        low_samples = [s for s in samples if s["ra"] <= 500.0]
        for i, s_cur in enumerate(low_samples):
            t_cur = s_cur["t"]
            win = [w for w in low_samples[: i + 1] if (t_cur - w["t"]) <= 5.0]
            if len(win) >= 2:
                vels = [w["wind_vel"] for w in win if w["wind_vel"] is not None]
                if len(vels) >= 2:
                    spread = max(vels) - min(vels)
                    if spread > max_gust:
                        max_gust = spread
                wxs = [w["wind_x"] for w in win if w["wind_x"] is not None]
                if len(wxs) >= 2:
                    dx = max(wxs) - min(wxs)
                    if dx > max_gust:
                        max_gust = dx
                wzs = [w["wind_z"] for w in win if w["wind_z"] is not None]
                if len(wzs) >= 2:
                    dz = max(wzs) - min(wzs)
                    if dz > max_gust:
                        max_gust = dz
        self.final_gust_spread_kt = round(max_gust, 1)

        vis_vals = [s["vis_m"] for s in samples if s["vis_m"] is not None and s["vis_m"] >= 0.0]
        if vis_vals:
            self.final_min_visibility_m = round(min(vis_vals), 0)

        self.final_low_ceiling_imc = any(
            (s["in_cloud"] and s["ra"] <= 600.0) or (s["vis_m"] is not None and s["vis_m"] < 1800.0)
            for s in samples
        )
        self.final_precip_active = any(s["precip"] for s in samples)

        # Build concise factual weather tags (empty [] on calm CAVOK)
        tags: List[str] = []
        if self.final_max_crosswind_kt >= 15.0:
            xw_int = int(round(self.final_max_crosswind_kt))
            if self.final_gust_spread_kt >= 8.0:
                peak_wind = max(
                    self.final_max_crosswind_kt + self.final_gust_spread_kt,
                    max((s["wind_vel"] for s in low_samples if s["wind_vel"] is not None), default=0.0),
                )
                tags.append(f"XWIND {xw_int}G{int(round(peak_wind))}KT")
            else:
                tags.append(f"XWIND {xw_int}KT")
        elif self.final_gust_spread_kt >= 10.0:
            tags.append(f"GUSTY +{int(round(self.final_gust_spread_kt))}KT")

        if self.final_tailwind_kt >= 7.0:
            tags.append(f"TAILWIND {int(round(self.final_tailwind_kt))}KT")

        if self.final_min_visibility_m is not None and self.final_min_visibility_m < 550.0:
            tags.append("LOW VIS CAT III")
        elif self.final_min_visibility_m is not None and self.final_min_visibility_m < 900.0:
            tags.append("LOW VIS CAT II")
        elif self.final_low_ceiling_imc:
            tags.append("LOW VIS IMC")

        if self.final_precip_active:
            tags.append("PRECIP")

        self.weather_tags = tags

    def ingest_sample(self, sample: Dict[str, Any], dt_sim_sec: float):
        """
        Processes a single telemetry frame.
        Parameters:
          sample: dict containing normalized SimConnect fields.
          dt_sim_sec: elapsed simulated seconds since previous sample.
                      Ignored/frozen whenever is_paused or zulu_clock_frozen is True.
        """
        if not isinstance(sample, dict):
            return
        with self._lock:
            is_paused = bool(sample.get("is_paused") or sample.get("zulu_clock_frozen"))
            if is_paused:
                return

            dt = max(0.0, min(5.0, float(dt_sim_sec or 0.0)))
            self.sim_time_sec += dt

            on_ground = sample.get("on_ground")
            if on_ground is not None:
                on_ground = bool(on_ground)

            ra_raw = sample.get("radio_alt_ft")
            if ra_raw is None:
                ra_raw = sample.get("agl_ft")
            ra = float(ra_raw) if ra_raw is not None else 0.0
            alt_msl = float(sample.get("alt_msl_ft")) if sample.get("alt_msl_ft") is not None else None
            vs_fpm = float(sample.get("vs_fpm")) if sample.get("vs_fpm") is not None else 0.0
            ias_kt = float(sample.get("ias_kt")) if sample.get("ias_kt") is not None else 0.0
            mach = float(sample.get("mach")) if sample.get("mach") is not None else 0.0
            gs_kt = float(sample.get("gs_kt")) if sample.get("gs_kt") is not None else 0.0
            g_force = float(sample.get("g_force")) if sample.get("g_force") is not None else None
            accel_z_fps2 = float(sample.get("accel_body_z_fps2")) if sample.get("accel_body_z_fps2") is not None else None
            lat = float(sample.get("lat")) if sample.get("lat") is not None else None
            lon = float(sample.get("lon")) if sample.get("lon") is not None else None

            # Calibrate static ground RA / CG height offset during taxi so wheel AGL is accurate
            if (
                on_ground is True
                and gs_kt < 40.0
                and 0.0 <= ra <= 25.0
                and lat is not None
                and lon is not None
                and (abs(lat) >= 1e-4 or abs(lon) >= 1e-4)
            ):
                if self._ground_ra_offset_ft is None:
                    self._ground_ra_offset_ft = ra
                else:
                    self._ground_ra_offset_ft = 0.85 * self._ground_ra_offset_ft + 0.15 * ra
            wheel_agl_ft = 0.0 if (on_ground is True) else max(0.0, ra - float(self._ground_ra_offset_ft or 0.0))
            lim_comp = float(self.clearance_limits.get("tail_compressed_deg", 11.5))
            lim_ext = float(self.clearance_limits.get("tail_extended_deg", 13.2))
            lim_bank = float(self.clearance_limits.get("wingtip_bank_deg", 10.5))
            hdg_true = float(sample.get("heading_true_deg")) if sample.get("heading_true_deg") is not None else None
            # Normalized pitch (+ = nose up, - = nose down)
            pitch_up = float(sample.get("pitch_deg")) if sample.get("pitch_deg") is not None else None
            bank_deg = float(sample.get("bank_deg")) if sample.get("bank_deg") is not None else None
            gear_pct = normalize_pct_0_100(sample.get("gear_pct"))
            flaps_pct = normalize_pct_0_100(sample.get("flaps_pct"))
            td_nv_fps = sample.get("touchdown_normal_vel_fps")
            overspeed_warn = bool(sample.get("overspeed_warning", False))
            flap_spd_exc = bool(sample.get("flap_speed_exceeded", False))
            gear_spd_exc = bool(sample.get("gear_speed_exceeded", False))

            wind_x = float(sample.get("aircraft_wind_x_kt")) if sample.get("aircraft_wind_x_kt") is not None else None
            wind_z = float(sample.get("aircraft_wind_z_kt")) if sample.get("aircraft_wind_z_kt") is not None else None
            wind_vel = float(sample.get("ambient_wind_vel_kt")) if sample.get("ambient_wind_vel_kt") is not None else None
            wind_dir_deg = float(sample.get("ambient_wind_dir_deg")) if sample.get("ambient_wind_dir_deg") is not None else None
            ambient_temp_c = float(sample.get("ambient_temp_c")) if sample.get("ambient_temp_c") is not None else None
            gross_weight_kg = float(sample.get("gross_weight_kg")) if sample.get("gross_weight_kg") is not None else None
            zulu_time_sec = float(sample.get("zulu_time_sec")) if sample.get("zulu_time_sec") is not None else None
            vis_m = float(sample.get("ambient_visibility_m")) if sample.get("ambient_visibility_m") is not None else None
            in_cloud = bool(sample.get("ambient_in_cloud", False))
            precip_mask = int(sample.get("ambient_precip_state") or 0)
            precip_active = bool(precip_mask & (4 | 8)) if precip_mask else bool(sample.get("precip_active", False))

            sp_l = normalize_pct_0_100(sample.get("spoilers_left_pct"))
            sp_r = normalize_pct_0_100(sample.get("spoilers_right_pct"))
            spoilers_pct = max((v for v in (sp_l, sp_r) if v is not None), default=None)

            raw_ap = sample.get("ap_master")
            ap_on = bool(raw_ap) if raw_ap is not None else None
            raw_athr = sample.get("athr_arm")
            athr_on = bool(raw_athr) if raw_athr is not None else None
            nav_has_loc = bool(sample.get("nav_has_loc", False))
            nav_has_gs = bool(sample.get("nav_has_gs", False))
            nav_cdi = float(sample.get("nav_cdi")) if sample.get("nav_cdi") is not None else None
            nav_gsi = float(sample.get("nav_gsi")) if sample.get("nav_gsi") is not None else None

            fuel_kg = sample.get("fuel_total_kg")
            if fuel_kg is not None:
                try:
                    fval = float(fuel_kg)
                    if fval > 0.0:
                        self.last_fuel_kg = round(fval, 1)
                except Exception:
                    pass

            # Distance to destination (NM) if known
            dist_dest_nm = None
            if lat is not None and lon is not None and self.dest_lat is not None and self.dest_lon is not None:
                dist_dest_nm = haversine_nm(lat, lon, self.dest_lat, self.dest_lon)

            # Track airborne state
            if on_ground is False:
                self.airborne_sim_sec += dt
                if ra > self.max_radio_alt_ft:
                    self.max_radio_alt_ft = ra
                if ra >= 50.0 and gs_kt >= 50.0:
                    self.has_been_airborne = True

                # Buffer pre-impact airborne samples (last ~600ms)
                self._pre_impact_buf.append({
                    "t": self.sim_time_sec,
                    "vs_fpm": vs_fpm,
                    "g_force": g_force,
                    "ias_kt": ias_kt,
                    "lat": lat,
                    "lon": lon,
                    "hdg_true": hdg_true,
                    "bank_deg": bank_deg,
                })

                # Track pre-touchdown spoilers state, AP/A-THR disengage altitude, and 50 ft flare anchor
                if not self.touchdown_captured:
                    if spoilers_pct is not None and wheel_agl_ft <= 300.0:
                        self._pre_td_spoilers_pct = spoilers_pct
                    if ap_on is True:
                        self._ap_seen_on = True
                    elif self._ap_seen_on and self._prev_ap_on is True and ap_on is False:
                        self.ap_off_agl_ft = round(wheel_agl_ft, 0)
                    if athr_on is True:
                        self._athr_seen_on = True
                    elif self._athr_seen_on and self._prev_athr_on is True and athr_on is False:
                        self.athr_off_agl_ft = round(wheel_agl_ft, 0)

                    # Flare anchor: capture exact downward 50 ft wheel AGL crossing
                    if 50.0 <= wheel_agl_ft <= 600.0:
                        self._flare_entry = {
                            "t": self.sim_time_sec,
                            "lat": lat,
                            "lon": lon,
                            "gs_kt": gs_kt,
                            "agl": wheel_agl_ft,
                        }
                    elif (
                        self._prev_wheel_agl_ft is not None
                        and self._prev_wheel_agl_ft > 50.0
                        and wheel_agl_ft < 50.0
                        and self._flare_entry is not None
                    ):
                        # Linearly interpolate crossing at exact 50.0 ft wheel AGL
                        span = max(0.01, self._prev_wheel_agl_ft - wheel_agl_ft)
                        frac = max(0.0, min(1.0, (self._prev_wheel_agl_ft - 50.0) / span))
                        prev_t = float(self._flare_entry["t"])
                        interp_t = prev_t + frac * (self.sim_time_sec - prev_t)
                        p_lat = self._flare_entry.get("lat")
                        p_lon = self._flare_entry.get("lon")
                        if p_lat is not None and p_lon is not None and lat is not None and lon is not None:
                            i_lat = p_lat + frac * (lat - p_lat)
                            i_lon = p_lon + frac * (lon - p_lon)
                        else:
                            i_lat, i_lon = p_lat, p_lon
                        self._flare_entry = {
                            "t": interp_t,
                            "lat": i_lat,
                            "lon": i_lon,
                            "gs_kt": gs_kt,
                            "agl": 50.0,
                        }

            # High-frequency landing profile ring buffer (-75 s .. +15 s at 10 Hz)
            is_td_edge_now = bool(
                self.prev_on_ground is False and on_ground is True and self.has_been_airborne and not self.touchdown_captured
            )
            in_profile_window = (
                (on_ground is False and self.has_been_airborne and wheel_agl_ft <= 2500.0)
                or (
                    self.touchdown_captured
                    and self._td_impact_sim_t is not None
                    and (self.sim_time_sec - self._td_impact_sim_t) <= 16.0
                )
                or is_td_edge_now
            )
            if in_profile_window and (is_td_edge_now or (self.sim_time_sec - self._landing_profile_last_t) >= 0.095):
                self._landing_profile_buf.append({
                    "t": self.sim_time_sec,
                    "ra": 0.0 if (on_ground is True) else wheel_agl_ft,
                    "vs": vs_fpm,
                })
                self._landing_profile_last_t = self.sim_time_sec
                if (
                    self.touchdown_captured
                    and self._td_impact_sim_t is not None
                    and self._landing_profile_frozen is None
                    and (self.sim_time_sec - self._td_impact_sim_t) >= 15.2
                ):
                    self._landing_profile_frozen = self._build_decimated_landing_profile()

            # ------------------------------------------------------------------
            # STEP A: EXACT TOUCHDOWN CAPTURE (SIM ON GROUND: False -> True)
            # ------------------------------------------------------------------
            if self.prev_on_ground is False and on_ground is True and self.has_been_airborne and not self.touchdown_captured:
                # 1. Touchdown vertical speed (fpm, negative downward)
                td_fpm = None
                if td_nv_fps is not None:
                    try:
                        nv = float(td_nv_fps)
                        if abs(nv) >= 0.05:
                            td_fpm = -abs(nv) * 60.0
                    except Exception:
                        pass

                # Cross-check with pre-impact airborne VS frames in [-80ms, 0ms]
                recent_pre = [
                    p for p in self._pre_impact_buf
                    if (self.sim_time_sec - p["t"]) <= 0.12
                ]
                pre_vs_vals = [p["vs_fpm"] for p in recent_pre if p["vs_fpm"] is not None]
                if td_fpm is None:
                    if pre_vs_vals:
                        # Take the sink rate right before wheel contact (most negative or last descending)
                        neg_vs = [v for v in pre_vs_vals if v < 0.0]
                        td_fpm = min(neg_vs) if neg_vs else pre_vs_vals[-1]
                    else:
                        td_fpm = vs_fpm
                elif pre_vs_vals:
                    # Guard against post-bounce zeroed SimVar while respecting true MSFS impact velocity
                    if abs(td_fpm) < 5.0 and min(pre_vs_vals) < -20.0:
                        td_fpm = min(pre_vs_vals)

                # 2. Peak G-force in [-100ms, +250ms] impact window
                pre_g_vals = [
                    p["g_force"] for p in self._pre_impact_buf
                    if p["g_force"] is not None and (self.sim_time_sec - p["t"]) <= 0.12
                ]
                if g_force is not None:
                    pre_g_vals.append(g_force)
                peak_g = max(pre_g_vals) if pre_g_vals else None

                # Guard against transient null/(0,0) SimVar on exact impact edge using pre-impact ring buffer
                td_lat = lat
                td_lon = lon
                td_hdg = hdg_true
                if td_lat is None or td_lon is None or (abs(td_lat) < 1e-4 and abs(td_lon) < 1e-4):
                    for p in reversed(self._pre_impact_buf):
                        plat, plon = p.get("lat"), p.get("lon")
                        if plat is not None and plon is not None and (abs(plat) >= 1e-4 or abs(plon) >= 1e-4):
                            td_lat, td_lon = plat, plon
                            break
                if td_hdg is None:
                    for p in reversed(self._pre_impact_buf):
                        if p.get("hdg_true") is not None:
                            td_hdg = p["hdg_true"]
                            break

                self.touchdown_captured = True
                self._td_impact_sim_t = self.sim_time_sec
                self._td_ground_elapsed_sec = 0.0
                self._td_min_gs_after_td_kt = gs_kt
                self._td_settled = False
                self._balked_climb_sec = 0.0
                self.touchdown_fpm = round(float(td_fpm), 1) if td_fpm is not None else None
                self.touchdown_g = round(float(peak_g), 2) if peak_g is not None else None
                self.touchdown_ias_kt = round(ias_kt, 1)
                self.touchdown_lat = td_lat
                self.touchdown_lon = td_lon
                self.touchdown_heading_true = round(td_hdg, 1) if td_hdg is not None else None
                self.touchdown_bank_deg = round(bank_deg, 1) if bank_deg is not None else None
                self.touchdown_pitch_deg = round(pitch_up, 1) if pitch_up is not None else None
                if pitch_up is not None and pitch_up >= lim_comp:
                    self.tail_strike_detected = True
                    if self.tail_strike_pitch_deg is None or pitch_up >= self.tail_strike_pitch_deg:
                        self.tail_strike_phase = "LANDING"
                        self.tail_strike_pitch_deg = round(pitch_up, 1)
                        self.tail_strike_limit_deg = lim_comp
                if bank_deg is not None and abs(bank_deg) >= lim_bank:
                    self.wingtip_scrape_detected = True
                    self.wingtip_limit_deg = lim_bank
                rwy_geom = project_touchdown_onto_runway(td_lat, td_lon, td_hdg, self.runways)
                # Diversion / unsynced arr_icao fallback: lookup nearest airport within 5 NM of touchdown coords
                if not rwy_geom.get("runway_geometry_available") and td_lat is not None and td_lon is not None:
                    near_icao, near_rwys = find_nearest_runways_within_nm(td_lat, td_lon, max_nm=5.0)
                    if near_rwys:
                        fb_geom = project_touchdown_onto_runway(td_lat, td_lon, td_hdg, near_rwys)
                        if fb_geom.get("runway_geometry_available"):
                            fb_geom["matched_airport_icao"] = near_icao
                            rwy_geom = fb_geom
                self.runway_geometry = rwy_geom
                if rwy_geom.get("runway_geometry_available"):
                    td_cl_init = rwy_geom.get("centerline_offset_m")
                    td_pct_init = rwy_geom.get("tdz_pct")
                    if td_cl_init is not None:
                        self.rollout_max_centerline_m = round(float(td_cl_init), 2)
                        self.rollout_max_cl_gs_kt = round(float(gs_kt), 1)
                        if float(td_cl_init) > 22.0 and gs_kt > 40.0:
                            self.runway_excursion_detected = True
                    if td_pct_init is not None and float(td_pct_init) > 100.0:
                        self.runway_excursion_detected = True
                # Finalize final-weather summary at touchdown
                self._update_final_weather_summary()

                # High-Precision Landing Context & Flare / Rollout Initialization (v2.0.3)
                self.touchdown_zulu_str = format_zulu_hhmm(zulu_time_sec)
                if gross_weight_kg is not None and gross_weight_kg > 500.0:
                    self.touchdown_weight_t = round(gross_weight_kg / 1000.0, 1)
                if ambient_temp_c is not None and -80.0 <= ambient_temp_c <= 65.0:
                    self.touchdown_oat_c = round(ambient_temp_c, 0)
                self.touchdown_gs_kt = round(gs_kt, 1)
                if flaps_pct is not None:
                    self.touchdown_flaps_pct = round(flaps_pct, 0)
                    self.touchdown_flaps_label = format_flaps_label(flaps_pct, self.family, self.aircraft_icao, self.aircraft_title)
                if wind_dir_deg is not None:
                    self.touchdown_wind_dir_deg = int(round(wind_dir_deg)) % 360
                if wind_vel is not None:
                    self.touchdown_wind_kt = round(max(0.0, wind_vel), 1)
                if wind_z is not None:
                    # AIRCRAFT WIND Z: negative = headwind, positive = tailwind -> store headwind positive, tailwind negative
                    self.touchdown_headwind_kt = round(-wind_z, 1)
                if wind_x is not None:
                    # AIRCRAFT WIND X: positive = wind from right (pushing left), negative = wind from left
                    self.touchdown_crosswind_kt = round(abs(wind_x), 1)
                    self.touchdown_crosswind_side = "R" if wind_x > 0.3 else ("L" if wind_x < -0.3 else "")

                # Autoland check if AP / A-THR stayed engaged through touchdown
                if self._ap_seen_on and ap_on is True and self.ap_off_agl_ft is None:
                    self.ap_off_agl_ft = 0.0
                if self._athr_seen_on and athr_on is True and self.athr_off_agl_ft is None:
                    self.athr_off_agl_ft = 0.0

                # Compute Flare duration (s) & ground distance (m) from 50 ft wheel AGL to touchdown
                if self._flare_entry is not None:
                    fl_dt = self.sim_time_sec - float(self._flare_entry["t"])
                    if 0.1 <= fl_dt <= 45.0:
                        self.flare_duration_s = round(fl_dt, 1)
                        fl_lat = self._flare_entry.get("lat")
                        fl_lon = self._flare_entry.get("lon")
                        if fl_lat is not None and fl_lon is not None and td_lat is not None and td_lon is not None:
                            de, dn = latlon_to_local_enu_m(float(td_lat), float(td_lon), float(fl_lat), float(fl_lon))
                            self.flare_distance_m = round(math.hypot(de, dn), 0)
                        else:
                            avg_gs_mps = ((float(self._flare_entry.get("gs_kt") or gs_kt) + gs_kt) * 0.5) * 0.514444
                            self.flare_distance_m = round(avg_gs_mps * fl_dt, 0)

                # Median approach speed (500 -> 100 ft RA)
                if self._approach_speed_samples:
                    try:
                        self.approach_median_ias_kt = round(float(statistics.median(self._approach_speed_samples)), 0)
                    except Exception:
                        pass

                # Spoilers already deployed on exact touchdown frame
                if spoilers_pct is not None and spoilers_pct >= 40.0 and (self._pre_td_spoilers_pct is None or self._pre_td_spoilers_pct < 35.0):
                    self.spoilers_deploy_delay_s = 0.1

                # Lock touchdown runway vector for rollout polyline & 30 kt metrics
                self.touchdown_alignment_deg = rwy_geom.get("alignment_deg")
                if rwy_geom.get("runway_geometry_available") and rwy_geom.get("threshold_lat") is not None and rwy_geom.get("opposite_lat") is not None:
                    t_lat_r = float(rwy_geom["threshold_lat"])
                    t_lon_r = float(rwy_geom["threshold_lon"])
                    o_lat_r = float(rwy_geom["opposite_lat"])
                    o_lon_r = float(rwy_geom["opposite_lon"])
                    re_v, rn_v = latlon_to_local_enu_m(o_lat_r, o_lon_r, t_lat_r, t_lon_r)
                    r_len_v = math.hypot(re_v, rn_v)
                    if r_len_v > 50.0:
                        td_along_0 = float(rwy_geom.get("tdz_distance_m") or 0.0)
                        td_cross_0 = float(rwy_geom.get("centerline_signed_m") or 0.0)
                        self._td_rwy_ref = {
                            "threshold_lat": t_lat_r,
                            "threshold_lon": t_lon_r,
                            "ux": re_v / r_len_v,
                            "uy": rn_v / r_len_v,
                            "length_m": float(rwy_geom.get("matched_runway_length_m") or r_len_v),
                            "td_along_m": td_along_0,
                            "td_lat": td_lat,
                            "td_lon": td_lon,
                            "td_gs_kt": gs_kt,
                        }
                        self.rollout_path = [[round(td_along_0, 1), round(td_cross_0, 2), round(gs_kt, 1), 0.0]]
                        self._rollout_last_t = 0.0
                        self._rollout_last_along_m = td_along_0
                        self._rollout_prev_gs_kt = gs_kt
                        self._rollout_prev_along_m = td_along_0
                        self._rollout_prev_t = 0.0

            # v2.0.1: Calibrated takeoff rotation tail-strike detector (strictly on_ground or wheel_agl < 3 ft, airframe limits, debounced)
            in_to_rot_window = (
                not self.touchdown_captured
                and not self.has_been_airborne
                and pitch_up is not None
                and gs_kt >= 60.0
                and (on_ground is True or wheel_agl_ft < 3.0)
            )
            if in_to_rot_window:
                if self.takeoff_max_pitch_low_agl_deg is None or pitch_up > self.takeoff_max_pitch_low_agl_deg:
                    self.takeoff_max_pitch_low_agl_deg = round(pitch_up, 1)
                if on_ground is True and (self.takeoff_max_pitch_on_ground_deg is None or pitch_up > self.takeoff_max_pitch_on_ground_deg):
                    self.takeoff_max_pitch_on_ground_deg = round(pitch_up, 1)
                eff_to_lim = lim_comp if (on_ground is True) else lim_ext
                if pitch_up >= eff_to_lim:
                    self._to_ts_accum_sec += dt
                    self._to_ts_ticks += 1
                    if self._to_ts_accum_sec >= 0.08 and (self._to_ts_ticks >= 2 or dt >= 0.5):
                        self.tail_strike_detected = True
                        if self.tail_strike_pitch_deg is None or pitch_up >= self.tail_strike_pitch_deg:
                            self.tail_strike_phase = "TAKEOFF"
                            self.tail_strike_pitch_deg = round(pitch_up, 1)
                            self.tail_strike_limit_deg = eff_to_lim
                else:
                    self._to_ts_accum_sec = 0.0
                    self._to_ts_ticks = 0
            else:
                self._to_ts_accum_sec = 0.0
                self._to_ts_ticks = 0

            # Continue updating peak G-load, pitch & bank for +250ms after wheel contact
            if self.touchdown_captured and self._td_impact_sim_t is not None:
                if (self.sim_time_sec - self._td_impact_sim_t) <= 0.25:
                    if g_force is not None and (self.touchdown_g is None or g_force > self.touchdown_g):
                        self.touchdown_g = round(float(g_force), 2)
                    if pitch_up is not None and (on_ground is True or wheel_agl_ft < 3.0):
                        if self.touchdown_pitch_deg is None or pitch_up > self.touchdown_pitch_deg:
                            self.touchdown_pitch_deg = round(pitch_up, 1)
                        eff_td_lim = lim_comp if (on_ground is True) else lim_ext
                        if pitch_up >= eff_td_lim:
                            self.tail_strike_detected = True
                            if self.tail_strike_pitch_deg is None or pitch_up >= self.tail_strike_pitch_deg:
                                self.tail_strike_phase = "LANDING"
                                self.tail_strike_pitch_deg = round(pitch_up, 1)
                                self.tail_strike_limit_deg = eff_td_lim
                    if bank_deg is not None and (on_ground is True or wheel_agl_ft < 3.0):
                        if self.touchdown_bank_deg is None or abs(bank_deg) > abs(self.touchdown_bank_deg):
                            self.touchdown_bank_deg = round(bank_deg, 1)
                        if abs(bank_deg) >= lim_bank:
                            self.wingtip_scrape_detected = True
                            self.wingtip_limit_deg = lim_bank

            # Track settled full-stop rollout (< 35 kt taxi speed) + high-speed lateral excursion (> 22 m at > 40 kt)
            if self.touchdown_captured and on_ground is True:
                self._td_ground_elapsed_sec += dt
                self._balked_climb_sec = 0.0
                if gs_kt > 40.0 and lat is not None and lon is not None and self.runways:
                    roll_geom = project_touchdown_onto_runway(lat, lon, hdg_true, self.runways)
                    if roll_geom.get("runway_geometry_available"):
                        rcl = roll_geom.get("centerline_offset_m")
                        rpct = roll_geom.get("tdz_pct")
                        if rcl is not None:
                            rcl_f = float(rcl)
                            if self.rollout_max_centerline_m is None or rcl_f > self.rollout_max_centerline_m:
                                self.rollout_max_centerline_m = round(rcl_f, 2)
                                self.rollout_max_cl_gs_kt = round(float(gs_kt), 1)
                            if rcl_f > 22.0:
                                self.runway_excursion_detected = True
                        if rpct is not None and float(rpct) > 100.0:
                            self.runway_excursion_detected = True
                if self._td_min_gs_after_td_kt is None or gs_kt < self._td_min_gs_after_td_kt:
                    self._td_min_gs_after_td_kt = gs_kt
                # Only settle touchdown once aircraft genuinely decelerates below taxi speed (< 35 kt).
                # High-speed runway contact during TOGA spool-up (even > 4s at 60-140 kt) remains re-armable!
                if gs_kt < 35.0:
                    self._td_settled = True
                    if self.unstabilized:
                        self.unstabilized_forced_landing = True

                # High-Precision Post-Touchdown: Bounces closure, Ground Spoilers delay, Rollout 2D polyline & 30 kt metrics
                td_t_rel = (self.sim_time_sec - self._td_impact_sim_t) if self._td_impact_sim_t is not None else 0.0
                if self._bounce_active:
                    air_dur = self.sim_time_sec - (self._bounce_start_t or self.sim_time_sec)
                    agl_gain = self._bounce_peak_agl_ft - self._bounce_start_agl_ft
                    # Genuine physical bounce MUST show upward rebound velocity (VS >= +80 fpm),
                    # real height gain (>= 1.5 ft above lift-off RA, peak >= 2.0 ft), and >= 0.45 s airborne.
                    # Prevents false positives from Fenix/PMDG oleo settling / bogie tilt while VS stays negative!
                    if (
                        air_dur >= 0.45
                        and self._bounce_peak_vs_fpm >= 80.0
                        and self._bounce_peak_agl_ft >= 2.0
                        and agl_gain >= 1.5
                    ):
                        self.bounce_count += 1
                        self.bounce_max_agl_ft = round(max(self.bounce_max_agl_ft or 0.0, self._bounce_peak_agl_ft), 1)
                    self._bounce_active = False
                    self._bounce_start_t = None
                    self._bounce_start_agl_ft = 0.0
                    self._bounce_peak_agl_ft = 0.0
                    self._bounce_peak_vs_fpm = -9999.0

                if (
                    self.spoilers_deploy_delay_s is None
                    and spoilers_pct is not None
                    and spoilers_pct >= 40.0
                    and (self._pre_td_spoilers_pct is None or self._pre_td_spoilers_pct < 35.0)
                    and 0.0 <= td_t_rel <= 15.0
                ):
                    self.spoilers_deploy_delay_s = round(max(0.1, td_t_rel), 1)

                if not self.rollout_30kt_captured and td_t_rel > 0.15:
                    proj = self._project_onto_td_runway(lat, lon)
                    cur_along = proj[0] if proj is not None else None
                    cur_cross = proj[1] if proj is not None else None
                    if proj is not None and len(self.rollout_path) < 80:
                        dt_ro = td_t_rel - self._rollout_last_t
                        fwd_m = (cur_along - self._rollout_last_along_m) if self._rollout_last_along_m is not None else 999.0
                        prev_cross_val = self.rollout_path[-1][1] if self.rollout_path else cur_cross
                        # Reject impossible single-frame lateral teleport/tearing spikes (> 4.5 m in < 0.6 s)
                        is_lateral_spike = (dt_ro < 0.6 and abs(cur_cross - prev_cross_val) > 4.5)
                        if not is_lateral_spike and fwd_m >= 15.0 and (dt_ro >= 0.55 or fwd_m >= 40.0):
                            self.rollout_path.append([round(cur_along, 1), round(cur_cross, 2), round(gs_kt, 1), round(td_t_rel, 1)])
                            self._rollout_last_t = td_t_rel
                            self._rollout_last_along_m = cur_along

                    if gs_kt <= 30.0:
                        # Interpolate exact 30 kt point when crossing from above 30 kt
                        t_30 = td_t_rel
                        along_30 = cur_along
                        cross_30 = cur_cross
                        if self._rollout_prev_gs_kt is not None and self._rollout_prev_gs_kt > 30.0 and gs_kt < self._rollout_prev_gs_kt:
                            frac = (self._rollout_prev_gs_kt - 30.0) / max(0.01, self._rollout_prev_gs_kt - gs_kt)
                            frac = max(0.0, min(1.0, frac))
                            prev_t_r = self._rollout_prev_t if self._rollout_prev_t is not None else 0.0
                            t_30 = prev_t_r + frac * (td_t_rel - prev_t_r)
                            if cur_along is not None and self._rollout_prev_along_m is not None:
                                along_30 = self._rollout_prev_along_m + frac * (cur_along - self._rollout_prev_along_m)
                        if along_30 is not None and cross_30 is not None:
                            self.rollout_path.append([round(along_30, 1), round(cross_30, 2), 30.0, round(t_30, 1)])
                        self.rollout_30kt_captured = True
                        self.rollout_to_30kt_s = round(max(0.5, t_30), 1)
                        td_gs_0 = float(self.touchdown_gs_kt or 30.0)
                        if t_30 > 0.5 and td_gs_0 > 30.0:
                            dv_mps = (td_gs_0 - 30.0) * 0.514444
                            avg_g = (dv_mps / t_30) / 9.80665
                            self.rollout_avg_decel_g = round(max(0.02, min(1.20, avg_g)), 2)
                        if self._td_rwy_ref is not None and along_30 is not None:
                            dist_30 = max(0.0, along_30 - float(self._td_rwy_ref["td_along_m"]))
                            rem_30 = max(0.0, float(self._td_rwy_ref["length_m"]) - along_30)
                            self.rollout_to_30kt_dist_m = round(dist_30, 0)
                            self.runway_remaining_at_30kt_m = round(rem_30, 0)
                        elif self.touchdown_lat is not None and self.touchdown_lon is not None and lat is not None and lon is not None:
                            de_r, dn_r = latlon_to_local_enu_m(float(lat), float(lon), float(self.touchdown_lat), float(self.touchdown_lon))
                            self.rollout_to_30kt_dist_m = round(math.hypot(de_r, dn_r), 0)

                    self._rollout_prev_gs_kt = gs_kt
                    self._rollout_prev_along_m = cur_along
                    self._rollout_prev_t = td_t_rel

            # Track active bounce while briefly airborne after touchdown (< 100 ft, before settled)
            if self.touchdown_captured and not self._td_settled and on_ground is False:
                if not self._bounce_active:
                    self._bounce_active = True
                    self._bounce_start_t = self.sim_time_sec
                    self._bounce_start_agl_ft = wheel_agl_ft
                    self._bounce_peak_agl_ft = wheel_agl_ft
                    self._bounce_peak_vs_fpm = vs_fpm
                else:
                    if wheel_agl_ft > self._bounce_peak_agl_ft:
                        self._bounce_peak_agl_ft = wheel_agl_ft
                    if vs_fpm > self._bounce_peak_vs_fpm:
                        self._bounce_peak_vs_fpm = vs_fpm

            # ------------------------------------------------------------------
            # STEP B: 1000 FT RA STABILIZED APPROACH GATE, AIRBORNE GO-AROUND & BALKED LANDING (16D)
            # ------------------------------------------------------------------
            # CASE 2 — BALKED LANDING / TOUCH & GO:
            # Wheels touched runway, pilot did NOT complete rollout (< 35 kt), and took off again
            # climbing past 150 ft AGL with VS >= +300 fpm for >= 3.0s -> archive aborted impact & FULL RE-ARM!
            if self.touchdown_captured and not self._td_settled and on_ground is False:
                if vs_fpm >= 300.0:
                    self._balked_climb_sec += dt
                elif vs_fpm < 100.0:
                    self._balked_climb_sec = 0.0

                if ra >= 150.0 and self._balked_climb_sec >= 3.0:
                    attempt_fpm = self.touchdown_fpm
                    attempt_g = self.touchdown_g
                    attempt_cl_m = self.runway_geometry.get("centerline_offset_m")
                    attempt_tdz_pct = self.runway_geometry.get("tdz_pct")
                    attempt_tdz_cls = self.runway_geometry.get("tdz_class")
                    self.balked_landings.append({
                        "attempt": len(self.balked_landings) + 1,
                        "fpm": round(float(attempt_fpm), 1) if attempt_fpm is not None else None,
                        "g": round(float(attempt_g), 2) if attempt_g is not None else None,
                        "cl_m": round(float(attempt_cl_m), 2) if attempt_cl_m is not None else None,
                        "tdz_pct": round(float(attempt_tdz_pct), 1) if attempt_tdz_pct is not None else None,
                        "tdz_class": attempt_tdz_cls,
                        "hard": bool(attempt_fpm is not None and abs(float(attempt_fpm)) > 450.0),
                    })
                    self._reset_approach_gate_for_next_circuit(reset_rollout_braking=True)

            # CASE 1 — PURE AIRBORNE GO-AROUND (ZERO wheel contact before climb-out):
            # Descended below 1,000 ft AGL without touching ground, then climbed >= +250 ft above approach min
            # with VS > +400 fpm above 300 ft AGL (or > 1,200 ft AGL sustained climb).
            if self.approach_gate_entered and not self.touchdown_captured and on_ground is False:
                if self._approach_min_ra_ft is None or ra < self._approach_min_ra_ft:
                    self._approach_min_ra_ft = ra
                if vs_fpm > 400.0:
                    self._ga_climb_sec += dt
                elif vs_fpm < 150.0:
                    self._ga_climb_sec = 0.0

                climbed_from_min = (
                    self._approach_min_ra_ft is not None
                    and (ra - self._approach_min_ra_ft) >= 250.0
                    and ra > 300.0
                )
                if self._ga_climb_sec >= 2.0 and (climbed_from_min or ra > 1200.0):
                    adverse_wx_now = bool(
                        self.final_max_crosswind_kt >= 15.0
                        or self.final_gust_spread_kt >= 10.0
                        or self.final_low_ceiling_imc
                        or self.final_precip_active
                        or (self.final_min_visibility_m is not None and self.final_min_visibility_m < 2500.0)
                    )
                    self.airborne_go_arounds += 1
                    self.go_around_count = self.airborne_go_arounds
                    self.good_decision_go_around = True
                    if self.unstabilized or adverse_wx_now:
                        self.good_ga_unstable_or_wx = True
                    self._reset_approach_gate_for_next_circuit(reset_rollout_braking=False)

            # Arm 1000 ft RA gate when descending toward destination (never during initial takeoff climb!)
            can_enter_approach = (
                on_ground is False
                and self.has_been_airborne
                and (self.max_radio_alt_ft >= 1150.0 or self.airborne_sim_sec >= 60.0)
                and (dist_dest_nm is None or dist_dest_nm < 15.0)
            )
            if can_enter_approach and ra <= 1000.0 and not self.approach_gate_entered:
                if vs_fpm < 300.0:
                    self.approach_gate_armed = True
                    self.approach_gate_entered = True
                    ref_cap = 185.0 if self.is_widebody else 175.0
                    self.ias_at_1000ft = round(min(ias_kt, ref_cap), 1)

            # Monitor stability strictly between 1000 ft RA and 50 ft RA (flare entry)
            if self.approach_gate_entered and on_ground is False and 50.0 <= ra <= 1000.0:
                headwind_kt = max(0.0, -(wind_z or 0.0))

                # 1. Landing Gear locked down (>= 99%)
                gear_bad = (gear_pct is not None and gear_pct < 99.0)
                self._accum_stab("GEAR_NOT_DOWN", gear_bad, dt)

                # 2. Landing Flaps (>= 58%, accepts Airbus CONF 3 ~70% and Boeing Flaps 25/30/40)
                flaps_bad = (flaps_pct is not None and flaps_pct < 58.0)
                self._accum_stab("FLAPS_NOT_LANDING", flaps_bad, dt)

                # 3. Geometric Glidepath Angle (300..1000 ft RA toward TDZ Aiming Point 300m past threshold)
                # Cut off below 300 ft RA so MSFS PAPI/payware slope & flare entry never cause false positives.
                gp_bad = False
                if 300.0 <= ra <= 1000.0 and lat is not None and lon is not None and hdg_true is not None and self.runways:
                    m_rwy = match_active_approach_runway(lat, lon, hdg_true, self.runways, max_heading_diff_deg=35.0, max_lateral_m=600.0)
                    if m_rwy is not None:
                        dist_to_thr_m = -float(m_rwy["along_m"])  # positive when approaching threshold
                        if dist_to_thr_m >= 300.0:
                            dist_to_aim_m = dist_to_thr_m + 300.0  # Standard ILS/PAPI aiming point (~1,000 ft past threshold)
                            if alt_msl is not None and m_rwy.get("threshold_elev_ft") is not None:
                                alt_above_thr_m = max(0.0, (alt_msl - float(m_rwy["threshold_elev_ft"])) * FT_TO_M)
                            else:
                                alt_above_thr_m = max(0.0, ra * FT_TO_M)
                            gp_deg = math.degrees(math.atan2(alt_above_thr_m, dist_to_aim_m))
                            max_gp = 5.8 if self.is_steep_airport else 4.8
                            if gp_deg < 1.5 or gp_deg > max_gp:
                                gp_bad = True
                self._accum_stab("GLIDEPATH_DEV", gp_bad, dt)

                # 4. Sink Rate (<-1350 fpm below 1000ft, <-1000 fpm below 300ft; extra margin for steep/headwind)
                extra_sink = 150.0 if (self.is_steep_airport or headwind_kt > 25.0) else 0.0
                sink_limit = -(1000.0 + extra_sink) if ra < 300.0 else -(1350.0 + extra_sink)
                sink_bad = (vs_fpm < sink_limit)
                self._accum_stab("HIGH_SINK_RATE", sink_bad, dt)

                # 5. Airspeed Discipline below 800 ft RA
                fast_bad = False
                if ra <= 800.0:
                    cap_kt = 192.0 if self.is_widebody else 180.0
                    ref_ias = self.ias_at_1000ft if self.ias_at_1000ft is not None else cap_kt
                    speed_limit = max(ref_ias + 20.0, cap_kt)
                    if ias_kt > speed_limit:
                        fast_bad = True
                self._accum_stab("FAST_APPROACH", fast_bad, dt)

                # 6. Bank Angle (<=25 deg 1000..400 ft RA, <=15 deg 400..50 ft RA)
                bank_bad = False
                if bank_deg is not None:
                    bank_lim = 25.0 if ra > 400.0 else 15.0
                    if abs(bank_deg) > bank_lim:
                        bank_bad = True
                self._accum_stab("EXCESSIVE_BANK", bank_bad, dt)

            # High-Precision Approach Telemetry (1,000 ft & 500 ft snapshots, median speed, max sink, threshold crossing, LOC/GS)
            if self.approach_gate_entered and on_ground is False and not self.touchdown_captured:
                # Match active approach runway once per tick when below 1,200 ft RA
                app_rwy = None
                app_gp_deg = None
                if wheel_agl_ft <= 1200.0 and lat is not None and lon is not None and hdg_true is not None and self.runways:
                    app_rwy = match_active_approach_runway(lat, lon, hdg_true, self.runways, max_heading_diff_deg=35.0, max_lateral_m=600.0)
                    if app_rwy is not None:
                        d_thr_m = -float(app_rwy["along_m"])
                        if d_thr_m >= 50.0:
                            d_aim_m = d_thr_m + 300.0
                            if alt_msl is not None and app_rwy.get("threshold_elev_ft") is not None:
                                h_thr_m = max(0.0, (alt_msl - float(app_rwy["threshold_elev_ft"])) * FT_TO_M)
                            else:
                                h_thr_m = max(0.0, wheel_agl_ft * FT_TO_M)
                            app_gp_deg = round(math.degrees(math.atan2(h_thr_m, d_aim_m)), 1)

                # Snapshot at 1,000 ft gate (first tick <= 1,020 ft)
                if self.gate_1000ft is None and wheel_agl_ft <= 1020.0:
                    self.gate_1000ft = {
                        "ias_kt": round(ias_kt, 0),
                        "vs_fpm": round(abs(vs_fpm), 0) if vs_fpm < 0.0 else 0,
                        "gear_down": bool(gear_pct is None or gear_pct >= 99.0),
                        "flaps_pct": round(flaps_pct, 0) if flaps_pct is not None else None,
                        "flaps_label": format_flaps_label(flaps_pct, self.family, self.aircraft_icao, self.aircraft_title),
                        "gp_deg": app_gp_deg,
                    }

                # Snapshot at 500 ft gate (first tick <= 510 ft)
                if self.gate_500ft is None and wheel_agl_ft <= 510.0:
                    self.gate_500ft = {
                        "ias_kt": round(ias_kt, 0),
                        "vs_fpm": round(abs(vs_fpm), 0) if vs_fpm < 0.0 else 0,
                        "gear_down": bool(gear_pct is None or gear_pct >= 99.0),
                        "flaps_pct": round(flaps_pct, 0) if flaps_pct is not None else None,
                        "flaps_label": format_flaps_label(flaps_pct, self.family, self.aircraft_icao, self.aircraft_title),
                        "gp_deg": app_gp_deg,
                    }

                # Median approach speed (500 -> 100 ft wheel AGL)
                if 100.0 <= wheel_agl_ft <= 500.0 and ias_kt > 40.0:
                    if (self.sim_time_sec - self._approach_speed_last_t) >= 0.45 and len(self._approach_speed_samples) < 250:
                        self._approach_speed_samples.append(ias_kt)
                        self._approach_speed_last_t = self.sim_time_sec

                # Highest descent rate between 1,000 ft and 50 ft wheel AGL
                if 50.0 <= wheel_agl_ft <= 1000.0 and vs_fpm < 0.0:
                    sink_abs = abs(vs_fpm)
                    if self.highest_descent_fpm is None or sink_abs > self.highest_descent_fpm:
                        self.highest_descent_fpm = round(sink_abs, 0)
                        self.highest_descent_alt_ft = round(wheel_agl_ft, 0)

                # Over the threshold crossing (along_m crosses from < 0 to >= 0)
                if app_rwy is not None and wheel_agl_ft <= 400.0 and self.threshold_crossing_ft is None:
                    cur_along_app = float(app_rwy["along_m"])
                    if self._prev_thr_probe is not None and self._prev_thr_probe["along_m"] < 0.0 <= cur_along_app:
                        span_a = max(0.1, cur_along_app - self._prev_thr_probe["along_m"])
                        frac_a = max(0.0, min(1.0, (0.0 - self._prev_thr_probe["along_m"]) / span_a))
                        self.threshold_crossing_ft = round(
                            self._prev_thr_probe["agl"] + frac_a * (wheel_agl_ft - self._prev_thr_probe["agl"]), 0
                        )
                        self.threshold_crossing_ias_kt = round(
                            self._prev_thr_probe["ias"] + frac_a * (ias_kt - self._prev_thr_probe["ias"]), 0
                        )
                    self._prev_thr_probe = {"along_m": cur_along_app, "agl": wheel_agl_ft, "ias": ias_kt}

                # Most off Localizer & Glideslope (100 .. 1,000 ft RA; ILS NAV1 first, geometric ENU fallback)
                if 100.0 <= wheel_agl_ft <= 1000.0:
                    dist_thr_nm = round(max(0.0, -float(app_rwy["along_m"])) / 1852.0, 1) if app_rwy is not None else None
                    # Localizer
                    loc_dots = None
                    loc_side = None
                    loc_src = None
                    if nav_has_loc and nav_cdi is not None and abs(nav_cdi) <= 130.0:
                        self._ils_loc_seen = True
                        loc_dots = round(abs(nav_cdi) / 63.5, 2)
                        loc_side = "left" if nav_cdi > 1.0 else ("right" if nav_cdi < -1.0 else "on")
                        loc_src = "ILS"
                    elif not self._ils_loc_seen and app_rwy is not None:
                        d_loc_m = max(300.0, -float(app_rwy["along_m"]) + float(app_rwy["runway_length_m"]))
                        lat_ang = math.degrees(math.atan2(float(app_rwy["cross_signed_m"]), d_loc_m))
                        loc_dots = round(min(2.5, abs(lat_ang) / 1.25), 2)
                        loc_side = "right" if float(app_rwy["cross_signed_m"]) > 0.5 else ("left" if float(app_rwy["cross_signed_m"]) < -0.5 else "on")
                        loc_src = "GEOM"
                    if loc_dots is not None:
                        if self.max_loc_dev is None or (loc_src == "ILS" and self.max_loc_dev.get("source") != "ILS") or loc_dots > float(self.max_loc_dev["dots"]):
                            self.max_loc_dev = {"dots": round(loc_dots, 1), "side": loc_side, "dist_nm": dist_thr_nm, "source": loc_src}

                    # Glideslope
                    gs_dots = None
                    gs_side = None
                    gs_src = None
                    if nav_has_gs and nav_gsi is not None and abs(nav_gsi) <= 125.0:
                        self._ils_gs_seen = True
                        gs_dots = round(abs(nav_gsi) / 59.5, 2)
                        gs_side = "above" if nav_gsi > 1.0 else ("below" if nav_gsi < -1.0 else "on")
                        gs_src = "ILS"
                    elif not self._ils_gs_seen and app_gp_deg is not None and app_rwy is not None and (-float(app_rwy["along_m"])) >= 200.0:
                        ref_gp = 5.5 if self.is_steep_airport else 3.0
                        gs_err = app_gp_deg - ref_gp
                        gs_dots = round(min(2.5, abs(gs_err) / 0.35), 2)
                        gs_side = "above" if gs_err > 0.05 else ("below" if gs_err < -0.05 else "on")
                        gs_src = "GEOM"
                    if gs_dots is not None:
                        if self.max_gs_dev is None or (gs_src == "ILS" and self.max_gs_dev.get("source") != "ILS") or gs_dots > float(self.max_gs_dev["dots"]):
                            self.max_gs_dev = {"dots": round(gs_dots, 1), "side": gs_side, "dist_nm": dist_thr_nm, "source": gs_src}

            # ------------------------------------------------------------------
            # STEP C1: AIRMANSHIP ENVELOPE MONITORS (DEBOUNCED IN SIM SECONDS)
            # ------------------------------------------------------------------
            env_lim = FAMILY_ENVELOPE_LIMITS.get(self.family, FAMILY_ENVELOPE_LIMITS["DEFAULT"])
            if on_ground is False and self.has_been_airborne:
                # 1. 250 KIAS below 10,000 ft MSL (threshold >258 kt below 9,800 ft MSL for >=12.0s;
                #    Widebody climb exemption up to 275 kt when climbing >+300 fpm)
                if alt_msl is not None and alt_msl < 9800.0:
                    if ias_kt > self.max_ias_below_10k_kt:
                        self.max_ias_below_10k_kt = round(ias_kt, 1)
                    spd_thresh = 275.0 if (self.is_widebody and vs_fpm > 300.0) else 258.0
                    if ias_kt > spd_thresh:
                        self._env_timers["speed_250"] += dt
                        if self._env_timers["speed_250"] >= 12.0:
                            self.speed_250_below_10k_violated = True
                    else:
                        self._env_timers["speed_250"] = 0.0
                else:
                    self._env_timers["speed_250"] = 0.0

                # 2. VMO / MMO Overspeed (>= 5.0s continuous)
                is_vmo_over = bool(
                    overspeed_warn
                    or ias_kt > (env_lim["vmo"] + 5.0)
                    or (mach > 0.0 and mach > (env_lim["mmo"] + 0.015))
                )
                if is_vmo_over:
                    if ias_kt > self.max_overspeed_kt:
                        self.max_overspeed_kt = round(ias_kt, 1)
                    self._env_timers["vmo"] += dt
                    if self._env_timers["vmo"] >= 5.0:
                        self.vmo_overspeed_violated = True
                else:
                    self._env_timers["vmo"] = 0.0

                # 3. Flaps Overspeed VFE (>= 5.0s continuous; native + family fallback)
                vfe_exceeded_fb = False
                if flaps_pct is not None and flaps_pct >= 5.0:
                    if flaps_pct >= 90.0:
                        vfe_lim = env_lim["vfe_full"] + 8.0
                    elif flaps_pct >= 50.0:
                        vfe_lim = env_lim["vfe_mid"] + 8.0
                    else:
                        vfe_lim = env_lim["vfe_init"] + 8.0
                    if ias_kt > vfe_lim:
                        vfe_exceeded_fb = True
                if flap_spd_exc or vfe_exceeded_fb:
                    self._env_timers["flap"] += dt
                    if self._env_timers["flap"] >= 5.0:
                        self.flap_overspeed_violated = True
                else:
                    self._env_timers["flap"] = 0.0

                # 4. Gear Overspeed VLE (>= 5.0s continuous; native + family fallback)
                gear_over_fb = bool(gear_pct is not None and gear_pct > 25.0 and ias_kt > (env_lim["vle"] + 5.0))
                if gear_spd_exc or gear_over_fb:
                    self._env_timers["gear"] += dt
                    if self._env_timers["gear"] >= 5.0:
                        self.gear_overspeed_violated = True
                else:
                    self._env_timers["gear"] = 0.0

                # 5. Forgotten Landing Gear in Climb (>= 25.0s above 3,000 ft RA & > 190 kt while climbing)
                gear_climb_bad = bool(
                    gear_pct is not None and gear_pct > 50.0
                    and ra > 3000.0 and ias_kt > 190.0 and vs_fpm > 200.0
                )
                if gear_climb_bad:
                    self._env_timers["gear_climb"] += dt
                    if self._env_timers["gear_climb"] >= 25.0:
                        self.gear_forgotten_climb = True
                else:
                    self._env_timers["gear_climb"] = 0.0

                # ------------------------------------------------------------------
                # STEP C2: PASSIVE CABIN COMFORT (AIRBORNE ATTITUDE SMOOTHNESS ONLY)
                # Zero Seatbelt monitoring, Zero vertical weather G penalty!
                # ------------------------------------------------------------------
                if bank_deg is not None:
                    ab = abs(bank_deg)
                    if ab > self.max_abs_bank_deg:
                        self.max_abs_bank_deg = round(ab, 1)
                    if ab > 33.0:
                        self._comfort_timers["bank"] += dt
                        if self._comfort_timers["bank"] >= 2.0:
                            self.bank_comfort_exceeded = True
                    else:
                        self._comfort_timers["bank"] = 0.0

                if pitch_up is not None:
                    if pitch_up > self.max_pitch_up_deg:
                        self.max_pitch_up_deg = round(pitch_up, 1)
                    if pitch_up < self.min_pitch_down_deg:
                        self.min_pitch_down_deg = round(pitch_up, 1)
                    if pitch_up > 20.0 or pitch_up < -8.0:
                        self._comfort_timers["pitch"] += dt
                        if self._comfort_timers["pitch"] >= 2.0:
                            self.pitch_comfort_exceeded = True
                    else:
                        self._comfort_timers["pitch"] = 0.0
            else:
                for k in self._env_timers:
                    self._env_timers[k] = 0.0
                self._comfort_timers["bank"] = 0.0
                self._comfort_timers["pitch"] = 0.0

            # Passive Cabin Comfort: Rollout / Taxi Braking Deceleration (on ground)
            if on_ground is True and gs_kt >= 5.0 and accel_z_fps2 is not None and accel_z_fps2 < 0.0:
                decel_g = abs(accel_z_fps2) / GRAVITY_FPS2
                if decel_g > self.max_braking_decel_g:
                    self.max_braking_decel_g = round(decel_g, 3)
                if decel_g > 0.38:
                    self._comfort_timers["braking"] += dt
                    if self._comfort_timers["braking"] >= 1.5:
                        self.harsh_braking_exceeded = True
                else:
                    self._comfort_timers["braking"] = 0.0
            else:
                self._comfort_timers["braking"] = 0.0

            # ------------------------------------------------------------------
            # STEP C3: LIVE FINAL WEATHER CHALLENGE (<= 1000 FT RA -> TOUCHDOWN)
            # ------------------------------------------------------------------
            if on_ground is False and self.has_been_airborne and ra <= 1000.0 and not self.touchdown_captured:
                self._final_wx_samples.append({
                    "t": self.sim_time_sec,
                    "ra": ra,
                    "wind_x": wind_x,
                    "wind_z": wind_z,
                    "wind_vel": wind_vel,
                    "vis_m": vis_m,
                    "in_cloud": in_cloud,
                    "precip": precip_active,
                })
                # Keep rolling 90s simulated-time window
                while self._final_wx_samples and (self.sim_time_sec - self._final_wx_samples[0]["t"]) > 90.0:
                    self._final_wx_samples.popleft()
                self._update_final_weather_summary()

            # Update descriptive live FOQA phase
            if self.touchdown_captured:
                self.phase = "ROLLOUT" if (on_ground is True and gs_kt >= 35.0) else "POST_LANDING"
            elif on_ground is False:
                self.phase = "FINAL_APPROACH" if (self.approach_gate_entered or ra <= 1100.0) else "AIRBORNE"
            else:
                self.phase = "GROUND"

            self.prev_on_ground = on_ground
            self._prev_wheel_agl_ft = wheel_agl_ft
            if ap_on is not None:
                self._prev_ap_on = ap_on
            if athr_on is not None:
                self._prev_athr_on = athr_on

    def _accum_stab(self, reason: str, violated: bool, dt: float):
        if violated:
            self._stab_timers[reason] = float(self._stab_timers.get(reason, 0.0)) + dt
            if reason == "GLIDEPATH_DEV":
                # Soft glidepath advisory (6.5s debounce): never triggers hard UNSTABILIZED FORCED LANDING on its own
                if self._stab_timers[reason] >= 6.5:
                    self.glidepath_deviation = True
            elif self._stab_timers[reason] >= 4.0:
                self.unstabilized = True
                if reason not in self.unstabilized_reasons:
                    self.unstabilized_reasons.append(reason)
        else:
            self._stab_timers[reason] = 0.0

    def mark_gate_in(self, fuel_kg: Optional[float] = None) -> Dict[str, Any]:
        """Captures gate-in fuel reserve & returns finalized leg FOQA snapshot."""
        with self._lock:
            if fuel_kg is not None:
                try:
                    fv = float(fuel_kg)
                    if fv > 0.0:
                        self.gate_in_fuel_kg = round(fv, 1)
                except Exception:
                    pass
            if self.gate_in_fuel_kg is None and self.last_fuel_kg is not None:
                self.gate_in_fuel_kg = self.last_fuel_kg
            if self.touchdown_captured and self.unstabilized:
                self.unstabilized_forced_landing = True
            self.phase = "COMPLETED"
            return self.get_snapshot()

    def get_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "phase": self.phase,
                "arr_icao": self.arr_icao,
                "aircraft_icao": self.aircraft_icao,
                "aircraft_title": self.aircraft_title,
                "aircraft_family": self.family,
                "is_widebody": self.is_widebody,
                "clearance_limits": dict(self.clearance_limits),
                # Step A: Touchdown & Runway Geometry
                "touchdown_captured": self.touchdown_captured,
                "touchdown_fpm": self.touchdown_fpm,
                "touchdown_g": self.touchdown_g,
                "touchdown_ias_kt": self.touchdown_ias_kt,
                "touchdown_lat": self.touchdown_lat,
                "touchdown_lon": self.touchdown_lon,
                "touchdown_heading_true": self.touchdown_heading_true,
                "touchdown_bank_deg": self.touchdown_bank_deg,
                "touchdown_pitch_deg": self.touchdown_pitch_deg,
                "takeoff_max_pitch_low_agl_deg": self.takeoff_max_pitch_low_agl_deg,
                "takeoff_max_pitch_on_ground_deg": self.takeoff_max_pitch_on_ground_deg,
                "tail_strike_detected": self.tail_strike_detected,
                "tail_strike_phase": self.tail_strike_phase,
                "tail_strike_pitch_deg": self.tail_strike_pitch_deg,
                "tail_strike_limit_deg": self.tail_strike_limit_deg,
                "wingtip_scrape_detected": self.wingtip_scrape_detected,
                "wingtip_limit_deg": self.wingtip_limit_deg,
                "tail_strike_calibration_v2": True,
                "rollout_max_centerline_m": self.rollout_max_centerline_m,
                "rollout_max_cl_gs_kt": self.rollout_max_cl_gs_kt,
                "runway_excursion_detected": self.runway_excursion_detected,
                "runway_geometry_available": bool(self.runway_geometry.get("runway_geometry_available", False)),
                "matched_runway_ident": self.runway_geometry.get("matched_runway_ident"),
                "matched_runway_length_m": self.runway_geometry.get("matched_runway_length_m"),
                "centerline_offset_m": self.runway_geometry.get("centerline_offset_m"),
                "centerline_side": self.runway_geometry.get("centerline_side"),
                "tdz_distance_m": self.runway_geometry.get("tdz_distance_m"),
                "tdz_pct": self.runway_geometry.get("tdz_pct"),
                "tdz_class": self.runway_geometry.get("tdz_class"),
                "long_landing_go_around_missed": bool(self.runway_geometry.get("long_landing_go_around_missed", False)),
                # Step B: 1000 ft RA Stabilized Approach Gate & Smart Go-Around
                "approach_gate_entered": self.approach_gate_entered,
                "ias_at_1000ft": self.ias_at_1000ft,
                "stabilized_1000ft": (not self.unstabilized) if self.approach_gate_entered else None,
                "unstabilized": self.unstabilized,
                "unstabilized_reasons": list(self.unstabilized_reasons),
                "unstabilized_forced_landing": self.unstabilized_forced_landing,
                "glidepath_deviation": self.glidepath_deviation,
                "airborne_go_arounds": self.airborne_go_arounds,
                "go_around_count": self.airborne_go_arounds,
                "good_decision_go_around": self.good_decision_go_around,
                "good_ga_unstable_or_wx": self.good_ga_unstable_or_wx,
                "balked_landings": [dict(b) for b in self.balked_landings],
                "balked_landing_count": len(self.balked_landings),
                # Step C1: Airmanship Envelope
                "speed_250_below_10k_violated": self.speed_250_below_10k_violated,
                "max_ias_below_10k_kt": self.max_ias_below_10k_kt,
                "vmo_overspeed_violated": self.vmo_overspeed_violated,
                "max_overspeed_kt": self.max_overspeed_kt,
                "flap_overspeed_violated": self.flap_overspeed_violated,
                "gear_overspeed_violated": self.gear_overspeed_violated,
                "gear_forgotten_climb": self.gear_forgotten_climb,
                # Step C2: Passive Cabin Comfort
                "max_abs_bank_deg": self.max_abs_bank_deg,
                "bank_comfort_exceeded": self.bank_comfort_exceeded,
                "max_pitch_up_deg": self.max_pitch_up_deg,
                "min_pitch_down_deg": self.min_pitch_down_deg,
                "pitch_comfort_exceeded": self.pitch_comfort_exceeded,
                "max_braking_decel_g": self.max_braking_decel_g,
                "harsh_braking_exceeded": self.harsh_braking_exceeded,
                # Step C3: Live Final Weather Challenge
                "final_max_crosswind_kt": self.final_max_crosswind_kt,
                "final_mean_crosswind_kt": self.final_mean_crosswind_kt,
                "final_tailwind_kt": self.final_tailwind_kt,
                "final_gust_spread_kt": self.final_gust_spread_kt,
                "final_min_visibility_m": self.final_min_visibility_m,
                "final_low_ceiling_imc": self.final_low_ceiling_imc,
                "final_precip_active": self.final_precip_active,
                "weather_tags": list(self.weather_tags),
                # Fuel Reserve
                "gate_in_fuel_kg": self.gate_in_fuel_kg if self.gate_in_fuel_kg is not None else self.last_fuel_kg,
                # High-Precision Landing & Approach Telemetry (v2.0.3)
                "touchdown_zulu_str": self.touchdown_zulu_str,
                "touchdown_weight_t": self.touchdown_weight_t,
                "touchdown_oat_c": self.touchdown_oat_c,
                "touchdown_gs_kt": self.touchdown_gs_kt,
                "touchdown_flaps_pct": self.touchdown_flaps_pct,
                "touchdown_flaps_label": self.touchdown_flaps_label,
                "touchdown_alignment_deg": self.touchdown_alignment_deg,
                "runway_bearing_true": self.runway_geometry.get("runway_bearing_true"),
                "centerline_signed_m": self.runway_geometry.get("centerline_signed_m"),
                "touchdown_wind": {
                    "dir_deg": self.touchdown_wind_dir_deg,
                    "speed_kt": self.touchdown_wind_kt,
                    "headwind_kt": self.touchdown_headwind_kt,
                    "crosswind_kt": self.touchdown_crosswind_kt,
                    "crosswind_side": self.touchdown_crosswind_side,
                } if (self.touchdown_wind_kt is not None or self.touchdown_wind_dir_deg is not None) else None,
                "flare_duration_s": self.flare_duration_s,
                "flare_distance_m": self.flare_distance_m,
                "bounce_count": int(self.bounce_count),
                "bounce_max_agl_ft": self.bounce_max_agl_ft,
                "spoilers_deploy_delay_s": self.spoilers_deploy_delay_s,
                "rollout_to_30kt_s": self.rollout_to_30kt_s,
                "rollout_to_30kt_dist_m": self.rollout_to_30kt_dist_m,
                "rollout_avg_decel_g": self.rollout_avg_decel_g,
                "runway_remaining_at_30kt_m": self.runway_remaining_at_30kt_m,
                "rollout_path": list(self.rollout_path) if self.rollout_path else [],
                "landing_profile": self._build_decimated_landing_profile(),
                "landing_fps": self._build_landing_fps_summary(),
                "approach_detail": {
                    "ap_off_agl_ft": self.ap_off_agl_ft,
                    "athr_off_agl_ft": self.athr_off_agl_ft,
                    "approach_median_ias_kt": self.approach_median_ias_kt,
                    "threshold_crossing_ft": self.threshold_crossing_ft,
                    "threshold_crossing_ias_kt": self.threshold_crossing_ias_kt,
                    "highest_descent_fpm": self.highest_descent_fpm,
                    "highest_descent_alt_ft": self.highest_descent_alt_ft,
                    "gate_1000ft": dict(self.gate_1000ft) if self.gate_1000ft else None,
                    "gate_500ft": dict(self.gate_500ft) if self.gate_500ft else None,
                    "max_loc_dev": dict(self.max_loc_dev) if self.max_loc_dev else None,
                    "max_gs_dev": dict(self.max_gs_dev) if self.max_gs_dev else None,
                },
            }
