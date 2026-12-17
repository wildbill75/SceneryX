#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SceneryX - Micro-Serveur HTTP REST Local pour In-Game Toolbar Panel MSFS.
Fournit une API locale ultra-légère multi-thread (127.0.0.1:8383) pour la communication
entre le simulateur (CoherentGT) et SceneryX en vol.
"""

import json
import math
import os
import time
import threading
import socketserver
from datetime import datetime, timezone, timedelta
from http.server import HTTPServer, SimpleHTTPRequestHandler
from typing import Optional, Dict, Any, List, Tuple

import local_api_security as _las
import sx_log

try:
    import psutil as _psutil
except Exception:
    _psutil = None

try:
    import duty_share_client as _duty_share_client
except Exception:
    _duty_share_client = None

DEFAULT_TURNAROUND_MIN = 45
WIDEBODY_TURNAROUND_MIN = 60
DEFAULT_EOBT_BUFFER_MIN = 30
READY_NOW_LEAD_MIN = 0
IATA_DEP_GRACE_MIN = 10
IATA_ARR_ON_TIME_MIN = 15
RESUME_LEAD_MIN = 30
NEXT_LEG_FALLBACK_TURNAROUND_MIN = 30
_MONTHS_EN = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
# Shared with dispatch_engine.py (single source: aircraft_rules.py)
from aircraft_rules import WIDEBODY_TURNAROUND_ICAOS
from aircraft_rules import WIDEBODY_NAME_TOKENS as _WIDEBODY_NAME_TOKENS


def get_default_turnaround_min(
    icao_type: str = "",
    basetype: str = "",
    aircraft_name: str = "",
    category: str = "",
) -> int:
    """Returns realistic GSX Pro turnaround buffer: 60 min for Widebody aircraft, 45 min for Narrowbody/Regional."""
    if str(category or "").strip().lower() == "widebody":
        return WIDEBODY_TURNAROUND_MIN
    for raw in (icao_type, basetype):
        code = str(raw or "").strip().upper()
        if code in WIDEBODY_TURNAROUND_ICAOS:
            return WIDEBODY_TURNAROUND_MIN
    nm = str(aircraft_name or "").upper()
    if any(tok in nm for tok in _WIDEBODY_NAME_TOKENS):
        return WIDEBODY_TURNAROUND_MIN
    return DEFAULT_TURNAROUND_MIN


DEFAULT_TAXI_IN_MIN = 6
DEFAULT_TAXI_OUT_MIN = 15
MAJOR_HUB_TAXI_OUT_MIN = 20
MAJOR_HUB_TAXI_IN_MIN = 9
MIN_TAXI_OUT_MIN = 15
MAX_TAXI_OUT_MIN = 35
MIN_TAXI_IN_MIN = 6
MAX_TAXI_IN_MIN = 18
MIN_GROUND_BLOCK_BUFFER_MIN = 18
APPROACH_DECEL_MAX_MIN = 6.0
APPROACH_TAPER_HIGH_NM = 35.0
APPROACH_TAPER_LOW_NM = 5.0

_FALLBACK_MAJOR_HUB_ICAOS = frozenset({
    "LFPG", "LFPO", "EGLL", "EGKK", "EGSS", "EDDF", "EDDM", "EDDB", "EHAM",
    "LEMD", "LEBL", "LIRF", "LIMC", "LSZH", "LOWW", "LTFM", "LTAC", "LTAI",
    "EBBR", "EKCH", "ESSA", "ENGM", "EFHK", "EPWA", "LPPT", "LGAV", "EIDW",
    "UUEE", "UUDD",
    "KJFK", "KEWR", "KLGA", "KATL", "KORD", "KLAX", "KSFO", "KDFW", "KDEN",
    "KMIA", "KBOS", "KIAD", "KSEA", "KPHX", "KLAS", "KDTW", "KMSP", "KCLT",
    "KIAH", "KMCO", "KFLL", "KPHL", "KBWI", "KSLC", "KSAN", "CYYZ", "CYVR",
    "CYUL", "MMMX",
    "SBGR", "SBGL", "SCEL", "SKBO", "SPJC", "SAEZ",
    "OMDB", "OMAA", "OTHH", "OEJN", "OERK", "FAOR", "HECA", "GMMN",
    "VHHH", "WSSS", "RJTT", "RJAA", "RJBB", "RKSI", "ZSPD", "ZBAA", "ZBAD",
    "ZGGG", "ZGSZ", "RCTP", "VTBS", "WMKK", "RPLL", "WIII", "VIDP", "VABB",
    "YSSY", "YMML", "NZAA",
})


def _resolve_airport_taxi_buffers(dep_icao: str = "", arr_icao: str = "") -> Tuple[int, int]:
    """Returns realistic GSX Pro + ATC ground buffers (taxi_out_min, taxi_in_min) by airport class."""
    try:
        import dispatch_engine
        if hasattr(dispatch_engine, "get_airport_taxi_buffers"):
            t_out, t_in = dispatch_engine.get_airport_taxi_buffers(dep_icao, arr_icao)
            return int(t_out), int(t_in)
    except Exception:
        pass
    dep_u = str(dep_icao or "").strip().upper()
    arr_u = str(arr_icao or "").strip().upper()
    t_out = MAJOR_HUB_TAXI_OUT_MIN if dep_u in _FALLBACK_MAJOR_HUB_ICAOS else DEFAULT_TAXI_OUT_MIN
    t_in = MAJOR_HUB_TAXI_IN_MIN if arr_u in _FALLBACK_MAJOR_HUB_ICAOS else DEFAULT_TAXI_IN_MIN
    return t_out, t_in


def _clamp_taxi_in_min(val: Any, fallback_min: int = DEFAULT_TAXI_IN_MIN) -> int:
    try:
        v = float(val)
    except Exception:
        return max(MIN_TAXI_IN_MIN, int(fallback_min or DEFAULT_TAXI_IN_MIN))
    if v <= 0.0:
        return max(MIN_TAXI_IN_MIN, int(fallback_min or DEFAULT_TAXI_IN_MIN))
    return max(MIN_TAXI_IN_MIN, min(MAX_TAXI_IN_MIN, int(round(v))))


def _clamp_taxi_out_min(val: Any, fallback_min: int = DEFAULT_TAXI_OUT_MIN) -> int:
    try:
        v = float(val)
    except Exception:
        return max(MIN_TAXI_OUT_MIN, int(fallback_min or DEFAULT_TAXI_OUT_MIN))
    if v <= 0.0:
        return max(MIN_TAXI_OUT_MIN, int(fallback_min or DEFAULT_TAXI_OUT_MIN))
    return max(MIN_TAXI_OUT_MIN, min(MAX_TAXI_OUT_MIN, int(round(v))))


def _resolve_leg_ofp_dict(
    state: Optional[Dict[str, Any]],
    leg_idx: int,
    cur_lg: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    if not isinstance(state, dict):
        return None
    by_leg = state.get("ofp_by_leg")
    if isinstance(by_leg, dict):
        raw = by_leg.get(str(leg_idx))
        if isinstance(raw, dict):
            return raw
    act_ofp = state.get("active_ofp")
    if isinstance(act_ofp, dict):
        act_idx = state.get("active_ofp_leg_index")
        if act_idx == leg_idx:
            return act_ofp
        if isinstance(cur_lg, dict):
            dep_u = str(cur_lg.get("dep_icao") or "").strip().upper()
            arr_u = str(cur_lg.get("arr_icao") or "").strip().upper()
            if (
                dep_u
                and arr_u
                and str(act_ofp.get("orig_icao") or "").strip().upper() == dep_u
                and str(act_ofp.get("dest_icao") or "").strip().upper() == arr_u
            ):
                return act_ofp
    return None


def _resolve_leg_taxi_out_min(
    state: Optional[Dict[str, Any]],
    leg_idx: int,
    cur_lg: Optional[Dict[str, Any]] = None,
) -> int:
    """Resolves realistic taxi-out buffer (SimBrief OFP with 15m GSX floor, else 20m major hub / 15m standard)."""
    dep_ic = str((cur_lg or {}).get("dep_icao") or "").strip().upper()
    arr_ic = str((cur_lg or {}).get("arr_icao") or "").strip().upper()
    dep_def_out, _ = _resolve_airport_taxi_buffers(dep_ic, arr_ic)
    ofp_cand = _resolve_leg_ofp_dict(state, leg_idx, cur_lg)
    for src in (ofp_cand, cur_lg):
        if not isinstance(src, dict):
            continue
        t_min = src.get("taxi_out_min")
        if t_min is not None:
            try:
                if float(t_min) > 0.0:
                    return _clamp_taxi_out_min(t_min, fallback_min=dep_def_out)
            except Exception:
                pass
        t_sec = src.get("taxi_out_seconds")
        if t_sec is not None:
            try:
                if float(t_sec) > 0.0:
                    return _clamp_taxi_out_min(float(t_sec) / 60.0, fallback_min=dep_def_out)
            except Exception:
                pass
    return dep_def_out


def _resolve_leg_taxi_in_min(
    state: Optional[Dict[str, Any]],
    leg_idx: int,
    cur_lg: Optional[Dict[str, Any]] = None,
) -> int:
    """Extracts SimBrief OFP taxi_in minutes (floor 6m, max 18m), else airport class default (9m major hub / 6m standard)."""
    dep_ic = str((cur_lg or {}).get("dep_icao") or "").strip().upper()
    arr_ic = str((cur_lg or {}).get("arr_icao") or "").strip().upper()
    _, arr_def_in = _resolve_airport_taxi_buffers(dep_ic, arr_ic)
    ofp_cand = _resolve_leg_ofp_dict(state, leg_idx, cur_lg)
    for src in (ofp_cand, cur_lg):
        if not isinstance(src, dict):
            continue
        t_min = src.get("taxi_in_min")
        if t_min is not None:
            try:
                if float(t_min) > 0.0:
                    return _clamp_taxi_in_min(t_min, fallback_min=arr_def_in)
            except Exception:
                pass
        t_sec = src.get("taxi_in_seconds")
        if t_sec is not None:
            try:
                if float(t_sec) > 0.0:
                    return _clamp_taxi_in_min(float(t_sec) / 60.0, fallback_min=arr_def_in)
            except Exception:
                pass
    return arr_def_in


def _extract_simbrief_ofp_block_components(
    ofp_dict: Optional[Dict[str, Any]],
    dep_icao: str = "",
    arr_icao: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Computes authoritative SimBrief gate-to-gate block time with GSX Pro ground buffer floors:
      simbrief_block_min = ete_min + max(taxi_out_min, 15) + max(taxi_in_min, 6)
    """
    if not isinstance(ofp_dict, dict):
        return None
    ete_min: Optional[int] = None
    for k_sec in ("ete_seconds", "est_time_enroute"):
        raw_s = ofp_dict.get(k_sec)
        if raw_s is not None:
            try:
                val_s = float(raw_s)
                if val_s >= 300.0:
                    ete_min = max(10, int(round(val_s / 60.0)))
                    break
            except Exception:
                pass
    if ete_min is None:
        raw_m = ofp_dict.get("ete_min")
        if raw_m is not None:
            try:
                val_m = float(raw_m)
                if val_m >= 10.0:
                    ete_min = max(10, int(round(val_m)))
            except Exception:
                pass
    if ete_min is None:
        s_ete = str(ofp_dict.get("ete_str") or "").strip().lower()
        if ":" in s_ete:
            try:
                hp, mp = s_ete.split(":", 1)
                tot = int("".join(c for c in hp if c.isdigit()) or "0") * 60 + int("".join(c for c in mp if c.isdigit()) or "0")
                if tot >= 10:
                    ete_min = tot
            except Exception:
                pass
        elif "h" in s_ete:
            try:
                hp, mp = s_ete.split("h", 1)
                tot = int("".join(c for c in hp if c.isdigit()) or "0") * 60 + int("".join(c for c in mp if c.isdigit()) or "0")
                if tot >= 10:
                    ete_min = tot
            except Exception:
                pass
    if ete_min is None:
        return None

    dep_u = str(dep_icao or ofp_dict.get("orig_icao") or "").strip().upper()
    arr_u = str(arr_icao or ofp_dict.get("dest_icao") or "").strip().upper()
    def_out, def_in = _resolve_airport_taxi_buffers(dep_u, arr_u)

    sb_out: Optional[float] = None
    if ofp_dict.get("taxi_out_seconds") is not None:
        try:
            v = float(ofp_dict["taxi_out_seconds"])
            if v > 0.0:
                sb_out = v / 60.0
        except Exception:
            pass
    if sb_out is None and ofp_dict.get("taxi_out_min") is not None:
        try:
            v = float(ofp_dict["taxi_out_min"])
            if v > 0.0:
                sb_out = v
        except Exception:
            pass
    eff_out = _clamp_taxi_out_min(sb_out, fallback_min=def_out) if sb_out is not None else def_out

    sb_in: Optional[float] = None
    if ofp_dict.get("taxi_in_seconds") is not None:
        try:
            v = float(ofp_dict["taxi_in_seconds"])
            if v > 0.0:
                sb_in = v / 60.0
        except Exception:
            pass
    if sb_in is None and ofp_dict.get("taxi_in_min") is not None:
        try:
            v = float(ofp_dict["taxi_in_min"])
            if v > 0.0:
                sb_in = v
        except Exception:
            pass
    eff_in = _clamp_taxi_in_min(sb_in, fallback_min=def_in) if sb_in is not None else def_in

    planned_block_min = max(ete_min + MIN_GROUND_BLOCK_BUFFER_MIN, ete_min + eff_out + eff_in)
    return {
        "ete_min": int(ete_min),
        "taxi_out_min": int(eff_out),
        "taxi_in_min": int(eff_in),
        "planned_block_min": int(planned_block_min),
        "planned_block_formatted": f"{planned_block_min // 60}h{planned_block_min % 60:02d}",
    }


def _resolve_leg_flight_profile(
    state: Optional[Dict[str, Any]],
    leg_idx: int,
    cur_lg: Optional[Dict[str, Any]] = None,
    taxi_in_min: int = DEFAULT_TAXI_IN_MIN,
) -> Dict[str, Optional[float]]:
    """
    Resolves planned airborne ETE (minutes) and great-circle leg distance (NM) for FMS-grade climb blending:
      - Primary ETE: SimBrief OFP ete_seconds / 60.0 (or ete_min).
      - Fallback ETE: max(20.0, block_duration_min - taxi_out_min - taxi_in_min).
      - Leg distance: Haversine dep->arr NM (matches live remaining_nm geometry), fallback distance_nm / route_distance_nm.
    """
    ofp_cand = _resolve_leg_ofp_dict(state, leg_idx, cur_lg)
    planned_ete_min: Optional[float] = None

    for src in (ofp_cand, cur_lg):
        if not isinstance(src, dict):
            continue
        ete_s = src.get("ete_seconds")
        if ete_s is not None:
            try:
                if float(ete_s) >= 300.0:
                    planned_ete_min = float(ete_s) / 60.0
                    break
            except Exception:
                pass
        ete_m = src.get("ete_min") or src.get("airborne_ete_min")
        if ete_m is not None:
            try:
                if float(ete_m) >= 5.0:
                    planned_ete_min = float(ete_m)
                    break
            except Exception:
                pass

    if planned_ete_min is None and isinstance(cur_lg, dict):
        blk_m = _parse_duration_min(cur_lg)
        if blk_m > 0:
            t_out = _resolve_leg_taxi_out_min(state, leg_idx, cur_lg)
            planned_ete_min = max(20.0, float(blk_m) - float(t_out) - float(_clamp_taxi_in_min(taxi_in_min)))

    total_leg_dist_nm: Optional[float] = None
    if isinstance(cur_lg, dict):
        d_lat = cur_lg.get("dep_lat")
        d_lon = cur_lg.get("dep_lon")
        a_lat = cur_lg.get("arr_lat")
        a_lon = cur_lg.get("arr_lon")
        if d_lat is not None and d_lon is not None and a_lat is not None and a_lon is not None:
            try:
                gc = _haversine_nm(float(d_lat), float(d_lon), float(a_lat), float(a_lon))
                if gc >= 10.0:
                    total_leg_dist_nm = round(gc, 1)
            except Exception:
                total_leg_dist_nm = None
        if total_leg_dist_nm is None:
            for k in ("distance_nm", "route_distance_nm"):
                raw_d = cur_lg.get(k)
                if raw_d is not None:
                    try:
                        if float(raw_d) >= 10.0:
                            total_leg_dist_nm = round(float(raw_d), 1)
                            break
                    except Exception:
                        pass
    if total_leg_dist_nm is None and isinstance(ofp_cand, dict):
        raw_d = ofp_cand.get("route_distance_nm")
        if raw_d is not None:
            try:
                if float(raw_d) >= 10.0:
                    total_leg_dist_nm = round(float(raw_d), 1)
            except Exception:
                pass

    planned_cruise_gs_kt: Optional[float] = None
    if planned_ete_min is not None and planned_ete_min > 0.0 and total_leg_dist_nm is not None and total_leg_dist_nm > 10.0:
        planned_cruise_gs_kt = max(240.0, min(490.0, total_leg_dist_nm / (planned_ete_min / 60.0)))
    elif planned_ete_min is not None and planned_ete_min > 0.0:
        planned_cruise_gs_kt = 430.0

    return {
        "planned_ete_min": round(planned_ete_min, 2) if planned_ete_min is not None else None,
        "total_leg_dist_nm": total_leg_dist_nm,
        "planned_cruise_gs_kt": round(planned_cruise_gs_kt, 1) if planned_cruise_gs_kt is not None else None,
    }


def compute_in_flight_gate_eta_components(
    dist_to_dest_nm: float,
    gs_kt: float,
    agl_ft: float = 0.0,
    taxi_in_min: int = DEFAULT_TAXI_IN_MIN,
    planned_ete_min: Optional[float] = None,
    total_leg_dist_nm: Optional[float] = None,
    elapsed_airborne_min: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Computes FMS-grade Gate-to-Gate remaining minutes while AIRBORNE:
      - Live GS branch: t_raw_min = (dist / max(120, gs)) * 60 + tapered approach deceleration buffer (+6m -> 0m over 35->5 NM).
      - FMS climb-blending branch (when planned_ete_min is known): avoids fake +65m/+29m delays while accelerating/climbing
        at low GS (150-355 kt) by anchoring initial climb to planned OFP/FMS remaining airborne time, then smoothly ramping
        live groundspeed weight w_live from 0.0 -> 1.0 as cruise altitude/speed establishes (or within 60->45 NM of arrival),
        so real cruise headwind/tailwind & final approach speeds are reflected accurately with zero step jumps.
      - Adds taxi_in_min (OFP taxi_in clamped to [4, 15], default 8 min) for apples-to-apples EST GATE vs SCHED STA.
    """
    safe_dist = max(0.0, float(dist_to_dest_nm or 0.0))
    safe_gs = float(gs_kt or 0.0)
    safe_agl = max(0.0, float(agl_ft or 0.0))
    eff_gs = max(120.0, safe_gs)
    t_raw_min = (safe_dist / eff_gs) * 60.0
    taper_span = max(1.0, APPROACH_TAPER_HIGH_NM - APPROACH_TAPER_LOW_NM)
    dist_factor = max(0.0, min(1.0, (safe_dist - APPROACH_TAPER_LOW_NM) / taper_span))
    # Scale approach deceleration allowance smoothly by how much cruise speed remains to bleed off
    # (420+ kt cruise = 1.0 -> full +6.0m buffer; already slowed to 250 kt at FL100 = ~0.39 -> avoids double-counting slow descent GS)
    speed_decel_factor = max(0.0, min(1.0, (eff_gs - 140.0) / 280.0))
    approach_decel_min = APPROACH_DECEL_MAX_MIN * dist_factor * speed_decel_factor
    t_live_air_min = t_raw_min + approach_decel_min
    safe_taxi_in = _clamp_taxi_in_min(taxi_in_min)

    w_live = 1.0
    planned_cruise_gs_kt: Optional[float] = None
    t_fms_air_min: Optional[float] = None

    if planned_ete_min is not None and float(planned_ete_min) > 0.0:
        p_ete = float(planned_ete_min)
        p_dist = float(total_leg_dist_nm) if (total_leg_dist_nm is not None and float(total_leg_dist_nm) >= 10.0) else None
        if p_dist is not None:
            planned_cruise_gs_kt = max(240.0, min(490.0, p_dist / (p_ete / 60.0)))
        else:
            planned_cruise_gs_kt = 430.0

        t_fms_dist: Optional[float] = None
        if p_dist is not None:
            progress = max(0.0, min(1.0, 1.0 - (safe_dist / p_dist)))
            t_fms_dist = max(0.0, p_ete * (1.0 - progress))

        t_fms_time: Optional[float] = None
        if elapsed_airborne_min is not None:
            el_m = max(0.0, float(elapsed_airborne_min))
            t_fms_time = max(0.0, p_ete - el_m)

        if t_fms_time is not None and t_fms_dist is not None:
            # Time-anchored remaining ETE stays immune to slow climb GS; floor at 90% of distance ratio prevents false 0m on holds
            t_fms_air_min = max(t_fms_time, t_fms_dist * 0.90)
        elif t_fms_time is not None:
            t_fms_air_min = t_fms_time
        elif t_fms_dist is not None:
            t_fms_air_min = t_fms_dist
        else:
            t_fms_air_min = (safe_dist / planned_cruise_gs_kt) * 60.0

        # Smooth, monotonic Climb -> Cruise -> Descent live GS blending weight w_live in [0.0, 1.0]:
        # - Terminal/approach zone (< 60 -> 45 NM): always ramps to 1.0 so live approach GS governs final descent
        w_approach = max(0.0, min(1.0, (60.0 - safe_dist) / 15.0))
        # - Climb acceleration window: w_live stays 0.0 for the first ~12m of climb (scaled on short hops),
        #   then smoothly ramps 0.0 -> 1.0 over 12..22m and STAYS 1.0 through cruise & descent (never reverts during TOD!)
        ramp_start = min(12.0, max(4.0, p_ete * 0.20))
        ramp_span = min(10.0, max(4.0, p_ete * 0.15))
        if elapsed_airborne_min is not None:
            w_time = max(0.0, min(1.0, (max(0.0, float(elapsed_airborne_min)) - ramp_start) / ramp_span))
        else:
            prog = (1.0 - (safe_dist / p_dist)) if p_dist else 0.0
            w_time = max(0.0, min(1.0, (prog - 0.12) / 0.16))
        w_live = max(w_approach, w_time)
        t_air_remaining_min = ((1.0 - w_live) * t_fms_air_min) + (w_live * t_live_air_min)
    else:
        t_air_remaining_min = t_live_air_min

    t_gate_remaining_min = t_air_remaining_min + float(safe_taxi_in)
    return {
        "raw_flight_min": round(t_raw_min, 2),
        "approach_decel_min": round(approach_decel_min, 2),
        "air_remaining_min": round(t_air_remaining_min, 2),
        "fms_air_remaining_min": round(t_fms_air_min, 2) if t_fms_air_min is not None else None,
        "live_air_remaining_min": round(t_live_air_min, 2),
        "eta_live_weight": round(w_live, 3),
        "planned_cruise_gs_kt": round(planned_cruise_gs_kt, 1) if planned_cruise_gs_kt is not None else None,
        "taxi_in_min": safe_taxi_in,
        "gate_remaining_min": round(t_gate_remaining_min, 2),
        "gate_remaining_min_int": max(1, int(round(t_gate_remaining_min))),
        "agl_ft": round(safe_agl, 1),
    }


def _fmt_hm_upper(mins: Optional[int]) -> str:
    if mins is None:
        return ""
    m = max(0, int(round(mins)))
    if m >= 60:
        return f"{m // 60}H {m % 60:02d}M"
    return f"{m}M"


# =============================================================================
# AUTONOMOUS NON-BLOCKING SERVER-SIDE METAR FETCHER & PARSER (MINI-BATCH 15G)
# =============================================================================
_METAR_CACHE_TTL_SEC = 600.0
_METAR_MISS_RETRY_SEC = 120.0
_METAR_CACHE_LOCK = threading.RLock()
_metar_cache: Dict[str, Dict[str, Any]] = {}
_METAR_INFLIGHT: set = set()

_METAR_TONE_TO_PILL_STYLE = {
    "vfr": "vfr",
    "mvfr": "mvfr",
    "caution": "caution",
    "ifr": "ifr",
}


def _sanitize_ascii_metar(raw_text: Any) -> str:
    """Returns clean single-line uppercase ASCII METAR string (zero middle-dots, zero newlines)."""
    s = str(raw_text or "").replace("\r", " ").replace("\n", " ").replace("\u00b7", " ").strip()
    if not s:
        return ""
    s = " ".join(s.split())
    s = s.encode("ascii", errors="ignore").decode("ascii").strip()
    if s.upper().startswith("METAR "):
        s = s[6:].strip()
    elif s.upper().startswith("SPECI "):
        s = s[6:].strip()
    return s.upper()


def parse_metar_to_pill(raw_metar: str, noaa_meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Parses a raw METAR (plus optional aviationweather.gov JSON fields) into a crisp dot-free
    flight category + wind/weather summary pill for /api/telemetry & SceneryX_Remote:
      - Examples: "VFR 6KT", "MVFR 12KT", "IFR 18G26KT", "LIFR FG 4KT"
      - Tone mapping: "vfr" (#14382D/#6EE7B7), "mvfr" (#1E3A5F/#93C5FD),
        "caution" (>=20KT wind/gust: #3B2313/#FCD34D), "ifr" (IFR/LIFR: #3F151B/#FCA5A5).
    """
    import re as _re

    clean_raw = _sanitize_ascii_metar(raw_metar)
    meta = noaa_meta if isinstance(noaa_meta, dict) else {}
    body = _re.split(r"\bRMK\b|\bTEMPO\b|\bBECMG\b", clean_raw, maxsplit=1)[0].strip() if clean_raw else ""

    # 1. Wind & gusts
    wind_kt: Optional[int] = None
    gust_kt: Optional[int] = None
    m_wind = _re.search(r"\b(?:VRB|\d{3})(\d{2,3})(?:G(\d{2,3}))?(KT|MPS)\b", body)
    if m_wind:
        try:
            w_val = int(m_wind.group(1))
            g_val = int(m_wind.group(2)) if m_wind.group(2) else None
            if m_wind.group(3) == "MPS":
                w_val = int(round(w_val * 1.94384))
                if g_val is not None:
                    g_val = int(round(g_val * 1.94384))
            wind_kt = w_val
            gust_kt = g_val
        except Exception:
            pass
    if wind_kt is None:
        for k_w in ("wspd", "wind_kt"):
            if meta.get(k_w) is not None:
                try:
                    wind_kt = int(round(float(meta[k_w])))
                    break
                except Exception:
                    pass
    if gust_kt is None:
        for k_g in ("wgst", "gust_kt"):
            if meta.get(k_g) is not None:
                try:
                    gv = int(round(float(meta[k_g])))
                    if gv > 0:
                        gust_kt = gv
                        break
                except Exception:
                    pass

    wind_summary = ""
    if gust_kt is not None and gust_kt > 0:
        wind_summary = f"{wind_kt if wind_kt is not None else 0}G{gust_kt}KT"
    elif wind_kt is not None:
        wind_summary = "CALM" if wind_kt == 0 else f"{wind_kt}KT"

    # 2. Significant weather phenomena
    wx_phenom = ""
    wx_tokens = body.split()
    phenom_priority = ("TS", "FZRA", "FG", "SN", "RA", "SHRA", "DZ", "BR", "HZ")
    found_phenoms = []
    for tok in wx_tokens[2:]:
        t_u = tok.strip("+-")
        if _re.match(r"^(?:VC|MI|PR|BC|DR|BL|SH|TS|FZ)?(?:DZ|RA|SN|SG|IC|PL|GR|GS|BR|FG|FU|VA|DU|SA|HZ|SQ|FC|DS|SS|TS)+$", t_u):
            for p_code in phenom_priority:
                if p_code in t_u and p_code not in found_phenoms:
                    found_phenoms.append(p_code)
    if found_phenoms:
        wx_phenom = found_phenoms[0]

    # 3. Ceiling (lowest BKN/OVC/VV) & Visibility (SM)
    ceiling_ft: Optional[int] = None
    for m_cld in _re.finditer(r"\b(?:BKN|OVC|VV)(\d{3})\b", body):
        try:
            ft = int(m_cld.group(1)) * 100
            if ceiling_ft is None or ft < ceiling_ft:
                ceiling_ft = ft
        except Exception:
            pass

    vis_sm: Optional[float] = None
    if _re.search(r"\bCAVOK\b", body):
        vis_sm = 10.0
    else:
        m_mix = _re.search(r"\bM?(\d+)\s+(\d+)/(\d+)SM\b", body)
        m_frac = _re.search(r"\bM?(\d+)/(\d+)SM\b", body)
        m_sm = _re.search(r"\b[PM]?(\d+(?:\.\d+)?)SM\b", body)
        if m_mix:
            try:
                vis_sm = float(m_mix.group(1)) + float(m_mix.group(2)) / max(1.0, float(m_mix.group(3)))
            except Exception:
                pass
        elif m_frac:
            try:
                vis_sm = float(m_frac.group(1)) / max(1.0, float(m_frac.group(2)))
            except Exception:
                pass
        elif m_sm:
            try:
                vis_sm = float(m_sm.group(1))
            except Exception:
                pass
        else:
            # European/ICAO 4-digit metric visibility after wind token
            for idx_t, tok in enumerate(wx_tokens):
                if idx_t < 2:
                    continue
                if _re.match(r"^\d{4}$", tok):
                    try:
                        m_val = int(tok)
                        vis_sm = 10.0 if m_val >= 9999 else round(m_val / 1609.34, 2)
                        break
                    except Exception:
                        pass

    # 4. Flight category (LIFR / IFR / MVFR / VFR)
    noaa_cat = str(meta.get("fltCat") or meta.get("flight_cat") or meta.get("category") or "").strip().upper()
    if noaa_cat not in ("VFR", "MVFR", "IFR", "LIFR"):
        noaa_cat = ""

    parsed_cat = ""
    if (ceiling_ft is not None and ceiling_ft < 500) or (vis_sm is not None and vis_sm < 1.0):
        parsed_cat = "LIFR"
    elif (ceiling_ft is not None and ceiling_ft < 1000) or (vis_sm is not None and vis_sm < 3.0):
        parsed_cat = "IFR"
    elif (ceiling_ft is not None and ceiling_ft <= 3000) or (vis_sm is not None and vis_sm <= 5.0):
        parsed_cat = "MVFR"
    elif ceiling_ft is not None or vis_sm is not None:
        parsed_cat = "VFR"

    category = noaa_cat or parsed_cat or "VFR"
    if parsed_cat and noaa_cat:
        rank = {"VFR": 0, "MVFR": 1, "IFR": 2, "LIFR": 3}
        if rank[parsed_cat] > rank[noaa_cat]:
            category = parsed_cat

    # 5. Pill text (strictly dot-free!) & semantic tone
    parts = [category]
    if wx_phenom and (category in ("IFR", "LIFR") or wx_phenom in ("TS", "FG", "FZRA", "SN")):
        parts.append(wx_phenom)
    if wind_summary:
        parts.append(wind_summary)
    pill_text = " ".join(parts).strip()

    if category in ("IFR", "LIFR"):
        pill_tone = "ifr"
    elif (gust_kt is not None and gust_kt >= 20) or (wind_kt is not None and wind_kt >= 20):
        pill_tone = "caution"
    elif category == "MVFR":
        pill_tone = "mvfr"
    else:
        pill_tone = "vfr"

    return {
        "raw": clean_raw,
        "category": category,
        "wind_summary": wind_summary,
        "wx_phenom": wx_phenom,
        "pill_text": pill_text,
        "pill_tone": pill_tone,
        "wind_kt": wind_kt,
        "gust_kt": gust_kt,
    }


def seed_metar_cache(
    icao: str,
    raw_metar: str,
    noaa_meta: Optional[Dict[str, Any]] = None,
    fetched_ts: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """Immediately seeds the in-memory METAR cache for `icao` (0ms hit for /api/telemetry)."""
    ic = str(icao or "").strip().upper()
    clean_raw = _sanitize_ascii_metar(raw_metar)
    if len(ic) not in (3, 4) or not clean_raw:
        return None
    parsed = parse_metar_to_pill(clean_raw, noaa_meta=noaa_meta)
    entry = {
        "icao": ic,
        **parsed,
        "fetched_ts": float(fetched_ts if fetched_ts is not None else time.time()),
        "no_report": False,
    }
    with _METAR_CACHE_LOCK:
        _metar_cache[ic] = entry
    return entry


def _seed_metar_cache_from_dispatch_weather_dict(icao: str, wx_dict: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(wx_dict, dict):
        return None
    raw_m = wx_dict.get("raw_metar") or wx_dict.get("rawOb") or wx_dict.get("raw") or ""
    if not str(raw_m).strip():
        return None
    ts_val = wx_dict.get("fetched_at") or wx_dict.get("fetched_ts")
    try:
        ts_f = float(ts_val) if ts_val else time.time()
    except Exception:
        ts_f = time.time()
    return seed_metar_cache(icao, str(raw_m), noaa_meta=wx_dict, fetched_ts=ts_f)


def _fetch_metars_background_worker(icaos_to_fetch: list):
    """Daemon worker fetching live METARs from aviationweather.gov (primary) + VATSIM (fallback), timeout=4s."""
    import urllib.request as _ureq
    import urllib.parse as _uparse

    clean_list = [str(ic).strip().upper() for ic in icaos_to_fetch if len(str(ic).strip()) in (3, 4)]
    if not clean_list:
        return
    found_icaos = set()
    now_ts = time.time()
    try:
        # 1. Primary: NOAA Aviation Weather Center JSON API (batch)
        ids_q = _uparse.quote(",".join(clean_list))
        url = f"https://aviationweather.gov/api/data/metar?ids={ids_q}&format=json"
        req = _ureq.Request(url, headers={"User-Agent": "SceneryX/2.0"})
        try:
            with _ureq.urlopen(req, timeout=4.0) as resp:
                if resp.status == 200:
                    body = resp.read().decode("utf-8", errors="ignore").strip()
                    if body:
                        arr = json.loads(body)
                        if isinstance(arr, list):
                            for item in arr:
                                if not isinstance(item, dict):
                                    continue
                                ic = str(item.get("icaoId") or item.get("stationId") or "").strip().upper()
                                raw_ob = str(item.get("rawOb") or "").strip()
                                if ic and raw_ob:
                                    seed_metar_cache(ic, raw_ob, noaa_meta=item, fetched_ts=now_ts)
                                    found_icaos.add(ic)
                                    # Cross-seed dispatch_engine memory cache silently so Desktop benefits immediately
                                    try:
                                        import dispatch_engine as _de
                                        if hasattr(_de, "_parse_noaa_metar_entry") and hasattr(_de, "_WEATHER_MEM_CACHE"):
                                            p_de = _de._parse_noaa_metar_entry(item)
                                            if p_de and p_de.get("icao"):
                                                with _de._WEATHER_LOCK:
                                                    _de._WEATHER_MEM_CACHE[p_de["icao"]] = {"ts": now_ts, "data": p_de}
                                    except Exception:
                                        pass
        except Exception:
            pass

        # 2. Fallback: VATSIM plain-text METAR endpoint for any ICAO not returned by NOAA
        still_missing = [ic for ic in clean_list if ic not in found_icaos]
        for ic in still_missing:
            try:
                v_url = f"https://metar.vatsim.net/{_uparse.quote(ic)}"
                v_req = _ureq.Request(v_url, headers={"User-Agent": "SceneryX/2.0"})
                with _ureq.urlopen(v_req, timeout=4.0) as v_resp:
                    if v_resp.status == 200:
                        txt = _sanitize_ascii_metar(v_resp.read().decode("utf-8", errors="ignore"))
                        if txt and txt.startswith(ic + " "):
                            seed_metar_cache(ic, txt, noaa_meta=None, fetched_ts=now_ts)
                            found_icaos.add(ic)
            except Exception:
                pass

        # 3. Record short-TTL negative cache for stations with genuinely no METAR report
        with _METAR_CACHE_LOCK:
            for ic in clean_list:
                if ic not in found_icaos:
                    prev = _metar_cache.get(ic)
                    if not prev or prev.get("no_report"):
                        _metar_cache[ic] = {
                            "icao": ic,
                            "raw": "NO METAR AVAILABLE",
                            "category": "",
                            "wind_summary": "",
                            "wx_phenom": "",
                            "pill_text": "",
                            "pill_tone": "",
                            "wind_kt": None,
                            "gust_kt": None,
                            "fetched_ts": time.time(),
                            "no_report": True,
                        }
    finally:
        with _METAR_CACHE_LOCK:
            for ic in clean_list:
                _METAR_INFLIGHT.discard(ic)
        try:
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
        except Exception:
            pass


def _ensure_leg_metars_cached(dep_icao: str, arr_icao: str, extra_icaos: Optional[list] = None) -> None:
    """
    Guarantees live METARs for `dep_icao`, `arr_icao` (and optional extra rotation ICAOs)
    via a 10-minute thread-safe cache. Strictly NON-BLOCKING (< 0.2 ms): spawns a daemon
    background thread whenever any ICAO is missing or stale (> 600s).
    """
    raw_list = [dep_icao, arr_icao] + (list(extra_icaos) if extra_icaos else [])
    unique_icaos = []
    for x in raw_list:
        ic = str(x or "").strip().upper()
        if len(ic) in (3, 4) and ic not in unique_icaos:
            unique_icaos.append(ic)
    if not unique_icaos:
        return

    now = time.time()
    need_lookup = []
    with _METAR_CACHE_LOCK:
        for ic in unique_icaos:
            ent = _metar_cache.get(ic)
            if ent is not None:
                ttl = _METAR_MISS_RETRY_SEC if ent.get("no_report") else _METAR_CACHE_TTL_SEC
                if (now - float(ent.get("fetched_ts") or 0.0)) < ttl:
                    continue
            if ic not in _METAR_INFLIGHT:
                need_lookup.append(ic)

    if not need_lookup:
        return

    # Instant 0ms cross-check against dispatch_engine's already-loaded memory cache (never cold-import on hot path!)
    still_need = []
    try:
        import sys as _sys
        _de = _sys.modules.get("dispatch_engine")
        if _de is not None and hasattr(_de, "get_cached_or_fetch_weather_batch"):
            de_cached = _de.get_cached_or_fetch_weather_batch(need_lookup, force_refresh=False, network_fetch=False) or {}
        else:
            de_cached = {}
    except Exception:
        de_cached = {}

    for ic in need_lookup:
        wx_hit = de_cached.get(ic)
        if isinstance(wx_hit, dict) and wx_hit.get("raw_metar"):
            ts_hit = float(wx_hit.get("fetched_at") or now)
            if (now - ts_hit) < _METAR_CACHE_TTL_SEC:
                seed_metar_cache(ic, str(wx_hit["raw_metar"]), noaa_meta=wx_hit, fetched_ts=ts_hit)
                continue
        still_need.append(ic)

    if not still_need:
        return

    to_spawn = []
    with _METAR_CACHE_LOCK:
        for ic in still_need:
            if ic not in _METAR_INFLIGHT:
                _METAR_INFLIGHT.add(ic)
                to_spawn.append(ic)

    if to_spawn:
        threading.Thread(
            target=_fetch_metars_background_worker,
            args=(to_spawn,),
            daemon=True,
            name="SceneryX-MetarBgFetch",
        ).start()


def _get_cached_metar_view(icao: str) -> Tuple[str, Optional[Dict[str, str]]]:
    """Returns `(raw_metar_str, wx_pill_dict_or_None)` immediately without blocking."""
    ic = str(icao or "").strip().upper()
    if len(ic) not in (3, 4):
        return "", None
    with _METAR_CACHE_LOCK:
        ent = _metar_cache.get(ic)
        inflight = ic in _METAR_INFLIGHT
    if isinstance(ent, dict):
        if ent.get("no_report"):
            return ("METAR PENDING..." if inflight else "NO METAR AVAILABLE"), None
        raw_s = str(ent.get("raw") or "").strip()
        p_txt = str(ent.get("pill_text") or "").strip()
        p_tone = str(ent.get("pill_tone") or "vfr").strip().lower()
        if raw_s and p_txt:
            return raw_s, {"text": p_txt, "tone": p_tone}
        if raw_s:
            return raw_s, None
    return ("METAR PENDING..." if inflight else "NO METAR AVAILABLE"), None


def _merge_wx_pill_into_pills_list(
    existing_pills: Optional[list],
    wx_pill: Optional[Dict[str, str]],
    raw_metar: str,
    side_tag: str,
    icao: str,
) -> list:
    """Places the authoritative live `wx_pill` FIRST inside `dep_pills`/`arr_pills`, preserving solar & Cat B/C pills."""
    non_wx = [
        dict(p) for p in (existing_pills or [])
        if isinstance(p, dict) and str(p.get("kind") or "").lower() != "metar"
    ]
    if isinstance(wx_pill, dict) and wx_pill.get("text"):
        metar_pill = {
            "kind": "metar",
            "side": side_tag,
            "icao": str(icao or "").upper(),
            "label": str(wx_pill["text"]),
            "tone": str(wx_pill.get("tone") or "vfr"),
            "raw": str(raw_metar or ""),
            "tooltip": f"METAR {raw_metar}" if raw_metar else f"{icao} {wx_pill['text']}",
        }
        return [metar_pill] + non_wx
    return non_wx


def build_telemetry_metar_enrichment(
    rot_snap: Optional[Dict[str, Any]],
    base_dep_pills: Optional[list] = None,
    base_arr_pills: Optional[list] = None,
) -> Dict[str, Any]:
    """
    Guarantees live server-side METAR fields on /api/telemetry without blocking:
      - Triggers background fetch for active leg + all rotation ICAOs if missing/stale (> 600s).
      - Returns top-level dep_metar_raw, arr_metar_raw, dep_wx_pill, arr_wx_pill, dep_pills, arr_pills,
        and enriches every leg in `rot_snap["legs"]` for multi-leg cockpit inspection.
    """
    if not isinstance(rot_snap, dict) or not rot_snap.get("has_rotation") or not rot_snap.get("legs"):
        return {
            "dep_metar_raw": "",
            "arr_metar_raw": "",
            "dep_wx_pill": None,
            "arr_wx_pill": None,
            "dep_pills": list(base_dep_pills or []),
            "arr_pills": list(base_arr_pills or []),
        }

    legs = rot_snap.get("legs") or []
    act_idx = int(rot_snap.get("active_flight_leg_index", rot_snap.get("focused_leg_index", 0)) or 0)
    act_idx = max(0, min(len(legs) - 1, act_idx))
    act_lg = legs[act_idx]

    # Seed from any leg-attached weather objects immediately (0ms)
    all_icaos = []
    for lg in legs:
        if not isinstance(lg, dict):
            continue
        d_ic = str(lg.get("dep_icao") or "").strip().upper()
        a_ic = str(lg.get("arr_icao") or "").strip().upper()
        if d_ic:
            if d_ic not in all_icaos:
                all_icaos.append(d_ic)
            if isinstance(lg.get("dep_weather"), dict):
                _seed_metar_cache_from_dispatch_weather_dict(d_ic, lg["dep_weather"])
        if a_ic:
            if a_ic not in all_icaos:
                all_icaos.append(a_ic)
            if isinstance(lg.get("weather"), dict):
                _seed_metar_cache_from_dispatch_weather_dict(a_ic, lg["weather"])

    act_dep_ic = str(act_lg.get("dep_icao") or "").strip().upper()
    act_arr_ic = str(act_lg.get("arr_icao") or "").strip().upper()
    _ensure_leg_metars_cached(act_dep_ic, act_arr_ic, extra_icaos=all_icaos)

    # Enrich EVERY leg in rot_snap["legs"] so inspecting Leg 2/3/4 in cockpit shows live METARs too
    for idx, lg in enumerate(legs):
        if not isinstance(lg, dict):
            continue
        d_ic = str(lg.get("dep_icao") or "").strip().upper()
        a_ic = str(lg.get("arr_icao") or "").strip().upper()
        d_raw, d_pill = _get_cached_metar_view(d_ic)
        a_raw, a_pill = _get_cached_metar_view(a_ic)
        lg["dep_metar_raw"] = d_raw
        lg["arr_metar_raw"] = a_raw
        lg["dep_wx_pill"] = d_pill
        lg["arr_wx_pill"] = a_pill
        if idx == act_idx:
            lg["dep_pills"] = _merge_wx_pill_into_pills_list(base_dep_pills, d_pill, d_raw, "dep", d_ic)
            lg["arr_pills"] = _merge_wx_pill_into_pills_list(base_arr_pills, a_pill, a_raw, "arr", a_ic)
        else:
            lg["dep_pills"] = _merge_wx_pill_into_pills_list(lg.get("dep_pills"), d_pill, d_raw, "dep", d_ic)
            lg["arr_pills"] = _merge_wx_pill_into_pills_list(lg.get("arr_pills"), a_pill, a_raw, "arr", a_ic)

    dep_raw, dep_wx_pill = _get_cached_metar_view(act_dep_ic)
    arr_raw, arr_wx_pill = _get_cached_metar_view(act_arr_ic)
    merged_dep_pills = _merge_wx_pill_into_pills_list(base_dep_pills, dep_wx_pill, dep_raw, "dep", act_dep_ic)
    merged_arr_pills = _merge_wx_pill_into_pills_list(base_arr_pills, arr_wx_pill, arr_raw, "arr", act_arr_ic)

    return {
        "dep_metar_raw": dep_raw,
        "arr_metar_raw": arr_raw,
        "dep_wx_pill": dep_wx_pill,
        "arr_wx_pill": arr_wx_pill,
        "dep_pills": merged_dep_pills,
        "arr_pills": merged_arr_pills,
    }


SERVER_PORT = 8383
_server_instance: Optional[HTTPServer] = None
_server_instance_v6: Optional[HTTPServer] = None
_server_thread_v6: Optional[threading.Thread] = None
_server_thread: Optional[threading.Thread] = None
_telemetry_poller_thread: Optional[threading.Thread] = None
_telemetry_poller_stop = threading.Event()
_CACHED_PANEL_TELEMETRY: Dict[str, Any] = {}
_CACHED_LOD_STATUS: Dict[str, Any] = {}
_CACHED_ACTIVE_HIGHLIGHTS: Dict[str, Dict[str, str]] = {}
_CACHED_ROLLING_CACHE_GB: Optional[float] = None
_LAST_MANUAL_LOD: Dict[str, float] = {}
_CURRENT_LANGUAGE: str = "en"
_DISPATCH_ROTATION_LOCK = threading.RLock()
_DISPATCH_BG_OFP_HANDLER = None
_LATEST_SIMBRIEF_OFP_BRIEFING: Optional[Dict[str, Any]] = None
_DISPATCH_ROTATION_STATE: Dict[str, Any] = {
    "has_rotation": False,
    "rotation_id": "",
    "was_surprise_me": False,
    "last_logbook_event_ts": 0.0,
    "total_legs": 0,
    "focused_leg_index": 0,
    "active_ofp_leg_index": -1,
    "active_flight_leg_index": 0,
    "dispatched_legs": [],
    "aircraft_id": "",
    "aircraft_name": "",
    "aircraft_category": "",
    "icao_type": "",
    "basetype": "",
    "simbrief_type": "",
    "livery_registration": "",
    "livery_selcal": "",
    "time_mode": "REAL",
    "custom_hhmm": "",
    "turnaround_min": DEFAULT_TURNAROUND_MIN,
    "schedule_anchored": False,
    "sim_clock_pending": False,
    "anchored_source": "REAL",
    "anchored_base_utc_min": None,
    "anchored_date_str": "",
    "total_block_min": 0,
    "total_turnaround_min": 0,
    "total_rotation_min": 0,
    "total_rotation_str": "",
    "legs": [],
    "oooi_by_leg": {},
    "foqa_by_leg": {},
    "foqa_result_by_leg": {},
    "points_result_by_leg": {},
    "foqa_debrief_by_leg": {},
    "duty_summary": None,
    "last_completed_foqa": None,
    "last_completed_foqa_result": None,
    "last_completed_leg_debrief": None,
    "turnaround_started_zulu_min": None,
    "turnaround_for_leg_index": -1,
    "turnaround_last_zulu_min": None,
    "inter_leg_clock_rebalance_armed": False,
    "ready_now_snapped_leg_index": -1,
    "on_break": False,
    "break_started_ts": None,
    "pause_mode": "",
    "pause_context": "",
    "paused_at_epoch": None,
    "paused_prep_remaining_min": None,
    "post_resume_grace_until_ts": None,
    "post_resume_zulu_anchor_sec": None,
    "post_resume_wall_elapsed_sec": 0.0,
    "post_resume_was_airborne": False,
    "total_paused_sec": 0.0,
    "last_native_pause_accum_sec": None,
    "native_pause_pending_sec": 0.0,
    "active_prep_remaining_min": None,
    "restored_from_disk": False,
    "desktop_rotation_blob": None,
    "schedule_revision": 0,
    "simconnect_connected": False,
    "sim_zulu_minutes": None,
    "sim_zulu_hhmm": None,
    "sim_zulu_date_str": "",
    "clock_mismatch": {
        "has_mismatch": False,
        "severity": "none",
        "code": "",
        "diff_min": 0,
        "message": "",
        "can_sync_to_sim": False,
        "can_set_sim_clock": False,
    },
    "live_punctuality": {},
    "active_ofp": None,
    "ofp_by_leg": {},
    "leg_overrides": {},
    "generation_status": "idle",
    "generating_leg_index": -1,
    "generation_message": "",
    "last_generated_ts": 0.0,
    "efb_reimport_notice": None,
    "active_sim_rate": 1,
    "end_of_leg_fuel_kg": None,
    "saved_fuel_kg": None,
    "fuel_restore_pending": False,
    "fuel_restored_status": "",
    "fuel_restore_injected_ts": None,
    "fuel_restore_target_kg": None,
}

# =========================================================
# ACTIVE ROTATION ATOMIC DISK PERSISTENCE (active_rotation.json)
# =========================================================
_ACTIVE_ROTATION_PERSIST_KEYS = (
    "has_rotation", "rotation_id", "was_surprise_me", "total_legs",
    "focused_leg_index", "active_ofp_leg_index", "active_flight_leg_index",
    "dispatched_legs", "aircraft_id", "aircraft_name", "aircraft_category",
    "icao_type", "basetype", "simbrief_type", "livery_registration", "livery_selcal",
    "time_mode", "custom_hhmm", "turnaround_min", "schedule_anchored",
    "sim_clock_pending", "anchored_source", "anchored_base_utc_min", "anchored_date_str",
    "total_block_min", "total_turnaround_min", "total_rotation_min", "total_rotation_str",
    "legs", "oooi_by_leg", "foqa_by_leg", "foqa_result_by_leg", "points_result_by_leg", "foqa_debrief_by_leg", "duty_summary",
    "last_completed_foqa_result", "last_completed_leg_debrief", "turnaround_started_zulu_min", "turnaround_for_leg_index",
    "turnaround_last_zulu_min", "inter_leg_clock_rebalance_armed",
    "ready_now_snapped_leg_index", "on_break", "break_started_ts",
    "pause_mode", "pause_context", "paused_at_epoch", "paused_prep_remaining_min", "total_paused_sec",
    "end_of_leg_fuel_kg", "saved_fuel_kg",
    "restored_from_disk",
    "schedule_revision", "active_ofp", "ofp_by_leg", "leg_overrides", "desktop_rotation_blob",
    "ofp_std_set_aside_keys",
)


def _get_active_rotation_path(path_override: Optional[str] = None, state: Optional[Dict[str, Any]] = None) -> str:
    if path_override:
        return str(path_override)
    if isinstance(state, dict) and state.get("_test_active_rotation_path"):
        return str(state.get("_test_active_rotation_path"))
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, "SceneryX", "active_rotation.json")


def _get_saved_rotation_hold_path(path_override: Optional[str] = None, state: Optional[Dict[str, Any]] = None) -> str:
    if path_override:
        return str(path_override)
    if isinstance(state, dict) and state.get("_test_saved_hold_path"):
        return str(state.get("_test_saved_hold_path"))
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, "SceneryX", "saved_rotation_hold.json")


def _delete_saved_rotation_hold_file(path_override: Optional[str] = None, state: Optional[Dict[str, Any]] = None) -> bool:
    target = _get_saved_rotation_hold_path(path_override=path_override, state=state)
    try:
        if os.path.exists(target):
            os.remove(target)
            return True
    except Exception as e:
        print(f"[HoldSnapshot] Delete warning: {e}")
    return False


# =========================================================
# MINI-BATCH 15Q: UNCONDITIONAL ATOMIC DISPATCH SELECTION PERSISTENCE
# (%APPDATA%\SceneryX\last_dispatch_selection.json)
# =========================================================
_LAST_DISPATCH_PERSIST_LOCK = threading.RLock()


def _get_last_dispatch_selection_path(path_override: Optional[str] = None, state: Optional[Dict[str, Any]] = None) -> str:
    if path_override:
        return str(path_override)
    if isinstance(state, dict) and state.get("_test_last_dispatch_path"):
        return str(state.get("_test_last_dispatch_path"))
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, "SceneryX", "last_dispatch_selection.json")


def save_last_dispatch_selection(
    payload: Optional[Dict[str, Any]],
    path_override: Optional[str] = None,
    sync_runtime: bool = False,
) -> Dict[str, Any]:
    """
    Atomically persists the user's current DISPATCH rotation selection (1..4 legs, with or without SimBrief OFP)
    to %APPDATA%\\SceneryX\\last_dispatch_selection.json via temp-file + os.replace so fast exit never corrupts it.
    """
    if not isinstance(payload, dict):
        return {"status": "error", "message": "Invalid persistence payload."}
    rot_obj = payload.get("rotation") if isinstance(payload.get("rotation"), dict) else payload
    legs = rot_obj.get("legs") if isinstance(rot_obj, dict) else None
    if not isinstance(legs, list) or len(legs) == 0:
        return {"status": "empty", "saved": False}

    target = _get_last_dispatch_selection_path(path_override=path_override, state=_DISPATCH_ROTATION_STATE)
    record = dict(payload)
    record["has_selection"] = True
    record["schema_version"] = "15Q"
    record["saved_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    with _LAST_DISPATCH_PERSIST_LOCK:
        try:
            parent = os.path.dirname(target)
            if parent:
                os.makedirs(parent, exist_ok=True)
            tmp_path = f"{target}.tmp.{os.getpid()}"
            with open(tmp_path, "w", encoding="utf-8") as fh:
                json.dump(record, fh, ensure_ascii=False)
                fh.flush()
                try:
                    os.fsync(fh.fileno())
                except Exception:
                    pass
            os.replace(tmp_path, target)
        except Exception as e:
            print(f"[DispatchPersist] Atomic save error: {e}")
            return {"status": "error", "saved": False, "message": str(e)}

    if sync_runtime:
        bridge_snap = record.get("remote_bridge_snapshot")
        if isinstance(bridge_snap, dict) and bridge_snap.get("has_rotation") and bridge_snap.get("legs"):
            try:
                update_dispatch_rotation_state(bridge_snap)
            except Exception as se:
                print(f"[DispatchPersist] Runtime telemetry sync notice: {se}")

    return {"status": "ok", "saved": True, "path": target, "legs_count": len(legs)}


def load_last_dispatch_selection(path_override: Optional[str] = None) -> Dict[str, Any]:
    """Reads %APPDATA%\\SceneryX\\last_dispatch_selection.json cleanly if present and non-empty."""
    target = _get_last_dispatch_selection_path(path_override=path_override, state=_DISPATCH_ROTATION_STATE)
    with _LAST_DISPATCH_PERSIST_LOCK:
        if not os.path.isfile(target):
            return {"status": "ok", "has_selection": False, "selection": None}
        try:
            with open(target, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception as e:
            print(f"[DispatchPersist] Load warning: {e}")
            return {"status": "ok", "has_selection": False, "selection": None}
    if not isinstance(data, dict):
        return {"status": "ok", "has_selection": False, "selection": None}
    rot_obj = data.get("rotation") if isinstance(data.get("rotation"), dict) else data
    legs = rot_obj.get("legs") if isinstance(rot_obj, dict) else None
    if not isinstance(legs, list) or len(legs) == 0:
        return {"status": "ok", "has_selection": False, "selection": None}
    return {"status": "ok", "has_selection": True, "selection": data}


def delete_last_dispatch_selection(path_override: Optional[str] = None) -> Dict[str, Any]:
    """Deletes last_dispatch_selection.json on explicit user CLEAR / DISCARD."""
    target = _get_last_dispatch_selection_path(path_override=path_override, state=_DISPATCH_ROTATION_STATE)
    deleted = False
    with _LAST_DISPATCH_PERSIST_LOCK:
        try:
            if os.path.exists(target):
                os.remove(target)
                deleted = True
        except Exception as e:
            print(f"[DispatchPersist] Delete warning: {e}")
            return {"status": "error", "deleted": False, "message": str(e)}
    return {"status": "ok", "deleted": deleted}


def _build_bridge_payload_from_persisted_selection(sel: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Extracts or synthesizes a valid update_dispatch_rotation_state payload from last_dispatch_selection.json."""
    if not isinstance(sel, dict):
        return None
    snap = sel.get("remote_bridge_snapshot")
    if isinstance(snap, dict) and snap.get("has_rotation") and isinstance(snap.get("legs"), list) and len(snap["legs"]) > 0:
        out = dict(snap)
        if sel.get("selectedViewLegIndex") is not None:
            try:
                out["focused_leg_index"] = int(sel["selectedViewLegIndex"])
            except Exception:
                pass
        return out
    rot = sel.get("rotation") if isinstance(sel.get("rotation"), dict) else sel
    legs = rot.get("legs") if isinstance(rot, dict) else None
    if not isinstance(legs, list) or not legs:
        return None
    ofp_by_leg = dict(rot.get("_ofpBriefingByLeg") or {}) if isinstance(rot.get("_ofpBriefingByLeg"), dict) else {}
    for idx, lg in enumerate(legs):
        if isinstance(lg, dict) and isinstance(lg.get("navlog"), list) and len(lg["navlog"]) >= 2:
            cur_ob = dict(ofp_by_leg.get(str(idx)) or {})
            if not cur_ob.get("navlog_waypoints"):
                cur_ob["navlog_waypoints"] = list(lg["navlog"])
                cur_ob.setdefault("orig_icao", str(lg.get("dep_icao") or "").upper())
                cur_ob.setdefault("dest_icao", str(lg.get("arr_icao") or "").upper())
                ofp_by_leg[str(idx)] = cur_ob
    return {
        "has_rotation": True,
        "rotation_id": str(rot.get("_rotationId") or rot.get("rotation_id") or f"rot_restored_{int(time.time())}"),
        "was_surprise_me": bool(rot.get("_wasSurpriseMe", False)),
        "total_legs": len(legs),
        "focused_leg_index": int(sel.get("selectedViewLegIndex") or 0),
        "active_ofp_leg_index": int(rot.get("activeSimBriefLegIdx") if rot.get("activeSimBriefLegIdx") is not None else -1),
        "dispatched_legs": list(rot.get("simbriefDispatchedLegs") or []),
        "aircraft_id": str(rot.get("aircraft_id") or ""),
        "aircraft_name": str(rot.get("aircraft_name") or rot.get("icao_type") or "Aircraft"),
        "aircraft_category": str(rot.get("aircraft_category") or ""),
        "airline_icao": str(rot.get("airline_icao") or (legs[0].get("airline_icao") if legs else "") or "").upper(),
        "airline_iata": str(rot.get("airline_iata") or (legs[0].get("airline_iata") if legs else "") or "").upper(),
        "airline_name": str(rot.get("airline_name") or (legs[0].get("airline_name") if legs else "") or ""),
        "icao_type": str(rot.get("icao_type") or "A320").upper(),
        "basetype": str(rot.get("basetype") or rot.get("icao_type") or "A320").upper(),
        "simbrief_type": str(rot.get("simbrief_type") or ""),
        "livery_registration": str(rot.get("livery_registration") or rot.get("registration") or ""),
        "livery_selcal": str(rot.get("livery_selcal") or ""),
        "time_mode": str(sel.get("timeMode") or rot.get("time_mode") or "REAL").upper(),
        "custom_hhmm": str(sel.get("customHhmm") or ""),
        "turnaround_min": int(rot.get("turnaround_min") or DEFAULT_TURNAROUND_MIN),
        "ofp_by_leg": ofp_by_leg,
        "desktop_rotation_blob": dict(rot),
        "legs": [dict(lg) for lg in legs if isinstance(lg, dict)],
    }


def restore_last_dispatch_selection_on_startup(
    path_override: Optional[str] = None,
    hold_path_override: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Restores last_dispatch_selection.json into live _DISPATCH_ROTATION_STATE on app startup so
    /api/telemetry (and SceneryX_Remote in MSFS) immediately reflects the persisted rotation.
    Respects saved_rotation_hold.json priority if an active mid-duty Save & End Duty hold exists.
    """
    try:
        hold_info = load_saved_rotation_hold(path_override=hold_path_override)
        if hold_info.get("has_saved_hold"):
            return {"status": "ok", "restored": False, "reason": "saved_hold_active"}
    except Exception:
        pass

    with _DISPATCH_ROTATION_LOCK:
        if _DISPATCH_ROTATION_STATE.get("has_rotation") and _DISPATCH_ROTATION_STATE.get("legs"):
            return {"status": "ok", "restored": False, "reason": "already_active"}

    loaded = load_last_dispatch_selection(path_override=path_override)
    if not loaded.get("has_selection") or not isinstance(loaded.get("selection"), dict):
        return {"status": "ok", "restored": False, "reason": "no_selection"}

    bridge_payload = _build_bridge_payload_from_persisted_selection(loaded["selection"])
    if not bridge_payload:
        return {"status": "ok", "restored": False, "reason": "invalid_payload"}

    update_dispatch_rotation_state(bridge_payload)
    return {
        "status": "ok",
        "restored": True,
        "legs_count": len(bridge_payload.get("legs") or []),
        "rotation_id": bridge_payload.get("rotation_id", ""),
    }


def _capture_ground_aircraft_snapshot_unlocked(
    state: Dict[str, Any],
    sim_telem: Optional[Dict[str, Any]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Captures rich SimConnect ground/aircraft snapshot (TITLE, ATC ID, stand airport, lat/lon/hdg, fuel, gross weight)."""
    telem = sim_telem if isinstance(sim_telem, dict) else _get_live_simconnect_data()
    legs = state.get("legs") or []
    act_idx = max(0, min(len(legs) - 1, int(state.get("active_flight_leg_index", 0) or 0))) if legs else 0
    first_un = _first_uncompleted_leg_index_unlocked(state) if legs else 0
    if legs and _is_leg_completed_unlocked(state, act_idx) and not _is_leg_completed_unlocked(state, first_un):
        act_idx = first_un
    act_lg = legs[act_idx] if legs and act_idx < len(legs) else {}

    lat_val = None
    lon_val = None
    try:
        if telem.get("lat") is not None and telem.get("lon") is not None:
            la = float(telem["lat"])
            lo = float(telem["lon"])
            if abs(la) > 0.001 or abs(lo) > 0.001:
                lat_val = round(la, 6)
                lon_val = round(lo, 6)
    except Exception:
        lat_val, lon_val = None, None

    stand_airport = str(act_lg.get("dep_icao") or "").strip().upper()
    if lat_val is not None and lon_val is not None:
        try:
            import logbook_db
            near = logbook_db.find_nearest_airport(lat_val, lon_val, max_nm=8.0)
            if isinstance(near, dict) and near.get("icao"):
                stand_airport = str(near["icao"]).strip().upper()
        except Exception:
            pass

    hdg_val = None
    for hk in ("heading_true_deg", "heading_true"):
        if telem.get(hk) is not None:
            try:
                hdg_val = round(float(telem[hk]) % 360.0, 1)
                break
            except Exception:
                pass

    fuel_kg = None
    if telem.get("fuel_total_kg") is not None:
        try:
            fk = float(telem["fuel_total_kg"])
            if fk >= 0.0:
                fuel_kg = int(round(fk))
        except Exception:
            pass
    if fuel_kg is None:
        for _fb_k in ("end_of_leg_fuel_kg", "saved_fuel_kg"):
            _fb_v = state.get(_fb_k)
            if _fb_v is not None:
                try:
                    _fb_f = float(_fb_v)
                    if _fb_f > 0.0:
                        fuel_kg = int(round(_fb_f))
                        break
                except Exception:
                    pass

    gw_kg = None
    if telem.get("gross_weight_kg") is not None:
        try:
            gw = float(telem["gross_weight_kg"])
            if gw > 0.0:
                gw_kg = int(round(gw))
        except Exception:
            pass

    now_dt = now_utc if isinstance(now_utc, datetime) else datetime.now(timezone.utc)
    return {
        "aircraft_title": str(telem.get("aircraft") or state.get("aircraft_name") or "").strip(),
        "atc_id": str(telem.get("atc_id") or state.get("livery_registration") or "").strip(),
        "icao_stand_airport": stand_airport,
        "lat": lat_val,
        "lon": lon_val,
        "heading_true": hdg_val,
        "on_ground": bool(telem.get("on_ground")) if telem.get("on_ground") is not None else None,
        "total_fuel_kg": fuel_kg,
        "saved_fuel_kg": fuel_kg,
        "gross_weight_kg": gw_kg,
        "simconnect_captured": bool(telem.get("connected") and lat_val is not None),
        "saved_at_utc": now_dt.isoformat(),
    }


def _build_hold_summary_dict(payload: Dict[str, Any]) -> Dict[str, Any]:
    legs = payload.get("legs") or []
    total = len(legs)
    completed = int(payload.get("completed_legs") or 0)
    act_idx = max(0, min(total - 1, int(payload.get("active_leg_index", payload.get("active_flight_leg_index", 0)) or 0))) if total else 0
    act_lg = legs[act_idx] if total and act_idx < total else {}
    ac_snap = payload.get("aircraft_snapshot") if isinstance(payload.get("aircraft_snapshot"), dict) else {}
    chain_icaos = ([str(legs[0].get("dep_icao") or "").upper()] + [str(x.get("arr_icao") or "").upper() for x in legs]) if total else []
    al_name = str(act_lg.get("airline_name") or payload.get("airline_name") or "").strip()
    callsign = str(act_lg.get("callsign") or "").strip()
    if not callsign:
        al_ic = str(act_lg.get("airline_icao") or payload.get("airline_icao") or "").strip().upper()
        fnum = str(act_lg.get("flight_number") or "").strip()
        callsign = f"{al_ic} {fnum}".strip()
    return {
        "rotation_id": str(payload.get("rotation_id") or ""),
        "airline_name": al_name,
        "airline_icao": str(act_lg.get("airline_icao") or payload.get("airline_icao") or "").strip().upper(),
        "callsign": callsign,
        "active_leg_index": act_idx,
        "active_leg_number": act_idx + 1,
        "completed_legs": completed,
        "total_legs": total,
        "dep_icao": str(act_lg.get("dep_icao") or "").strip().upper(),
        "arr_icao": str(act_lg.get("arr_icao") or "").strip().upper(),
        "route_chain": " -> ".join(c for c in chain_icaos if c),
        "aircraft_id": str(payload.get("aircraft_id") or ""),
        "aircraft_name": str(payload.get("aircraft_name") or ac_snap.get("aircraft_title") or ""),
        "aircraft_title": str(ac_snap.get("aircraft_title") or payload.get("aircraft_name") or ""),
        "icao_type": str(payload.get("icao_type") or ""),
        "livery_registration": str(payload.get("livery_registration") or ac_snap.get("atc_id") or ""),
        "icao_stand_airport": str(ac_snap.get("icao_stand_airport") or act_lg.get("dep_icao") or "").strip().upper(),
        "total_fuel_kg": (
            payload.get("saved_fuel_kg")
            if payload.get("saved_fuel_kg") is not None
            else (
                ac_snap.get("saved_fuel_kg")
                if ac_snap.get("saved_fuel_kg") is not None
                else (
                    ac_snap.get("total_fuel_kg")
                    if ac_snap.get("total_fuel_kg") is not None
                    else payload.get("end_of_leg_fuel_kg")
                )
            )
        ),
        "saved_fuel_kg": (
            payload.get("saved_fuel_kg")
            if payload.get("saved_fuel_kg") is not None
            else (
                ac_snap.get("saved_fuel_kg")
                if ac_snap.get("saved_fuel_kg") is not None
                else (
                    ac_snap.get("total_fuel_kg")
                    if ac_snap.get("total_fuel_kg") is not None
                    else payload.get("end_of_leg_fuel_kg")
                )
            )
        ),
        "gross_weight_kg": ac_snap.get("gross_weight_kg"),
        "saved_at_utc": str(payload.get("saved_at_utc") or ac_snap.get("saved_at_utc") or ""),
        "aircraft_snapshot": ac_snap,
    }


def _evaluate_saved_stand_reposition_hint_unlocked(
    state: Dict[str, Any],
    sim_telem: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Returns optional 1-click ground stand reposition hint if parked at saved airport > 60m away."""
    hint = state.get("saved_stand_hint")
    if not isinstance(hint, dict) or hint.get("lat") is None or hint.get("lon") is None:
        return {"available": False}
    telem = sim_telem if isinstance(sim_telem, dict) else _get_live_simconnect_data()
    if not telem.get("connected") or telem.get("on_ground") is not True:
        return {"available": False}
    if float(telem.get("ground_speed_kts") or 0.0) >= 2.0:
        return {"available": False}
    cur_lat = telem.get("lat")
    cur_lon = telem.get("lon")
    if cur_lat is None or cur_lon is None:
        return {"available": False}
    try:
        dist_nm = _haversine_nm(float(cur_lat), float(cur_lon), float(hint["lat"]), float(hint["lon"]))
        dist_m = round(dist_nm * 1852.0, 1)
    except Exception:
        return {"available": False}
    # Same airport (< 5 NM) and > 60m away from saved stand coordinates
    if 60.0 < dist_m < 9260.0:
        return {
            "available": True,
            "icao_stand_airport": str(hint.get("icao_stand_airport") or "").upper(),
            "distance_m": int(round(dist_m)),
            "lat": float(hint["lat"]),
            "lon": float(hint["lon"]),
            "heading_true": hint.get("heading_true"),
        }
    return {"available": False, "distance_m": int(round(dist_m))}


def save_rotation_hold_snapshot(
    sim_telem: Optional[Dict[str, Any]] = None,
    now_utc: Optional[datetime] = None,
    path_override: Optional[str] = None,
    isolation_state: Optional[Dict[str, Any]] = None,
    reason: str = "hold",
) -> Dict[str, Any]:
    """
    Atomically persists full rotation + completed leg FOQA/points + SimConnect ground aircraft snapshot
    to %APPDATA%\\SceneryX\\saved_rotation_hold.json.
    """
    with _DISPATCH_ROTATION_LOCK:
        legs = _DISPATCH_ROTATION_STATE.get("legs") or []
        if not _DISPATCH_ROTATION_STATE.get("has_rotation") or not legs:
            return {"status": "error", "message": "No active rotation to save."}
        completed = _count_completed_legs_unlocked(_DISPATCH_ROTATION_STATE)
        if completed >= len(legs):
            return {"status": "error", "message": "Rotation already completed."}

        act_idx = _first_uncompleted_leg_index_unlocked(_DISPATCH_ROTATION_STATE)
        _DISPATCH_ROTATION_STATE["active_flight_leg_index"] = act_idx
        _DISPATCH_ROTATION_STATE["on_break"] = True
        if not _DISPATCH_ROTATION_STATE.get("break_started_ts"):
            _DISPATCH_ROTATION_STATE["break_started_ts"] = time.time()

        ac_snap = _capture_ground_aircraft_snapshot_unlocked(_DISPATCH_ROTATION_STATE, sim_telem=sim_telem, now_utc=now_utc)
        now_dt = now_utc if isinstance(now_utc, datetime) else datetime.now(timezone.utc)
        saved_fk_val = ac_snap.get("saved_fuel_kg") if ac_snap.get("saved_fuel_kg") is not None else ac_snap.get("total_fuel_kg")
        if saved_fk_val is not None:
            _DISPATCH_ROTATION_STATE["saved_fuel_kg"] = int(round(float(saved_fk_val)))

        payload: Dict[str, Any] = {
            "schema_version": 2,
            "saved_at_utc": now_dt.isoformat(),
            "reason": str(reason or "hold"),
            "active_leg_index": act_idx,
            "completed_legs": completed,
            "total_legs": len(legs),
            "saved_fuel_kg": int(round(float(saved_fk_val))) if saved_fk_val is not None else None,
            "aircraft_snapshot": ac_snap,
            "scenery_isolation_state": dict(isolation_state) if isinstance(isolation_state, dict) else _DISPATCH_ROTATION_STATE.get("scenery_isolation_state"),
        }
        for k in _ACTIVE_ROTATION_PERSIST_KEYS:
            if k in _DISPATCH_ROTATION_STATE:
                payload[k] = _DISPATCH_ROTATION_STATE[k]
        payload["has_rotation"] = True
        payload["on_break"] = True

        target = _get_saved_rotation_hold_path(path_override=path_override, state=_DISPATCH_ROTATION_STATE)
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            tmp_path = f"{target}.{os.getpid()}.{int(time.time() * 1000)}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
                f.flush()
                try:
                    os.fsync(f.fileno())
                except Exception:
                    pass
            os.replace(tmp_path, target)
        except Exception as e:
            return {"status": "error", "message": f"Failed to write hold snapshot: {e}"}

        _DISPATCH_ROTATION_STATE["saved_stand_hint"] = dict(ac_snap)
        if isinstance(isolation_state, dict):
            _DISPATCH_ROTATION_STATE["scenery_isolation_state"] = dict(isolation_state)
        summary = _build_hold_summary_dict(payload)
    return {
        "status": "ok",
        "saved_path": target,
        "summary": summary,
        "aircraft_snapshot": ac_snap,
    }


def load_saved_rotation_hold(
    path_override: Optional[str] = None,
    db_path_override: Optional[str] = None,
) -> Dict[str, Any]:
    """Reads %APPDATA%\\SceneryX\\saved_rotation_hold.json (if present and uncompleted) for startup Resume modal."""
    target = _get_saved_rotation_hold_path(path_override=path_override, state=_DISPATCH_ROTATION_STATE)
    if not os.path.exists(target):
        return {"has_saved_hold": False, "saved_hold": None, "summary": None}
    try:
        with open(target, "r", encoding="utf-8") as f:
            saved = json.load(f)
    except Exception as e:
        print(f"[HoldSnapshot] Corrupt hold snapshot purged: {e}")
        _delete_saved_rotation_hold_file(path_override=path_override, state=_DISPATCH_ROTATION_STATE)
        return {"has_saved_hold": False, "saved_hold": None, "summary": None}

    if not isinstance(saved, dict) or not saved.get("has_rotation") or not isinstance(saved.get("legs"), list) or not saved.get("legs"):
        _delete_saved_rotation_hold_file(path_override=path_override, state=_DISPATCH_ROTATION_STATE)
        return {"has_saved_hold": False, "saved_hold": None, "summary": None}

    _hydrate_completed_legs_from_logbook_unlocked(saved, db_path=db_path_override)
    _sanitize_unfinished_oooi_after_crash_unlocked(saved, reason="load_saved_hold")
    total = len(saved["legs"])
    completed = _count_completed_legs_unlocked(saved)
    if completed >= total:
        _delete_saved_rotation_hold_file(path_override=path_override, state=_DISPATCH_ROTATION_STATE)
        return {"has_saved_hold": False, "saved_hold": None, "summary": None}

    saved["completed_legs"] = completed
    saved["total_legs"] = total
    saved["active_leg_index"] = _first_uncompleted_leg_index_unlocked(saved)
    return {
        "has_saved_hold": True,
        "saved_hold": saved,
        "summary": _build_hold_summary_dict(saved),
    }


def get_active_uncompleted_rotation_summary(sim_telem: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Returns summary for native app-close (X) intercept modal whenever an uncompleted rotation is active."""
    with _DISPATCH_ROTATION_LOCK:
        legs = _DISPATCH_ROTATION_STATE.get("legs") or []
        if not _DISPATCH_ROTATION_STATE.get("has_rotation") or not legs:
            return {"has_active_rotation": False}
        total = len(legs)
        completed = _count_completed_legs_unlocked(_DISPATCH_ROTATION_STATE)
        if completed >= total:
            return {"has_active_rotation": False}
        act_idx = _first_uncompleted_leg_index_unlocked(_DISPATCH_ROTATION_STATE)
        ac_snap = _capture_ground_aircraft_snapshot_unlocked(_DISPATCH_ROTATION_STATE, sim_telem=sim_telem)
        tmp_payload = {
            **{k: _DISPATCH_ROTATION_STATE.get(k) for k in ("rotation_id", "airline_name", "airline_icao", "aircraft_id", "aircraft_name", "icao_type", "livery_registration", "legs", "end_of_leg_fuel_kg", "saved_fuel_kg")},
            "active_leg_index": act_idx,
            "completed_legs": completed,
            "total_legs": total,
            "aircraft_snapshot": ac_snap,
        }
        summary = _build_hold_summary_dict(tmp_payload)
        summary["has_active_rotation"] = True
        return summary


def resume_saved_rotation_hold(
    sim_telem: Optional[Dict[str, Any]] = None,
    now_utc: Optional[datetime] = None,
    lead_min: int = RESUME_LEAD_MIN,
    auto_regen_ofp: bool = True,
    path_override: Optional[str] = None,
    db_path_override: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Restores saved_rotation_hold.json (or resumes current on-break rotation), re-anchors active leg k
    to `utc_now + 30 min`, sets `effective_sta = effective_std + planned_block`, cascades subsequent legs,
    clears saved_rotation_hold.json, and optionally triggers automatic SimBrief OFP regeneration!
    """
    loaded_info = load_saved_rotation_hold(path_override=path_override, db_path_override=db_path_override)
    with _DISPATCH_ROTATION_LOCK:
        if loaded_info.get("has_saved_hold") and isinstance(loaded_info.get("saved_hold"), dict):
            saved = loaded_info["saved_hold"]
            _reset_rotation_state_unlocked()
            if path_override:
                _DISPATCH_ROTATION_STATE["_test_saved_hold_path"] = str(path_override)
            if db_path_override:
                _DISPATCH_ROTATION_STATE["_test_logbook_db_path"] = str(db_path_override)
            for k in _ACTIVE_ROTATION_PERSIST_KEYS:
                if k in saved:
                    _DISPATCH_ROTATION_STATE[k] = saved[k]
            _DISPATCH_ROTATION_STATE["has_rotation"] = True
            _DISPATCH_ROTATION_STATE["total_legs"] = len(saved.get("legs") or [])
            _DISPATCH_ROTATION_STATE["active_flight_leg_index"] = _first_uncompleted_leg_index_unlocked(_DISPATCH_ROTATION_STATE)
            _DISPATCH_ROTATION_STATE["focused_leg_index"] = _DISPATCH_ROTATION_STATE["active_flight_leg_index"]
            if isinstance(saved.get("aircraft_snapshot"), dict):
                _DISPATCH_ROTATION_STATE["saved_stand_hint"] = dict(saved["aircraft_snapshot"])
            if isinstance(saved.get("scenery_isolation_state"), dict):
                _DISPATCH_ROTATION_STATE["scenery_isolation_state"] = dict(saved["scenery_isolation_state"])
            _restored_fk = (
                saved.get("saved_fuel_kg")
                if saved.get("saved_fuel_kg") is not None
                else (
                    (saved.get("aircraft_snapshot") or {}).get("saved_fuel_kg")
                    if isinstance(saved.get("aircraft_snapshot"), dict) and (saved.get("aircraft_snapshot") or {}).get("saved_fuel_kg") is not None
                    else (
                        (saved.get("aircraft_snapshot") or {}).get("total_fuel_kg")
                        if isinstance(saved.get("aircraft_snapshot"), dict)
                        else saved.get("end_of_leg_fuel_kg")
                    )
                )
            )
            if _restored_fk is not None:
                try:
                    _rfk_int = int(round(float(_restored_fk)))
                    if _rfk_int > 0:
                        _DISPATCH_ROTATION_STATE["saved_fuel_kg"] = _rfk_int
                        _DISPATCH_ROTATION_STATE["fuel_restore_pending"] = True
                        _DISPATCH_ROTATION_STATE["fuel_restored_status"] = "pending"
                        _DISPATCH_ROTATION_STATE["fuel_restore_injected_ts"] = None
                        _DISPATCH_ROTATION_STATE["fuel_restore_target_kg"] = _rfk_int
                except Exception:
                    pass

        legs = _DISPATCH_ROTATION_STATE.get("legs") or []
        if not _DISPATCH_ROTATION_STATE.get("has_rotation") or not legs:
            return {"status": "error", "message": "No saved or active rotation found."}

        act_flt_idx = _first_uncompleted_leg_index_unlocked(_DISPATCH_ROTATION_STATE)
        _DISPATCH_ROTATION_STATE["active_flight_leg_index"] = act_flt_idx
        _DISPATCH_ROTATION_STATE["focused_leg_index"] = act_flt_idx

        ref_dt, is_sim_clock, sim_zulu_min, _ = _resolve_sim_zulu_clock(sim_telem, now_utc)
        cur_zulu_min = sim_zulu_min if (is_sim_clock and sim_zulu_min is not None) else (ref_dt.hour * 60 + ref_dt.minute)
        safe_lead = max(5, min(120, int(lead_min or RESUME_LEAD_MIN)))
        new_std_min = (cur_zulu_min + safe_lead) % 1440

        turn_m = int(
            _DISPATCH_ROTATION_STATE.get("turnaround_min")
            or get_default_turnaround_min(
                _DISPATCH_ROTATION_STATE.get("icao_type", ""),
                _DISPATCH_ROTATION_STATE.get("basetype", ""),
                _DISPATCH_ROTATION_STATE.get("aircraft_name", ""),
                _DISPATCH_ROTATION_STATE.get("aircraft_category", ""),
            )
        )
        _DISPATCH_ROTATION_STATE["on_break"] = False
        _DISPATCH_ROTATION_STATE["break_started_ts"] = None
        _DISPATCH_ROTATION_STATE["pause_mode"] = ""
        _DISPATCH_ROTATION_STATE["pause_context"] = ""
        _DISPATCH_ROTATION_STATE["paused_at_epoch"] = None
        _DISPATCH_ROTATION_STATE["paused_prep_remaining_min"] = None
        _DISPATCH_ROTATION_STATE["restored_from_disk"] = False
        _DISPATCH_ROTATION_STATE["generation_status"] = "idle"
        _DISPATCH_ROTATION_STATE["generating_leg_index"] = -1
        _DISPATCH_ROTATION_STATE["turnaround_started_zulu_min"] = cur_zulu_min if act_flt_idx > 0 else None
        _DISPATCH_ROTATION_STATE["turnaround_for_leg_index"] = act_flt_idx if act_flt_idx > 0 else -1
        _DISPATCH_ROTATION_STATE["ready_now_snapped_leg_index"] = act_flt_idx
        _DISPATCH_ROTATION_STATE["schedule_anchored"] = True
        _DISPATCH_ROTATION_STATE["sim_clock_pending"] = False
        ov_map = dict(_DISPATCH_ROTATION_STATE.get("leg_overrides") or {})
        ov_map.pop(str(act_flt_idx), None)
        _DISPATCH_ROTATION_STATE["leg_overrides"] = ov_map

        if not _DISPATCH_ROTATION_STATE.get("fuel_restore_pending") and _DISPATCH_ROTATION_STATE.get("fuel_restored_status") in ("", None):
            _inmem_fk = _DISPATCH_ROTATION_STATE.get("saved_fuel_kg") or _DISPATCH_ROTATION_STATE.get("end_of_leg_fuel_kg")
            if _inmem_fk is not None and float(_inmem_fk) > 0:
                _DISPATCH_ROTATION_STATE["saved_fuel_kg"] = int(round(float(_inmem_fk)))
                _DISPATCH_ROTATION_STATE["fuel_restore_pending"] = True
                _DISPATCH_ROTATION_STATE["fuel_restored_status"] = "pending"
                _DISPATCH_ROTATION_STATE["fuel_restore_injected_ts"] = None
                _DISPATCH_ROTATION_STATE["fuel_restore_target_kg"] = int(round(float(_inmem_fk)))

        _reanchor_from_leg_unlocked(_DISPATCH_ROTATION_STATE, act_flt_idx, new_std_min, ref_dt, turnaround_min=turn_m)
        _refresh_rotation_clock_and_oooi_unlocked(_DISPATCH_ROTATION_STATE, sim_telem=sim_telem, now_utc=now_utc)
        _delete_saved_rotation_hold_file(path_override=path_override, state=_DISPATCH_ROTATION_STATE)
        _save_active_rotation_to_disk_unlocked(_DISPATCH_ROTATION_STATE)
        act_lg = legs[act_flt_idx]
        resumed_std_hhmm = str(act_lg.get("effective_std_hhmm") or _fmt_hhmm(new_std_min))
        resumed_sta_hhmm = str(act_lg.get("effective_sta_hhmm") or "")
        desktop_blob = _DISPATCH_ROTATION_STATE.get("desktop_rotation_blob")
        ac_snap_hint = _DISPATCH_ROTATION_STATE.get("saved_stand_hint")

    ofp_regen_triggered = False
    ofp_regen_res = None
    if auto_regen_ofp and callable(_DISPATCH_BG_OFP_HANDLER):
        ofp_regen_res = begin_dispatch_rotation_ofp_generation(
            req_idx=act_flt_idx,
            raw_overrides={"eobt_mode": "SCHED"},
            now_utc=now_utc,
        )
        ofp_regen_triggered = bool(isinstance(ofp_regen_res, dict) and ofp_regen_res.get("success"))

    snap = get_dispatch_rotation_telemetry_snapshot(sim_telem=sim_telem, now_utc=now_utc)
    return {
        "status": "ok",
        "on_break": False,
        "leg_index": act_flt_idx,
        "resumed_std_hhmm": resumed_std_hhmm,
        "resumed_sta_hhmm": resumed_sta_hhmm,
        "ofp_regen_triggered": ofp_regen_triggered,
        "ofp_regen": ofp_regen_res,
        "desktop_rotation_blob": desktop_blob,
        "aircraft_snapshot": ac_snap_hint,
        "rotation": snap,
    }


def reposition_to_saved_stand(sim_telem: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Optional 1-click ground reposition helper if SimConnect is parked > 60m from saved stand."""
    with _DISPATCH_ROTATION_LOCK:
        hint = _DISPATCH_ROTATION_STATE.get("saved_stand_hint")
    if not isinstance(hint, dict) or hint.get("lat") is None or hint.get("lon") is None:
        return {"status": "error", "message": "No saved stand coordinates available."}
    sc_client = _get_simconnect_client()
    if sc_client is None or not hasattr(sc_client, "reposition_aircraft_to_saved_stand"):
        return {"status": "unsupported", "message": "SimConnect client unavailable."}
    return sc_client.reposition_aircraft_to_saved_stand(
        float(hint["lat"]),
        float(hint["lon"]),
        heading_true_deg=hint.get("heading_true"),
    )


def _process_pending_fuel_restore_unlocked(
    state: Dict[str, Any],
    sim_telem: Optional[Dict[str, Any]] = None,
    now_ts: Optional[float] = None,
) -> Dict[str, Any]:
    """
    One-shot SimConnect fuel tank restoration on stationary ground spawn after resuming a saved rotation,
    followed by a single 3-second verification read (Fenix / external EFB override aware — zero retry loops!).
    """
    pending = bool(state.get("fuel_restore_pending"))
    status = str(state.get("fuel_restored_status") or "")
    target_kg = state.get("fuel_restore_target_kg") or state.get("saved_fuel_kg")
    if not pending and status != "verifying":
        return {"action": "none", "status": status}
    if target_kg is None or float(target_kg) <= 0.0:
        state["fuel_restore_pending"] = False
        return {"action": "none", "status": status}

    telem = sim_telem if isinstance(sim_telem, dict) else _get_live_simconnect_data()
    if not telem.get("connected"):
        return {"action": "wait_sim", "status": status}
    ts_now = float(now_ts) if now_ts is not None else time.time()

    if pending:
        raw_ac = str(telem.get("aircraft") or "").strip()
        in_cockpit = bool(telem.get("in_flight") or (raw_ac and raw_ac.lower() not in ("none", "not detected")))
        og = telem.get("on_ground")
        gs = float(telem.get("ground_speed_kts") or 0.0)
        legs = state.get("legs") or []
        act_i = max(0, min(len(legs) - 1, int(state.get("active_flight_leg_index", 0) or 0))) if legs else 0
        oooi_cur = (state.get("oooi_by_leg") or {}).get(str(act_i)) or {}
        if oooi_cur.get("out_min") is not None or oooi_cur.get("off_min") is not None:
            state["fuel_restore_pending"] = False
            state["fuel_restored_status"] = "skipped_departed"
            return {"action": "skipped_departed", "status": "skipped_departed"}
        if not (in_cockpit and og is True and gs < 1.0):
            return {"action": "wait_ground", "status": "pending"}
        sc_client = _get_simconnect_client()
        if sc_client is None or not hasattr(sc_client, "inject_fuel_kg"):
            state["fuel_restore_pending"] = False
            state["fuel_restored_status"] = "unsupported"
            return {"action": "unsupported", "status": "unsupported"}
        inj_res = sc_client.inject_fuel_kg(float(target_kg))
        if isinstance(inj_res, dict) and inj_res.get("injected"):
            state["fuel_restore_pending"] = False
            state["fuel_restored_status"] = "verifying"
            state["fuel_restore_injected_ts"] = ts_now
            return {"action": "injected", "status": "verifying", "result": inj_res}
        if isinstance(inj_res, dict) and inj_res.get("status") in ("offline", "not_stationary_ground"):
            return {"action": "wait_ground", "status": "pending"}
        state["fuel_restore_pending"] = False
        state["fuel_restored_status"] = "unsupported"
        return {"action": "error", "status": "unsupported", "result": inj_res}

    if status == "verifying":
        inj_ts = float(state.get("fuel_restore_injected_ts") or 0.0)
        if (ts_now - inj_ts) < 3.0:
            return {"action": "verifying_wait", "status": "verifying"}
        raw_fk = telem.get("fuel_total_kg")
        if raw_fk is None:
            return {"action": "verifying_no_fuel", "status": "verifying"}
        try:
            live_fk = float(raw_fk)
            if abs(live_fk - float(target_kg)) <= 150.0:
                state["fuel_restored_status"] = "injected"
            else:
                state["fuel_restored_status"] = "external_override"
        except Exception:
            state["fuel_restored_status"] = "external_override"
        return {"action": "verified", "status": state["fuel_restored_status"]}

    return {"action": "none", "status": status}


def _parse_hhmm_to_min_opt(raw_hhmm: Any) -> Optional[int]:
    s = str(raw_hhmm or "").strip()
    if ":" not in s:
        return None
    try:
        hh, mm = s.split(":", 1)
        h_i = int(hh)
        m_i = int(mm[:2])
        if 0 <= h_i <= 23 and 0 <= m_i <= 59:
            return h_i * 60 + m_i
    except Exception:
        pass
    return None


def _is_leg_completed_unlocked(state: Dict[str, Any], idx: int) -> bool:
    """Returns True if leg `idx` is permanently completed (in_min / in_triggered / phase COMPLETED / logbook_recorded)."""
    legs = state.get("legs") or []
    if idx < 0 or idx >= len(legs):
        return False
    oooi_map = state.get("oooi_by_leg") or {}
    o = oooi_map.get(str(int(idx)))
    if isinstance(o, dict):
        if o.get("in_min") is not None:
            return True
        if bool(o.get("in_triggered")) or bool(o.get("logbook_recorded")):
            return True
        if str(o.get("phase") or "").strip().upper() == "COMPLETED":
            return True
    lg = legs[idx]
    if isinstance(lg, dict) and str(lg.get("status") or "").strip().upper() == "COMPLETED":
        return True
    return False


def _first_uncompleted_leg_index_unlocked(state: Dict[str, Any]) -> int:
    """Monotonic resolver: returns the lowest index `k` not yet completed (or `len(legs)-1` if all completed)."""
    legs = state.get("legs") or []
    if not legs:
        return 0
    for idx in range(len(legs)):
        if not _is_leg_completed_unlocked(state, idx):
            return idx
    return len(legs) - 1


def _count_completed_legs_unlocked(state: Dict[str, Any]) -> int:
    legs = state.get("legs") or []
    cnt = 0
    for idx in range(len(legs)):
        if _is_leg_completed_unlocked(state, idx):
            cnt += 1
    return cnt


def _hydrate_completed_legs_from_logbook_unlocked(
    state: Dict[str, Any],
    db_path: Optional[str] = None,
) -> int:
    """
    Cross-checks `logbook.db` by `rotation_id` and immutably restores any already-completed legs'
    OOOI timestamps, FOQA scores/grades, and duty summary. Guarantees multi-day HOLD restarts or
    Desktop OFP regenerations can NEVER erase completed legs or regress `active_flight_leg_index`.
    """
    if not isinstance(state, dict):
        return 0
    rot_id = str(state.get("rotation_id") or "").strip()
    legs = state.get("legs") or []
    if not rot_id or not legs:
        return 0
    eff_db = db_path or state.get("_test_logbook_db_path")
    try:
        import logbook_db
        rows = logbook_db.get_flights_for_rotation(rot_id, db_path=eff_db)
    except Exception:
        return 0
    if not rows:
        return 0

    oooi_map = state.setdefault("oooi_by_leg", {})
    foqa_res_map = state.setdefault("foqa_result_by_leg", {})
    restored_cnt = 0

    for row in rows:
        try:
            l_idx = int(row.get("leg_index"))
        except Exception:
            continue
        if l_idx < 0 or l_idx >= len(legs):
            continue
        lg = legs[l_idx]
        if not isinstance(lg, dict):
            continue
        row_dep = str(row.get("dep_icao") or "").strip().upper()
        row_arr = str(row.get("arr_icao") or "").strip().upper()
        lg_dep = str(lg.get("dep_icao") or "").strip().upper()
        lg_arr = str(lg.get("arr_icao") or "").strip().upper()
        if lg_dep and row_dep and lg_dep != row_dep:
            continue
        if not row.get("diverted") and lg_arr and row_arr and lg_arr != row_arr:
            continue

        o = _ensure_oooi_entry(oooi_map, l_idx)
        in_hhmm = str(row.get("actual_in_utc") or "").strip()
        on_hhmm = str(row.get("actual_on_utc") or "").strip()
        off_hhmm = str(row.get("actual_off_utc") or "").strip()
        out_hhmm = str(row.get("actual_out_utc") or "").strip()
        in_m = _parse_hhmm_to_min_opt(in_hhmm)
        on_m = _parse_hhmm_to_min_opt(on_hhmm)
        off_m = _parse_hhmm_to_min_opt(off_hhmm)
        out_m = _parse_hhmm_to_min_opt(out_hhmm)

        if o.get("in_min") is None:
            o["out_min"] = out_m if out_m is not None else o.get("out_min")
            o["off_min"] = off_m if off_m is not None else o.get("off_min")
            o["on_min"] = on_m if on_m is not None else o.get("on_min")
            o["in_min"] = in_m if in_m is not None else (on_m if on_m is not None else 0)
            o["out_hhmm"] = out_hhmm or o.get("out_hhmm") or ""
            o["off_hhmm"] = off_hhmm or o.get("off_hhmm") or ""
            o["on_hhmm"] = on_hhmm or o.get("on_hhmm") or ""
            o["in_hhmm"] = in_hhmm or o.get("in_hhmm") or ""
            o["actual_in_zulu"] = o["in_hhmm"]
            if row.get("punctuality_delta_min") is not None:
                o["final_delta_min"] = int(row["punctuality_delta_min"])
            o["diverted"] = bool(row.get("diverted"))
            o["actual_arr_icao"] = row_arr or lg_arr
            o["phase"] = "COMPLETED"
            o["in_triggered"] = True
            o["logbook_recorded"] = True
            restored_cnt += 1
        else:
            o["phase"] = "COMPLETED"
            o["in_triggered"] = True
            o["logbook_recorded"] = True

        lg["status"] = "COMPLETED"
        if row.get("scheduled_std_hhmm") and not lg.get("scheduled_std_hhmm"):
            lg["scheduled_std_hhmm"] = str(row["scheduled_std_hhmm"])
            sm = _parse_hhmm_to_min_opt(row["scheduled_std_hhmm"])
            if sm is not None:
                lg["scheduled_std_min"] = sm
        if row.get("scheduled_sta_hhmm") and not lg.get("scheduled_sta_hhmm"):
            lg["scheduled_sta_hhmm"] = str(row["scheduled_sta_hhmm"])
            em = _parse_hhmm_to_min_opt(row["scheduled_sta_hhmm"])
            if em is not None:
                lg["scheduled_sta_min"] = em

        if not isinstance(foqa_res_map.get(str(l_idx)), dict) and row.get("leg_score") is not None:
            parsed_det = None
            raw_det = row.get("foqa_details_json")
            if isinstance(raw_det, str) and raw_det.strip():
                try:
                    parsed_det = json.loads(raw_det)
                except Exception:
                    parsed_det = None
            if isinstance(parsed_det, dict) and parsed_det.get("leg_score") is not None:
                f_rec = dict(parsed_det)
            else:
                w_tags = [t.strip() for t in str(row.get("weather_tags") or "").split(",") if t.strip()]
                f_flags = []
                if isinstance(row.get("foqa_flags_json"), str):
                    try:
                        f_flags = json.loads(row["foqa_flags_json"]) or []
                    except Exception:
                        f_flags = []
                f_rec = {
                    "leg_score": float(row["leg_score"]),
                    "leg_grade": str(row.get("leg_grade") or "B").upper(),
                    "airmanship_score": float(row["airmanship_score"]) if row.get("airmanship_score") is not None else None,
                    "cabin_comfort_score": float(row["cabin_comfort_score"]) if row.get("cabin_comfort_score") is not None else None,
                    "touchdown_fpm": float(row["touchdown_fpm"]) if row.get("touchdown_fpm") is not None else None,
                    "touchdown_g": float(row["touchdown_g"]) if row.get("touchdown_g") is not None else None,
                    "centerline_m": float(row["centerline_m"]) if row.get("centerline_m") is not None else None,
                    "tdz_pct": float(row["tdz_pct"]) if row.get("tdz_pct") is not None else None,
                    "tdz_class": row.get("tdz_class"),
                    "weather_tags": w_tags,
                    "flags": f_flags,
                    "notable_tags": list(dict.fromkeys(w_tags + f_flags)),
                }
            f_rec["leg_index"] = l_idx
            f_rec["dep_icao"] = row_dep or lg_dep
            f_rec["arr_icao"] = row_arr or lg_arr
            foqa_res_map[str(l_idx)] = f_rec
            lg["foqa_result"] = dict(f_rec)

    # Recompute duty_summary across all completed legs monotonically
    try:
        import foqa_scoring
        ordered_res = [
            foqa_res_map[str(i)]
            for i in range(len(legs))
            if isinstance(foqa_res_map.get(str(i)), dict)
        ]
        if ordered_res:
            state["duty_summary"] = foqa_scoring.evaluate_rotation_duty(
                ordered_res,
                planned_legs_count=len(legs),
                is_finalized_incomplete=False,
            )
    except Exception:
        pass

    # Lock active_flight_leg_index monotonically to first uncompleted leg
    first_un = _first_uncompleted_leg_index_unlocked(state)
    cur_act = int(state.get("active_flight_leg_index", 0) or 0)
    if _is_leg_completed_unlocked(state, cur_act) or cur_act < first_un:
        state["active_flight_leg_index"] = first_un
    return restored_cnt


def _delete_active_rotation_file(path_override: Optional[str] = None, state: Optional[Dict[str, Any]] = None) -> bool:
    target = _get_active_rotation_path(path_override=path_override, state=state)
    try:
        if os.path.exists(target):
            os.remove(target)
            return True
    except Exception as e:
        print(f"[ActiveRotation] Delete warning: {e}")
    return False


def _save_active_rotation_to_disk_unlocked(state: Dict[str, Any], path_override: Optional[str] = None) -> bool:
    if not isinstance(state, dict) or not state.get("has_rotation") or not state.get("legs"):
        _delete_active_rotation_file(path_override=path_override, state=state)
        return False
    target = _get_active_rotation_path(path_override=path_override, state=state)
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        payload = {}
        for k in _ACTIVE_ROTATION_PERSIST_KEYS:
            if k in state:
                payload[k] = state[k]
        payload["saved_at_utc"] = datetime.now(timezone.utc).isoformat()
        payload["schema_version"] = 1
        tmp_path = f"{target}.{os.getpid()}.{int(time.time() * 1000)}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception:
                pass
        os.replace(tmp_path, target)
        return True
    except Exception as e:
        print(f"[ActiveRotation] Atomic save warning: {e}")
        return False


def _reset_rotation_state_unlocked():
    for _k in ("native_pause_anchor", "native_pause_rewind", "native_pause_carry_sec", "ofp_std_set_aside_keys"):
        _DISPATCH_ROTATION_STATE.pop(_k, None)
    _DISPATCH_ROTATION_STATE.update({
        "has_rotation": False,
        "rotation_id": "",
        "was_surprise_me": False,
        "total_legs": 0,
        "focused_leg_index": 0,
        "active_ofp_leg_index": -1,
        "active_flight_leg_index": 0,
        "dispatched_legs": [],
        "aircraft_id": "",
        "aircraft_name": "",
        "aircraft_category": "",
        "icao_type": "",
        "basetype": "",
        "simbrief_type": "",
        "livery_registration": "",
        "livery_selcal": "",
        "time_mode": "REAL",
        "custom_hhmm": "",
        "user_pinned_real_clock": False,
        "auto_synced_to_sim_hhmm": "",
        "turnaround_min": DEFAULT_TURNAROUND_MIN,
        "schedule_anchored": False,
        "sim_clock_pending": False,
        "anchored_source": "REAL",
        "anchored_base_utc_min": None,
        "anchored_date_str": "",
        "total_block_min": 0,
        "total_turnaround_min": 0,
        "total_rotation_min": 0,
        "total_rotation_str": "",
        "legs": [],
        "oooi_by_leg": {},
        "foqa_by_leg": {},
        "foqa_result_by_leg": {},
        "points_result_by_leg": {},
        "foqa_debrief_by_leg": {},
        "last_completed_foqa": None,
        "last_completed_foqa_result": None,
        "last_completed_leg_debrief": None,
        "duty_summary": None,
        "turnaround_started_zulu_min": None,
        "turnaround_for_leg_index": -1,
        "turnaround_last_zulu_min": None,
        "inter_leg_clock_rebalance_armed": False,
        "ready_now_snapped_leg_index": -1,
        "on_break": False,
        "break_started_ts": None,
        "pause_mode": "",
        "pause_context": "",
        "paused_at_epoch": None,
        "paused_prep_remaining_min": None,
        "post_resume_grace_until_ts": None,
        "post_resume_zulu_anchor_sec": None,
        "post_resume_wall_elapsed_sec": 0.0,
        "post_resume_was_airborne": False,
        "total_paused_sec": 0.0,
        "last_native_pause_accum_sec": None,
        "native_pause_pending_sec": 0.0,
        "active_prep_remaining_min": None,
        "restored_from_disk": False,
        "desktop_rotation_blob": None,
        "active_ofp": None,
        "ofp_by_leg": {},
        "leg_overrides": {},
        "live_punctuality": {},
        "generation_status": "idle",
        "generating_leg_index": -1,
        "generation_message": "",
        "efb_reimport_notice": None,
        "active_sim_rate": 1,
        "end_of_leg_fuel_kg": None,
        "saved_fuel_kg": None,
        "fuel_restore_pending": False,
        "fuel_restored_status": "",
        "fuel_restore_injected_ts": None,
        "fuel_restore_target_kg": None,
    })


def load_persisted_active_rotation_if_any(
    path_override: Optional[str] = None,
    sim_telem: Optional[Dict[str, Any]] = None,
    now_utc: Optional[datetime] = None,
    db_path_override: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Loads %APPDATA%\\SceneryX\\active_rotation.json at startup and cross-checks logbook.db
    by rotation_id so completed legs & FOQA grades are immutable across multi-day restarts.
    Anti-ghost rule: restores ONLY if 1 <= completed_legs < total_legs.
    Always opens in ON HOLD (CREW BREAK) state pointing at the first unflown leg
    with zero overdue delay until the user clicks RESUME ROTATION.
    """
    target = _get_active_rotation_path(path_override=path_override)
    if not os.path.exists(target):
        return {"restored": False, "reason": "no_file"}
    try:
        with open(target, "r", encoding="utf-8") as f:
            saved = json.load(f)
    except Exception as e:
        print(f"[ActiveRotation] Corrupt file purged: {e}")
        _delete_active_rotation_file(path_override=path_override)
        return {"restored": False, "reason": "corrupt"}

    if not isinstance(saved, dict) or not saved.get("has_rotation") or not isinstance(saved.get("legs"), list) or not saved.get("legs"):
        _delete_active_rotation_file(path_override=path_override)
        return {"restored": False, "reason": "empty"}

    # Cross-check logbook.db before evaluating completed legs (immutable source of truth!)
    _hydrate_completed_legs_from_logbook_unlocked(saved, db_path=db_path_override)
    # Mini-Batch 17B: Purge any stale unfinished mid-flight OOOI left over from a crash/restart
    _sanitize_unfinished_oooi_after_crash_unlocked(saved, reason="startup_restore")

    total = len(saved["legs"])
    completed = _count_completed_legs_unlocked(saved)
    if completed <= 0 or completed >= total:
        # Anti-ghost: never restore an unflown draft (0 completed) or an already finished rotation
        _delete_active_rotation_file(path_override=path_override)
        return {"restored": False, "reason": "anti_ghost_purged", "completed_legs": completed, "total_legs": total}

    first_unflown = _first_uncompleted_leg_index_unlocked(saved)

    with _DISPATCH_ROTATION_LOCK:
        _reset_rotation_state_unlocked()
        if path_override:
            _DISPATCH_ROTATION_STATE["_test_active_rotation_path"] = str(path_override)
        if db_path_override:
            _DISPATCH_ROTATION_STATE["_test_logbook_db_path"] = str(db_path_override)
        for k in _ACTIVE_ROTATION_PERSIST_KEYS:
            if k in saved:
                _DISPATCH_ROTATION_STATE[k] = saved[k]
        _DISPATCH_ROTATION_STATE["has_rotation"] = True
        _DISPATCH_ROTATION_STATE["total_legs"] = total
        _DISPATCH_ROTATION_STATE["active_flight_leg_index"] = first_unflown
        _DISPATCH_ROTATION_STATE["focused_leg_index"] = first_unflown
        _DISPATCH_ROTATION_STATE["on_break"] = True
        _DISPATCH_ROTATION_STATE["restored_from_disk"] = True
        _DISPATCH_ROTATION_STATE["break_started_ts"] = saved.get("break_started_ts") or time.time()
        _DISPATCH_ROTATION_STATE["turnaround_started_zulu_min"] = None
        _DISPATCH_ROTATION_STATE["turnaround_for_leg_index"] = -1
        _DISPATCH_ROTATION_STATE["ready_now_snapped_leg_index"] = -1
        _DISPATCH_ROTATION_STATE["generation_status"] = "idle"
        _DISPATCH_ROTATION_STATE["generating_leg_index"] = -1
        _DISPATCH_ROTATION_STATE["generation_message"] = ""
        _refresh_rotation_clock_and_oooi_unlocked(_DISPATCH_ROTATION_STATE, sim_telem=sim_telem, now_utc=now_utc)
        _save_active_rotation_to_disk_unlocked(_DISPATCH_ROTATION_STATE, path_override=path_override)
    snap = get_dispatch_rotation_telemetry_snapshot(sim_telem=sim_telem, now_utc=now_utc)
    print(f"[ActiveRotation] Restored Crew Break rotation ({completed}/{total} legs done, next L{first_unflown + 1} ON HOLD)")
    return {
        "restored": True,
        "completed_legs": completed,
        "total_legs": total,
        "next_leg_index": first_unflown,
        "rotation": snap,
    }


def cleanup_active_rotation_on_exit(path_override: Optional[str] = None) -> Dict[str, Any]:
    """
    Shutdown anti-ghost & inter-session handler:
      - If 0 completed legs OR all legs completed OR no rotation: DELETE active_rotation.json.
      - If 1 <= completed_legs < total_legs: persist atomically with on_break=True so next launch resumes cleanly in ON HOLD.
    """
    try:
        # A leg in progress is kept for "resume": checkpoint it BEFORE the unfinished OOOI is wiped below.
        import flight_resume
        flight_resume.write_now()
    except Exception as _fr_err:
        sx_log.swallowed("flight_remote_server.cleanup_active_rotation_on_exit.flight_resume", _fr_err)
    with _DISPATCH_ROTATION_LOCK:
        legs = _DISPATCH_ROTATION_STATE.get("legs") or []
        if not _DISPATCH_ROTATION_STATE.get("has_rotation") or not legs:
            _delete_active_rotation_file(path_override=path_override, state=_DISPATCH_ROTATION_STATE)
            return {"action": "deleted", "reason": "no_rotation"}
        total = len(legs)
        completed = _count_completed_legs_unlocked(_DISPATCH_ROTATION_STATE)
        if completed <= 0 or completed >= total:
            _delete_active_rotation_file(path_override=path_override, state=_DISPATCH_ROTATION_STATE)
            return {"action": "deleted", "reason": "zero_or_all_completed", "completed_legs": completed, "total_legs": total}
        _DISPATCH_ROTATION_STATE["on_break"] = True
        if not _DISPATCH_ROTATION_STATE.get("break_started_ts"):
            _DISPATCH_ROTATION_STATE["break_started_ts"] = time.time()
        _DISPATCH_ROTATION_STATE["turnaround_started_zulu_min"] = None
        _DISPATCH_ROTATION_STATE["turnaround_for_leg_index"] = -1
        # Mini-Batch 17B: Never persist an unfinished mid-flight off_min/on_min to active_rotation.json on exit
        _sanitize_unfinished_oooi_after_crash_unlocked(_DISPATCH_ROTATION_STATE, reason="exit_cleanup")
        saved = _save_active_rotation_to_disk_unlocked(_DISPATCH_ROTATION_STATE, path_override=path_override)
        return {"action": "saved_on_break", "saved": saved, "completed_legs": completed, "total_legs": total}


def get_restorable_active_rotation_payload() -> Dict[str, Any]:
    """Returns hydrated rotation + Desktop blob if an inter-session persisted rotation is currently active in memory."""
    with _DISPATCH_ROTATION_LOCK:
        legs = _DISPATCH_ROTATION_STATE.get("legs") or []
        if not _DISPATCH_ROTATION_STATE.get("has_rotation") or not legs:
            return {"restorable": False}
        completed = _count_completed_legs_unlocked(_DISPATCH_ROTATION_STATE)
        total = len(legs)
        if not _DISPATCH_ROTATION_STATE.get("restored_from_disk") and completed <= 0:
            return {"restorable": False}
        if completed >= total:
            return {"restorable": False}
        on_brk = bool(_DISPATCH_ROTATION_STATE.get("on_break", False))
        blob = _DISPATCH_ROTATION_STATE.get("desktop_rotation_blob")
        blob_copy = dict(blob) if isinstance(blob, dict) else None
    snap = get_dispatch_rotation_telemetry_snapshot()
    return {
        "restorable": True,
        "completed_legs": completed,
        "total_legs": total,
        "on_break": on_brk,
        "rotation": snap,
        "desktop_rotation_blob": blob_copy,
    }

# =========================================================
# VR PANEL COLLAPSIBLE SECTIONS PERSISTENCE (settings.json)
# =========================================================
_PANEL_SECTIONS_LOCK = threading.RLock()
_CACHED_PANEL_SECTIONS: Optional[Dict[str, bool]] = None
_PANEL_SECTION_KEYS = ("flight_schedule", "live_gfx", "smart_lod", "perf")
_DEFAULT_PANEL_SECTIONS: Dict[str, bool] = {
    "flight_schedule": True,
    "live_gfx": False,
    "smart_lod": False,
    "perf": False,
}


def _normalize_panel_sections(raw: Any) -> Dict[str, bool]:
    out = dict(_DEFAULT_PANEL_SECTIONS)
    if isinstance(raw, dict):
        for k in _PANEL_SECTION_KEYS:
            if k in raw and raw[k] is not None:
                out[k] = bool(raw[k])
    return out


def get_vr_panel_sections() -> Dict[str, bool]:
    global _CACHED_PANEL_SECTIONS
    with _PANEL_SECTIONS_LOCK:
        if _CACHED_PANEL_SECTIONS is not None:
            return dict(_CACHED_PANEL_SECTIONS)
        loaded = dict(_DEFAULT_PANEL_SECTIONS)
        try:
            import scanner
            st = scanner.get_settings()
            if isinstance(st, dict) and isinstance(st.get("vr_panel_sections_v2"), dict):
                loaded = _normalize_panel_sections(st.get("vr_panel_sections_v2"))
        except Exception:
            pass
        _CACHED_PANEL_SECTIONS = loaded
        return dict(loaded)


def save_vr_panel_sections(raw: Any) -> Dict[str, bool]:
    global _CACHED_PANEL_SECTIONS
    with _PANEL_SECTIONS_LOCK:
        current = dict(_CACHED_PANEL_SECTIONS) if _CACHED_PANEL_SECTIONS is not None else get_vr_panel_sections()
        if isinstance(raw, dict):
            src = raw.get("panel_sections") if isinstance(raw.get("panel_sections"), dict) else raw
            for k in _PANEL_SECTION_KEYS:
                if k in src and src[k] is not None:
                    current[k] = bool(src[k])
        _CACHED_PANEL_SECTIONS = current
        try:
            import scanner
            scanner.save_settings({"vr_panel_sections_v2": dict(current)})
        except Exception as e:
            print(f"[RemoteServer] Failed saving vr_panel_sections_v2: {e}")
        return dict(current)


# =========================================================
# NATIVE HYBRID GSX PRO TURNAROUND GUARD (CoherentGT L:Vars + Couatl/SimConnect fallback)
# =========================================================
_GSX_LIVE_LOCK = threading.RLock()
_GSX_LIVE_STATE: Dict[str, Any] = {
    "source": "none",
    "deboarding_state": 0,
    "boarding_state": 0,
    "pax_deboarding": 0,
    "pax_deboarding_total": 0,
    "coupled": False,
    "jetway_state": 0,
    "updated_at": 0.0,
}
_COUATL_CACHE: Dict[str, Any] = {"ts": 0.0, "running": False}
_GSX_LVAR_STALE_SEC = 20.0


def _is_couatl_running() -> bool:
    now_ts = time.time()
    if (now_ts - float(_COUATL_CACHE.get("ts") or 0.0)) < 3.0:
        return bool(_COUATL_CACHE.get("running", False))
    running = False
    if _psutil is not None:
        try:
            for p in _psutil.process_iter(["name"]):
                nm = str((p.info or {}).get("name") or "").lower()
                if nm in ("couatl64_msfs.exe", "couatl64_msfs2024.exe", "couatl64.exe", "couatl.exe"):
                    running = True
                    break
        except Exception:
            running = False
    _COUATL_CACHE["ts"] = now_ts
    _COUATL_CACHE["running"] = running
    return running


def update_gsx_live_state(payload: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        return get_gsx_live_state()
    with _GSX_LIVE_LOCK:
        def _to_int(v, default=0):
            try:
                return int(round(float(v)))
            except Exception:
                return default
        _GSX_LIVE_STATE["source"] = str(payload.get("source") or "coherent_lvar")
        _GSX_LIVE_STATE["deboarding_state"] = _to_int(payload.get("deboarding_state", 0), 0)
        _GSX_LIVE_STATE["boarding_state"] = _to_int(payload.get("boarding_state", 0), 0)
        _GSX_LIVE_STATE["pax_deboarding"] = max(0, _to_int(payload.get("pax_deboarding", 0), 0))
        _GSX_LIVE_STATE["pax_deboarding_total"] = max(0, _to_int(payload.get("pax_deboarding_total", 0), 0))
        _GSX_LIVE_STATE["coupled"] = bool(payload.get("coupled", False))
        _GSX_LIVE_STATE["jetway_state"] = _to_int(payload.get("jetway_state", 0), 0)
        _GSX_LIVE_STATE["updated_at"] = time.time()
    return get_gsx_live_state()


def get_gsx_live_state(couatl_override: Optional[bool] = None) -> Dict[str, Any]:
    now_ts = time.time()
    couatl_up = bool(couatl_override) if couatl_override is not None else _is_couatl_running()
    with _GSX_LIVE_LOCK:
        st = dict(_GSX_LIVE_STATE)
    age = now_ts - float(st.get("updated_at") or 0.0)
    lvars_fresh = (st.get("source") == "coherent_lvar" and age <= _GSX_LVAR_STALE_SEC)
    return {
        "couatl_running": couatl_up,
        "lvars_active": lvars_fresh,
        "source": "coherent_lvar" if lvars_fresh else ("couatl_process" if couatl_up else "simconnect_only"),
        "deboarding_state": int(st.get("deboarding_state", 0)) if lvars_fresh else 0,
        "boarding_state": int(st.get("boarding_state", 0)) if lvars_fresh else 0,
        "pax_deboarding": int(st.get("pax_deboarding", 0)) if lvars_fresh else 0,
        "pax_deboarding_total": int(st.get("pax_deboarding_total", 0)) if lvars_fresh else 0,
        "coupled": bool(st.get("coupled", False)) if lvars_fresh else False,
        "jetway_state": int(st.get("jetway_state", 0)) if lvars_fresh else 0,
        "age_sec": round(age, 1) if st.get("updated_at") else None,
    }


def evaluate_gsx_turnaround_guard(
    state: Dict[str, Any],
    target_leg_idx: int,
    sim_telem: Optional[Dict[str, Any]] = None,
    gsx_state: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Evaluates the GSX Pro / SimConnect OOOI turnaround safety state before generating Leg 2+ OFP.
    NEVER triggers on Leg 1 (target_leg_idx <= 0) and NEVER hard-blocks manual generation.
    """
    legs = state.get("legs") or []
    t_idx = int(target_leg_idx)
    leg_num = t_idx + 1
    gsx = gsx_state if isinstance(gsx_state, dict) else get_gsx_live_state()

    base_none = {
        "applicable": False,
        "deboarding_active": False,
        "target_leg_index": t_idx,
        "target_leg_number": leg_num,
        "status": "NONE",
        "severity": "none",
        "safe_to_generate": True,
        "message": "",
        "couatl_running": bool(gsx.get("couatl_running", False)),
        "lvars_active": bool(gsx.get("lvars_active", False)),
        "deboarding_state": int(gsx.get("deboarding_state", 0)),
        "boarding_state": int(gsx.get("boarding_state", 0)),
        "pax_deboarding": int(gsx.get("pax_deboarding", 0)),
        "pax_deboarding_total": int(gsx.get("pax_deboarding_total", 0)),
    }
    # STRICT RULE: Never display a deboarding warning for Leg 1!
    if t_idx <= 0 or t_idx >= len(legs):
        return base_none

    telem = sim_telem if isinstance(sim_telem, dict) else _get_live_simconnect_data()
    sim_connected = bool(telem.get("connected")) or bool(state.get("simconnect_connected"))
    if not sim_connected:
        return base_none

    oooi_map = state.get("oooi_by_leg") or {}
    prev_oooi = oooi_map.get(str(t_idx - 1)) or {}
    act_flt_idx = int(state.get("active_flight_leg_index", 0) or 0)
    on_ground = telem.get("on_ground")
    pbrake = telem.get("parking_brake")
    eng_run = telem.get("engines_running")
    is_parked_at_gate = bool(on_ground is True and pbrake is True and eng_run is False)
    prev_reached_in = bool(prev_oooi.get("in_min") is not None) or (act_flt_idx >= t_idx and is_parked_at_gate)

    deboard_st = int(gsx.get("deboarding_state", 0))
    couatl_up = bool(gsx.get("couatl_running", False))
    lvars_active = bool(gsx.get("lvars_active", False))
    gsx_present = couatl_up or lvars_active or bool(gsx.get("coupled", False))

    res = dict(base_none)

    # Rule 1: Previous leg still airborne or taxiing (before IN) -> stay hidden
    if not prev_reached_in:
        res.update({
            "applicable": False,
            "deboarding_active": False,
            "status": "WAIT_ARRIVAL",
            "severity": "none",
            "safe_to_generate": False,
            "message": "",
        })
        return res

    # Rule 2: GSX Deboarding actively requested (4) or in progress (5) -> ONLY visible banner state (ZERO PAX numbers!)
    if lvars_active and deboard_st in (4, 5):
        res.update({
            "applicable": True,
            "deboarding_active": True,
            "status": "DEBOARDING_IN_PROGRESS",
            "severity": "warning",
            "safe_to_generate": False,
            "message": "GSX DEBOARDING IN PROGRESS - WAIT BEFORE NEXT OFP",
        })
        return res

    # Rule 3: GSX Deboarding completed (state == 6) -> hide banner completely
    if lvars_active and deboard_st == 6:
        res.update({
            "applicable": False,
            "deboarding_active": False,
            "status": "SAFE_GSX_COMPLETE",
            "severity": "none",
            "safe_to_generate": True,
            "message": "",
        })
        return res

    # Rule 4: At gate (IN), GSX idle / not deboarding (< 4) -> hide banner completely
    if gsx_present and deboard_st < 4:
        res.update({
            "applicable": False,
            "deboarding_active": False,
            "status": "IDLE_AT_GATE",
            "severity": "none",
            "safe_to_generate": True,
            "message": "",
        })
        return res

    # Rule 5: Fallback when GSX/Couatl absent -> hide banner completely
    res.update({
        "applicable": False,
        "deboarding_active": False,
        "status": "SAFE_SIMCONNECT_IN",
        "severity": "none",
        "safe_to_generate": True,
        "message": "",
    })
    return res


def _fmt_sb_date(dt_obj: datetime) -> str:
    return f"{dt_obj.day:02d}{_MONTHS_EN[dt_obj.month - 1]}{str(dt_obj.year)[-2:]}"


def _fmt_hhmm(utc_min: Optional[int]) -> str:
    if utc_min is None:
        return ""
    m = int(round(utc_min)) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def _fmt_dur_hm(total_min: int) -> str:
    m = max(0, int(round(total_min)))
    return f"{m // 60}h{m % 60:02d}"


def _circular_min_diff(a_min: int, b_min: int) -> int:
    """Signed minute difference (a - b) wrapped into [-720, +720] across UTC midnight."""
    d = ((int(round(a_min)) - int(round(b_min))) % 1440)
    if d > 720:
        d -= 1440
    return d


def _haversine_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r_nm = 3440.065
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r_nm * math.asin(min(1.0, math.sqrt(max(0.0, a))))


def _classify_punctuality_delta(delta_min: Optional[int]) -> Dict[str, Any]:
    """IATA A14/A15 airline gate arrival standard: within -15..+15 min = ON_TIME, < -15 = EARLY, > +15 = DELAY."""
    if delta_min is None:
        return {"status": "PENDING", "delta_min": 0, "label": "PENDING"}
    d = int(round(delta_min))
    if -IATA_ARR_ON_TIME_MIN <= d <= IATA_ARR_ON_TIME_MIN:
        return {"status": "ON_TIME", "delta_min": d, "label": "ON TIME"}
    if d < -IATA_ARR_ON_TIME_MIN:
        return {"status": "EARLY", "delta_min": d, "label": f"EARLY {d}m"}
    return {"status": "DELAY", "delta_min": d, "label": f"DELAY +{d}m"}


def _parse_duration_min(lg: Dict[str, Any]) -> int:
    """Returns realistic gate-to-gate planned block duration (minutes), enforcing >= airborne_ete + 18m floor."""
    air_floor = 0
    raw_ete = lg.get("airborne_ete_min")
    if raw_ete is not None:
        try:
            e_v = int(round(float(raw_ete)))
            if e_v >= 10:
                air_floor = e_v + MIN_GROUND_BLOCK_BUFFER_MIN
        except Exception:
            pass

    for key in ("planned_block_min", "duration_min"):
        raw_m = lg.get(key)
        if raw_m is not None:
            try:
                v = int(round(float(raw_m)))
                if v >= 15:
                    return max(v, air_floor)
            except Exception:
                pass
    s = str(lg.get("planned_block_formatted") or lg.get("duration_str") or "").strip().lower()
    if "h" in s:
        try:
            hp, mp = s.split("h", 1)
            hh = int("".join(c for c in hp if c.isdigit()) or "0")
            mm = int("".join(c for c in mp if c.isdigit()) or "0")
            tot = hh * 60 + mm
            if tot >= 15:
                return max(tot, air_floor)
        except Exception:
            pass
    dist = float(lg.get("distance_nm") or 0)
    if dist > 0:
        dep_u = str(lg.get("dep_icao") or "").strip().upper()
        arr_u = str(lg.get("arr_icao") or "").strip().upper()
        try:
            import dispatch_engine
            dm, _ = dispatch_engine.compute_flight_duration(dist, 455, dep_icao=dep_u, arr_icao=arr_u)
            return max(dm, air_floor)
        except Exception:
            t_out, t_in = _resolve_airport_taxi_buffers(dep_u, arr_u)
            climb_dec = min(12.0, max(5.0, 4.0 + dist * 0.016))
            air_e = max(12, int(round((dist * 1.06 / 455.0) * 60.0 + climb_dec)))
            return max(35, air_e + max(MIN_GROUND_BLOCK_BUFFER_MIN, t_out + t_in), air_floor)
    return max(60, air_floor)


def _get_live_simconnect_data() -> Dict[str, Any]:
    try:
        import sys as _sys
        fpt = _sys.modules.get("flight_perf_tracker")
        if fpt is None:
            import flight_perf_tracker as fpt
        sc_client = getattr(fpt, "SIMCONNECT_CLIENT", None)
        if sc_client is not None:
            return sc_client.get_data() or {}
    except Exception:
        pass
    return {}


def _get_simconnect_client():
    try:
        import sys as _sys
        fpt = _sys.modules.get("flight_perf_tracker")
        if fpt is None:
            import flight_perf_tracker as fpt
        return getattr(fpt, "SIMCONNECT_CLIENT", None)
    except Exception:
        return None


def _sync_foqa_monitor_for_leg(state: Dict[str, Any], leg_idx: int, reset: bool = False):
    """Updates or resets the passive SimConnect FOQA monitor context for the active leg."""
    sc_client = _get_simconnect_client()
    if sc_client is None:
        return
    try:
        legs = state.get("legs") or []
        lg = legs[leg_idx] if (0 <= int(leg_idx) < len(legs)) else {}
        ctx = {
            "arr_icao": str(lg.get("arr_icao") or "").strip().upper(),
            "aircraft_icao": str(state.get("icao_type") or state.get("basetype") or "").strip().upper(),
            "aircraft_title": str(state.get("aircraft_name") or "").strip(),
            "dest_lat": lg.get("arr_lat"),
            "dest_lon": lg.get("arr_lon"),
        }
        if reset and hasattr(sc_client, "reset_foqa_monitor"):
            sc_client.reset_foqa_monitor(**ctx)
        elif hasattr(sc_client, "set_foqa_context"):
            sc_client.set_foqa_context(**ctx)
    except Exception:
        pass


def _capture_live_foqa_snapshot(mark_gate_in: bool = False) -> Optional[Dict[str, Any]]:
    sc_client = _get_simconnect_client()
    if sc_client is None:
        return None
    try:
        if mark_gate_in and hasattr(sc_client, "mark_foqa_gate_in"):
            return sc_client.mark_foqa_gate_in()
        if hasattr(sc_client, "get_foqa_snapshot"):
            return sc_client.get_foqa_snapshot()
    except Exception:
        pass
    return None


def _get_live_foqa_simdata() -> Dict[str, Any]:
    sc_client = _get_simconnect_client()
    if sc_client is None:
        return {}
    try:
        foqa_dd = getattr(sc_client, "foqa_dd", None)
        sdata = getattr(foqa_dd, "simdata", None)
        if sdata:
            return dict(sdata)
    except Exception:
        pass
    return {}


def _build_aircraft_live_snapshot(
    sim_telem: Optional[Dict[str, Any]] = None,
    foqa_sdata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Builds a clean, read-only real-time aircraft spatial snapshot for /api/telemetry."""
    empty = {
        "connected": False,
        "lat": None,
        "lon": None,
        "heading_true": None,
        "altitude_ft": None,
        "ground_speed_kt": None,
        "ias_kt": None,
        "on_ground": None,
    }
    try:
        sc_data = dict(sim_telem) if isinstance(sim_telem, dict) else _get_live_simconnect_data()
        if not sc_data or not bool(sc_data.get("connected", False)):
            return empty
        fs = dict(foqa_sdata) if isinstance(foqa_sdata, dict) else _get_live_foqa_simdata()

        raw_lat = sc_data.get("lat")
        if raw_lat is None:
            raw_lat = fs.get("PLANE LATITUDE")
        raw_lon = sc_data.get("lon")
        if raw_lon is None:
            raw_lon = fs.get("PLANE LONGITUDE")
        if raw_lat is None or raw_lon is None:
            return empty
        lat = float(raw_lat)
        lon = float(raw_lon)
        if not (math.isfinite(lat) and math.isfinite(lon)):
            return empty
        if abs(lat) < 0.01 and abs(lon) < 0.01:
            return empty

        raw_hdg = sc_data.get("heading_true")
        if raw_hdg is None:
            raw_hdg = sc_data.get("heading_true_deg")
        if raw_hdg is None:
            raw_hdg = fs.get("PLANE HEADING DEGREES TRUE")
        heading_true = round(float(raw_hdg) % 360.0, 1) if (raw_hdg is not None and math.isfinite(float(raw_hdg))) else 0.0

        raw_alt = sc_data.get("altitude_ft")
        if raw_alt is None:
            raw_alt = sc_data.get("alt_msl_ft")
        if raw_alt is None:
            raw_alt = fs.get("PLANE ALTITUDE")
        if raw_alt is None:
            raw_alt = sc_data.get("agl_ft")
        altitude_ft = int(round(float(raw_alt))) if (raw_alt is not None and math.isfinite(float(raw_alt))) else 0

        raw_gs = sc_data.get("ground_speed_kt")
        if raw_gs is None:
            raw_gs = sc_data.get("ground_speed_kts")
        if raw_gs is None:
            raw_gs = fs.get("GROUND VELOCITY")
        ground_speed_kt = max(0, int(round(float(raw_gs)))) if (raw_gs is not None and math.isfinite(float(raw_gs))) else 0

        raw_ias = sc_data.get("ias_kt")
        if raw_ias is None:
            raw_ias = sc_data.get("airspeed_kts")
        if raw_ias is None:
            raw_ias = fs.get("AIRSPEED INDICATED")
        ias_kt = max(0, int(round(float(raw_ias)))) if (raw_ias is not None and math.isfinite(float(raw_ias))) else 0

        raw_og = sc_data.get("on_ground")
        if raw_og is None:
            raw_og = fs.get("SIM ON GROUND")
        on_ground = bool(raw_og) if raw_og is not None else False

        out = {
            "connected": True,
            "lat": round(lat, 6),
            "lon": round(lon, 6),
            "heading_true": heading_true,
            "altitude_ft": altitude_ft,
            "ground_speed_kt": ground_speed_kt,
            "ias_kt": ias_kt,
            "on_ground": on_ground,
        }
        ac_title = str(sc_data.get("aircraft") or "").strip()
        if ac_title:
            out["aircraft"] = ac_title
        return out
    except Exception:
        return empty


def _compute_leg_progress_pct(
    cur_oooi: Optional[Dict[str, Any]],
    active_phase: str,
    remaining_nm: Optional[float],
    total_leg_dist_nm: Optional[float],
    cur_lg: Optional[Dict[str, Any]] = None,
    sim_telem: Optional[Dict[str, Any]] = None,
) -> float:
    """Computes active leg progress percentage (0.0 before OUT, clamped distance progress OUT->IN, 100.0 at IN)."""
    oooi = cur_oooi if isinstance(cur_oooi, dict) else {}
    phase_u = str(active_phase or "").strip().upper()
    if oooi.get("in_min") is not None or oooi.get("in_triggered") or phase_u == "COMPLETED":
        return 100.0
    out_started = bool(
        oooi.get("out_min") is not None
        or oooi.get("out_triggered")
        or phase_u in ("TAXI_OUT", "AIRBORNE", "TAXI_IN")
    )
    if not out_started:
        return 0.0

    dist_to_arr = remaining_nm
    if dist_to_arr is None and isinstance(cur_lg, dict) and isinstance(sim_telem, dict):
        p_lat = sim_telem.get("lat")
        p_lon = sim_telem.get("lon")
        a_lat = cur_lg.get("arr_lat")
        a_lon = cur_lg.get("arr_lon")
        if (
            p_lat is not None and p_lon is not None
            and a_lat is not None and a_lon is not None
            and not (abs(float(p_lat)) < 0.01 and abs(float(p_lon)) < 0.01)
        ):
            try:
                dist_to_arr = _haversine_nm(float(p_lat), float(p_lon), float(a_lat), float(a_lon))
            except Exception:
                dist_to_arr = None

    tot_nm = 0.0
    if total_leg_dist_nm is not None:
        try:
            tot_nm = float(total_leg_dist_nm)
        except Exception:
            tot_nm = 0.0
    if tot_nm <= 1.0 and isinstance(cur_lg, dict):
        try:
            d_lat = cur_lg.get("dep_lat")
            d_lon = cur_lg.get("dep_lon")
            a_lat = cur_lg.get("arr_lat")
            a_lon = cur_lg.get("arr_lon")
            if d_lat is not None and d_lon is not None and a_lat is not None and a_lon is not None:
                tot_nm = _haversine_nm(float(d_lat), float(d_lon), float(a_lat), float(a_lon))
        except Exception:
            tot_nm = 0.0
        if tot_nm <= 1.0:
            try:
                tot_nm = float(cur_lg.get("distance_nm") or 0.0)
            except Exception:
                tot_nm = 0.0

    if dist_to_arr is not None and tot_nm > 1.0:
        raw_pct = (1.0 - (float(dist_to_arr) / max(tot_nm, 1.0))) * 100.0
        return round(max(0.0, min(100.0, raw_pct)), 1)
    if phase_u == "TAXI_IN":
        return 98.0
    if phase_u == "TAXI_OUT":
        return 2.0
    return 0.0


def _get_live_foqa_phase() -> str:
    sc_client = _get_simconnect_client()
    if sc_client is None:
        return "GROUND"
    try:
        mon = getattr(sc_client, "foqa_monitor", None)
        if mon is not None:
            return str(getattr(mon, "phase", "GROUND") or "GROUND")
    except Exception:
        pass
    return "GROUND"


def _resolve_sim_zulu_clock(sim_telem: Optional[Dict[str, Any]] = None, now_utc: Optional[datetime] = None):
    """
    Returns (ref_dt_utc, sim_zulu_available, sim_zulu_min, ref_date_str).
    Uses live MSFS SimConnect Zulu time + Zulu year/month/day whenever connected.
    """
    sys_now = now_utc if isinstance(now_utc, datetime) else datetime.now(timezone.utc)
    if sys_now.tzinfo is None:
        sys_now = sys_now.replace(tzinfo=timezone.utc)
    telem = sim_telem if isinstance(sim_telem, dict) else _get_live_simconnect_data()
    sc_connected = bool(telem.get("connected"))
    z_sec = telem.get("zulu_time_sec")
    if sc_connected and z_sec is not None:
        try:
            z_total_sec = int(round(float(z_sec))) % 86400
            z_min = (z_total_sec // 60) % 1440
            zy = telem.get("zulu_year")
            zm = telem.get("zulu_month")
            zd = telem.get("zulu_day")
            try:
                y = int(zy) if zy and 1970 <= int(zy) <= 2100 else sys_now.year
                mo = int(zm) if zm and 1 <= int(zm) <= 12 else sys_now.month
                da = int(zd) if zd and 1 <= int(zd) <= 31 else sys_now.day
                sim_dt = datetime(y, mo, da, z_min // 60, z_min % 60, z_total_sec % 60, tzinfo=timezone.utc)
            except Exception:
                sim_dt = sys_now.replace(hour=z_min // 60, minute=z_min % 60, second=z_total_sec % 60, microsecond=0)
            return sim_dt, True, z_min, _fmt_sb_date(sim_dt)
        except Exception:
            pass
    return sys_now, False, None, _fmt_sb_date(sys_now)


def _anchor_rotation_legs_unlocked(
    state: Dict[str, Any],
    base_utc_min: int,
    ref_dt: datetime,
    source_mode: str,
    turnaround_min: int = DEFAULT_TURNAROUND_MIN,
    anchored: bool = True,
    sim_clock_pending: bool = False,
):
    legs = state.get("legs") or []
    t_min = max(10, int(turnaround_min or DEFAULT_TURNAROUND_MIN))
    base_norm = int(round(base_utc_min)) % 1440
    ref_cur_min = ref_dt.hour * 60 + ref_dt.minute
    base_day_offset = 1 if (base_norm < ref_cur_min - 120) else 0
    base_abs = (base_day_offset * 1440) + base_norm
    base_midnight = ref_dt.replace(hour=0, minute=0, second=0, microsecond=0)

    total_block = 0
    total_turn = 0
    prev_abs_arr = base_abs
    for idx, lg in enumerate(legs):
        leg_turn = t_min if idx > 0 else 0
        dur_m = _parse_duration_min(lg)
        abs_dep = base_abs if idx == 0 else (prev_abs_arr + leg_turn)
        abs_arr = abs_dep + dur_m
        dep_day_off = max(0, abs_dep // 1440)
        dep_utc_min = abs_dep % 1440
        arr_utc_min = abs_arr % 1440
        dep_dt = base_midnight + timedelta(minutes=abs_dep)
        arr_dt = base_midnight + timedelta(minutes=abs_arr)
        dep_hh = f"{dep_utc_min // 60:02d}"
        dep_mm = f"{dep_utc_min % 60:02d}"
        arr_hh = f"{arr_utc_min // 60:02d}"
        arr_mm = f"{arr_utc_min % 60:02d}"

        dur_fmt = _fmt_dur_hm(dur_m)
        dep_hhmm = f"{dep_hh}:{dep_mm}"
        arr_hhmm = f"{arr_hh}:{arr_mm}"
        lg["duration_min"] = dur_m
        lg["duration_str"] = dur_fmt
        lg["planned_block_min"] = dur_m
        lg["planned_block_formatted"] = dur_fmt
        lg["turnaround_min"] = leg_turn
        lg["original_scheduled_std_min"] = dep_utc_min
        lg["original_scheduled_sta_min"] = arr_utc_min
        lg["original_scheduled_std_hhmm"] = dep_hhmm
        lg["original_scheduled_sta_hhmm"] = arr_hhmm
        lg["effective_std_min"] = dep_utc_min
        lg["effective_sta_min"] = arr_utc_min
        lg["effective_std_hhmm"] = dep_hhmm
        lg["effective_sta_hhmm"] = arr_hhmm
        lg["scheduled_std_min"] = dep_utc_min
        lg["scheduled_sta_min"] = arr_utc_min
        lg["scheduled_std_hhmm"] = dep_hhmm
        lg["scheduled_sta_hhmm"] = arr_hhmm
        lg["scheduled_dep_day_offset"] = dep_day_off
        lg["sched_dep_hh"] = dep_hh
        lg["sched_dep_mm"] = dep_mm
        lg["sched_dep_hhmm"] = dep_hhmm
        lg["sched_date_str"] = _fmt_sb_date(dep_dt)
        lg["sched_std_epoch"] = int(dep_dt.timestamp())
        lg["sched_sta_epoch"] = int(arr_dt.timestamp())
        prev_abs_arr = abs_arr
        total_block += dur_m
        total_turn += leg_turn

    total_rot = total_block + total_turn
    state["turnaround_min"] = t_min
    state["schedule_anchored"] = bool(anchored)
    state["sim_clock_pending"] = bool(sim_clock_pending)
    state["anchored_source"] = str(source_mode or "REAL").upper()
    state["anchored_base_utc_min"] = base_norm if anchored else None
    state["anchored_date_str"] = _fmt_sb_date(base_midnight + timedelta(minutes=base_abs))
    state["total_block_min"] = total_block
    state["total_turnaround_min"] = total_turn
    state["total_rotation_min"] = total_rot
    state["total_rotation_str"] = _fmt_dur_hm(total_rot)
    state["schedule_revision"] = int(state.get("schedule_revision") or 0) + 1


def _reanchor_from_leg_unlocked(
    state: Dict[str, Any],
    start_leg_idx: int,
    new_dep_utc_min: int,
    ref_dt: datetime,
    turnaround_min: Optional[int] = None,
    preserve_original_std: bool = False,
):
    """Cascades STD/STA from `start_leg_idx` through the final leg without modifying completed earlier legs."""
    legs = state.get("legs") or []
    if not legs:
        return
    s_idx = max(0, min(len(legs) - 1, int(start_leg_idx)))
    t_min = max(10, int(
        turnaround_min
        or state.get("turnaround_min")
        or get_default_turnaround_min(state.get("icao_type", ""), state.get("basetype", ""), state.get("aircraft_name", ""))
    ))
    base_norm = int(round(new_dep_utc_min)) % 1440
    ref_cur_min = ref_dt.hour * 60 + ref_dt.minute
    base_day_offset = 1 if (base_norm < ref_cur_min - 120) else 0
    base_abs = (base_day_offset * 1440) + base_norm
    base_midnight = ref_dt.replace(hour=0, minute=0, second=0, microsecond=0)

    prev_abs_arr = base_abs
    first_reanchored = True
    for idx in range(s_idx, len(legs)):
        if _is_leg_completed_unlocked(state, idx):
            continue
        lg = legs[idx]
        leg_turn = t_min if idx > 0 else 0
        dur_m = _parse_duration_min(lg)
        abs_dep = base_abs if first_reanchored else (prev_abs_arr + leg_turn)
        first_reanchored = False
        abs_arr = abs_dep + dur_m
        dep_day_off = max(0, abs_dep // 1440)
        dep_utc_min = abs_dep % 1440
        arr_utc_min = abs_arr % 1440
        dep_dt = base_midnight + timedelta(minutes=abs_dep)
        arr_dt = base_midnight + timedelta(minutes=abs_arr)
        dep_hh = f"{dep_utc_min // 60:02d}"
        dep_mm = f"{dep_utc_min % 60:02d}"
        arr_hh = f"{arr_utc_min // 60:02d}"
        arr_mm = f"{arr_utc_min % 60:02d}"

        dur_fmt = _fmt_dur_hm(dur_m)
        dep_hhmm = f"{dep_hh}:{dep_mm}"
        arr_hhmm = f"{arr_hh}:{arr_mm}"
        lg["duration_min"] = dur_m
        lg["duration_str"] = dur_fmt
        lg["planned_block_min"] = dur_m
        lg["planned_block_formatted"] = dur_fmt
        lg["turnaround_min"] = leg_turn
        if not preserve_original_std or lg.get("original_scheduled_std_min") is None:
            lg["original_scheduled_std_min"] = dep_utc_min
            lg["original_scheduled_sta_min"] = arr_utc_min
            lg["original_scheduled_std_hhmm"] = dep_hhmm
            lg["original_scheduled_sta_hhmm"] = arr_hhmm
        lg["effective_std_min"] = dep_utc_min
        lg["effective_sta_min"] = arr_utc_min
        lg["effective_std_hhmm"] = dep_hhmm
        lg["effective_sta_hhmm"] = arr_hhmm
        lg["scheduled_std_min"] = dep_utc_min
        lg["scheduled_sta_min"] = arr_utc_min
        lg["scheduled_std_hhmm"] = dep_hhmm
        lg["scheduled_sta_hhmm"] = arr_hhmm
        lg["scheduled_dep_day_offset"] = dep_day_off
        lg["sched_dep_hh"] = dep_hh
        lg["sched_dep_mm"] = dep_mm
        lg["sched_dep_hhmm"] = dep_hhmm
        lg["sched_date_str"] = _fmt_sb_date(dep_dt)
        lg["sched_std_epoch"] = int(dep_dt.timestamp())
        lg["sched_sta_epoch"] = int(arr_dt.timestamp())
        prev_abs_arr = abs_arr

    total_block = sum(_parse_duration_min(lg) for lg in legs)
    total_turn = sum(t_min if idx > 0 else 0 for idx in range(len(legs)))
    total_rot = total_block + total_turn
    state["turnaround_min"] = t_min
    state["schedule_anchored"] = True
    state["sim_clock_pending"] = False
    state["total_block_min"] = total_block
    state["total_turnaround_min"] = total_turn
    state["total_rotation_min"] = total_rot
    state["total_rotation_str"] = _fmt_dur_hm(total_rot)
    state["schedule_revision"] = int(state.get("schedule_revision") or 0) + 1


def _shift_schedule_forward_unlocked(
    state: Dict[str, Any],
    start_leg_idx: int,
    delta_sec: float,
    shift_std: bool = True,
    ref_dt: Optional[datetime] = None,
):
    """
    Shifts uncompleted rotation legs forward by exact `delta_sec` seconds (e.g. after PAUSE ROTATION
    or passive MSFS ESC pause) without ever touching MSFS Zulu clock or completed leg history.
    When `shift_std=False` (airborne pause), active leg keeps its actual/scheduled STD while its STA
    and all subsequent legs `k+1..N` shift forward cleanly so arrival punctuality incurs zero penalty.
    """
    legs = state.get("legs") or []
    delta_s = max(0.0, float(delta_sec or 0.0))
    if not legs or delta_s < 1.0:
        return
    s_idx = max(0, min(len(legs) - 1, int(start_leg_idx)))
    delta_m = int(round(delta_s / 60.0))
    for idx in range(s_idx, len(legs)):
        if _is_leg_completed_unlocked(state, idx):
            continue
        lg = legs[idx]
        do_std = bool(shift_std or idx > s_idx)
        if do_std:
            if lg.get("sched_std_epoch") is not None:
                try:
                    new_std_ep = int(round(float(lg["sched_std_epoch"]) + delta_s))
                    std_dt = datetime.fromtimestamp(new_std_ep, tz=timezone.utc)
                    dep_m = std_dt.hour * 60 + std_dt.minute
                    dep_hh = f"{std_dt.hour:02d}"
                    dep_mm = f"{std_dt.minute:02d}"
                    dep_hhmm = f"{dep_hh}:{dep_mm}"
                    lg["sched_std_epoch"] = new_std_ep
                    lg["effective_std_min"] = dep_m
                    lg["scheduled_std_min"] = dep_m
                    lg["effective_std_hhmm"] = dep_hhmm
                    lg["scheduled_std_hhmm"] = dep_hhmm
                    lg["sched_dep_hh"] = dep_hh
                    lg["sched_dep_mm"] = dep_mm
                    lg["sched_dep_hhmm"] = dep_hhmm
                    lg["sched_date_str"] = _fmt_sb_date(std_dt)
                except Exception:
                    pass
            else:
                cur_m = lg.get("effective_std_min") if lg.get("effective_std_min") is not None else lg.get("scheduled_std_min")
                if cur_m is not None:
                    dep_m = (int(cur_m) + delta_m) % 1440
                    dep_hhmm = _fmt_hhmm(dep_m)
                    lg["effective_std_min"] = dep_m
                    lg["scheduled_std_min"] = dep_m
                    lg["effective_std_hhmm"] = dep_hhmm
                    lg["scheduled_std_hhmm"] = dep_hhmm
                    lg["sched_dep_hh"] = dep_hhmm[:2]
                    lg["sched_dep_mm"] = dep_hhmm[3:5]
                    lg["sched_dep_hhmm"] = dep_hhmm
        if lg.get("sched_sta_epoch") is not None:
            try:
                new_sta_ep = int(round(float(lg["sched_sta_epoch"]) + delta_s))
                sta_dt = datetime.fromtimestamp(new_sta_ep, tz=timezone.utc)
                arr_m = sta_dt.hour * 60 + sta_dt.minute
                arr_hhmm = f"{sta_dt.hour:02d}:{sta_dt.minute:02d}"
                lg["sched_sta_epoch"] = new_sta_ep
                lg["effective_sta_min"] = arr_m
                lg["scheduled_sta_min"] = arr_m
                lg["effective_sta_hhmm"] = arr_hhmm
                lg["scheduled_sta_hhmm"] = arr_hhmm
            except Exception:
                pass
        else:
            cur_a = lg.get("effective_sta_min") if lg.get("effective_sta_min") is not None else lg.get("scheduled_sta_min")
            if cur_a is not None:
                arr_m = (int(cur_a) + delta_m) % 1440
                arr_hhmm = _fmt_hhmm(arr_m)
                lg["effective_sta_min"] = arr_m
                lg["scheduled_sta_min"] = arr_m
                lg["effective_sta_hhmm"] = arr_hhmm
                lg["scheduled_sta_hhmm"] = arr_hhmm
    if not shift_std and not _is_leg_completed_unlocked(state, s_idx):
        # Airborne pause: the clock ran while the aircraft did not fly. The in-flight ETA leaves it out
        # of the time flown since takeoff (see _punctuality_live_estimates).
        oooi_map = state.get("oooi_by_leg")
        if isinstance(oooi_map, dict):
            ent = oooi_map.get(str(s_idx))
            if isinstance(ent, dict) and ent.get("off_min") is not None:
                ent["air_paused_sec"] = float(ent.get("air_paused_sec") or 0.0) + delta_s
    state["schedule_revision"] = int(state.get("schedule_revision", 0) or 0) + 1


def _update_anti_spike_sim_rate_unlocked(
    cur_oooi: Dict[str, Any],
    raw_sim_rate_val: float,
    dt_real: float,
    delta_sim_sec: float,
    paused: bool = False,
    in_cockpit: bool = True,
) -> int:
    """
    Mini-Batch 16D Anti-Spike Sim-Rate Verification:
    - Ignores MSFS stutters/freezes/clock catch-up jumps (requires 0.25s <= dt_real <= 2.5s and
      delta_sim_sec <= dt_real * 8.0 for ratio samples).
    - Computes the rolling median over a 10-sample window (>= 5 clean samples required).
    - Only classifies active_sim_rate = 2 or 4 AFTER:
        * explicit SIMULATION RATE SimVar >= 1.75 continuously for >= 5.0 seconds, OR
        * rolling median ratio >= 1.75 continuously for >= 12.0 seconds!
    """
    if paused or not in_cockpit:
        cur_oooi["sr_ratio_window"] = []
        cur_oooi["sr_simvar_accel_sec"] = 0.0
        cur_oooi["sr_ratio_accel_sec"] = 0.0
        cur_oooi["sr_confirmed_rate"] = 1
        return 1

    dt_clean = float(dt_real or 0.0)
    ds_clean = float(delta_sim_sec or 0.0)
    raw_sr = float(raw_sim_rate_val or 1.0)
    if raw_sr < 0.5 or raw_sr > 32.0:
        raw_sr = 1.0

    # Path 1: Explicit SimConnect SIMULATION RATE SimVar (>= 1.75 sustained for >= 5.0s)
    confirmed_sv = 1
    if raw_sr >= 1.75 and 0.0 < dt_clean <= 5.0:
        sv_acc = float(cur_oooi.get("sr_simvar_accel_sec") or 0.0) + dt_clean
        cur_oooi["sr_simvar_accel_sec"] = sv_acc
        if sv_acc >= 5.0:
            confirmed_sv = 4 if raw_sr >= 3.0 else 2
    else:
        cur_oooi["sr_simvar_accel_sec"] = 0.0

    # Path 2: Rolling 10-sample median of clean sim_dt / wall_dt ticks (>= 1.75 sustained for >= 12.0s)
    win = list(cur_oooi.get("sr_ratio_window") or [])
    if 0.25 <= dt_clean <= 2.5 and 0.0 < ds_clean <= (dt_clean * 8.0):
        win.append(round(ds_clean / dt_clean, 3))
        if len(win) > 10:
            win = win[-10:]
        cur_oooi["sr_ratio_window"] = win

    confirmed_med = 1
    if len(win) >= 5 and 0.0 < dt_clean <= 2.5:
        s_win = sorted(win)
        mid = len(s_win) // 2
        med_ratio = s_win[mid] if (len(s_win) % 2 == 1) else 0.5 * (s_win[mid - 1] + s_win[mid])
        if 1.75 <= med_ratio <= 8.0:
            r_acc = float(cur_oooi.get("sr_ratio_accel_sec") or 0.0) + dt_clean
            cur_oooi["sr_ratio_accel_sec"] = r_acc
            if r_acc >= 12.0:
                confirmed_med = 4 if med_ratio >= 3.0 else 2
        else:
            cur_oooi["sr_ratio_accel_sec"] = 0.0
    elif dt_clean > 2.5 or ds_clean > (dt_clean * 8.0):
        # Pause / freeze / resync spike tick: do not advance sustained ratio confirmation
        pass

    confirmed = max(confirmed_sv, confirmed_med)
    cur_oooi["sr_confirmed_rate"] = confirmed
    return confirmed


def _classify_effective_sim_rate(raw_rate: Any = 1.0, ratio: Any = 1.0, paused: bool = False) -> int:
    """Universal Sim-Rate classifier (1, 2 for 1.6<=r<3.0, 4 for r>=3.0; hard ceiling at 4)."""
    if paused:
        return 1
    try:
        rr = float(raw_rate or 1.0)
    except Exception:
        rr = 1.0
    try:
        rt = float(ratio or 1.0)
    except Exception:
        rt = 1.0
    if rr < 0.5 or rr > 32.0:
        rr = 1.0
    if rt < 0.0 or rt > 24.0:
        rt = 1.0
    eff = max(rr, rt)
    if eff >= 3.0:
        return 4
    if eff >= 1.6:
        return 2
    return 1


def _apply_leg_time_compression_unlocked(
    state: Dict[str, Any],
    start_leg_idx: int,
    compressed_gain_sec: float,
    cur_oooi: Optional[Dict[str, Any]] = None,
    ref_dt: Optional[datetime] = None,
) -> float:
    """
    Pulls active leg's effective_sta_utc AND all subsequent unflown legs (k+1..N) earlier by
    exact `compressed_gain_sec` seconds gained while flying at x2 / x4 time compression.
    Preserves exact sub-minute float precision on epochs AND whole-minute parity on HH:MM fields.
    NEVER modifies completed earlier legs or active leg's STD, and NEVER alters MSFS Zulu clock.
    """
    legs = state.get("legs") or []
    gain_s = max(0.0, float(compressed_gain_sec or 0.0))
    if not legs or gain_s < 0.05:
        return 0.0
    s_idx = max(0, min(len(legs) - 1, int(start_leg_idx)))
    prev_total = float((cur_oooi or {}).get("leg_compressed_sec") or 0.0)
    new_total = prev_total + gain_s
    prev_applied_m = int((cur_oooi or {}).get("leg_compressed_applied_min") or 0)
    new_applied_m = int(round(new_total / 60.0))
    delta_min_step = new_applied_m - prev_applied_m
    if isinstance(cur_oooi, dict):
        cur_oooi["leg_compressed_sec"] = new_total
        cur_oooi["leg_compressed_applied_min"] = new_applied_m

    changed = False
    for idx in range(s_idx, len(legs)):
        if _is_leg_completed_unlocked(state, idx):
            continue
        lg = legs[idx]
        if idx > s_idx:
            if lg.get("sched_std_epoch") is not None:
                try:
                    raw_ep = float(lg.get("_sched_std_epoch_exact") if lg.get("_sched_std_epoch_exact") is not None else lg["sched_std_epoch"])
                    new_ep_f = raw_ep - gain_s
                    new_ep = int(round(new_ep_f))
                    lg["_sched_std_epoch_exact"] = new_ep_f
                    lg["sched_std_epoch"] = new_ep
                    std_dt = datetime.fromtimestamp(new_ep, tz=timezone.utc)
                    dep_m = std_dt.hour * 60 + std_dt.minute
                    dep_hh = f"{std_dt.hour:02d}"
                    dep_mm = f"{std_dt.minute:02d}"
                    dep_hhmm = f"{dep_hh}:{dep_mm}"
                    lg["effective_std_min"] = dep_m
                    lg["scheduled_std_min"] = dep_m
                    lg["effective_std_hhmm"] = dep_hhmm
                    lg["scheduled_std_hhmm"] = dep_hhmm
                    lg["sched_dep_hh"] = dep_hh
                    lg["sched_dep_mm"] = dep_mm
                    lg["sched_dep_hhmm"] = dep_hhmm
                    lg["sched_date_str"] = _fmt_sb_date(std_dt)
                    changed = True
                except Exception:
                    pass
            elif delta_min_step > 0:
                cur_m = lg.get("effective_std_min") if lg.get("effective_std_min") is not None else lg.get("scheduled_std_min")
                if cur_m is not None:
                    dep_m = (int(cur_m) - delta_min_step) % 1440
                    dep_hhmm = _fmt_hhmm(dep_m)
                    lg["effective_std_min"] = dep_m
                    lg["scheduled_std_min"] = dep_m
                    lg["effective_std_hhmm"] = dep_hhmm
                    lg["scheduled_std_hhmm"] = dep_hhmm
                    lg["sched_dep_hh"] = dep_hhmm[:2]
                    lg["sched_dep_mm"] = dep_hhmm[3:5]
                    lg["sched_dep_hhmm"] = dep_hhmm
                    changed = True

        if lg.get("sched_sta_epoch") is not None:
            try:
                raw_a_ep = float(lg.get("_sched_sta_epoch_exact") if lg.get("_sched_sta_epoch_exact") is not None else lg["sched_sta_epoch"])
                new_a_f = raw_a_ep - gain_s
                new_a = int(round(new_a_f))
                lg["_sched_sta_epoch_exact"] = new_a_f
                lg["sched_sta_epoch"] = new_a
                sta_dt = datetime.fromtimestamp(new_a, tz=timezone.utc)
                arr_m = sta_dt.hour * 60 + sta_dt.minute
                arr_hhmm = f"{sta_dt.hour:02d}:{sta_dt.minute:02d}"
                lg["effective_sta_min"] = arr_m
                lg["scheduled_sta_min"] = arr_m
                lg["effective_sta_hhmm"] = arr_hhmm
                lg["scheduled_sta_hhmm"] = arr_hhmm
                changed = True
            except Exception:
                pass
        elif delta_min_step > 0:
            cur_a = lg.get("effective_sta_min") if lg.get("effective_sta_min") is not None else lg.get("scheduled_sta_min")
            if cur_a is not None:
                arr_m = (int(cur_a) - delta_min_step) % 1440
                arr_hhmm = _fmt_hhmm(arr_m)
                lg["effective_sta_min"] = arr_m
                lg["scheduled_sta_min"] = arr_m
                lg["effective_sta_hhmm"] = arr_hhmm
                lg["scheduled_sta_hhmm"] = arr_hhmm
                changed = True

    if changed and delta_min_step > 0:
        state["schedule_revision"] = int(state.get("schedule_revision", 0) or 0) + 1
    return gain_s


def _apply_adaptive_out_anchor_unlocked(
    state: Dict[str, Any],
    leg_idx: int,
    actual_out_min: int,
    ref_dt: datetime,
    oooi_entry: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Zero-config adaptive pushback anchoring triggered once when `OUT` (or synthesized `OFF`) occurs:
      - Scenario 1 (Fast / Instant prep: actual_out < original_std):
          effective_std = actual_out, effective_sta = actual_out + planned_block_min, cascade Leg k+1..N.
      - Scenario 2A (GSX + ATC within +10m IATA departure grace: 0 <= delta <= +10):
          effective_std = actual_out, effective_sta = actual_out + planned_block_min, cascade Leg k+1..N (0 penalty).
      - Scenario 2B (Late pushback beyond +10m grace: delta > +10):
          effective_std = original_std + 10, effective_sta = effective_std + planned_block_min, cascade Leg k+1..N
          (only excess delay beyond +10m grace carries forward).
    """
    legs = state.get("legs") or []
    if not legs or leg_idx < 0 or leg_idx >= len(legs):
        return {"applied": False}
    lg = legs[leg_idx]
    act_out_norm = int(actual_out_min) % 1440
    orig_std = lg.get("original_scheduled_std_min")
    if orig_std is None:
        orig_std = lg.get("effective_std_min")
    if orig_std is None:
        orig_std = lg.get("scheduled_std_min")

    if orig_std is None:
        raw_out_delta = 0
        new_eff_std = act_out_norm
        anchor_mode = "AUTO_UNANCHORED"
    else:
        raw_out_delta = _circular_min_diff(act_out_norm, int(orig_std))
        if raw_out_delta < 0:
            new_eff_std = act_out_norm
            anchor_mode = "INSTANT_EARLY"
        elif raw_out_delta <= IATA_DEP_GRACE_MIN:
            new_eff_std = act_out_norm
            anchor_mode = "GRACE_ABSORBED"
        else:
            new_eff_std = (int(orig_std) + IATA_DEP_GRACE_MIN) % 1440
            anchor_mode = "EXCESS_DELAY_CARRIED"

    _reanchor_from_leg_unlocked(
        state,
        leg_idx,
        new_eff_std,
        ref_dt,
        preserve_original_std=True,
    )
    if isinstance(oooi_entry, dict):
        oooi_entry["out_reanchored"] = True
        oooi_entry["out_anchor_mode"] = anchor_mode
        oooi_entry["raw_out_delta_min"] = int(raw_out_delta)
    _save_active_rotation_to_disk_unlocked(state)
    return {
        "applied": True,
        "mode": anchor_mode,
        "raw_out_delta_min": int(raw_out_delta),
        "effective_std_min": int(new_eff_std),
        "effective_sta_min": lg.get("effective_sta_min"),
    }


OFP_STD_MATCH_TOLERANCE_MIN = 5
OFP_STD_SET_ASIDE_MAX_KEYS = 16


def _ofp_std_key(ofp: Optional[Dict[str, Any]]) -> str:
    """Identifies one SimBrief OFP and the departure time it was planned for."""
    if not isinstance(ofp, dict):
        return ""
    out = str(ofp.get("sched_out_utc") or "").strip().upper().rstrip("Z").strip()[:5]
    if ":" not in out:
        return ""
    try:
        gen = int(ofp.get("time_generated") or 0)
    except (TypeError, ValueError):
        gen = 0
    return "|".join((
        str(ofp.get("orig_icao") or "").strip().upper(),
        str(ofp.get("dest_icao") or "").strip().upper(),
        out,
        str(gen),
    ))


def _set_aside_mismatched_ofp_departures_unlocked(state: Dict[str, Any], extra_ofps=()) -> None:
    """Called when the pilot puts the schedule on another clock (REAL / SIM / CUSTOM, SYNC TO SIM).

    An OFP planned for another departure time must no longer move the schedule back: its key goes to
    state["ofp_std_set_aside_keys"] and its leg shows the time it was planned for (ofp_std_stale_hhmm)
    until the leg is sent to SimBrief again. An OFP that matches the new schedule is followed as before.
    """
    legs = state.get("legs") or []
    if not legs:
        return
    keys = [k for k in (state.get("ofp_std_set_aside_keys") or []) if isinstance(k, str)]
    cands = []
    for k_idx, ofp in (state.get("ofp_by_leg") or {}).items():
        cands.append((k_idx, ofp))
    for ofp in (state.get("active_ofp"), _LATEST_SIMBRIEF_OFP_BRIEFING) + tuple(extra_ofps or ()):
        cands.append((None, ofp))
    oooi_map = state.get("oooi_by_leg") or {}
    changed = False
    for k_idx, ofp in cands:
        key = _ofp_std_key(ofp)
        if not key:
            continue
        orig, dest, out_hhmm = key.split("|")[:3]
        idx = -1
        if k_idx is not None:
            try:
                idx = int(k_idx)
            except (TypeError, ValueError):
                idx = -1
        if not (0 <= idx < len(legs)) or str(legs[idx].get("dep_icao") or "").upper() != orig or str(legs[idx].get("arr_icao") or "").upper() != dest:
            idx = next(
                (
                    i for i, lg in enumerate(legs)
                    if str(lg.get("dep_icao") or "").upper() == orig
                    and str(lg.get("arr_icao") or "").upper() == dest
                    and not _is_leg_completed_unlocked(state, i)
                ),
                -1,
            )
        if idx < 0 or _is_leg_completed_unlocked(state, idx):
            continue
        leg_oooi = oooi_map.get(str(idx)) if isinstance(oooi_map, dict) else None
        if isinstance(leg_oooi, dict) and (leg_oooi.get("out_min") is not None or leg_oooi.get("off_min") is not None):
            continue
        lg = legs[idx]
        sb_min = _parse_hhmm_to_min_opt(out_hhmm)
        leg_std = lg.get("effective_std_min") if lg.get("effective_std_min") is not None else lg.get("scheduled_std_min")
        if sb_min is None or leg_std is None:
            continue
        if abs(_circular_min_diff(int(sb_min), int(leg_std))) > OFP_STD_MATCH_TOLERANCE_MIN:
            if key not in keys:
                keys.append(key)
                changed = True
            lg["ofp_std_stale_hhmm"] = _fmt_hhmm(int(sb_min))
            lg.pop("simbrief_std_min", None)
            lg.pop("simbrief_std_hhmm", None)
        else:
            if key in keys:
                keys.remove(key)
                changed = True
            lg.pop("ofp_std_stale_hhmm", None)
    if changed:
        state["ofp_std_set_aside_keys"] = keys[-OFP_STD_SET_ASIDE_MAX_KEYS:]


def _apply_simbrief_ofp_block_time_unlocked(
    state: Dict[str, Any],
    leg_idx: int,
    ofp_dict: Optional[Dict[str, Any]],
    ref_dt: Optional[datetime] = None,
) -> bool:
    """
    Immediately overrides leg `planned_block_min` / `duration_min` with authoritative SimBrief OFP block time:
      simbrief_block_min = ete_min + max(taxi_out_min, 15) + max(taxi_in_min, 6)
    Updates `effective_sta_min` / `scheduled_sta_min` without shifting `effective_std_min`,
    cascades subsequent unflown legs k+1..N, and bumps `schedule_revision`.
    """
    legs = state.get("legs") or []
    if not legs or leg_idx < 0 or leg_idx >= len(legs):
        return False
    if _is_leg_completed_unlocked(state, leg_idx):
        return False
    lg = legs[leg_idx]
    comp = _extract_simbrief_ofp_block_components(
        ofp_dict,
        dep_icao=str(lg.get("dep_icao") or ""),
        arr_icao=str(lg.get("arr_icao") or ""),
    )
    if not comp:
        return False

    new_blk = int(comp["planned_block_min"])
    new_fmt = str(comp["planned_block_formatted"])
    prev_blk = int(lg.get("planned_block_min") or lg.get("duration_min") or 0)

    lg["duration_min"] = new_blk
    lg["duration_str"] = new_fmt
    lg["planned_block_min"] = new_blk
    lg["planned_block_formatted"] = new_fmt
    lg["airborne_ete_min"] = int(comp["ete_min"])
    lg["taxi_out_min"] = int(comp["taxi_out_min"])
    lg["taxi_in_min"] = int(comp["taxi_in_min"])
    lg["block_source"] = "SIMBRIEF_OFP"

    # v2.0.1: Sync authoritative SimBrief scheduled departure (sched_out_utc) onto the leg so
    # Smart Dispatch always preserves the true SimBrief Scheduled STD/STA separately from Actual OUT.
    sb_std_min: Optional[int] = None
    raw_sb_out = str(ofp_dict.get("sched_out_utc") or "").strip().upper().rstrip("Z").strip()
    if ":" in raw_sb_out:
        sb_std_min = _parse_hhmm_to_min_opt(raw_sb_out[:5])
    if sb_std_min is not None and _ofp_std_key(ofp_dict) in (state.get("ofp_std_set_aside_keys") or []):
        # The pilot moved the schedule to another clock after this OFP was made: keep the block time only.
        sb_std_min = None
    elif sb_std_min is not None:
        lg.pop("ofp_std_stale_hhmm", None)
    if sb_std_min is not None:
        sb_std_hhmm = _fmt_hhmm(sb_std_min)
        sb_sta_min = (sb_std_min + new_blk) % 1440
        sb_sta_hhmm = _fmt_hhmm(sb_sta_min)
        lg["simbrief_std_min"] = sb_std_min
        lg["simbrief_std_hhmm"] = sb_std_hhmm
        lg["original_scheduled_std_min"] = sb_std_min
        lg["original_scheduled_std_hhmm"] = sb_std_hhmm
        lg["original_scheduled_sta_min"] = sb_sta_min
        lg["original_scheduled_sta_hhmm"] = sb_sta_hhmm

    oooi_map_sb = state.get("oooi_by_leg") or {}
    leg_oooi_sb = oooi_map_sb.get(str(int(leg_idx))) if isinstance(oooi_map_sb, dict) else None
    leg_has_pushed_back = bool(
        isinstance(leg_oooi_sb, dict)
        and (leg_oooi_sb.get("out_min") is not None or leg_oooi_sb.get("off_min") is not None)
    )

    cur_std = lg.get("effective_std_min")
    if cur_std is None:
        cur_std = lg.get("scheduled_std_min")
    if not leg_has_pushed_back and sb_std_min is not None:
        # Pre-departure OFP matched: anchor active schedule directly on SimBrief STD (+ cascade Leg k+1..N)
        eff_ref = ref_dt or datetime.now(timezone.utc)
        _reanchor_from_leg_unlocked(
            state,
            leg_idx,
            int(sb_std_min),
            eff_ref,
            preserve_original_std=False,
        )
    elif not leg_has_pushed_back and cur_std is not None and state.get("schedule_anchored"):
        if new_blk != prev_blk or lg.get("effective_sta_min") is None:
            eff_ref = ref_dt or datetime.now(timezone.utc)
            _reanchor_from_leg_unlocked(
                state,
                leg_idx,
                int(cur_std),
                eff_ref,
                preserve_original_std=True,
            )
    elif leg_has_pushed_back and new_blk != prev_blk and prev_blk > 0 and state.get("schedule_anchored"):
        # CRITICAL (17E P0): Leg has already pushed back / taken off -> NEVER re-anchor from cur_std + block
        # (which wipes airborne pause compensation & Sim-Rate x2/x4 time compression and wraps dates past midnight!).
        # Apply ONLY the incremental block-time delta to STA and subsequent uncompleted legs k+1..N.
        blk_delta_sec = float(new_blk - prev_blk) * 60.0
        for _bi in range(leg_idx, len(legs)):
            if _is_leg_completed_unlocked(state, _bi):
                continue
            _blg = legs[_bi]
            if _bi > leg_idx:
                if _blg.get("sched_std_epoch") is not None:
                    try:
                        _nstd_ep = int(round(float(_blg["sched_std_epoch"]) + blk_delta_sec))
                        _nstd_dt = datetime.fromtimestamp(_nstd_ep, tz=timezone.utc)
                        _ndep_m = _nstd_dt.hour * 60 + _nstd_dt.minute
                        _ndep_hh = f"{_nstd_dt.hour:02d}"
                        _ndep_mm = f"{_nstd_dt.minute:02d}"
                        _ndep_hhmm = f"{_ndep_hh}:{_ndep_mm}"
                        _blg["sched_std_epoch"] = _nstd_ep
                        if _blg.get("_sched_std_epoch_exact") is not None:
                            _blg["_sched_std_epoch_exact"] = float(_blg["_sched_std_epoch_exact"]) + blk_delta_sec
                        _blg["effective_std_min"] = _ndep_m
                        _blg["scheduled_std_min"] = _ndep_m
                        _blg["effective_std_hhmm"] = _ndep_hhmm
                        _blg["scheduled_std_hhmm"] = _ndep_hhmm
                        _blg["sched_dep_hh"] = _ndep_hh
                        _blg["sched_dep_mm"] = _ndep_mm
                        _blg["sched_dep_hhmm"] = _ndep_hhmm
                        _blg["sched_date_str"] = _fmt_sb_date(_nstd_dt)
                    except Exception:
                        pass
                else:
                    _cm = _blg.get("effective_std_min") if _blg.get("effective_std_min") is not None else _blg.get("scheduled_std_min")
                    if _cm is not None:
                        _ndep_m = (int(_cm) + (new_blk - prev_blk)) % 1440
                        _ndep_hhmm = _fmt_hhmm(_ndep_m)
                        _blg["effective_std_min"] = _ndep_m
                        _blg["scheduled_std_min"] = _ndep_m
                        _blg["effective_std_hhmm"] = _ndep_hhmm
                        _blg["scheduled_std_hhmm"] = _ndep_hhmm
                        _blg["sched_dep_hh"] = _ndep_hhmm[:2]
                        _blg["sched_dep_mm"] = _ndep_hhmm[3:5]
                        _blg["sched_dep_hhmm"] = _ndep_hhmm
            if _blg.get("sched_sta_epoch") is not None:
                try:
                    _nsta_ep = int(round(float(_blg["sched_sta_epoch"]) + blk_delta_sec))
                    _nsta_dt = datetime.fromtimestamp(_nsta_ep, tz=timezone.utc)
                    _narr_m = _nsta_dt.hour * 60 + _nsta_dt.minute
                    _narr_hhmm = f"{_nsta_dt.hour:02d}:{_nsta_dt.minute:02d}"
                    _blg["sched_sta_epoch"] = _nsta_ep
                    if _blg.get("_sched_sta_epoch_exact") is not None:
                        _blg["_sched_sta_epoch_exact"] = float(_blg["_sched_sta_epoch_exact"]) + blk_delta_sec
                    _blg["effective_sta_min"] = _narr_m
                    _blg["scheduled_sta_min"] = _narr_m
                    _blg["effective_sta_hhmm"] = _narr_hhmm
                    _blg["scheduled_sta_hhmm"] = _narr_hhmm
                except Exception:
                    pass
            else:
                _ca = _blg.get("effective_sta_min") if _blg.get("effective_sta_min") is not None else _blg.get("scheduled_sta_min")
                if _ca is not None:
                    _narr_m = (int(_ca) + (new_blk - prev_blk)) % 1440
                    _narr_hhmm = _fmt_hhmm(_narr_m)
                    _blg["effective_sta_min"] = _narr_m
                    _blg["scheduled_sta_min"] = _narr_m
                    _blg["effective_sta_hhmm"] = _narr_hhmm
                    _blg["scheduled_sta_hhmm"] = _narr_hhmm
        state["total_block_min"] = sum(_parse_duration_min(x) for x in legs)
        t_m = int(state.get("turnaround_min") or DEFAULT_TURNAROUND_MIN)
        tot_t = sum(t_m if i > 0 else 0 for i in range(len(legs)))
        state["total_turnaround_min"] = tot_t
        state["total_rotation_min"] = state["total_block_min"] + tot_t
        state["total_rotation_str"] = _fmt_dur_hm(state["total_rotation_min"])
        state["schedule_revision"] = int(state.get("schedule_revision") or 0) + 1
    elif new_blk != prev_blk or (not leg_has_pushed_back and sb_std_min is not None):
        state["total_block_min"] = sum(_parse_duration_min(x) for x in legs)
        t_m = int(state.get("turnaround_min") or DEFAULT_TURNAROUND_MIN)
        tot_t = sum(t_m if i > 0 else 0 for i in range(len(legs)))
        state["total_turnaround_min"] = tot_t
        state["total_rotation_min"] = state["total_block_min"] + tot_t
        state["total_rotation_str"] = _fmt_dur_hm(state["total_rotation_min"])
        state["schedule_revision"] = int(state.get("schedule_revision") or 0) + 1
    return True


def _ensure_oooi_entry(oooi_map: Dict[str, Any], idx: int) -> Dict[str, Any]:
    k = str(int(idx))
    ent = oooi_map.get(k)
    defaults = {
        "out_min": None,
        "off_min": None,
        "on_min": None,
        "in_min": None,
        "out_hhmm": "",
        "off_hhmm": "",
        "on_hhmm": "",
        "in_hhmm": "",
        "phase": "SCHEDULED",
        "out_synthesized_from_off": False,
        "out_reanchored": False,
        "out_anchor_mode": "",
        "raw_out_delta_min": None,
        "final_delta_min": None,
        "airborne_tick_streak": 0,
        "airborne_ticks_total": 0,
        "pending_off_min": None,
        "pending_off_lat": None,
        "pending_off_lon": None,
        "pending_off_ts": None,
        "off_ts": None,
        "off_lat": None,
        "off_lon": None,
        "on_ts": None,
        "on_lat": None,
        "on_lon": None,
        "max_agl_ft": 0.0,
        "max_dist_from_off_nm": 0.0,
        "airborne_sec": 0.0,
        "was_airborne": False,
        "max_airborne_gs_kt": 0.0,
        "last_airborne_vs_fpm": None,
        "touchdown_captured": False,
        "touchdown_fpm": None,
        "slowed_on_ground": False,
        "off_sim_session_id": None,
        "last_lat": None,
        "last_lon": None,
        "last_gs": 0.0,
        "last_on_ground": None,
        "last_zulu_min": None,
        "last_zulu_sec": None,
        "last_abs_time_sec": None,
        "leg_compressed_sec": 0.0,
        "leg_compressed_applied_min": 0,
        "zulu_compressed_sec": 0.0,
        "accelerated_seconds": 0.0,
        "accelerated_x4_seconds": 0.0,
        "max_sim_rate_used": 1,
        "active_sim_rate": 1,
        "sr_ratio_window": [],
        "sr_simvar_accel_sec": 0.0,
        "sr_ratio_accel_sec": 0.0,
        "sr_confirmed_rate": 1,
        "last_sim_date_str": "",
        "last_aircraft_title": "",
        "last_tick_ts": None,
        "pbrake_stop_since_ts": None,
        "pbrake_stop_sim_sec": 0.0,
        "diverted": False,
        "actual_arr_icao": "",
        "in_triggered": False,
        "actual_in_zulu": "",
        "logbook_recorded": False,
    }
    if not isinstance(ent, dict):
        ent = dict(defaults)
        oooi_map[k] = ent
    else:
        for dk, dv in defaults.items():
            if dk not in ent:
                ent[dk] = dv
    return ent


def _sanitize_unfinished_oooi_after_crash_unlocked(
    state: Dict[str, Any],
    reason: str = "crash_or_disconnect",
) -> int:
    """
    Mini-Batch 17B Crash / SimConnect Disconnect Guard:
    Resets any uncompleted leg's partial mid-flight OOOI (`out_min`/`off_min`/`on_min`)
    cleanly back to STANDBY/RESUMABLE so a subsequent MSFS/SceneryX restart can NEVER
    falsely synthesize ON/IN, mark DIVERTED, or log a bogus zero-telemetry flight.
    Already-completed legs remain 100% immutable.
    """
    if not isinstance(state, dict):
        return 0
    legs = state.get("legs") or []
    oooi_map = state.get("oooi_by_leg")
    if not isinstance(oooi_map, dict) or not legs:
        return 0
    foqa_map = state.get("foqa_by_leg") if isinstance(state.get("foqa_by_leg"), dict) else None
    reset_cnt = 0
    for idx, lg in enumerate(legs):
        if _is_leg_completed_unlocked(state, idx):
            continue
        k = str(idx)
        o = oooi_map.get(k)
        if not isinstance(o, dict):
            continue
        had_partial = bool(
            o.get("out_min") is not None
            or o.get("off_min") is not None
            or o.get("on_min") is not None
            or o.get("was_airborne")
            or o.get("touchdown_captured")
            or o.get("diverted")
        )
        if not had_partial:
            continue
        o["out_min"] = None
        o["out_hhmm"] = ""
        o["off_min"] = None
        o["off_hhmm"] = ""
        o["on_min"] = None
        o["on_hhmm"] = ""
        o["in_min"] = None
        o["in_hhmm"] = ""
        o["actual_in_zulu"] = ""
        o["in_triggered"] = False
        o["out_synthesized_from_off"] = False
        o["out_reanchored"] = False
        o["out_anchor_mode"] = ""
        o["raw_out_delta_min"] = None
        o["final_delta_min"] = None
        o["airborne_tick_streak"] = 0
        o["airborne_ticks_total"] = 0
        o["pending_off_min"] = None
        o["pending_off_lat"] = None
        o["pending_off_lon"] = None
        o["pending_off_ts"] = None
        o["off_ts"] = None
        o["off_lat"] = None
        o["off_lon"] = None
        o["on_ts"] = None
        o["on_lat"] = None
        o["on_lon"] = None
        o["max_agl_ft"] = 0.0
        o["max_dist_from_off_nm"] = 0.0
        o["airborne_sec"] = 0.0
        o["was_airborne"] = False
        o["max_airborne_gs_kt"] = 0.0
        o["last_airborne_vs_fpm"] = None
        o["touchdown_captured"] = False
        o["touchdown_fpm"] = None
        o["slowed_on_ground"] = False
        o["off_sim_session_id"] = None
        o["pbrake_stop_since_ts"] = None
        o["pbrake_stop_sim_sec"] = 0.0
        o["diverted"] = False
        o["actual_arr_icao"] = ""
        o["phase"] = "TURNAROUND" if idx > 0 else "PREFLIGHT"
        if isinstance(lg, dict):
            if str(lg.get("status") or "").upper() != "COMPLETED":
                lg["status"] = "SCHEDULED"
            lg.pop("foqa_telemetry", None)
        if foqa_map is not None:
            foqa_map.pop(k, None)
        reset_cnt += 1
    if reset_cnt > 0:
        print(f"[OOOI-17B] Sanitized {reset_cnt} unfinished leg(s) after {reason} (kept RESUMABLE, zero bogus completion)")
    return reset_cnt


def _extract_valid_negative_td_fpm(oooi: Dict[str, Any], foqa_telem: Optional[Dict[str, Any]] = None) -> Optional[float]:
    """Returns a verified finite negative touchdown vertical speed (fpm < 0.0) or None."""
    candidates = []
    if isinstance(foqa_telem, dict):
        candidates.append(foqa_telem.get("touchdown_fpm"))
    if isinstance(oooi, dict):
        candidates.append(oooi.get("touchdown_fpm"))
    for raw in candidates:
        if raw is None:
            continue
        try:
            val = float(raw)
            if math.isfinite(val) and val < 0.0:
                return round(val, 1)
        except (TypeError, ValueError):
            continue
    return None


def _validate_real_flight_for_logbook(
    oooi: Dict[str, Any],
    lg: Dict[str, Any],
    foqa_telem: Optional[Dict[str, Any]] = None,
    require_touchdown_fpm: bool = True,
    require_slowed_on_ground: bool = False,
) -> Tuple[bool, str, float]:
    """
    Mini-Batch 17B Strict Anti-Fake-Flight & Anti-Crash-Completion Physical Validation:
    Rejects cockpit spawns, GateFinder/Slew repositionings, single-tick spikes, aborted taxis,
    AND mid-flight MSFS/SceneryX crashes/disconnects lacking a real touchdown + ground slowdown.
    Returns (is_valid, reason, flown_distance_nm).
    """
    if oooi.get("off_min") is None or oooi.get("on_min") is None:
        return False, "missing_off_or_on", 0.0
    if int(oooi.get("airborne_ticks_total") or 0) < 3:
        return False, "insufficient_airborne_ticks", 0.0
    max_agl = float(oooi.get("max_agl_ft") or 0.0)
    max_air_gs = float(oooi.get("max_airborne_gs_kt") or 0.0)
    was_airborne = bool(oooi.get("was_airborne")) or (max_agl > 300.0 and max_air_gs > 60.0)
    if not was_airborne or max_agl <= 300.0:
        return False, f"not_genuinely_airborne(agl={max_agl:.0f}ft,gs={max_air_gs:.0f}kt)", 0.0

    air_sec = float(oooi.get("airborne_sec") or 0.0)
    planned_dist = float(lg.get("distance_nm") or 0.0)
    min_air_sec = 180.0 if (0.0 < planned_dist < 25.0 and max_agl > 300.0) else 300.0
    if air_sec < min_air_sec:
        return False, f"airborne_too_short({air_sec:.0f}s<{min_air_sec:.0f}s)", 0.0

    # A resumed leg that landed while SceneryX was not watching has no touchdown rate: accepted, flagged, and kept off the ranking.
    if require_touchdown_fpm and not oooi.get("landing_unobserved"):
        valid_td_fpm = _extract_valid_negative_td_fpm(oooi, foqa_telem)
        if valid_td_fpm is None:
            return False, "missing_valid_touchdown_fpm", 0.0

    if require_slowed_on_ground:
        slowed = bool(oooi.get("slowed_on_ground")) or (
            oooi.get("last_on_ground") is True and float(oooi.get("last_gs") or 0.0) < 25.0
        )
        if not slowed:
            return False, "not_slowed_on_ground", 0.0

    direct_nm = 0.0
    if (
        oooi.get("off_lat") is not None and oooi.get("off_lon") is not None
        and oooi.get("on_lat") is not None and oooi.get("on_lon") is not None
    ):
        try:
            direct_nm = _haversine_nm(
                float(oooi["off_lat"]), float(oooi["off_lon"]),
                float(oooi["on_lat"]), float(oooi["on_lon"]),
            )
        except Exception:
            direct_nm = 0.0
    flown_nm = max(direct_nm, float(oooi.get("max_dist_from_off_nm") or 0.0))
    if flown_nm < 10.0:
        return False, f"distance_too_short({flown_nm:.1f}nm<10nm)", flown_nm

    return True, "ok", flown_nm


def _finalize_completed_leg_to_logbook_unlocked(
    state: Dict[str, Any],
    leg_idx: int,
    oooi: Dict[str, Any],
    lg: Dict[str, Any],
    db_path: Optional[str] = None,
    sync_visits: bool = True,
) -> Dict[str, Any]:
    """
    Validates strict physical flight + touchdown telemetry criteria, verifies nominal arrival vs
    true diversion (>15 NM from planned arr_icao AND >15 NM from dep_icao -> nearest airport <=10 NM),
    and idempotently writes the completed SceneryX Dispatched leg into SQLite logbook.db.
    """
    if oooi.get("logbook_recorded"):
        return {"recorded": False, "reason": "already_recorded"}

    foqa_telem_pre = (state.get("foqa_by_leg") or {}).get(str(leg_idx))
    if not isinstance(foqa_telem_pre, dict):
        foqa_telem_pre = lg.get("foqa_telemetry") if isinstance(lg.get("foqa_telemetry"), dict) else {}

    is_valid, reason, flown_nm = _validate_real_flight_for_logbook(
        oooi,
        lg,
        foqa_telem=foqa_telem_pre,
        require_touchdown_fpm=True,
        require_slowed_on_ground=True,
    )
    if not is_valid:
        return {"recorded": False, "reason": reason}

    try:
        import logbook_db
    except Exception as e:
        print(f"[Logbook] Module unavailable: {e}")
        return {"recorded": False, "reason": f"import_error:{e}"}

    dep_icao = str(lg.get("dep_icao") or "").strip().upper()
    planned_arr = str(lg.get("arr_icao") or "").strip().upper()
    actual_arr = planned_arr
    diverted = False

    # Mini-Batch 17B True DIVERTED Rule:
    # Only flag DIVERTED after verified touchdown + Gate IN when landing coords are
    # > 15 NM from planned arrival ICAO AND > 15 NM from departure ICAO.
    on_lat = oooi.get("on_lat") if oooi.get("on_lat") is not None else oooi.get("last_lat")
    on_lon = oooi.get("on_lon") if oooi.get("on_lon") is not None else oooi.get("last_lon")
    p_arr_lat = lg.get("arr_lat")
    p_arr_lon = lg.get("arr_lon")
    if (p_arr_lat is None or p_arr_lon is None) and planned_arr:
        pm = logbook_db.enrich_airport_meta(planned_arr)
        p_arr_lat, p_arr_lon = pm.get("lat"), pm.get("lon")
    p_dep_lat = lg.get("dep_lat")
    p_dep_lon = lg.get("dep_lon")
    if (p_dep_lat is None or p_dep_lon is None) and dep_icao:
        dm = logbook_db.enrich_airport_meta(dep_icao)
        p_dep_lat, p_dep_lon = dm.get("lat"), dm.get("lon")

    if on_lat is not None and on_lon is not None and p_arr_lat is not None and p_arr_lon is not None:
        try:
            dist_to_planned = _haversine_nm(float(on_lat), float(on_lon), float(p_arr_lat), float(p_arr_lon))
            dist_to_dep = (
                _haversine_nm(float(on_lat), float(on_lon), float(p_dep_lat), float(p_dep_lon))
                if (p_dep_lat is not None and p_dep_lon is not None)
                else None
            )
            if dist_to_planned > 15.0 and (dist_to_dep is None or dist_to_dep > 15.0):
                diverted = True
                nearest = logbook_db.find_nearest_airport(float(on_lat), float(on_lon), max_nm=10.0)
                if nearest and nearest.get("icao"):
                    actual_arr = str(nearest["icao"]).upper()
        except Exception:
            pass

    oooi["diverted"] = diverted
    oooi["actual_arr_icao"] = actual_arr

    if diverted:
        punct_status = "DIVERTED"
        punct_delta = None
        oooi["final_delta_min"] = None
    else:
        p_info = _classify_punctuality_delta(oooi.get("final_delta_min"))
        punct_status = p_info["status"] if p_info["status"] != "PENDING" else "ON_TIME"
        punct_delta = p_info["delta_min"] if oooi.get("final_delta_min") is not None else 0

    air_min = max(1, int(round(float(oooi.get("airborne_sec") or 0.0) / 60.0)))
    out_m = oooi.get("out_min")
    in_m = oooi.get("in_min")
    if out_m is not None and in_m is not None:
        blk_diff = _circular_min_diff(int(in_m), int(out_m))
        if blk_diff <= 0:
            blk_diff = air_min
        actual_block_min = max(air_min, blk_diff)
    else:
        actual_block_min = air_min

    sched_block_min = _parse_duration_min(lg)
    dist_record = round(flown_nm, 1) if diverted else round(float(lg.get("distance_nm") or flown_nm), 1)
    rot_id = str(state.get("rotation_id") or "").strip() or f"rot_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{int(time.time() * 1000) % 10000:04d}"
    leg_uid = f"{rot_id}:L{int(leg_idx)}:{dep_icao}:{actual_arr}"

    legs_list = state.get("legs") or []
    planned_legs = max(1, min(4, len(legs_list) or int(state.get("total_legs") or 1)))

    # Step A/B (Mini-Batch 12D): Compute deterministic FOQA Leg Score & Multi-Leg Rotation Duty Summary
    foqa_result = None
    duty_summary = None
    try:
        import foqa_scoring
        foqa_telem = dict(foqa_telem_pre) if isinstance(foqa_telem_pre, dict) else {}
        if foqa_telem.get("touchdown_fpm") is None:
            _v_td = _extract_valid_negative_td_fpm(oooi, foqa_telem)
            if _v_td is not None:
                foqa_telem["touchdown_fpm"] = _v_td
        prev_delay = 0.0
        if int(leg_idx) >= 1:
            prev_o = (state.get("oooi_by_leg") or {}).get(str(int(leg_idx) - 1)) or {}
            if prev_o.get("final_delta_min") is not None:
                prev_delay = max(0.0, float(prev_o.get("final_delta_min") or 0.0))
        leg_ofp_dict = _resolve_leg_ofp_dict(state, leg_idx)
        ofp_min_res = foqa_scoring.extract_ofp_min_reserve_kg(leg_ofp_dict)
        planned_arr_rwy_ofp = str(
            (leg_ofp_dict or {}).get("dest_rwy")
            or lg.get("dest_rwy")
            or ""
        ).strip().upper()
        if planned_arr_rwy_ofp and not foqa_telem.get("planned_arr_runway"):
            foqa_telem["planned_arr_runway"] = planned_arr_rwy_ofp
        ac_icao_str = str(state.get("icao_type") or state.get("basetype") or "").strip().upper()
        ac_title_str = str(oooi.get("last_aircraft_title") or state.get("aircraft_name") or "").strip()
        is_wb = None
        try:
            import foqa_capture
            is_wb = foqa_capture.is_widebody_aircraft(ac_icao_str, ac_title_str)
        except Exception:
            pass
        foqa_result = foqa_scoring.evaluate_leg_foqa(
            foqa_telem,
            arr_delta_min=punct_delta,
            leg_index=int(leg_idx),
            prev_leg_inherited_delay_min=prev_delay,
            diverted=diverted,
            ofp_min_reserve_kg=ofp_min_res,
            is_widebody=is_wb,
            aircraft_icao=ac_icao_str,
            aircraft_title=ac_title_str,
            arr_icao=actual_arr,
            planned_arr_icao=planned_arr,
        )
        foqa_result["leg_index"] = int(leg_idx)
        foqa_result["dep_icao"] = dep_icao
        foqa_result["arr_icao"] = actual_arr
        if planned_arr_rwy_ofp:
            foqa_result["planned_arr_runway"] = planned_arr_rwy_ofp
        # Informational x2/x4 Sim-Rate tagging ONLY (Mini-Batch 16D: requires >= 60.0 cumulative confirmed seconds!) — ZERO FOQA or Punctuality deduction!
        max_sr_used = int(oooi.get("max_sim_rate_used") or 1)
        acc_sec_used = float(oooi.get("accelerated_seconds") or 0.0)
        acc_x4_sec = float(oooi.get("accelerated_x4_seconds") or 0.0)
        if max_sr_used >= 2 and acc_sec_used >= 60.0:
            eff_max_sr = 4 if (max_sr_used >= 4 and (acc_x4_sec >= 15.0 or acc_x4_sec == 0.0)) else 2
            foqa_result["max_sim_rate_used"] = eff_max_sr
            foqa_result["accelerated_seconds"] = round(acc_sec_used, 1)
            sr_tag = "SIM RATE X4" if eff_max_sr >= 4 else "SIM RATE X2"
            foqa_result["sim_rate_tag"] = sr_tag
            ntags = list(foqa_result.get("notable_tags") or [])
            if sr_tag not in ntags:
                ntags.append(sr_tag)
            foqa_result["notable_tags"] = ntags
        else:
            foqa_result["max_sim_rate_used"] = 1
            foqa_result["accelerated_seconds"] = round(acc_sec_used, 1)
        state.setdefault("foqa_result_by_leg", {})[str(leg_idx)] = dict(foqa_result)
        lg["foqa_result"] = dict(foqa_result)
        state["last_completed_foqa_result"] = dict(foqa_result)

        all_res_map = state.get("foqa_result_by_leg") or {}
        ordered_results = [
            all_res_map[str(i)]
            for i in range(planned_legs)
            if isinstance(all_res_map.get(str(i)), dict)
        ]
        duty_summary = foqa_scoring.evaluate_rotation_duty(
            ordered_results,
            planned_legs_count=planned_legs,
            is_finalized_incomplete=False,
        )
        state["duty_summary"] = dict(duty_summary)
    except Exception as e:
        print(f"[FOQA] Scoring evaluation notice: {e}")

    if isinstance(foqa_result, dict) and oooi.get("resumed"):
        # Resumed leg (SceneryX was closed or MSFS restarted in flight): say so in the debrief too
        foqa_result["resumed"] = True
        foqa_result["resume_gap_sec"] = int(float(oooi.get("resume_gap_sec") or 0.0))
        foqa_result["landing_unobserved"] = bool(oooi.get("landing_unobserved"))
        state.setdefault("foqa_result_by_leg", {})[str(leg_idx)] = dict(foqa_result)
        lg["foqa_result"] = dict(foqa_result)
        state["last_completed_foqa_result"] = dict(foqa_result)

    rot_complete_flag = bool(duty_summary and duty_summary.get("duty_status") == "COMPLETE")

    # Mini-Batch 16D: Automatic Gate IN Benchmark Snapshot & Multi-Leg Buffer Rollover!
    benchmark_html_path = ""
    try:
        import flight_perf_tracker as _fpt_gi
        bb = getattr(_fpt_gi, "BLACKBOX", None)
        if bb is not None and getattr(bb, "is_running", False) and hasattr(bb, "flush_leg_snapshot_on_gate_in"):
            ac_for_bench = str(oooi.get("last_aircraft_title") or state.get("aircraft_name") or state.get("icao_type") or "").strip()
            gi_bench_res = bb.flush_leg_snapshot_on_gate_in(
                dep_icao=dep_icao,
                arr_icao=actual_arr,
                aircraft=ac_for_bench or None,
                keep_monitoring_next_leg=(not rot_complete_flag),
                timeout_sec=18.0,
                landing_report=foqa_result.get("landing_report") if isinstance(foqa_result, dict) else None,
            )
            if isinstance(gi_bench_res, dict) and gi_bench_res.get("html_path"):
                benchmark_html_path = str(gi_bench_res["html_path"])
                if isinstance(foqa_result, dict):
                    foqa_result["benchmark_html_path"] = benchmark_html_path
                    foqa_result["benchmark_filename"] = str(gi_bench_res.get("filename") or os.path.basename(benchmark_html_path))
                    state.setdefault("foqa_result_by_leg", {})[str(leg_idx)] = dict(foqa_result)
                    lg["foqa_result"] = dict(foqa_result)
                    state["last_completed_foqa_result"] = dict(foqa_result)
                lg["benchmark_html_path"] = benchmark_html_path
    except Exception as _gi_bench_err:
        print(f"[Telemetry] Gate IN benchmark auto-save notice: {_gi_bench_err}")
    entry = {
        "leg_uid": leg_uid,
        "source": "dispatch_rotation",
        "rotation_id": rot_id,
        "leg_index": int(leg_idx),
        "planned_legs": planned_legs,
        "rotation_complete": rot_complete_flag,
        "rotation_duty_score": duty_summary.get("duty_score") if isinstance(duty_summary, dict) else None,
        "rotation_duty_grade": duty_summary.get("duty_grade") if isinstance(duty_summary, dict) else None,
        "was_surprise_me": bool(state.get("was_surprise_me", False)),
        "diverted": diverted,
        "dep_icao": dep_icao,
        "dep_name": str(lg.get("dep_name") or ""),
        "dep_category": str(lg.get("dep_category") or ""),
        "arr_icao": actual_arr,
        "arr_name": "" if diverted else str(lg.get("arr_name") or ""),
        "arr_category": "" if diverted else str(lg.get("arr_category") or ""),
        "distance_nm": dist_record,
        "airline_icao": str(lg.get("airline_icao") or ""),
        "airline_name": str(lg.get("airline_name") or ""),
        "flight_number": str(lg.get("flight_number") or ""),
        "callsign": str(lg.get("callsign") or ""),
        "aircraft_icao": str(state.get("icao_type") or state.get("basetype") or ""),
        "aircraft_title": str(oooi.get("last_aircraft_title") or state.get("aircraft_name") or ""),
        "registration": str(state.get("livery_registration") or ""),
        "time_mode": str(state.get("time_mode") or "REAL"),
        "sim_date_str": str(oooi.get("last_sim_date_str") or state.get("sim_zulu_date_str") or ""),
        "scheduled_std_hhmm": str(lg.get("scheduled_std_hhmm") or lg.get("sched_dep_hhmm") or ""),
        "scheduled_sta_hhmm": str(lg.get("scheduled_sta_hhmm") or ""),
        "actual_out_utc": str(oooi.get("out_hhmm") or ""),
        "actual_off_utc": str(oooi.get("off_hhmm") or ""),
        "actual_on_utc": str(oooi.get("on_hhmm") or ""),
        "actual_in_utc": str(oooi.get("in_hhmm") or ""),
        "scheduled_block_min": sched_block_min,
        "actual_block_min": actual_block_min,
        "airborne_min": air_min,
        "punctuality_delta_min": punct_delta,
        "punctuality_status": punct_status,
        # FOQA columns (None when unavailable so legacy/null safety is preserved)
        "leg_score": foqa_result.get("leg_score") if isinstance(foqa_result, dict) else None,
        "leg_grade": foqa_result.get("leg_grade") if isinstance(foqa_result, dict) else None,
        "airmanship_score": foqa_result.get("airmanship_score") if isinstance(foqa_result, dict) else None,
        "cabin_comfort_score": foqa_result.get("cabin_comfort_score") if isinstance(foqa_result, dict) else None,
        "touchdown_fpm": foqa_result.get("touchdown_fpm") if isinstance(foqa_result, dict) else None,
        "touchdown_g": foqa_result.get("touchdown_g") if isinstance(foqa_result, dict) else None,
        "centerline_m": foqa_result.get("centerline_m") if isinstance(foqa_result, dict) else None,
        "tdz_pct": foqa_result.get("tdz_pct") if isinstance(foqa_result, dict) else None,
        "tdz_class": foqa_result.get("tdz_class") if isinstance(foqa_result, dict) else None,
        "arr_delay_min": punct_delta,
        "stabilized_1000ft": foqa_result.get("stabilized_1000ft") if isinstance(foqa_result, dict) else None,
        "go_arounds": foqa_result.get("go_arounds") if isinstance(foqa_result, dict) else 0,
        "max_crosswind_kt": foqa_result.get("max_crosswind_kt") if isinstance(foqa_result, dict) else None,
        "weather_bonus": foqa_result.get("weather_bonus") if isinstance(foqa_result, dict) else 0.0,
        "weather_tags": foqa_result.get("weather_tags") if isinstance(foqa_result, dict) else [],
        "foqa_flags_json": foqa_result.get("flags") if isinstance(foqa_result, dict) else None,
        "foqa_details_json": foqa_result if isinstance(foqa_result, dict) else None,
    }
    res = logbook_db.record_dispatched_flight(entry, db_path=db_path, sync_visits=sync_visits)
    oooi["logbook_recorded"] = True
    if oooi.get("resumed") and res.get("id"):
        try:
            logbook_db.mark_flight_resumed(
                int(res["id"]),
                gap_sec=int(float(oooi.get("resume_gap_sec") or 0.0)),
                landing_unobserved=bool(oooi.get("landing_unobserved")),
                db_path=db_path,
            )
        except Exception as _rs_err:
            sx_log.swallowed("flight_remote_server._finalize_completed_leg_to_logbook.mark_resumed", _rs_err)

    # Batch 15B-1: Award & persist verified Post-Flight Points (+ multi-leg completion bonus if complete)
    points_result = None
    try:
        import flight_points_engine
        fid_award = res.get("id")
        if fid_award:
            points_result = flight_points_engine.award_and_persist_completed_leg_points(
                flight_id=int(fid_award),
                foqa_telemetry=foqa_telem if isinstance(foqa_telem, dict) else None,
                dep_weather=lg.get("dep_weather") if isinstance(lg.get("dep_weather"), dict) else None,
                arr_weather=lg.get("weather") if isinstance(lg.get("weather"), dict) else None,
                db_path=db_path,
            )
            newly_unlocked_badges = []
            badges_summary = {"unlocked_count": 0, "total_count": 24, "unlocked_ids": []}
            clean_career_summary = points_result.get("career_summary")
            try:
                import pilot_badges_engine
                newly_unlocked_badges, badges_summary = pilot_badges_engine.compute_newly_unlocked_badges_for_flight(
                    int(fid_award), db_path=db_path
                )
                if isinstance(clean_career_summary, dict):
                    clean_career_summary = pilot_badges_engine.strip_artificial_rank_fields(clean_career_summary)
                    clean_career_summary["badges_unlocked_count"] = badges_summary["unlocked_count"]
                    clean_career_summary["badges_total_count"] = badges_summary["total_count"]
            except Exception as _bdg_err:
                print(f"[PilotBadges] Post-flight evaluation notice: {_bdg_err}")

            lg["points_result"] = dict(points_result)
            state.setdefault("points_result_by_leg", {})[str(leg_idx)] = dict(points_result)
            pts_bd_out = points_result.get("points_breakdown") or {}
            chal_outcomes = list(pts_bd_out.get("challenge_outcomes") or [])
            if isinstance(foqa_result, dict):
                foqa_result["earned_pts"] = int(points_result.get("earned_pts") or 0)
                foqa_result["leg_earned_pts"] = int(points_result.get("leg_earned_pts") or 0)
                foqa_result["rotation_bonus_pts"] = int(points_result.get("rotation_bonus_pts") or 0)
                foqa_result["challenge_outcomes"] = chal_outcomes
                foqa_result["challenge_net_pts"] = int(pts_bd_out.get("challenge_net_pts") or 0)
                foqa_result["career_summary"] = clean_career_summary
                foqa_result["newly_unlocked_badges"] = newly_unlocked_badges
                state.setdefault("foqa_result_by_leg", {})[str(leg_idx)] = dict(foqa_result)
                lg["foqa_result"] = dict(foqa_result)
                state["last_completed_foqa_result"] = dict(foqa_result)
            debrief_entry = {
                "flight_id": int(fid_award),
                "rotation_id": rot_id,
                "leg_index": int(leg_idx),
                "planned_legs": planned_legs,
                "dep_icao": dep_icao,
                "arr_icao": actual_arr,
                "earned_pts": int(points_result.get("earned_pts") or 0),
                "leg_earned_pts": int(points_result.get("leg_earned_pts") or 0),
                "rotation_bonus_pts": int(points_result.get("rotation_bonus_pts") or 0),
                "rotation_total_points": int(points_result.get("rotation_total_points") or 0),
                "points_breakdown": pts_bd_out,
                "challenge_outcomes": chal_outcomes,
                "foqa_result": dict(foqa_result) if isinstance(foqa_result, dict) else None,
                "duty_summary": dict(duty_summary) if isinstance(duty_summary, dict) else None,
                "career_summary": clean_career_summary,
                "newly_unlocked_badges": newly_unlocked_badges,
                "badges_summary": badges_summary,
                "completed_ts": time.time(),
            }
            state["last_completed_leg_debrief"] = debrief_entry
            state.setdefault("foqa_debrief_by_leg", {})[str(leg_idx)] = dict(debrief_entry)
    except Exception as _pts_err:
        print(f"[FlightPoints] Post-flight award notice: {_pts_err}")

    if isinstance(duty_summary, dict) and rot_id:
        try:
            chain_icaos = ([str(legs_list[0].get("dep_icao") or "").upper()] if legs_list else [dep_icao]) + [
                str(l.get("arr_icao") or "").upper() for l in legs_list
            ]
            route_chain = " -> ".join(c for c in chain_icaos if c)
            logbook_db.upsert_rotation_summary(
                {
                    "rotation_id": rot_id,
                    "planned_legs": planned_legs,
                    "completed_legs": int(duty_summary.get("completed_legs") or 0),
                    "duty_status": str(duty_summary.get("duty_status") or "ACTIVE"),
                    "avg_leg_score": duty_summary.get("avg_leg_score"),
                    "completion_bonus": float(duty_summary.get("completion_bonus") or 0.0),
                    "duty_score": duty_summary.get("duty_score"),
                    "duty_grade": str(duty_summary.get("duty_grade") or ""),
                    "route_chain": route_chain,
                    "airline_icao": str(lg.get("airline_icao") or state.get("airline_icao") or ""),
                    "aircraft_icao": str(state.get("icao_type") or state.get("basetype") or ""),
                    "aircraft_title": str(oooi.get("last_aircraft_title") or state.get("aircraft_name") or ""),
                    "registration": str(state.get("livery_registration") or ""),
                },
                db_path=db_path,
            )
        except Exception as e:
            print(f"[Logbook] rotations_log upsert notice: {e}")

    # Always bump last_logbook_event_ts on Gate IN completion so Desktop immediately invalidates
    # Pilot Hub Analytics / Footprint / Logbook / Community caches without restarting SceneryX.exe!
    state["last_logbook_event_ts"] = time.time()
    if res.get("inserted"):
        sc_txt = f", FOQA {foqa_result['leg_grade']} {foqa_result['leg_score']}%" if isinstance(foqa_result, dict) else ""
        print(f"[Logbook] Recorded completed flight: {dep_icao} -> {actual_arr} ({punct_status}, {actual_block_min}m, diverted={diverted}{sc_txt})")
        # Mini-Batch 15U: Non-blocking background Supabase leaderboard upsert on Gate IN (strict 5s timeout, never blocks!)
        try:
            import leaderboard_sync
            leaderboard_sync.sync_leaderboard_profile_async(db_path=db_path)
        except Exception:
            pass
        # Strictly opt-in async community submission hook (0ms & 0 network when opted out)
        try:
            import duty_share_client
            duty_share_client.maybe_enqueue_gate_in_submission_async(entry, duty_summary, db_path=db_path)
        except Exception:
            pass
    return {
        "recorded": bool(res.get("inserted")),
        "foqa_result": foqa_result,
        "duty_summary": duty_summary,
        "points_result": points_result,
        "earned_pts": int(points_result.get("earned_pts") or 0) if isinstance(points_result, dict) else 0,
        "career_summary": points_result.get("career_summary") if isinstance(points_result, dict) else None,
        **res,
    }


def finalize_landed_leg_on_sim_exit(db_path: Optional[str] = None, sync_visits: bool = True) -> Dict[str, Any]:
    """
    Safety net invoked on MSFS SimStop / RECV_QUIT / RUNNING->STOPPED:
    ONLY finalizes IN to logbook.db if ALL strict physical milestones already occurred while connected:
      1. Genuinely airborne (was_airborne == True, AGL > 300 ft, GS > 60 kt)
      2. Real touchdown captured (touchdown_captured == True, valid negative touchdown_fpm)
      3. Slowed on the ground (last_on_ground == True and GS < 25 kt)
    NEVER finalizes a crashed or disconnected mid-flight leg!
    """
    with _DISPATCH_ROTATION_LOCK:
        legs = _DISPATCH_ROTATION_STATE.get("legs") or []
        if not _DISPATCH_ROTATION_STATE.get("has_rotation") or not legs:
            return {"finalized": False, "reason": "no_rotation"}
        oooi_map = _DISPATCH_ROTATION_STATE.get("oooi_by_leg") or {}
        act_idx = max(0, min(len(legs) - 1, int(_DISPATCH_ROTATION_STATE.get("active_flight_leg_index", 0) or 0)))
        cur_oooi = _ensure_oooi_entry(oooi_map, act_idx)
        cur_lg = legs[act_idx]
        if cur_oooi.get("logbook_recorded"):
            return {"finalized": False, "reason": "already_recorded"}
        if cur_oooi.get("on_min") is None or cur_oooi.get("in_min") is not None:
            return {"finalized": False, "reason": "not_post_landing_pending_in"}
        if not cur_oooi.get("touchdown_captured"):
            return {"finalized": False, "reason": "no_verified_touchdown"}
        if cur_oooi.get("last_on_ground") is not True or float(cur_oooi.get("last_gs") or 0.0) >= 25.0:
            return {"finalized": False, "reason": "not_slow_on_ground"}

        foqa_t = (_DISPATCH_ROTATION_STATE.get("foqa_by_leg") or {}).get(str(act_idx))
        if not isinstance(foqa_t, dict):
            foqa_t = cur_lg.get("foqa_telemetry") if isinstance(cur_lg.get("foqa_telemetry"), dict) else {}

        # Strict real-flight invariant: NEVER finalize IN or advance active_flight_leg_index without verified airborne leg + touchdown!
        is_valid_exit, reject_exit_reason, _ = _validate_real_flight_for_logbook(
            cur_oooi,
            cur_lg,
            foqa_telem=foqa_t,
            require_touchdown_fpm=True,
            require_slowed_on_ground=True,
        )
        if not is_valid_exit:
            return {"finalized": False, "reason": f"invalid_flight:{reject_exit_reason}"}

        in_zulu = cur_oooi.get("last_zulu_min")
        if in_zulu is None:
            in_zulu = cur_oooi.get("on_min")
        cur_oooi["in_min"] = int(in_zulu)
        cur_oooi["in_hhmm"] = _fmt_hhmm(int(in_zulu))
        cur_oooi["in_triggered"] = True
        cur_oooi["actual_in_zulu"] = cur_oooi["in_hhmm"]
        cur_oooi["phase"] = "COMPLETED"
        cur_lg["status"] = "COMPLETED"
        leg_sta = cur_lg.get("effective_sta_min") if cur_lg.get("effective_sta_min") is not None else cur_lg.get("scheduled_sta_min")
        if leg_sta is not None:
            cur_oooi["final_delta_min"] = _circular_min_diff(int(in_zulu), int(leg_sta))
        res = _finalize_completed_leg_to_logbook_unlocked(
            _DISPATCH_ROTATION_STATE, act_idx, cur_oooi, cur_lg, db_path=db_path, sync_visits=sync_visits
        )
        if not res.get("recorded"):
            # Roll back in_min if logbook write rejected it
            cur_oooi["in_min"] = None
            cur_oooi["in_hhmm"] = ""
            cur_oooi["in_triggered"] = False
            cur_oooi["actual_in_zulu"] = ""
            cur_oooi["phase"] = "TAXI_IN"
            cur_lg["status"] = "SCHEDULED"
            return {"finalized": False, **res}
        completed_now = _count_completed_legs_unlocked(_DISPATCH_ROTATION_STATE)
        if completed_now >= len(legs):
            _delete_active_rotation_file(state=_DISPATCH_ROTATION_STATE)
        else:
            if act_idx + 1 < len(legs):
                _DISPATCH_ROTATION_STATE["active_flight_leg_index"] = act_idx + 1
                _DISPATCH_ROTATION_STATE["focused_leg_index"] = act_idx + 1
            _DISPATCH_ROTATION_STATE["on_break"] = True
            if not _DISPATCH_ROTATION_STATE.get("break_started_ts"):
                _DISPATCH_ROTATION_STATE["break_started_ts"] = time.time()
            _DISPATCH_ROTATION_STATE["turnaround_started_zulu_min"] = None
            _DISPATCH_ROTATION_STATE["turnaround_for_leg_index"] = -1
            _save_active_rotation_to_disk_unlocked(_DISPATCH_ROTATION_STATE)
        return {"finalized": bool(res.get("recorded")), **res}


def handle_sim_disconnect_or_crash(db_path: Optional[str] = None, sync_visits: bool = True) -> Dict[str, Any]:
    """
    Mini-Batch 17B Unified SimConnect Disconnect / MSFS Crash Recovery Handler:
      1. If the active leg already completed a verified real touchdown + ground slowdown (< 25 kt),
         cleanly finalize IN into logbook.db via finalize_landed_leg_on_sim_exit().
      2. Otherwise (mid-flight crash / disconnect before valid touchdown + rollout):
         - NEVER mark the leg COMPLETED or DIVERTED!
         - NEVER write a bogus zero-telemetry flight to logbook.db or award points!
         - Reset the unfinished leg's OOOI cleanly to STANDBY/RESUMABLE and keep the rotation
           resumable (`on_break = True` when prior legs are completed) so the pilot can click RESUME ROTATION.
    """
    fin_res = finalize_landed_leg_on_sim_exit(db_path=db_path, sync_visits=sync_visits)
    if fin_res.get("finalized"):
        return fin_res

    with _DISPATCH_ROTATION_LOCK:
        legs = _DISPATCH_ROTATION_STATE.get("legs") or []
        if not _DISPATCH_ROTATION_STATE.get("has_rotation") or not legs:
            return {"finalized": False, "sanitized": 0, "resumable": False, "reason": "no_rotation"}
        sanitized = _sanitize_unfinished_oooi_after_crash_unlocked(
            _DISPATCH_ROTATION_STATE,
            reason="sim_disconnect_or_crash",
        )
        completed = _count_completed_legs_unlocked(_DISPATCH_ROTATION_STATE)
        total = len(legs)
        resumable = False
        if 0 <= completed < total:
            first_un = _first_uncompleted_leg_index_unlocked(_DISPATCH_ROTATION_STATE)
            _DISPATCH_ROTATION_STATE["active_flight_leg_index"] = first_un
            _DISPATCH_ROTATION_STATE["focused_leg_index"] = first_un
            if sanitized > 0 or completed > 0:
                _DISPATCH_ROTATION_STATE["on_break"] = True
                if not _DISPATCH_ROTATION_STATE.get("break_started_ts"):
                    _DISPATCH_ROTATION_STATE["break_started_ts"] = time.time()
                _DISPATCH_ROTATION_STATE["turnaround_started_zulu_min"] = None
                _DISPATCH_ROTATION_STATE["turnaround_for_leg_index"] = -1
                if completed > 0:
                    _save_active_rotation_to_disk_unlocked(_DISPATCH_ROTATION_STATE)
                resumable = True
        return {
            "finalized": False,
            "sanitized": sanitized,
            "completed_legs": completed,
            "total_legs": total,
            "resumable": resumable,
            "reason": fin_res.get("reason", "midflight_disconnect_rollback"),
        }


def compute_next_leg_simbrief_eobt(
    leg_idx: int,
    state: Optional[Dict[str, Any]] = None,
    sim_telem: Optional[Dict[str, Any]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Computes realistic upcoming SimBrief EOBT (`dep_hh`, `dep_mm`, `dep_hhmm`, `dep_date`)
    for the requested rotation leg using live MSFS SimConnect Zulu clock whenever connected:
      - Leg 1 (`idx == 0`): uses frozen `scheduled_std` if still realistic, or `ref_zulu + 30m`
      - Next Legs (`idx > 0`): `max(scheduled_std, current_sim_zulu + remaining_turnaround_or_25m)`
    Never overwrites frozen `scheduled_std` / `scheduled_sta`!
    """
    st = state if isinstance(state, dict) else _DISPATCH_ROTATION_STATE
    legs = st.get("legs") or []
    idx = max(0, min(len(legs) - 1, int(leg_idx or 0))) if legs else 0
    lg = legs[idx] if legs else {}

    ref_dt, is_sim_clock, sim_zulu_min, _ = _resolve_sim_zulu_clock(sim_telem, now_utc)
    time_mode = str(st.get("time_mode") or "REAL").strip().upper()
    if idx == 0 and time_mode == "REAL" and is_sim_clock and sim_zulu_min is not None:
        # REAL departure clock: leg 1 is planned on the real UTC, even when MSFS runs another time.
        sys_now = now_utc if isinstance(now_utc, datetime) else datetime.now(timezone.utc)
        if abs(_circular_min_diff(int(sim_zulu_min), sys_now.hour * 60 + sys_now.minute)) > 10:
            ref_dt = sys_now
            is_sim_clock, sim_zulu_min = False, None
    cur_zulu_min = sim_zulu_min if is_sim_clock and sim_zulu_min is not None else (ref_dt.hour * 60 + ref_dt.minute)

    sched_std_min = lg.get("scheduled_std_min")
    if sched_std_min is None and lg.get("sched_dep_hh") and lg.get("sched_dep_mm"):
        try:
            sched_std_min = (int(lg["sched_dep_hh"]) * 60 + int(lg["sched_dep_mm"])) % 1440
        except Exception:
            sched_std_min = None

    # Compute remaining turnaround if aircraft already reached IN on previous leg
    rem_turn = None
    if idx > 0:
        t_start = st.get("turnaround_started_zulu_min")
        t_for = int(st.get("turnaround_for_leg_index", -1))
        if t_start is not None and t_for == idx:
            elapsed = max(0, _circular_min_diff(cur_zulu_min, int(t_start)))
            rem_turn = max(0, int(st.get("turnaround_min") or DEFAULT_TURNAROUND_MIN) - elapsed)
        buf_min = rem_turn if (rem_turn is not None and rem_turn > 0) else NEXT_LEG_FALLBACK_TURNAROUND_MIN
    else:
        buf_min = DEFAULT_EOBT_BUFFER_MIN

    earliest_dt = ref_dt + timedelta(minutes=buf_min)
    earliest_min = (cur_zulu_min + buf_min) % 1440

    # Next-day overnight HOLD calendar guard: if stored sched_date_str is from an earlier day
    # (not today and not tomorrow relative to ref_dt), never trust yesterday's stale HH:MM!
    lg_date_str = str(lg.get("sched_date_str") or "").strip().upper()
    valid_dates = {_fmt_sb_date(ref_dt).upper(), _fmt_sb_date(ref_dt + timedelta(days=1)).upper()}
    if lg_date_str and lg_date_str not in valid_dates:
        sched_std_min = None

    # Decide between scheduled_std and earliest_realistic = max(scheduled_std, current_zulu + buf)
    use_sched = False
    chosen_dt = earliest_dt
    is_ready_now_snapped = (int(st.get("ready_now_snapped_leg_index", -1)) == idx)
    if sched_std_min is not None:
        if is_ready_now_snapped:
            diff_ready = _circular_min_diff(int(sched_std_min), cur_zulu_min)
            if 0 <= diff_ready <= 120:
                use_sched = True
                chosen_dt = ref_dt + timedelta(minutes=diff_ready)
        if not use_sched and idx == 0 and time_mode == "CUSTOM" and not is_sim_clock:
            use_sched = True
        elif not use_sched:
            # Circular lead of scheduled_std over earliest_realistic:
            # If scheduled_std is ahead of earliest_realistic (0 <= lead <= 360 min), honor scheduled_std.
            # Otherwise earliest_realistic has already passed scheduled_std (delay) OR schedule was stale -> use earliest_realistic!
            lead_min = _circular_min_diff(int(sched_std_min), earliest_min)
            if 0 <= lead_min <= 360:
                use_sched = True
                chosen_dt = earliest_dt + timedelta(minutes=lead_min)
            elif idx == 0 and time_mode == "CUSTOM":
                # For Leg 1 CUSTOM offline or explicit future window, honor custom scheduled time
                diff_from_now = _circular_min_diff(int(sched_std_min), cur_zulu_min)
                if diff_from_now >= 5:
                    use_sched = True
                    chosen_dt = ref_dt + timedelta(minutes=diff_from_now)

    if use_sched and sched_std_min is not None and chosen_dt == earliest_dt:
        diff_now = _circular_min_diff(int(sched_std_min), cur_zulu_min)
        if diff_now < -120:
            diff_now += 1440
        chosen_dt = ref_dt + timedelta(minutes=max(0, diff_now))

    dep_hh = f"{chosen_dt.hour:02d}"
    dep_mm = f"{chosen_dt.minute:02d}"
    return {
        "dep_hh": dep_hh,
        "dep_mm": dep_mm,
        "dep_hhmm": f"{dep_hh}:{dep_mm}",
        "dep_date": _fmt_sb_date(chosen_dt),
        "utc_min": chosen_dt.hour * 60 + chosen_dt.minute,
        "clock_source": "SIMCONNECT" if is_sim_clock else "SYSTEM_UTC",
        "used_scheduled": use_sched,
        "buffer_min": buf_min,
        "remaining_turnaround_min": rem_turn,
    }


def _is_rotation_clock_sync_allowed_unlocked(state: Dict[str, Any]) -> bool:
    """
    SYNC TO SIM / SET SIM CLOCK is strictly a pre-departure ground tool before Leg 1
    pushes back or departs (OUT/OFF/ON/IN). Once any leg has started or completed,
    STD/STA are permanently locked and live tracking follows MSFS SIM ZULU natively
    (including Sim Rate 2x/4x/8x/16x) without raising clock mismatch warnings.
    """
    legs = state.get("legs") or []
    if not state.get("has_rotation") or not legs:
        return False
    oooi_map = state.get("oooi_by_leg") or {}
    act_idx = max(0, min(len(legs) - 1, int(state.get("active_flight_leg_index", 0) or 0)))
    if act_idx > 0:
        return False
    for i in range(len(legs)):
        o = _ensure_oooi_entry(oooi_map, i)
        ph = str(o.get("phase") or "").strip().upper()
        if (
            o.get("out_min") is not None
            or o.get("off_min") is not None
            or o.get("on_min") is not None
            or o.get("in_min") is not None
            or ph in ("TAXI_OUT", "AIRBORNE", "TAXI_IN", "COMPLETED")
        ):
            return False
    return True


# ---------------------------------------------------------------------------
# Steps of _refresh_rotation_clock_and_oooi_unlocked (one tick of the rotation clock).
# Extracted verbatim; tests/test_oooi_replay.py checks the whole state tick by tick.
# ---------------------------------------------------------------------------

def _oooi_anchor_schedule(
    in_cockpit,
    is_sim_clock,
    legs,
    ref_dt,
    sim_zulu_min,
    state,
    sys_now,
    sys_utc_min,
    time_mode,
    turn_min,
):
    """Anchors the schedule once (SIM spawn, CUSTOM or REAL time) and re-anchors a stale unflown REAL schedule."""
    # 1. Auto-anchor in SIM mode the instant aircraft spawns in cockpit on Leg 1
    if time_mode == "SIM" and (not state.get("schedule_anchored") or state.get("sim_clock_pending")):
        if is_sim_clock and sim_zulu_min is not None and in_cockpit:
            _anchor_rotation_legs_unlocked(
                state,
                base_utc_min=(sim_zulu_min + DEFAULT_EOBT_BUFFER_MIN) % 1440,
                ref_dt=ref_dt,
                source_mode="SIM",
                turnaround_min=turn_min,
                anchored=True,
                sim_clock_pending=False,
            )
    elif not state.get("schedule_anchored"):
        # Ensure REAL / CUSTOM schedule is anchored once
        if time_mode == "CUSTOM" and ":" in str(state.get("custom_hhmm") or ""):
            try:
                ch, cm = str(state["custom_hhmm"]).split(":", 1)
                c_min = (max(0, min(23, int(ch))) * 60) + max(0, min(59, int(cm)))
            except Exception:
                c_min = (sys_utc_min + DEFAULT_EOBT_BUFFER_MIN) % 1440
            _anchor_rotation_legs_unlocked(state, c_min, sys_now, "CUSTOM", turn_min, anchored=True, sim_clock_pending=False)
        elif time_mode != "SIM":
            _anchor_rotation_legs_unlocked(
                state, (sys_utc_min + DEFAULT_EOBT_BUFFER_MIN) % 1440, sys_now, "REAL", turn_min, anchored=True, sim_clock_pending=False
            )

    oooi_map = state.get("oooi_by_leg")
    if not isinstance(oooi_map, dict):
        oooi_map = {}
        state["oooi_by_leg"] = oooi_map
    for i in range(len(legs)):
        _ensure_oooi_entry(oooi_map, i)

    # v2.0.1: Self-heal overnight/stale unflown REAL schedules (> 6h stale before any leg starts)
    if (
        time_mode == "REAL"
        and state.get("schedule_anchored")
        and not state.get("on_break")
        and _count_completed_legs_unlocked(state) == 0
        and legs[0].get("simbrief_std_min") is None
        and oooi_map.get("0", {}).get("out_min") is None
        and oooi_map.get("0", {}).get("off_min") is None
    ):
        _l0_ep = legs[0].get("sched_std_epoch")
        if _l0_ep is not None:
            try:
                if abs(float(_l0_ep) - float(sys_now.timestamp())) > 6.0 * 3600.0:
                    _anchor_rotation_legs_unlocked(
                        state,
                        (sys_utc_min + DEFAULT_EOBT_BUFFER_MIN) % 1440,
                        sys_now,
                        "REAL",
                        turn_min,
                        anchored=True,
                        sim_clock_pending=False,
                    )
            except Exception:
                pass
    return oooi_map


def _oooi_select_active_leg(
    in_cockpit,
    legs,
    oooi_map,
    state,
    telem,
):
    """Picks the leg being flown: never a completed one, and snaps to the leg whose departure the aircraft sits at."""
    # 2. Hardened OOOI Flight Phase Tracking (OUT / OFF / ON / IN) + Pause / SimRate (2x-16x) + Anti-Fake-Flight & Logbook Write
    # (Evaluated BEFORE clock-mismatch detection so OUT/OFF/SimRate immediately locks SYNC TO SIM on the very same tick!)
    # Monotonic leg-index lock: active_flight_leg_index must NEVER stay on an already-completed leg if unflown legs remain!
    act_flt_idx = max(0, min(len(legs) - 1, int(state.get("active_flight_leg_index", 0) or 0)))
    first_uncomp_idx = _first_uncompleted_leg_index_unlocked(state)
    if _is_leg_completed_unlocked(state, act_flt_idx) and not _is_leg_completed_unlocked(state, first_uncomp_idx):
        act_flt_idx = first_uncomp_idx
        state["active_flight_leg_index"] = act_flt_idx

    # Departure ICAO GPS & Active OFP sanity guard (protects circular/hub rotations like LIRF->LSGG->LFMN->LSGG):
    # If aircraft has NOT started OUT/OFF on act_flt_idx and is physically sitting >15 NM away from legs[act_flt_idx].dep_icao,
    # check if it matches an uncompleted leg's departure airport (<=12 NM) and snap active_flight_leg_index before OUT/OFF!
    _pre_oooi = _ensure_oooi_entry(oooi_map, act_flt_idx)
    if (
        in_cockpit
        and _pre_oooi.get("out_min") is None
        and _pre_oooi.get("off_min") is None
        and not _is_leg_completed_unlocked(state, act_flt_idx)
        and telem.get("lat") is not None
        and telem.get("lon") is not None
        and len(legs) > 1
    ):
        try:
            _ac_lat_g = float(telem["lat"])
            _ac_lon_g = float(telem["lon"])

            def _resolve_dep_latlon(leg_obj):
                dlat, dlon = leg_obj.get("dep_lat"), leg_obj.get("dep_lon")
                if dlat is not None and dlon is not None:
                    return float(dlat), float(dlon)
                dep_c = str(leg_obj.get("dep_icao") or "").strip().upper()
                if dep_c:
                    import logbook_db as _ldb
                    m = _ldb.enrich_airport_meta(dep_c)
                    if m.get("lat") is not None and m.get("lon") is not None:
                        return float(m["lat"]), float(m["lon"])
                return None, None

            _cur_dlat, _cur_dlon = _resolve_dep_latlon(legs[act_flt_idx])
            _cur_dist = _haversine_nm(_ac_lat_g, _ac_lon_g, _cur_dlat, _cur_dlon) if (_cur_dlat is not None and _cur_dlon is not None) else None
            if _cur_dist is None or _cur_dist > 15.0:
                _act_ofp_idx = int(state.get("active_ofp_leg_index", -1))
                _matching_uncomp = []
                for _k in range(len(legs)):
                    if _is_leg_completed_unlocked(state, _k):
                        continue
                    _kdlat, _kdlon = _resolve_dep_latlon(legs[_k])
                    if _kdlat is None or _kdlon is None:
                        continue
                    _kdist = _haversine_nm(_ac_lat_g, _ac_lon_g, _kdlat, _kdlon)
                    if _kdist <= 12.0:
                        _matching_uncomp.append((_k, _kdist))
                if _matching_uncomp:
                    _chosen_k = next((_k for _k, _ in _matching_uncomp if _k == _act_ofp_idx), _matching_uncomp[0][0])
                    if _chosen_k != act_flt_idx:
                        act_flt_idx = _chosen_k
                        state["active_flight_leg_index"] = act_flt_idx
                        state["focused_leg_index"] = act_flt_idx
        except Exception:
            pass

    cur_oooi = _ensure_oooi_entry(oooi_map, act_flt_idx)
    cur_lg = legs[act_flt_idx]
    return act_flt_idx, cur_lg, cur_oooi


def _oooi_read_sim_rate_and_guard_disconnect(
    cur_oooi,
    in_cockpit,
    state,
    telem,
):
    """Reads sim rate and pause, enforces the x4 ceiling, and rolls back an unfinished leg after a mid-flight disconnect."""
    raw_sim_rate = telem.get("sim_rate")
    try:
        raw_sim_rate_val = max(0.25, min(32.0, float(raw_sim_rate or 1.0)))
    except Exception:
        raw_sim_rate_val = 1.0
    # Hard x4 Sim-Rate ceiling enforcement (never allow 8x / 16x during active rotation telemetry)
    if raw_sim_rate_val > 4.0 and in_cockpit:
        try:
            _sc_cap = _get_simconnect_client()
            if _sc_cap is not None and hasattr(_sc_cap, "enforce_sim_rate_ceiling"):
                _sc_cap.enforce_sim_rate_ceiling(raw_sim_rate_val, max_rate=4.0)
        except Exception:
            pass
    eff_sim_rate = max(1.0, min(4.0, raw_sim_rate_val))
    explicit_paused = bool(telem.get("is_paused")) or bool(telem.get("zulu_clock_frozen"))
    effective_paused = explicit_paused
    delta_sim_sec = 0.0
    dz_zulu_tick = 0.0
    active_sim_rate_now = 1
    on_ground = telem.get("on_ground")

    # Mini-Batch 17B: If SimConnect disconnected mid-flight before a verified real touchdown + slowdown,
    # roll back the unfinished leg cleanly so a future reconnect at a gate NEVER falsely logs DIVERTED!
    if (
        not bool(telem.get("connected"))
        and cur_oooi.get("off_min") is not None
        and cur_oooi.get("in_min") is None
        and not (
            cur_oooi.get("touchdown_captured")
            and _extract_valid_negative_td_fpm(cur_oooi) is not None
            and cur_oooi.get("slowed_on_ground")
        )
    ):
        _sanitize_unfinished_oooi_after_crash_unlocked(state, reason="live_disconnect_guard")
        if _count_completed_legs_unlocked(state) > 0:
            state["on_break"] = True
            if not state.get("break_started_ts"):
                state["break_started_ts"] = time.time()
    return active_sim_rate_now, delta_sim_sec, dz_zulu_tick, eff_sim_rate, effective_paused, explicit_paused, on_ground, raw_sim_rate_val


def _oooi_measure_sim_time(
    active_sim_rate_now,
    cur_oooi,
    delta_sim_sec,
    dz_zulu_tick,
    eff_sim_rate,
    effective_paused,
    explicit_paused,
    in_cockpit,
    raw_sim_rate_val,
    state,
    telem,
):
    """Measures simulated seconds elapsed since the last tick (Zulu / absolute time / sim rate) with anti-spike checks."""
    now_mono = float(telem["_test_mono_ts"]) if telem.get("_test_mono_ts") is not None else time.time()
    dt_real = max(0.0, now_mono - float(cur_oooi["last_tick_ts"])) if cur_oooi.get("last_tick_ts") is not None else 0.0
    raw_z_sec = telem.get("zulu_time_sec")
    cur_z_sec = (float(raw_z_sec) % 86400.0) if raw_z_sec is not None else None
    prev_z_sec = cur_oooi.get("last_zulu_sec")
    raw_abs_sec = telem.get("absolute_time_sec")
    cur_abs_sec = float(raw_abs_sec) if raw_abs_sec is not None else None
    prev_abs_sec = cur_oooi.get("last_abs_time_sec")

    d_abs_sec = None
    if cur_abs_sec is not None and prev_abs_sec is not None:
        _da = cur_abs_sec - float(prev_abs_sec)
        if 0.0 <= _da <= 7200.0:
            d_abs_sec = _da

    if cur_z_sec is not None and prev_z_sec is not None:
        dz = (cur_z_sec - float(prev_z_sec)) % 86400.0
        if dz <= 0.01:
            dz_zulu_tick = 0.0
            if d_abs_sec is not None and d_abs_sec > 0.01:
                delta_sim_sec = d_abs_sec
            else:
                delta_sim_sec = 0.0
                if dt_real >= 0.25:
                    effective_paused = True
        elif dz > 7200.0:
            # Ignore manual backward or multi-hour clock jumps in MSFS weather/time toolbar
            dz_zulu_tick = 0.0
            delta_sim_sec = d_abs_sec if (d_abs_sec is not None and d_abs_sec > 0.01) else 0.0
        else:
            dz_zulu_tick = dz
            delta_sim_sec = d_abs_sec if (d_abs_sec is not None and d_abs_sec > 0.01) else dz
    elif d_abs_sec is not None and d_abs_sec > 0.01:
        delta_sim_sec = d_abs_sec
    elif cur_z_sec is None and not explicit_paused and dt_real > 0.0:
        delta_sim_sec = min(3600.0, dt_real * eff_sim_rate)

    # If SIMULATION RATE > 1.25 while MSFS Live Time keeps Zulu at 1x and ABSOLUTE TIME wasn't supplied, use dt_real * eff_sim_rate
    if not effective_paused and dt_real > 0.0 and raw_sim_rate_val >= 1.6 and delta_sim_sec < (dt_real * 1.25):
        delta_sim_sec = min(7200.0, dt_real * min(4.0, raw_sim_rate_val))

    # Mini-Batch 16D Anti-Spike Sim-Rate Verification:
    # Reject single-tick clock jumps (delta_sim_sec > dt_real * 8.0) and require sustained confirmation!
    is_clock_jump_spike = bool(dt_real > 0.0 and delta_sim_sec > (dt_real * 8.0))
    active_sim_rate_now = _update_anti_spike_sim_rate_unlocked(
        cur_oooi,
        raw_sim_rate_val=raw_sim_rate_val,
        dt_real=dt_real,
        delta_sim_sec=delta_sim_sec,
        paused=bool(effective_paused or state.get("on_break")),
        in_cockpit=bool(in_cockpit),
    )
    cur_oooi["active_sim_rate"] = active_sim_rate_now
    return active_sim_rate_now, cur_abs_sec, cur_z_sec, delta_sim_sec, dt_real, dz_zulu_tick, effective_paused, is_clock_jump_spike, now_mono


def _oooi_apply_resume_snap_and_compression(
    act_flt_idx,
    active_sim_rate_now,
    cur_abs_sec,
    cur_oooi,
    cur_z_sec,
    delta_sim_sec,
    dt_real,
    dz_zulu_tick,
    is_clock_jump_spike,
    ref_dt,
    state,
):
    """Absorbs the Live Time snap after a resume and credits x2/x4 time compression to the schedule."""
    if cur_abs_sec is not None:
        cur_oooi["last_abs_time_sec"] = cur_abs_sec
    # Post-resume MSFS Live-Time snap compensation (17E):
    # When resuming from `full_sim` pause while MSFS Zulu was frozen, Live Time may snap forward
    # by the wall-clock pause duration 1-15s after `set_sim_pause(False)`. Shift schedule cleanly once!
    _pr_grace = state.get("post_resume_grace_until_ts")
    if _pr_grace is not None:
        _now_wall = time.time()
        if _now_wall > float(_pr_grace):
            state["post_resume_grace_until_ts"] = None
            state["post_resume_zulu_anchor_sec"] = None
            state["post_resume_wall_elapsed_sec"] = 0.0
        elif cur_z_sec is not None and not state.get("on_break") and state.get("schedule_anchored"):
            _pr_anchor = state.get("post_resume_zulu_anchor_sec")
            _pr_wall = float(state.get("post_resume_wall_elapsed_sec") or 0.0)
            if _pr_anchor is not None:
                _pr_jump = (float(cur_z_sec) - float(_pr_anchor)) % 86400.0
                if 15.0 <= _pr_jump <= min(28800.0, max(180.0, _pr_wall + 180.0)):
                    _shift_schedule_forward_unlocked(
                        state,
                        act_flt_idx,
                        _pr_jump,
                        shift_std=(not bool(state.get("post_resume_was_airborne"))),
                        ref_dt=ref_dt,
                    )
                    state["total_paused_sec"] = float(state.get("total_paused_sec") or 0.0) + _pr_jump
                    state["post_resume_grace_until_ts"] = None
                    state["post_resume_zulu_anchor_sec"] = None
                    state["post_resume_wall_elapsed_sec"] = 0.0
                    _save_active_rotation_to_disk_unlocked(state)
    # Real-time x2/x4 time-compression schedule compensation (OUT -> IN, NOT paused):
    # STRICTLY gated on confirmed active_sim_rate_now >= 2 (NEVER triggered by 1x stutter spikes!)
    if (
        cur_oooi.get("out_min") is not None
        and cur_oooi.get("in_min") is None
        and not state.get("on_break")
        and not is_clock_jump_spike
    ):
        if active_sim_rate_now >= 2:
            cur_oooi["max_sim_rate_used"] = max(int(cur_oooi.get("max_sim_rate_used") or 1), int(active_sim_rate_now))
            if 0.0 < dt_real <= 5.0:
                cur_oooi["accelerated_seconds"] = float(cur_oooi.get("accelerated_seconds") or 0.0) + dt_real
                if active_sim_rate_now >= 4:
                    cur_oooi["accelerated_x4_seconds"] = float(cur_oooi.get("accelerated_x4_seconds") or 0.0) + dt_real
            if dt_real > 0.0 and delta_sim_sec > (dt_real * 1.25):
                compressed_gain_sec = max(0.0, delta_sim_sec - dt_real)
                if dz_zulu_tick > (dt_real * 1.25) and dz_zulu_tick <= (dt_real * 8.0):
                    cur_oooi["zulu_compressed_sec"] = float(cur_oooi.get("zulu_compressed_sec") or 0.0) + max(0.0, dz_zulu_tick - dt_real)
                _apply_leg_time_compression_unlocked(
                    state,
                    act_flt_idx,
                    compressed_gain_sec,
                    cur_oooi=cur_oooi,
                    ref_dt=ref_dt,
                )


def _oooi_read_physical_tick(
    cur_oooi,
    cur_z_sec,
    delta_sim_sec,
    dt_real,
    eff_sim_rate,
    now_mono,
    on_ground,
    sim_date_str,
    sim_zulu_min,
    state,
    telem,
):
    """Reads position/speed, detects teleports and sim restarts, stores last values, and classifies the tick as airborne or not."""
    on_ground = telem.get("on_ground")
    gs = float(telem.get("ground_speed_kts") or 0.0)
    agl = float(telem.get("agl_ft") or 0.0)
    pbrake = telem.get("parking_brake")
    eng_run = telem.get("engines_running")
    cur_lat = telem.get("lat")
    cur_lon = telem.get("lon")

    # Sim-rate-aware slew / GateFinder teleportation detector:
    # Compares distance jump strictly against ELAPSED SIMULATED TIME (never real-time wall seconds)
    # so 480 kt cruise at 8x / 16x (implied 480 kt <= 1200 kt) NEVER false-triggers teleport!
    is_teleport = False
    if (
        cur_lat is not None and cur_lon is not None
        and cur_oooi.get("last_lat") is not None and cur_oooi.get("last_lon") is not None
        and cur_oooi.get("last_tick_ts") is not None
    ):
        try:
            dt_tick = max(0.05, dt_real)
            jump_nm = _haversine_nm(
                float(cur_oooi["last_lat"]), float(cur_oooi["last_lon"]),
                float(cur_lat), float(cur_lon),
            )
            if jump_nm > 15.0:
                eff_dt_sim_sec = delta_sim_sec if delta_sim_sec > 0.01 else (dt_tick * eff_sim_rate)
                if eff_dt_sim_sec <= 0.5:
                    is_teleport = True
                else:
                    implied_gs_kt = jump_nm / (eff_dt_sim_sec / 3600.0)
                    if implied_gs_kt > 1200.0 or gs < 65.0:
                        is_teleport = True
        except Exception:
            is_teleport = False

    # Track latest physical telemetry on entry (used by sim-exit post-landing safety net)
    prev_on_ground_tick = cur_oooi.get("last_on_ground")
    cur_sess_id = telem.get("sim_session_id")
    if (
        cur_oooi.get("off_min") is not None
        and cur_oooi.get("in_min") is None
        and not cur_oooi.get("touchdown_captured")
    ):
        sess_changed = bool(
            cur_sess_id is not None
            and cur_oooi.get("off_sim_session_id") is not None
            and cur_sess_id != cur_oooi.get("off_sim_session_id")
        )
        cold_restart_gap = bool(
            dt_real > 300.0
            and on_ground is True
            and gs < 5.0
            and eng_run is False
        )
        if sess_changed or cold_restart_gap:
            _sanitize_unfinished_oooi_after_crash_unlocked(
                state,
                reason="sim_session_restart" if sess_changed else "cold_restart_gap",
            )
            if _count_completed_legs_unlocked(state) > 0:
                state["on_break"] = True
                if not state.get("break_started_ts"):
                    state["break_started_ts"] = time.time()

    if cur_lat is not None and cur_lon is not None:
        cur_oooi["last_lat"] = float(cur_lat)
        cur_oooi["last_lon"] = float(cur_lon)
    cur_oooi["last_gs"] = gs
    cur_oooi["last_on_ground"] = on_ground
    cur_oooi["last_zulu_min"] = sim_zulu_min
    if cur_z_sec is not None:
        cur_oooi["last_zulu_sec"] = cur_z_sec
    cur_oooi["last_sim_date_str"] = sim_date_str
    cur_oooi["last_tick_ts"] = now_mono
    if telem.get("aircraft"):
        cur_oooi["last_aircraft_title"] = str(telem.get("aircraft") or "")

    # Strict physical airborne tick: rejects MSFS 2024 spawn aerial camera, walkaround/avatar,
    # Fenix external model init, and GSX stand drops where GS ~ 0 kt and engines are OFF!
    is_airborne_tick = bool(
        ((on_ground is False and agl >= 30.0) or agl >= 100.0)
        and gs >= 35.0
        and not (eng_run is False and gs < 55.0)
    )
    if is_airborne_tick and not is_teleport:
        if gs > float(cur_oooi.get("max_airborne_gs_kt") or 0.0):
            cur_oooi["max_airborne_gs_kt"] = gs
        if telem.get("fpm") is not None:
            try:
                cur_oooi["last_airborne_vs_fpm"] = float(telem["fpm"])
            except Exception:
                pass
        if on_ground is False and agl > 300.0 and gs > 60.0:
            cur_oooi["was_airborne"] = True
    return agl, cur_lat, cur_lon, eng_run, gs, is_airborne_tick, is_teleport, on_ground, pbrake, prev_on_ground_tick


def _oooi_detect_out(
    act_flt_idx,
    agl,
    cur_oooi,
    eng_run,
    gs,
    is_teleport,
    on_ground,
    pbrake,
    ref_dt,
    sim_zulu_min,
    state,
):
    """OUT: off-block when the aircraft starts moving on the ground."""
    # OUT: off-block taxi/pushback detection (never triggers while parked Cold & Dark at gate)
    if cur_oooi["out_min"] is None and cur_oooi["in_min"] is None and not is_teleport:
        if on_ground is True and agl < 50.0 and (gs >= 2.0 or (pbrake is False and eng_run is True and gs >= 1.0)):
            cur_oooi["out_min"] = sim_zulu_min
            cur_oooi["out_hhmm"] = _fmt_hhmm(sim_zulu_min)
            cur_oooi["out_synthesized_from_off"] = False
            cur_oooi["phase"] = "TAXI_OUT"
            if not cur_oooi.get("out_reanchored"):
                _apply_adaptive_out_anchor_unlocked(
                    state, act_flt_idx, sim_zulu_min, ref_dt, oooi_entry=cur_oooi
                )
            cur_oooi["foqa_reset_done"] = True
            _sync_foqa_monitor_for_leg(state, act_flt_idx, reset=True)
            if state.get("on_break"):
                state["on_break"] = False
                state["break_started_ts"] = None
                state["restored_from_disk"] = False
            state["efb_reimport_notice"] = None


def _oooi_detect_off(
    act_flt_idx,
    agl,
    cur_lat,
    cur_lon,
    cur_oooi,
    delta_sim_sec,
    gs,
    is_airborne_tick,
    is_teleport,
    now_mono,
    on_ground,
    ref_dt,
    sim_zulu_min,
    state,
    telem,
):
    """OFF: takeoff confirmed by consecutive airborne ticks; then accumulates airborne time and distance."""
    # OFF: confirmed takeoff detection (3 consecutive genuine airborne ticks, OR liftoff agl>=50 + gs>=65 kt)
    if cur_oooi["off_min"] is None and cur_oooi["in_min"] is None:
        if is_airborne_tick and not is_teleport:
            cur_oooi["airborne_tick_streak"] = int(cur_oooi.get("airborne_tick_streak") or 0) + 1
            if cur_oooi["airborne_tick_streak"] == 1:
                cur_oooi["pending_off_min"] = sim_zulu_min
                cur_oooi["pending_off_lat"] = float(cur_lat) if cur_lat is not None else None
                cur_oooi["pending_off_lon"] = float(cur_lon) if cur_lon is not None else None
                cur_oooi["pending_off_ts"] = now_mono
            if cur_oooi["airborne_tick_streak"] >= 3 or (on_ground is False and agl >= 50.0 and gs >= 65.0):
                off_m = cur_oooi["pending_off_min"] if cur_oooi.get("pending_off_min") is not None else sim_zulu_min
                if cur_oooi["out_min"] is None:
                    cur_oooi["out_min"] = off_m
                    cur_oooi["out_hhmm"] = _fmt_hhmm(off_m)
                    cur_oooi["out_synthesized_from_off"] = True
                    if not cur_oooi.get("out_reanchored"):
                        _apply_adaptive_out_anchor_unlocked(
                            state, act_flt_idx, off_m, ref_dt, oooi_entry=cur_oooi
                        )
                cur_oooi["off_min"] = off_m
                cur_oooi["off_hhmm"] = _fmt_hhmm(off_m)
                cur_oooi["off_ts"] = cur_oooi.get("pending_off_ts") if cur_oooi.get("pending_off_ts") is not None else now_mono
                cur_oooi["off_sim_session_id"] = telem.get("sim_session_id")
                cur_oooi["off_lat"] = cur_oooi.get("pending_off_lat") if cur_oooi.get("pending_off_lat") is not None else (float(cur_lat) if cur_lat is not None else None)
                cur_oooi["off_lon"] = cur_oooi.get("pending_off_lon") if cur_oooi.get("pending_off_lon") is not None else (float(cur_lon) if cur_lon is not None else None)
                cur_oooi["airborne_ticks_total"] = max(int(cur_oooi.get("airborne_ticks_total") or 0), cur_oooi["airborne_tick_streak"])
                cur_oooi["max_agl_ft"] = max(float(cur_oooi.get("max_agl_ft") or 0.0), agl)
                # On initial OFF transition, do NOT credit prior ground-to-liftoff delta_sim_sec as airborne time!
                cur_oooi["airborne_sec"] = 0.0
                cur_oooi["phase"] = "AIRBORNE"
                if not cur_oooi.get("foqa_reset_done"):
                    cur_oooi["foqa_reset_done"] = True
                    _sync_foqa_monitor_for_leg(state, act_flt_idx, reset=True)
                else:
                    _sync_foqa_monitor_for_leg(state, act_flt_idx, reset=False)
                if state.get("on_break"):
                    state["on_break"] = False
                    state["break_started_ts"] = None
                    state["restored_from_disk"] = False
                state["efb_reimport_notice"] = None
        else:
            cur_oooi["airborne_tick_streak"] = 0
            cur_oooi["pending_off_min"] = None
            cur_oooi["pending_off_lat"] = None
            cur_oooi["pending_off_lon"] = None
            cur_oooi["pending_off_ts"] = None
    elif cur_oooi["off_min"] is not None and cur_oooi["on_min"] is None and is_airborne_tick and not is_teleport:
        cur_oooi["airborne_ticks_total"] = int(cur_oooi.get("airborne_ticks_total") or 0) + 1
        cur_oooi["max_agl_ft"] = max(float(cur_oooi.get("max_agl_ft") or 0.0), agl)
        cur_oooi["airborne_sec"] = float(cur_oooi.get("airborne_sec") or 0.0) + max(0.0, delta_sim_sec)
        if cur_lat is not None and cur_lon is not None and cur_oooi.get("off_lat") is not None and cur_oooi.get("off_lon") is not None:
            try:
                d_off = _haversine_nm(float(cur_oooi["off_lat"]), float(cur_oooi["off_lon"]), float(cur_lat), float(cur_lon))
                if d_off > float(cur_oooi.get("max_dist_from_off_nm") or 0.0):
                    cur_oooi["max_dist_from_off_nm"] = d_off
            except Exception:
                pass


def _oooi_detect_on(
    act_flt_idx,
    agl,
    cur_lat,
    cur_lg,
    cur_lon,
    cur_oooi,
    delta_sim_sec,
    eng_run,
    gs,
    is_teleport,
    now_mono,
    on_ground,
    prev_on_ground_tick,
    ref_dt,
    sim_zulu_min,
    state,
    telem,
):
    """ON: touchdown accepted only after a real flight with a valid touchdown rate; otherwise the takeoff is rolled back."""
    # ON: touchdown detection gated by strict physical real-flight + real touchdown_fpm validation (Mini-Batch 17B)
    # Requires live airborne->ground transition (or live FOQA touchdown capture) with valid negative touchdown_fpm,
    # genuinely airborne (AGL > 300 ft, GS > 60 kt), sim_airborne_sec >= 300s (180s <25 NM), flown_nm >= 10 NM.
    # Crash/restart ground spawns (no live airborne->ground transition, cold & dark, or touchdown_fpm=None) are REJECTED!
    if cur_oooi["off_min"] is not None and cur_oooi["on_min"] is None:
        if on_ground is True and agl < 50.0 and not is_teleport:
            foqa_on_snap = _capture_live_foqa_snapshot(mark_gate_in=False)
            foqa_td_cap = bool(
                (isinstance(foqa_on_snap, dict) and foqa_on_snap.get("touchdown_captured"))
                or telem.get("foqa_touchdown_captured")
            )
            live_air_to_ground_edge = bool(prev_on_ground_tick is False or foqa_td_cap)

            cand_td_fpm = _extract_valid_negative_td_fpm({}, foqa_on_snap)
            if cand_td_fpm is None:
                for _raw_td in (telem.get("foqa_touchdown_fpm"), telem.get("touchdown_fpm")):
                    if _raw_td is not None:
                        try:
                            _v = float(_raw_td)
                            if math.isfinite(_v) and _v < 0.0:
                                cand_td_fpm = round(_v, 1)
                                break
                        except (TypeError, ValueError):
                            pass
            if cand_td_fpm is None and live_air_to_ground_edge and gs >= 20.0:
                for _raw_vs in (telem.get("fpm"), cur_oooi.get("last_airborne_vs_fpm")):
                    if _raw_vs is not None:
                        try:
                            _v = float(_raw_vs)
                            if math.isfinite(_v) and _v < -5.0:
                                cand_td_fpm = round(_v, 1)
                                break
                        except (TypeError, ValueError):
                            pass

            cand_on_lat = float(cur_lat) if cur_lat is not None else cur_oooi.get("last_lat")
            cand_on_lon = float(cur_lon) if cur_lon is not None else cur_oooi.get("last_lon")
            sim_air_acc = float(cur_oooi.get("airborne_sec") or 0.0) + max(0.0, delta_sim_sec)
            cand_oooi = dict(cur_oooi)
            cand_oooi["on_min"] = sim_zulu_min
            cand_oooi["on_lat"] = cand_on_lat
            cand_oooi["on_lon"] = cand_on_lon
            cand_oooi["airborne_sec"] = sim_air_acc
            cand_oooi["touchdown_fpm"] = cand_td_fpm
            is_real_touchdown = False
            if live_air_to_ground_edge and cand_td_fpm is not None:
                is_real_touchdown, _, _ = _validate_real_flight_for_logbook(
                    cand_oooi,
                    cur_lg,
                    foqa_telem=foqa_on_snap,
                    require_touchdown_fpm=True,
                    require_slowed_on_ground=False,
                )
            if is_real_touchdown:
                cur_oooi["on_min"] = sim_zulu_min
                cur_oooi["on_hhmm"] = _fmt_hhmm(sim_zulu_min)
                cur_oooi["on_ts"] = now_mono
                cur_oooi["on_lat"] = cand_on_lat
                cur_oooi["on_lon"] = cand_on_lon
                cur_oooi["airborne_sec"] = sim_air_acc
                cur_oooi["touchdown_captured"] = True
                cur_oooi["touchdown_fpm"] = cand_td_fpm
                cur_oooi["slowed_on_ground"] = bool(gs < 25.0)
                cur_oooi["phase"] = "TAXI_IN"
                cur_oooi["pbrake_stop_since_ts"] = None
                cur_oooi["pbrake_stop_sim_sec"] = 0.0
                if isinstance(foqa_on_snap, dict):
                    if foqa_on_snap.get("touchdown_fpm") is None:
                        foqa_on_snap["touchdown_fpm"] = cand_td_fpm
                    state.setdefault("foqa_by_leg", {})[str(act_flt_idx)] = foqa_on_snap
                    cur_lg["foqa_telemetry"] = foqa_on_snap
                else:
                    _min_ft = {"touchdown_fpm": cand_td_fpm, "touchdown_captured": True}
                    state.setdefault("foqa_by_leg", {})[str(act_flt_idx)] = _min_ft
                    cur_lg["foqa_telemetry"] = _min_ft
            else:
                # Roll back non-flight / RTO / runway bounce / crash-restart ground spawn cleanly
                cur_oooi["off_min"] = None
                cur_oooi["off_hhmm"] = ""
                cur_oooi["off_ts"] = None
                cur_oooi["off_lat"] = None
                cur_oooi["off_lon"] = None
                cur_oooi["off_sim_session_id"] = None
                cur_oooi["pending_off_min"] = None
                cur_oooi["pending_off_lat"] = None
                cur_oooi["pending_off_lon"] = None
                cur_oooi["pending_off_ts"] = None
                cur_oooi["airborne_tick_streak"] = 0
                cur_oooi["airborne_ticks_total"] = 0
                cur_oooi["airborne_sec"] = 0.0
                cur_oooi["max_agl_ft"] = 0.0
                cur_oooi["max_dist_from_off_nm"] = 0.0
                cur_oooi["was_airborne"] = False
                cur_oooi["max_airborne_gs_kt"] = 0.0
                cur_oooi["last_airborne_vs_fpm"] = None
                cur_oooi["touchdown_captured"] = False
                cur_oooi["touchdown_fpm"] = None
                cur_oooi["slowed_on_ground"] = False
                cur_oooi["pbrake_stop_sim_sec"] = 0.0
                if cur_oooi.get("out_synthesized_from_off") or (gs < 2.0 and eng_run is False):
                    if cur_oooi.get("out_reanchored") and cur_lg.get("original_scheduled_std_min") is not None:
                        _reanchor_from_leg_unlocked(
                            state, act_flt_idx, int(cur_lg["original_scheduled_std_min"]), ref_dt, preserve_original_std=True
                        )
                    cur_oooi["out_min"] = None
                    cur_oooi["out_hhmm"] = ""
                    cur_oooi["out_synthesized_from_off"] = False
                    cur_oooi["out_reanchored"] = False
                    cur_oooi["out_anchor_mode"] = ""
                    cur_oooi["raw_out_delta_min"] = None
                    cur_oooi["phase"] = "TURNAROUND" if (act_flt_idx > 0 and state.get("turnaround_for_leg_index") == act_flt_idx) else "PREFLIGHT"
                else:
                    cur_oooi["phase"] = "TAXI_OUT"


def _oooi_detect_in(
    act_flt_idx,
    cur_lg,
    cur_oooi,
    delta_sim_sec,
    eng_run,
    gs,
    legs,
    on_ground,
    oooi_map,
    pbrake,
    ref_dt,
    sim_zulu_min,
    state,
    telem,
    turn_min,
):
    """IN: blocks-on at the gate; completes the leg, writes the logbook and moves to the next leg or ends the rotation."""
    # IN: gate arrival / blocks-on detection (eng_run=False immediate, OR pbrake=True held >=20 SIMULATED sec at gs<0.5)
    # Strictly requires active SimConnect connection + real touchdown + ground slowdown (< 25 kt)!
    if cur_oooi["on_min"] is not None and cur_oooi["in_min"] is None:
        if on_ground is True and gs < 25.0:
            cur_oooi["slowed_on_ground"] = True
        trigger_in = False
        if bool(telem.get("connected")) and on_ground is True and gs < 1.0 and cur_oooi.get("slowed_on_ground"):
            if eng_run is False:
                trigger_in = True
            elif pbrake is True and gs < 0.5:
                cur_oooi["pbrake_stop_sim_sec"] = float(cur_oooi.get("pbrake_stop_sim_sec") or 0.0) + max(0.0, delta_sim_sec)
                if cur_oooi["pbrake_stop_sim_sec"] >= 20.0:
                    trigger_in = True
            else:
                cur_oooi["pbrake_stop_sim_sec"] = 0.0
        else:
            cur_oooi["pbrake_stop_sim_sec"] = 0.0

        if trigger_in:
            # Defense-in-depth invariant: NEVER mark COMPLETED or advance active_flight_leg_index without a verified real flight + touchdown!
            foqa_in_check = (state.get("foqa_by_leg") or {}).get(str(act_flt_idx))
            is_real_in, _, _ = _validate_real_flight_for_logbook(
                cur_oooi,
                cur_lg,
                foqa_telem=foqa_in_check,
                require_touchdown_fpm=True,
                require_slowed_on_ground=True,
            )
            if not is_real_in:
                cur_oooi["on_min"] = None
                cur_oooi["on_hhmm"] = ""
                cur_oooi["on_ts"] = None
                cur_oooi["on_lat"] = None
                cur_oooi["on_lon"] = None
                cur_oooi["off_min"] = None
                cur_oooi["off_hhmm"] = ""
                cur_oooi["off_ts"] = None
                cur_oooi["off_lat"] = None
                cur_oooi["off_lon"] = None
                cur_oooi["off_sim_session_id"] = None
                cur_oooi["airborne_tick_streak"] = 0
                cur_oooi["airborne_ticks_total"] = 0
                cur_oooi["airborne_sec"] = 0.0
                cur_oooi["max_agl_ft"] = 0.0
                cur_oooi["max_dist_from_off_nm"] = 0.0
                cur_oooi["was_airborne"] = False
                cur_oooi["max_airborne_gs_kt"] = 0.0
                cur_oooi["last_airborne_vs_fpm"] = None
                cur_oooi["touchdown_captured"] = False
                cur_oooi["touchdown_fpm"] = None
                cur_oooi["slowed_on_ground"] = False
                cur_oooi["pbrake_stop_sim_sec"] = 0.0
                if cur_oooi.get("out_synthesized_from_off") or (gs < 2.0 and eng_run is False):
                    if cur_oooi.get("out_reanchored") and cur_lg.get("original_scheduled_std_min") is not None:
                        _reanchor_from_leg_unlocked(
                            state, act_flt_idx, int(cur_lg["original_scheduled_std_min"]), ref_dt, preserve_original_std=True
                        )
                    cur_oooi["out_min"] = None
                    cur_oooi["out_hhmm"] = ""
                    cur_oooi["out_synthesized_from_off"] = False
                    cur_oooi["out_reanchored"] = False
                    cur_oooi["out_anchor_mode"] = ""
                    cur_oooi["raw_out_delta_min"] = None
                    cur_oooi["phase"] = "TURNAROUND" if (act_flt_idx > 0 and state.get("turnaround_for_leg_index") == act_flt_idx) else "PREFLIGHT"
                else:
                    cur_oooi["phase"] = "TAXI_OUT"
            else:
                cur_oooi["in_min"] = sim_zulu_min
                cur_oooi["in_hhmm"] = _fmt_hhmm(sim_zulu_min)
                cur_oooi["in_triggered"] = True
                cur_oooi["actual_in_zulu"] = cur_oooi["in_hhmm"]
                cur_oooi["phase"] = "COMPLETED"
                cur_lg["status"] = "COMPLETED"
                foqa_in_snap = _capture_live_foqa_snapshot(mark_gate_in=True)
                if isinstance(foqa_in_snap, dict):
                    if foqa_in_snap.get("touchdown_fpm") is None and cur_oooi.get("touchdown_fpm") is not None:
                        foqa_in_snap["touchdown_fpm"] = cur_oooi["touchdown_fpm"]
                    state.setdefault("foqa_by_leg", {})[str(act_flt_idx)] = foqa_in_snap
                    cur_lg["foqa_telemetry"] = foqa_in_snap
                    state["last_completed_foqa"] = dict(foqa_in_snap)
                # Capture exact remaining fuel at Gate IN (On-Blocks / Engines Cut)
                _in_fk = telem.get("fuel_total_kg")
                if _in_fk is None and isinstance(foqa_in_snap, dict):
                    _in_fk = foqa_in_snap.get("fuel_gate_in_kg") or foqa_in_snap.get("fuel_total_kg")
                if _in_fk is not None:
                    try:
                        _in_fk_f = float(_in_fk)
                        if _in_fk_f >= 0.0:
                            _in_fk_int = int(round(_in_fk_f))
                            state["end_of_leg_fuel_kg"] = _in_fk_int
                            state["saved_fuel_kg"] = _in_fk_int
                            cur_oooi["end_of_leg_fuel_kg"] = _in_fk_int
                    except Exception:
                        pass
                leg_sta = cur_lg.get("effective_sta_min") if cur_lg.get("effective_sta_min") is not None else cur_lg.get("scheduled_sta_min")
                zulu_comp_min_in = int(round(float(cur_oooi.get("zulu_compressed_sec") or 0.0) / 60.0))
                if leg_sta is not None:
                    aligned_in_min = (sim_zulu_min - zulu_comp_min_in) % 1440
                    cur_oooi["final_delta_min"] = _circular_min_diff(aligned_in_min, int(leg_sta))
                # Write verified real flight to SQLite logbook.db (skip automatically if fake/slew/test)
                state["efb_reimport_notice"] = None
                _finalize_completed_leg_to_logbook_unlocked(
                    state, act_flt_idx, cur_oooi, cur_lg,
                    db_path=state.get("_test_logbook_db_path"),
                    sync_visits=bool(state.get("_test_sync_visits", True)),
                )
                completed_after_in = _count_completed_legs_unlocked(state)
                if completed_after_in < len(legs):
                    next_uncomp = _first_uncompleted_leg_index_unlocked(state)
                    state["turnaround_started_zulu_min"] = sim_zulu_min
                    state["turnaround_for_leg_index"] = next_uncomp
                    state["active_flight_leg_index"] = next_uncomp
                    state["turnaround_last_zulu_min"] = sim_zulu_min
                    state["inter_leg_clock_rebalance_armed"] = bool(zulu_comp_min_in > 0)
                    if zulu_comp_min_in > 0:
                        _reanchor_from_leg_unlocked(
                            state,
                            next_uncomp,
                            (sim_zulu_min + turn_min) % 1440,
                            ref_dt,
                            turnaround_min=turn_min,
                        )
                    act_flt_idx = next_uncomp
                    cur_oooi = _ensure_oooi_entry(oooi_map, act_flt_idx)
                    cur_lg = legs[act_flt_idx]
                    if cur_oooi["phase"] == "SCHEDULED":
                        cur_oooi["phase"] = "TURNAROUND"
                    _save_active_rotation_to_disk_unlocked(state)
                else:
                    # Final leg N reached IN -> rotation complete, delete active_rotation.json
                    state["inter_leg_clock_rebalance_armed"] = False
                    _delete_active_rotation_file(state=state)
    return act_flt_idx, cur_lg, cur_oooi


def _oooi_rebalance_next_leg_and_fuel(
    act_flt_idx,
    active_sim_rate_now,
    cur_lg,
    cur_oooi,
    effective_paused,
    in_cockpit,
    is_sim_clock,
    on_ground,
    ref_dt,
    sim_zulu_min,
    state,
    sys_utc_min,
    telem,
    turn_min,
):
    """Realigns the next legs after time compression on the ground and processes a pending fuel restore."""
    # Inter-leg ground clock rebalance (e.g. after Sim Rate x2/x4 on Leg k, user resets MSFS back to Live/Real Time
    # or resumes MSFS later on ground before Leg k+1 pushback -> seamlessly realigns Leg k+1..N STD/STA with zero penalty!)
    if (
        act_flt_idx >= 1
        and is_sim_clock
        and sim_zulu_min is not None
        and in_cockpit
        and not effective_paused
        and on_ground is True
        and active_sim_rate_now == 1
        and not state.get("on_break")
        and cur_oooi.get("out_min") is None
        and cur_oooi.get("off_min") is None
        and not cur_oooi.get("in_triggered")
    ):
        prev_turn_z = state.get("turnaround_last_zulu_min")
        cur_leg_std_m = cur_lg.get("effective_std_min") if cur_lg.get("effective_std_min") is not None else cur_lg.get("scheduled_std_min")
        clock_jump_min = _circular_min_diff(int(sim_zulu_min), int(prev_turn_z)) if prev_turn_z is not None else 0
        # Trigger rebalance if MSFS Zulu jumped backward >10m or forward >20m during turnaround,
        # OR if inter-leg rebalance was armed after x4 and MSFS clock is now back near Real UTC while next STD is far off.
        returned_to_real_after_x4 = bool(
            state.get("inter_leg_clock_rebalance_armed")
            and abs(_circular_min_diff(int(sim_zulu_min), int(sys_utc_min))) <= 15
            and cur_leg_std_m is not None
            and abs(_circular_min_diff(int(cur_leg_std_m), (int(sim_zulu_min) + turn_min) % 1440)) > 20
        )
        discrete_ground_jump = bool(
            prev_turn_z is not None
            and (clock_jump_min < -10 or clock_jump_min > 20)
        )
        if discrete_ground_jump or returned_to_real_after_x4:
            # Compute sensible remaining turnaround lead (at least 15m, capped at turn_min)
            t_start_prev = state.get("turnaround_started_zulu_min")
            elapsed_t = 0
            if t_start_prev is not None and prev_turn_z is not None:
                elapsed_t = max(0, _circular_min_diff(int(prev_turn_z), int(t_start_prev)))
            rem_lead = max(15, min(turn_min, turn_min - min(elapsed_t, max(0, turn_min - 15))))
            new_next_std = (int(sim_zulu_min) + rem_lead) % 1440
            _reanchor_from_leg_unlocked(
                state,
                act_flt_idx,
                new_next_std,
                ref_dt,
                turnaround_min=turn_min,
            )
            state["turnaround_started_zulu_min"] = int(sim_zulu_min)
            state["turnaround_for_leg_index"] = act_flt_idx
            state["inter_leg_clock_rebalance_armed"] = False
            _save_active_rotation_to_disk_unlocked(state)
        state["turnaround_last_zulu_min"] = int(sim_zulu_min)

    # Process one-shot ground fuel restoration + 3s Fenix override verification on resumed rotations
    if state.get("fuel_restore_pending") or state.get("fuel_restored_status") == "verifying":
        _now_fuel_ts = float(telem["_test_mono_ts"]) if telem.get("_test_mono_ts") is not None else time.time()
        _process_pending_fuel_restore_unlocked(state, sim_telem=telem, now_ts=_now_fuel_ts)


def _rotation_detect_clock_mismatch(
    active_sim_rate_now,
    in_cockpit,
    is_sim_clock,
    legs,
    ref_dt,
    sim_zulu_min,
    state,
    sys_utc_min,
    time_mode,
    turn_min,
):
    """Before the first departure, compares the schedule with the sim clock and offers SYNC TO SIM / set sim clock."""
    # 3. Clock mismatch detection strictly pre-departure on ground (before Leg 1 OUT/OFF and at 1x Sim Rate)
    # Once a flight has pushed back / lifted off or Sim Rate != 1x is active, LIVE tracking follows SIM ZULU seamlessly!
    can_sync_clock_now = _is_rotation_clock_sync_allowed_unlocked(state)
    sim_rate_active = bool(active_sim_rate_now >= 2)
    state["active_sim_rate"] = int(active_sim_rate_now)
    mismatch = {
        "has_mismatch": False,
        "severity": "none",
        "code": "",
        "diff_min": 0,
        "message": "",
        "can_sync_to_sim": False,
        "can_set_sim_clock": False,
    }
    if can_sync_clock_now and not sim_rate_active and is_sim_clock and sim_zulu_min is not None and in_cockpit:
        if time_mode == "REAL":
            diff_real = _circular_min_diff(sim_zulu_min, sys_utc_min)
            if abs(diff_real) > 10:
                # REAL is the default and stays REAL: SceneryX never switches to the MSFS clock by itself.
                # The pilot chooses: SYNC TO SIM CLOCK, or set the MSFS clock to the real UTC.
                mismatch = {
                    "has_mismatch": True,
                    "severity": "warning",
                    "code": "SIM_DIFFERS_FROM_REAL",
                    "diff_min": diff_real,
                    "message": f"MSFS clock ({_fmt_hhmm(sim_zulu_min)}Z) differs from Real UTC ({_fmt_hhmm(sys_utc_min)}Z)",
                    "can_sync_to_sim": True,
                    "can_set_sim_clock": True,
                }
        elif time_mode == "CUSTOM":
            l0_std = legs[0].get("scheduled_std_min")
            if l0_std is not None:
                # Normal pre-departure cockpit window is [STD - 30m, STD]; tolerate +-20m outside that window -> [STD - 50m, STD + 20m]
                d_to_std = _circular_min_diff(sim_zulu_min, int(l0_std))
                if d_to_std < -50 or d_to_std > 20:
                    mismatch = {
                        "has_mismatch": True,
                        "severity": "warning",
                        "code": "SIM_DIFFERS_FROM_CUSTOM",
                        "diff_min": d_to_std,
                        "message": f"Sim clock ({_fmt_hhmm(sim_zulu_min)}Z) differs from Custom STD ({_fmt_hhmm(l0_std)}Z)",
                        "can_sync_to_sim": True,
                        "can_set_sim_clock": True,
                    }
    state["clock_mismatch"] = mismatch
    return can_sync_clock_now, mismatch, sim_rate_active, time_mode


def _rotation_compensate_native_pause(
    act_flt_idx,
    cur_oooi,
    ref_dt,
    state,
    telem,
    is_sim_clock=False,
    delta_sim_sec=0.0,
):
    """Shifts the schedule forward for native MSFS pauses longer than 5 seconds.

    The shift equals the time the punctuality clock kept running during the pause:
    - sim clock (connected): the rotation clock is held during the pause and MSFS is set back to the
      start of the pause at the resume (_rotation_freeze_clock_during_pause), so nothing moves; only
      when the MSFS clock could not be set back does the schedule move by the time it ran.
    - system clock: the wall-clock pause time counted by the SimConnect client.
    """
    # 4. Live Punctuality Calculation (Per-leg + Active + Cumulative + Hero Countdown)
    # Passive MSFS ESC / Native Sim Pause Auto-Compensation (> 5s intervals shifted forward cleanly, never alters MSFS clock!)
    raw_native_p_accum = telem.get("native_pause_accum_sec")
    if is_sim_clock:
        # Keep the wall-clock accumulator in step so a later switch to the system clock adds nothing twice.
        if raw_native_p_accum is not None:
            try:
                state["last_native_pause_accum_sec"] = float(raw_native_p_accum)
            except (TypeError, ValueError):
                pass
        # time a pause cost when the MSFS clock could not be put back (see _rotation_freeze_clock_during_pause)
        carry_sec = float(state.pop("native_pause_carry_sec", 0.0) or 0.0)
        ran_sec = carry_sec
        if bool(telem.get("is_paused")):
            try:
                ran_sec += max(0.0, float(delta_sim_sec or 0.0))
            except (TypeError, ValueError):
                pass
        if (
            ran_sec <= 0.0
            or state.get("on_break")
            or not state.get("schedule_anchored")
            or _is_leg_completed_unlocked(state, act_flt_idx)
        ):
            return
        pend_sim = float(state.get("native_pause_pending_sec") or 0.0) + ran_sec
        if pend_sim >= 5.0:
            state["native_pause_pending_sec"] = 0.0
            is_air_nat = bool(
                (cur_oooi.get("phase") in ("AIRBORNE", "TAXI_IN"))
                or cur_oooi.get("off_min") is not None
            )
            _shift_schedule_forward_unlocked(
                state,
                act_flt_idx,
                pend_sim,
                shift_std=(not is_air_nat),
                ref_dt=ref_dt,
            )
            state["total_paused_sec"] = float(state.get("total_paused_sec") or 0.0) + pend_sim
        else:
            state["native_pause_pending_sec"] = pend_sim
        return
    if raw_native_p_accum is not None:
        try:
            nat_acc = float(raw_native_p_accum)
            prev_nat = state.get("last_native_pause_accum_sec")
            if prev_nat is None or nat_acc < float(prev_nat):
                state["last_native_pause_accum_sec"] = nat_acc
            elif nat_acc > float(prev_nat):
                d_nat = nat_acc - float(prev_nat)
                state["last_native_pause_accum_sec"] = nat_acc
                if (
                    not state.get("on_break")
                    and state.get("schedule_anchored")
                    and not _is_leg_completed_unlocked(state, act_flt_idx)
                ):
                    pend_nat = float(state.get("native_pause_pending_sec") or 0.0) + d_nat
                    if pend_nat >= 5.0:
                        state["native_pause_pending_sec"] = 0.0
                        is_air_nat = bool(
                            (cur_oooi.get("phase") in ("AIRBORNE", "TAXI_IN"))
                            or cur_oooi.get("off_min") is not None
                        )
                        _shift_schedule_forward_unlocked(
                            state,
                            act_flt_idx,
                            pend_nat,
                            shift_std=(not is_air_nat),
                            ref_dt=ref_dt,
                        )
                        state["total_paused_sec"] = float(state.get("total_paused_sec") or 0.0) + pend_nat
                    else:
                        state["native_pause_pending_sec"] = pend_nat
        except Exception:
            pass


def _punctuality_prepare_countdown(
    act_flt_idx,
    cur_lg,
    cur_oooi,
    is_sim_clock,
    ref_dt,
    sim_zulu_min,
    state,
    sys_utc_min,
    telem,
    time_mode,
):
    """Active phase, planned profile, effective clock and ground preparation countdown."""
    active_phase = cur_oooi.get("phase") or ("TURNAROUND" if act_flt_idx > 0 else "PREFLIGHT")
    if active_phase == "SCHEDULED":
        active_phase = "TURNAROUND" if (act_flt_idx > 0 and state.get("turnaround_for_leg_index") == act_flt_idx) else "PREFLIGHT"
        cur_oooi["phase"] = active_phase

    active_delta: Optional[int] = None
    eta_hhmm = ""
    est_gate_hhmm = ""
    remaining_nm: Optional[float] = None
    rem_flight_min_int: Optional[int] = None
    gate_remaining_min_int: Optional[int] = None
    rem_taxi_in_min: Optional[int] = None
    approach_decel_min: float = 0.0
    air_remaining_min: Optional[float] = None
    countdown_min: Optional[int] = None
    rem_turn_min: Optional[int] = None
    projected_eobt_hhmm = ""

    leg_std = cur_lg.get("effective_std_min") if cur_lg.get("effective_std_min") is not None else cur_lg.get("scheduled_std_min")
    leg_sta = cur_lg.get("effective_sta_min") if cur_lg.get("effective_sta_min") is not None else cur_lg.get("scheduled_sta_min")
    taxi_in_min = _resolve_leg_taxi_in_min(state, act_flt_idx, cur_lg)
    taxi_out_min = _resolve_leg_taxi_out_min(state, act_flt_idx, cur_lg)
    leg_profile = _resolve_leg_flight_profile(state, act_flt_idx, cur_lg, taxi_in_min=taxi_in_min)
    planned_ete_min = leg_profile.get("planned_ete_min")
    total_leg_dist_nm = leg_profile.get("total_leg_dist_nm")
    planned_cruise_gs_kt = leg_profile.get("planned_cruise_gs_kt")
    eta_live_weight: Optional[float] = None

    # Effective clock for live countdown: prefer SimConnect Zulu, fallback to System UTC when anchored in REAL mode or SimConnect connected
    eff_zulu_min: Optional[int] = None
    clock_source = "NONE"
    if is_sim_clock and sim_zulu_min is not None:
        eff_zulu_min = sim_zulu_min
        clock_source = "SIMCONNECT"
    elif state.get("schedule_anchored") and not state.get("sim_clock_pending") and (time_mode == "REAL" or bool(telem.get("connected"))):
        eff_zulu_min = sys_utc_min
        clock_source = "SYSTEM_UTC"

    # Canonical epoch for exact ground prep countdown parity (shared by BOTH connector pill & status bar!)
    now_epoch_live = float(ref_dt.timestamp())
    if is_sim_clock and telem.get("zulu_time_sec") is not None:
        try:
            base_mid_ep = ref_dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
            now_epoch_live = base_mid_ep + float(telem["zulu_time_sec"])
        except Exception:
            now_epoch_live = float(ref_dt.timestamp())

    is_on_break = bool(
        state.get("on_break")
        and cur_oooi.get("in_min") is None
    )
    pause_mode_cur = str(state.get("pause_mode") or ("timer_only" if is_on_break else "")).strip().lower()
    pause_ctx_cur = str(
        state.get("pause_context")
        or ("airborne" if (cur_oooi.get("off_min") is not None and cur_oooi.get("on_min") is None) else "ground")
    ).strip().lower() if is_on_break else ""

    # Single canonical ground prep / turnaround countdown: ceil((effective_std_utc - now) / 60.0)
    active_prep_remaining_min: Optional[int] = None
    is_ground_pre_dep_now = bool(
        cur_oooi.get("out_min") is None
        and cur_oooi.get("off_min") is None
        and cur_oooi.get("in_min") is None
    )
    if is_ground_pre_dep_now:
        if is_on_break and state.get("paused_prep_remaining_min") is not None:
            active_prep_remaining_min = int(state["paused_prep_remaining_min"])
        else:
            nxt_ep_cur = cur_lg.get("sched_std_epoch")
            if nxt_ep_cur is not None:
                try:
                    diff_s_cur = float(nxt_ep_cur) - now_epoch_live
                    if abs(diff_s_cur) <= 18.0 * 3600.0:
                        if diff_s_cur > 0.0:
                            active_prep_remaining_min = int(math.ceil(diff_s_cur / 60.0))
                        elif diff_s_cur > -60.0:
                            active_prep_remaining_min = 0
                        else:
                            active_prep_remaining_min = -int(math.floor(abs(diff_s_cur) / 60.0))
                except Exception:
                    active_prep_remaining_min = None
            if active_prep_remaining_min is None and leg_std is not None and eff_zulu_min is not None:
                active_prep_remaining_min = _circular_min_diff(int(leg_std), int(eff_zulu_min))
    state["active_prep_remaining_min"] = active_prep_remaining_min
    return active_delta, active_phase, active_prep_remaining_min, air_remaining_min, approach_decel_min, clock_source, countdown_min, eff_zulu_min, est_gate_hhmm, eta_hhmm, eta_live_weight, gate_remaining_min_int, is_on_break, leg_sta, leg_std, now_epoch_live, pause_ctx_cur, pause_mode_cur, planned_cruise_gs_kt, planned_ete_min, projected_eobt_hhmm, rem_taxi_in_min, rem_turn_min, remaining_nm, taxi_in_min, taxi_out_min, total_leg_dist_nm


def _punctuality_estimate_active_leg(
    act_flt_idx,
    active_delta,
    active_phase,
    active_prep_remaining_min,
    air_remaining_min,
    approach_decel_min,
    countdown_min,
    cur_lg,
    cur_oooi,
    eff_zulu_min,
    est_gate_hhmm,
    eta_hhmm,
    eta_live_weight,
    gate_remaining_min_int,
    is_on_break,
    leg_sta,
    leg_std,
    planned_cruise_gs_kt,
    planned_ete_min,
    projected_eobt_hhmm,
    rem_taxi_in_min,
    rem_turn_min,
    remaining_nm,
    state,
    taxi_in_min,
    taxi_out_min,
    telem,
    total_leg_dist_nm,
):
    """Delay, ETA and remaining time of the active leg (in the air, taxiing or at the gate)."""
    if cur_oooi.get("in_min") is not None:
        active_phase = "COMPLETED"
        active_delta = cur_oooi.get("final_delta_min")
    elif is_on_break:
        active_phase = "PAUSED"
        active_delta = 0
    elif eff_zulu_min is not None and state.get("schedule_anchored"):
        if active_phase == "AIRBORNE":
            p_lat = telem.get("lat")
            p_lon = telem.get("lon")
            a_lat = cur_lg.get("arr_lat")
            a_lon = cur_lg.get("arr_lon")
            gs = float(telem.get("ground_speed_kts") or 0.0)
            agl_ft = float(telem.get("agl_ft") or 0.0)
            if p_lat is not None and p_lon is not None and a_lat is not None and a_lon is not None:
                try:
                    remaining_nm = round(_haversine_nm(float(p_lat), float(p_lon), float(a_lat), float(a_lon)), 1)
                except Exception:
                    remaining_nm = None
            elapsed_airborne_min: Optional[float] = None
            off_m = cur_oooi.get("off_min")
            air_sec_m = float(cur_oooi.get("airborne_sec") or 0.0) / 60.0
            if off_m is not None:
                diff_off = float(max(0, _circular_min_diff(eff_zulu_min, int(off_m))))
                # minus the pauses during the flight, when the clock ran while the aircraft stood still
                diff_off = max(0.0, diff_off - float(cur_oooi.get("air_paused_sec") or 0.0) / 60.0)
                elapsed_airborne_min = air_sec_m if (air_sec_m > 0.0 and abs(air_sec_m - diff_off) <= 2.0) else diff_off
            elif air_sec_m > 0.0:
                elapsed_airborne_min = air_sec_m
            if remaining_nm is not None and gs >= 60.0:
                eta_comp = compute_in_flight_gate_eta_components(
                    remaining_nm,
                    gs,
                    agl_ft=agl_ft,
                    taxi_in_min=taxi_in_min,
                    planned_ete_min=planned_ete_min,
                    total_leg_dist_nm=total_leg_dist_nm,
                    elapsed_airborne_min=elapsed_airborne_min,
                )
                approach_decel_min = eta_comp["approach_decel_min"]
                air_remaining_min = eta_comp["air_remaining_min"]
                gate_remaining_min_int = eta_comp["gate_remaining_min_int"]
                eta_live_weight = eta_comp.get("eta_live_weight")
                if eta_comp.get("planned_cruise_gs_kt") is not None:
                    planned_cruise_gs_kt = eta_comp["planned_cruise_gs_kt"]
                rem_flight_min_int = gate_remaining_min_int
                zulu_comp_min_air = int(round(float(cur_oooi.get("zulu_compressed_sec") or 0.0) / 60.0))
                aligned_air_min = (eff_zulu_min - zulu_comp_min_air) % 1440
                eta_min = (aligned_air_min + gate_remaining_min_int) % 1440
                eta_hhmm = _fmt_hhmm(eta_min)
                est_gate_hhmm = eta_hhmm
                if leg_sta is not None:
                    active_delta = _circular_min_diff(eta_min, int(leg_sta))
            elif leg_sta is not None:
                rem_sched = _circular_min_diff(int(leg_sta), eff_zulu_min)
                gate_remaining_min_int = max(0, rem_sched)
                rem_flight_min_int = gate_remaining_min_int
                eta_hhmm = _fmt_hhmm(int(leg_sta)) if rem_sched >= 0 else _fmt_hhmm(eff_zulu_min)
                est_gate_hhmm = eta_hhmm
                if cur_oooi.get("out_min") is not None and leg_std is not None:
                    active_delta = _circular_min_diff(int(cur_oooi["out_min"]), int(leg_std))
                else:
                    active_delta = 0 if rem_sched >= 0 else -rem_sched
        elif active_phase == "TAXI_IN":
            on_m = cur_oooi.get("on_min")
            elapsed_taxi_in = max(0, _circular_min_diff(eff_zulu_min, int(on_m))) if on_m is not None else 0
            rem_taxi_in_min = max(1, taxi_in_min - elapsed_taxi_in)
            gate_remaining_min_int = rem_taxi_in_min
            rem_flight_min_int = rem_taxi_in_min
            zulu_comp_min_ti = int(round(float(cur_oooi.get("zulu_compressed_sec") or 0.0) / 60.0))
            aligned_ti_min = (eff_zulu_min - zulu_comp_min_ti) % 1440
            eta_min = (aligned_ti_min + rem_taxi_in_min) % 1440
            eta_hhmm = _fmt_hhmm(eta_min)
            est_gate_hhmm = eta_hhmm
            if leg_sta is not None:
                active_delta = _circular_min_diff(eta_min, int(leg_sta))
        elif active_phase == "TAXI_OUT":
            out_m = cur_oooi.get("out_min")
            dur_m = _parse_duration_min(cur_lg)
            est_gate_min: Optional[int] = None
            if leg_sta is not None and out_m is not None and leg_std is not None:
                # For early/within-grace pushback, effective_std == actual_out so excess_out_delay == 0;
                # for late pushback > +10m grace, effective_std == orig_std + 10 so only excess delay carries forward.
                excess_out_delay = max(0, _circular_min_diff(int(out_m), int(leg_std)))
                elapsed_taxi_out = max(0, _circular_min_diff(eff_zulu_min, int(out_m)))
                extra_hold = max(0, elapsed_taxi_out - max(15, int(taxi_out_min)))
                est_gate_min = (int(leg_sta) + excess_out_delay + extra_hold) % 1440
            elif out_m is not None and dur_m > 0:
                est_gate_min = (int(out_m) + dur_m) % 1440
            elif leg_sta is not None:
                est_gate_min = int(leg_sta)
            if est_gate_min is not None:
                eta_hhmm = _fmt_hhmm(est_gate_min)
                est_gate_hhmm = eta_hhmm
                if leg_sta is not None:
                    active_delta = _circular_min_diff(est_gate_min, int(leg_sta))
        else:
            # Ground: PREFLIGHT or TURNAROUND — strictly driven by canonical active_prep_remaining_min!
            if active_prep_remaining_min is not None:
                if active_prep_remaining_min >= 0:
                    countdown_min = int(active_prep_remaining_min)
                    if act_flt_idx > 0:
                        rem_turn_min = int(active_prep_remaining_min)
                    projected_eobt_hhmm = _fmt_hhmm(int(leg_std)) if leg_std is not None else _fmt_hhmm((eff_zulu_min + countdown_min) % 1440)
                    active_delta = 0
                else:
                    countdown_min = 0
                    if act_flt_idx > 0:
                        rem_turn_min = 0
                    projected_eobt_hhmm = _fmt_hhmm(eff_zulu_min)
                    active_delta = abs(int(active_prep_remaining_min))
            elif leg_std is not None:
                diff_to_std = _circular_min_diff(int(leg_std), eff_zulu_min)
                if diff_to_std >= 0:
                    countdown_min = diff_to_std
                    if act_flt_idx > 0:
                        rem_turn_min = diff_to_std
                    projected_eobt_hhmm = _fmt_hhmm(int(leg_std))
                    active_delta = 0
                else:
                    countdown_min = 0
                    if act_flt_idx > 0:
                        rem_turn_min = 0
                    projected_eobt_hhmm = _fmt_hhmm(eff_zulu_min)
                    active_delta = -diff_to_std
    return active_delta, active_phase, air_remaining_min, approach_decel_min, countdown_min, est_gate_hhmm, eta_hhmm, eta_live_weight, gate_remaining_min_int, planned_cruise_gs_kt, projected_eobt_hhmm, rem_taxi_in_min, rem_turn_min, remaining_nm


def _punctuality_per_leg_snapshot(
    act_flt_idx,
    active_delta,
    active_prep_remaining_min,
    countdown_min,
    cur_oooi,
    eta_hhmm,
    is_on_break,
    legs,
    oooi_map,
    state,
    sys_now,
    telem,
):
    """Per-leg OOOI and punctuality snapshot, cumulative delay and next-leg SimBrief EOBT."""
    # Attach per-leg OOOI & punctuality snapshot
    cum_delta = 0
    has_cum = False
    for idx, lg in enumerate(legs):
        o = _ensure_oooi_entry(oooi_map, idx)
        lg["oooi"] = {
            "out_hhmm": o.get("out_hhmm") or "",
            "off_hhmm": o.get("off_hhmm") or "",
            "on_hhmm": o.get("on_hhmm") or "",
            "in_hhmm": o.get("in_hhmm") or "",
            "out_min": o.get("out_min"),
            "off_min": o.get("off_min"),
            "on_min": o.get("on_min"),
            "in_min": o.get("in_min"),
        }
        lg["phase"] = o.get("phase") or "SCHEDULED"
        if o.get("in_min") is not None and o.get("final_delta_min") is not None:
            p_info = _classify_punctuality_delta(o["final_delta_min"])
            lg["punctuality"] = {**p_info, "eta_hhmm": o.get("in_hhmm") or "", "countdown_min": 0}
            cum_delta = int(o["final_delta_min"])
            has_cum = True
        elif idx == act_flt_idx and is_on_break:
            lg["phase"] = "PAUSED"
            lg["punctuality"] = {"status": "PAUSED", "delta_min": 0, "label": "PAUSED", "eta_hhmm": "", "countdown_min": active_prep_remaining_min}
        elif idx == act_flt_idx and active_delta is not None:
            p_info = _classify_punctuality_delta(active_delta)
            lg["punctuality"] = {**p_info, "eta_hhmm": eta_hhmm, "countdown_min": countdown_min}
            cum_delta = int(active_delta)
            has_cum = True
        else:
            lg["punctuality"] = {"status": "PENDING", "delta_min": 0, "label": "SCHEDULED", "eta_hhmm": "", "countdown_min": None}

    if is_on_break:
        active_p = {"status": "PAUSED", "delta_min": 0, "label": "PAUSED"}
    else:
        active_p = _classify_punctuality_delta(active_delta)
    cum_p = _classify_punctuality_delta(cum_delta if has_cum else None)

    # Preview realistic next-leg SimBrief EOBT
    next_sb_idx = act_flt_idx
    if act_flt_idx < len(legs) - 1 and cur_oooi.get("in_min") is not None:
        next_sb_idx = act_flt_idx + 1
    next_eobt_info = compute_next_leg_simbrief_eobt(next_sb_idx, state=state, sim_telem=telem, now_utc=sys_now)
    return active_p, cum_p, next_eobt_info


def _punctuality_hero_context(
    act_flt_idx,
    active_phase,
    active_prep_remaining_min,
    active_sim_rate_now,
    can_sync_clock_now,
    countdown_min,
    cur_oooi,
    eff_zulu_min,
    est_gate_hhmm,
    eta_hhmm,
    gate_remaining_min_int,
    is_on_break,
    is_sim_clock,
    leg_sta,
    leg_std,
    legs,
    pause_ctx_cur,
    pause_mode_cur,
    projected_eobt_hhmm,
    rem_taxi_in_min,
    remaining_nm,
    sim_rate_active,
    state,
    taxi_in_min,
    time_mode,
):
    """Hero countdown and operational context text shown in the app and the in-game panel."""
    # Build concise operational context text (100% ASCII for MSFS CoherentGT) & Hero Countdown payload
    overdue_min = 0
    target_pushback_hhmm = _fmt_hhmm(int(leg_std)) if leg_std is not None else ""
    sched_sta_hhmm = _fmt_hhmm(int(leg_sta)) if leg_sta is not None else ""
    context_text = ""
    hero_title = ""
    hero_title_short = ""
    est_label = ""
    hero_mode = "STANDBY"
    hero_remaining_min: Optional[int] = None
    est_time_hhmm = ""
    sched_time_hhmm = target_pushback_hhmm

    is_between_legs_turnaround = bool(
        act_flt_idx > 0
        and cur_oooi.get("out_min") is None
        and cur_oooi.get("off_min") is None
        and cur_oooi.get("in_min") is None
        and (
            active_phase in ("TURNAROUND", "PAUSED", "ON_HOLD")
            or state.get("turnaround_for_leg_index") == act_flt_idx
        )
    )
    turnaround_between_index = (act_flt_idx - 1) if is_between_legs_turnaround else -1

    if is_on_break:
        hero_mode = "PAUSED"
        hero_remaining_min = active_prep_remaining_min
        overdue_min = 0
        countdown_min = active_prep_remaining_min
        est_time_hhmm = ""
        sched_time_hhmm = ""
        est_label = ""
        if pause_ctx_cur == "airborne":
            hero_title = "FLIGHT PAUSED - SIM FROZEN"
        elif pause_mode_cur == "full_sim":
            hero_title = "ROTATION PAUSED - SIM FROZEN"
        elif pause_mode_cur == "save_end_duty":
            hero_title = "DUTY SAVED - READY TO RESUME"
        elif active_prep_remaining_min is not None and active_prep_remaining_min > 0:
            hero_title = f"ROTATION PAUSED ({active_prep_remaining_min}M FROZEN)"
        else:
            hero_title = "ROTATION PAUSED - TIMER HELD"
        hero_title_short = hero_title
        context_text = hero_title
    elif eff_zulu_min is None:
        if state.get("sim_clock_pending"):
            hero_title = "SIM CLOCK (+30M) - STANDBY"
            hero_title_short = hero_title
            context_text = "SIM CLOCK (+30M) | Auto-anchors in cockpit"
        elif target_pushback_hhmm:
            hero_title = f"TARGET PUSHBACK {target_pushback_hhmm}Z"
            hero_title_short = hero_title
            est_label = "TARGET"
            est_time_hhmm = target_pushback_hhmm
            context_text = f"Target Pushback {target_pushback_hhmm}Z"
        else:
            hero_title = "AWAITING MSFS COCKPIT"
            hero_title_short = hero_title
            context_text = "Awaiting MSFS cockpit"
    elif active_phase == "AIRBORNE":
        hero_mode = "ARRIVAL"
        hero_remaining_min = gate_remaining_min_int
        est_time_hhmm = est_gate_hhmm or eta_hhmm or sched_sta_hhmm
        sched_time_hhmm = sched_sta_hhmm
        est_label = "EST GATE"
        if gate_remaining_min_int is not None:
            hero_title_short = f"GATE IN {_fmt_hm_upper(gate_remaining_min_int)}"
            hero_title = f"{hero_title_short} ({int(round(remaining_nm))} NM)" if remaining_nm is not None else hero_title_short
        else:
            hero_title_short = "AIRBORNE"
            hero_title = f"AIRBORNE ({int(round(remaining_nm))} NM)" if remaining_nm is not None else "AIRBORNE"
        if eta_hhmm and remaining_nm is not None:
            context_text = f"Est. Gate {eta_hhmm}Z ({int(round(remaining_nm))} NM)"
        elif eta_hhmm:
            context_text = f"Est. Gate {eta_hhmm}Z"
        elif remaining_nm is not None:
            context_text = f"Airborne | {int(round(remaining_nm))} NM remaining"
        else:
            context_text = "Airborne"
    elif active_phase == "TAXI_IN":
        hero_mode = "TAXI_IN"
        hero_remaining_min = rem_taxi_in_min if rem_taxi_in_min is not None else taxi_in_min
        est_time_hhmm = est_gate_hhmm or eta_hhmm or _fmt_hhmm(eff_zulu_min)
        sched_time_hhmm = sched_sta_hhmm
        est_label = "EST GATE"
        hero_title = f"TAXI TO GATE (~{hero_remaining_min}M)"
        hero_title_short = hero_title
        context_text = f"Taxi to Gate (~{hero_remaining_min}m) | Est. Gate {est_time_hhmm}Z"
    elif active_phase == "COMPLETED":
        hero_mode = "COMPLETED"
        hero_remaining_min = 0
        in_str = cur_oooi.get("in_hhmm") or _fmt_hhmm(eff_zulu_min)
        est_time_hhmm = in_str
        est_gate_hhmm = in_str
        sched_time_hhmm = sched_sta_hhmm
        est_label = "IN"
        if act_flt_idx >= len(legs) - 1:
            hero_title = f"ROTATION COMPLETE - IN {in_str}Z"
            context_text = f"Rotation Complete - IN {in_str}Z"
        else:
            hero_title = f"ARRIVED - IN {in_str}Z"
            context_text = f"Arrived {in_str}Z"
        hero_title_short = hero_title
    elif active_phase == "TAXI_OUT":
        hero_mode = "TAXI_OUT"
        hero_remaining_min = 0
        est_time_hhmm = est_gate_hhmm or eta_hhmm or sched_sta_hhmm
        sched_time_hhmm = sched_sta_hhmm
        est_label = "EST GATE"
        hero_title = "TAXI OUT"
        hero_title_short = "TAXI OUT"
        context_text = f"Taxi Out | Est. Gate {est_time_hhmm}Z" if est_time_hhmm else "Taxi Out"
    else:
        # Ground: PREFLIGHT or TURNAROUND — strictly driven by canonical active_prep_remaining_min!
        if active_prep_remaining_min is not None:
            if active_prep_remaining_min < 0:
                overdue_min = abs(int(active_prep_remaining_min))
            else:
                overdue_min = 0
        elif leg_std is not None and eff_zulu_min is not None:
            diff_to_std = _circular_min_diff(int(leg_std), eff_zulu_min)
            if diff_to_std < 0:
                overdue_min = -diff_to_std
        est_time_hhmm = projected_eobt_hhmm or target_pushback_hhmm
        sched_time_hhmm = target_pushback_hhmm
        if active_phase == "TURNAROUND" and active_prep_remaining_min is not None:
            hero_mode = "TURNAROUND"
            rem_show_t = max(0, int(active_prep_remaining_min))
            hero_remaining_min = rem_show_t
            est_label = "EST STD" if (est_time_hhmm and sched_time_hhmm and est_time_hhmm != sched_time_hhmm) else "NEXT STD"
            if overdue_min > 0:
                hero_title = f"TURNAROUND OVERDUE +{overdue_min}M"
                context_text = f"Turnaround Overdue +{overdue_min}m"
            elif rem_show_t == 0:
                hero_title = "TURNAROUND - DUE NOW"
                context_text = f"Turnaround due now | Next STD {est_time_hhmm}Z"
            else:
                hero_title = f"TURNAROUND - {rem_show_t}M LEFT"
                context_text = f"Turnaround {rem_show_t}m left | Next STD {est_time_hhmm}Z"
            hero_title_short = hero_title
        else:
            hero_mode = "PUSHBACK"
            hero_remaining_min = countdown_min if countdown_min is not None else 0
            est_label = "EST DEP" if overdue_min > 0 else "TARGET"
            if overdue_min > 0:
                hero_title = f"PUSHBACK OVERDUE +{overdue_min}M"
                context_text = f"Target Pushback {target_pushback_hhmm}Z (Overdue +{overdue_min}m)"
            elif countdown_min is not None and target_pushback_hhmm:
                hero_title = "PUSHBACK DUE NOW" if countdown_min == 0 else f"PUSHBACK IN {_fmt_hm_upper(countdown_min)}"
                context_text = f"Target Pushback {target_pushback_hhmm}Z (in {countdown_min}m)"
            elif target_pushback_hhmm:
                hero_title = f"TARGET PUSHBACK {target_pushback_hhmm}Z"
                context_text = f"Target Pushback {target_pushback_hhmm}Z"
            else:
                hero_title = "PREFLIGHT STANDBY"
            hero_title_short = hero_title

    if sim_rate_active:
        sim_rate_label = f"SIM x{int(active_sim_rate_now)}"
    else:
        sim_rate_label = ""
    in_sim_zulu_tracking = bool(is_sim_clock and (time_mode == "SIM" or (not can_sync_clock_now) or sim_rate_active))
    if in_sim_zulu_tracking and (time_mode == "REAL" or sim_rate_active):
        clock_badge_label = "SIM ZULU"
    else:
        clock_badge_label = f"{time_mode} UTC"
    return clock_badge_label, context_text, countdown_min, est_gate_hhmm, est_label, est_time_hhmm, hero_mode, hero_remaining_min, hero_title, hero_title_short, in_sim_zulu_tracking, overdue_min, sched_sta_hhmm, sched_time_hhmm, sim_rate_label, target_pushback_hhmm, turnaround_between_index


def _punctuality_progress_and_connector_pills(
    act_flt_idx,
    active_phase,
    active_prep_remaining_min,
    cur_lg,
    cur_oooi,
    eff_zulu_min,
    is_on_break,
    is_sim_clock,
    legs,
    oooi_map,
    ref_dt,
    rem_turn_min,
    remaining_nm,
    state,
    telem,
    total_leg_dist_nm,
    turn_min,
):
    """Leg progress percentage and the turnaround / preparation pills between legs."""
    leg_progress_pct = _compute_leg_progress_pct(
        cur_oooi=cur_oooi,
        active_phase=active_phase,
        remaining_nm=remaining_nm,
        total_leg_dist_nm=total_leg_dist_nm,
        cur_lg=cur_lg,
        sim_telem=telem,
    )
    state["leg_progress_pct"] = leg_progress_pct

    # Build dynamic per-connector turnaround/prep pills (L1->L2, L2->L3, L3->L4) with 1-second live countdown
    connector_pills = []
    if len(legs) > 1:
        now_epoch_live = float(ref_dt.timestamp())
        if is_sim_clock and telem.get("zulu_time_sec") is not None:
            try:
                base_mid_ep = ref_dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
                now_epoch_live = base_mid_ep + float(telem["zulu_time_sec"])
            except Exception:
                now_epoch_live = float(ref_dt.timestamp())
        for ci in range(len(legs) - 1):
            prev_lg_c = legs[ci]
            next_lg_c = legs[ci + 1]
            prev_done_c = _is_leg_completed_unlocked(state, ci)
            next_o_c = _ensure_oooi_entry(oooi_map, ci + 1)
            next_dep_c = bool(
                next_o_c.get("out_min") is not None
                or next_o_c.get("off_min") is not None
                or _is_leg_completed_unlocked(state, ci + 1)
            )
            planned_t_c = max(10, int(next_lg_c.get("turnaround_min") or turn_min or DEFAULT_TURNAROUND_MIN))
            arr_ic_c = str(prev_lg_c.get("arr_icao") or "").strip().upper()

            if next_dep_c:
                connector_pills.append({
                    "index": ci,
                    "from_leg": ci,
                    "to_leg": ci + 1,
                    "airport": arr_ic_c,
                    "state": "completed",
                    "tone": "done",
                    "label": f"{planned_t_c}M",
                    "remaining_min": 0,
                    "planned_min": planned_t_c,
                    "tooltip": f"Completed turnaround at {arr_ic_c}" if arr_ic_c else "Completed turnaround",
                })
            elif prev_done_c:
                if is_on_break:
                    frozen_m = active_prep_remaining_min if (ci + 1 == act_flt_idx and active_prep_remaining_min is not None) else None
                    p_tip = f"Rotation Paused at {arr_ic_c}" if arr_ic_c else "Rotation Paused"
                    if frozen_m is not None and frozen_m > 0:
                        p_tip += f" ({frozen_m}m frozen)"
                    connector_pills.append({
                        "index": ci,
                        "from_leg": ci,
                        "to_leg": ci + 1,
                        "airport": arr_ic_c,
                        "state": "hold",
                        "tone": "hold",
                        "label": "PAUSED",
                        "remaining_min": frozen_m,
                        "planned_min": planned_t_c,
                        "tooltip": p_tip,
                    })
                else:
                    rem_c_min: Optional[int] = None
                    if ci + 1 == act_flt_idx and active_prep_remaining_min is not None:
                        rem_c_min = int(active_prep_remaining_min)
                    else:
                        nxt_ep = next_lg_c.get("sched_std_epoch")
                        if nxt_ep is not None:
                            try:
                                diff_s = float(nxt_ep) - now_epoch_live
                                if abs(diff_s) <= 18.0 * 3600.0:
                                    if diff_s > 0.0:
                                        rem_c_min = int(math.ceil(diff_s / 60.0))
                                    elif diff_s > -60.0:
                                        rem_c_min = 0
                                    else:
                                        rem_c_min = -int(math.floor(abs(diff_s) / 60.0))
                            except Exception:
                                rem_c_min = None
                        if rem_c_min is None:
                            nxt_std_m = next_lg_c.get("effective_std_min")
                            if nxt_std_m is None:
                                nxt_std_m = next_lg_c.get("scheduled_std_min")
                            if nxt_std_m is not None and eff_zulu_min is not None:
                                rem_c_min = _circular_min_diff(int(nxt_std_m), int(eff_zulu_min))
                            else:
                                rem_c_min = rem_turn_min if rem_turn_min is not None else planned_t_c

                    if rem_c_min > 0:
                        c_state = "active"
                        c_lbl = f"{rem_c_min}M"
                        c_tip = f"Active turnaround / prep at {arr_ic_c} - {rem_c_min}m until STD" if arr_ic_c else f"{rem_c_min}m until STD"
                    elif rem_c_min == 0:
                        c_state = "due"
                        c_lbl = "DUE"
                        c_tip = f"Departure due now at {arr_ic_c}" if arr_ic_c else "Departure due now"
                    else:
                        c_state = "overdue"
                        c_lbl = f"{rem_c_min}M"
                        c_tip = f"Past STD by {abs(rem_c_min)}m at {arr_ic_c}" if arr_ic_c else f"Past STD by {abs(rem_c_min)}m"

                    connector_pills.append({
                        "index": ci,
                        "from_leg": ci,
                        "to_leg": ci + 1,
                        "airport": arr_ic_c,
                        "state": c_state,
                        "tone": "amber",
                        "label": c_lbl,
                        "remaining_min": int(rem_c_min),
                        "planned_min": planned_t_c,
                        "tooltip": c_tip,
                    })
            else:
                connector_pills.append({
                    "index": ci,
                    "from_leg": ci,
                    "to_leg": ci + 1,
                    "airport": arr_ic_c,
                    "state": "future",
                    "tone": "slate",
                    "label": f"{planned_t_c}M",
                    "remaining_min": planned_t_c,
                    "planned_min": planned_t_c,
                    "tooltip": f"Planned {planned_t_c}m turnaround at {arr_ic_c}" if arr_ic_c else f"Planned {planned_t_c}m turnaround",
                })
    state["connector_pills"] = connector_pills
    return leg_progress_pct


# ---------------------------------------------------------------------------
# MSFS pause: SceneryX stops the clock, then puts the MSFS clock back at the resume.
# MSFS 2024 keeps its clock running in every pause mode (SU3 and later). While MSFS is paused,
# the rotation clock sees the time of the start of the pause; at the resume SceneryX sets the
# MSFS Zulu clock back to that time, so the schedule never has to move. If the sim clock cannot be
# set (no SimConnect client, or the clock is not back after PAUSE_REWIND_CONFIRM_SEC), the schedule
# moves by the time the clock ran instead (see _rotation_compensate_native_pause).
# ---------------------------------------------------------------------------
PAUSE_REWIND_MIN_SEC = 60.0
PAUSE_REWIND_CONFIRM_SEC = 20.0
PAUSE_REWIND_TOLERANCE_SEC = 150.0


def _frozen_clock_view(telem: Dict[str, Any], anchor: Dict[str, Any], extra_sec: float = 0.0) -> Dict[str, Any]:
    """Copy of the telemetry with the sim clock held at the start of the pause (+ extra_sec)."""
    view = dict(telem)
    view["zulu_time_sec"] = (float(anchor["zulu_sec"]) + float(extra_sec)) % 86400.0
    if anchor.get("abs_sec") is not None:
        view["absolute_time_sec"] = float(anchor["abs_sec"]) + float(extra_sec)
    for k in ("zulu_year", "zulu_month", "zulu_day"):
        if anchor.get(k) is not None:
            view[k] = anchor[k]
    return view


def _request_sim_clock_rewind(zulu_sec: float) -> bool:
    """Asks MSFS to set its Zulu clock to zulu_sec (minute precision). Sent from a short thread so the
    rotation lock is never held during a SimConnect call; returns False when no client can do it."""
    client = _get_simconnect_client()
    if client is None or not hasattr(client, "set_sim_zulu_time"):
        return False
    total_min = int(float(zulu_sec) // 60) % 1440

    def _send():
        try:
            client.set_sim_zulu_time(total_min // 60, total_min % 60)
        except Exception as e:
            sx_log.swallowed("flight_remote_server._request_sim_clock_rewind", e)

    threading.Thread(target=_send, name="sx-pause-clock-rewind", daemon=True).start()
    return True


def _skip_paused_clock_run_unlocked(state: Dict[str, Any], ran_sec: float) -> None:
    """The MSFS clock ran ran_sec during a pause and could not be set back: move the active leg's last
    clock readings forward by that much, so the next tick does not count it as flying or taxi time."""
    legs = state.get("legs") or []
    oooi_map = state.get("oooi_by_leg")
    if not legs or not isinstance(oooi_map, dict) or ran_sec <= 0.0:
        return
    act = max(0, min(len(legs) - 1, int(state.get("active_flight_leg_index", 0) or 0)))
    ent = oooi_map.get(str(act))
    if not isinstance(ent, dict):
        return
    if ent.get("last_zulu_sec") is not None:
        ent["last_zulu_sec"] = (float(ent["last_zulu_sec"]) + ran_sec) % 86400.0
    if ent.get("last_abs_time_sec") is not None:
        ent["last_abs_time_sec"] = float(ent["last_abs_time_sec"]) + ran_sec


def _rotation_freeze_clock_during_pause(state: Dict[str, Any], telem: Dict[str, Any]) -> Dict[str, Any]:
    """Returns the telemetry the rotation clock should use for this tick (see the block comment above)."""
    if not (state.get("has_rotation") and state.get("legs")):
        return telem
    if not telem.get("connected") or telem.get("zulu_time_sec") is None:
        return telem
    if state.get("on_break") and str(state.get("pause_mode") or "").strip().lower() != "full_sim":
        # SceneryX's HOLD TIMER (MSFS keeps running): the schedule is moved at the resume instead.
        # Its PAUSE that also pauses MSFS (full_sim) is handled here like a native MSFS pause.
        state.pop("native_pause_anchor", None)
        state.pop("native_pause_rewind", None)
        return telem
    now_mono = float(telem["_test_mono_ts"]) if telem.get("_test_mono_ts") is not None else time.time()
    cur_z = float(telem["zulu_time_sec"]) % 86400.0

    if bool(telem.get("is_paused")):
        state.pop("native_pause_rewind", None)
        anchor = state.get("native_pause_anchor")
        if not anchor:
            anchor = {
                "zulu_sec": cur_z,
                "abs_sec": telem.get("absolute_time_sec"),
                "zulu_year": telem.get("zulu_year"),
                "zulu_month": telem.get("zulu_month"),
                "zulu_day": telem.get("zulu_day"),
            }
            state["native_pause_anchor"] = anchor
        anchor["last_paused_sec"] = cur_z
        return _frozen_clock_view(telem, anchor)

    anchor = state.pop("native_pause_anchor", None)
    if anchor:
        # time the MSFS clock ran while paused (the resume tick's own progress is normal flying time)
        ran = (float(anchor.get("last_paused_sec", anchor["zulu_sec"])) - float(anchor["zulu_sec"])) % 86400.0
        since_last = (cur_z - float(anchor.get("last_paused_sec", anchor["zulu_sec"]))) % 86400.0
        if ran > 7200.0 or since_last > 7200.0:
            ran, since_last = 0.0, 0.0  # a manual multi-hour clock change, not a pause
        same_day = (
            telem.get("zulu_day") == anchor.get("zulu_day")
            and float(anchor["zulu_sec"]) + ran + since_last < 86400.0
        )
        if ran >= PAUSE_REWIND_MIN_SEC and same_day and _request_sim_clock_rewind(float(anchor["zulu_sec"]) + since_last):
            held = dict(anchor, zulu_sec=float(anchor["zulu_sec"]) + since_last)
            if anchor.get("abs_sec") is not None:
                held["abs_sec"] = float(anchor["abs_sec"]) + since_last
            state["native_pause_rewind"] = {"anchor": held, "ran_sec": ran, "resumed_ts": now_mono}
            return _frozen_clock_view(telem, held)
        if ran > 0.0:
            state["native_pause_carry_sec"] = float(state.get("native_pause_carry_sec") or 0.0) + ran
            _skip_paused_clock_run_unlocked(state, ran)
        return telem

    rewind = state.get("native_pause_rewind")
    if rewind:
        elapsed = max(0.0, now_mono - float(rewind["resumed_ts"]))
        expected = (float(rewind["anchor"]["zulu_sec"]) + elapsed) % 86400.0
        diff = abs(((cur_z - expected + 43200.0) % 86400.0) - 43200.0)
        if diff <= PAUSE_REWIND_TOLERANCE_SEC:
            state.pop("native_pause_rewind", None)
            state["total_paused_sec"] = float(state.get("total_paused_sec") or 0.0) + float(rewind["ran_sec"])
            return telem
        if elapsed > PAUSE_REWIND_CONFIRM_SEC:
            state.pop("native_pause_rewind", None)
            state["native_pause_carry_sec"] = float(state.get("native_pause_carry_sec") or 0.0) + float(rewind["ran_sec"])
            _skip_paused_clock_run_unlocked(state, float(rewind["ran_sec"]))
            return telem
        return _frozen_clock_view(telem, rewind["anchor"], elapsed)
    return telem


def _refresh_rotation_clock_and_oooi_unlocked(
    state: Dict[str, Any],
    sim_telem: Optional[Dict[str, Any]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Core 3-mode time anchoring, clock-mismatch detector, OOOI tracker & live punctuality engine.
    Must be called with _DISPATCH_ROTATION_LOCK held (or on an isolated dict in unit tests).
    """
    sys_now = now_utc if isinstance(now_utc, datetime) else datetime.now(timezone.utc)
    if sys_now.tzinfo is None:
        sys_now = sys_now.replace(tzinfo=timezone.utc)
    sys_utc_min = sys_now.hour * 60 + sys_now.minute

    telem = sim_telem if isinstance(sim_telem, dict) else _get_live_simconnect_data()
    telem = _rotation_freeze_clock_during_pause(state, telem)
    ref_dt, is_sim_clock, sim_zulu_min, sim_date_str = _resolve_sim_zulu_clock(telem, sys_now)
    raw_ac_title = str(telem.get("aircraft") or "").strip()
    has_ac_title = bool(raw_ac_title and raw_ac_title.lower() not in ("none", "not detected"))
    in_cockpit = bool(telem.get("connected") and (telem.get("in_flight") or has_ac_title))

    state["simconnect_connected"] = bool(telem.get("connected"))
    state["sim_zulu_minutes"] = sim_zulu_min
    state["sim_zulu_hhmm"] = _fmt_hhmm(sim_zulu_min) if sim_zulu_min is not None else None
    state["sim_zulu_date_str"] = sim_date_str if is_sim_clock else ""

    legs = state.get("legs") or []
    if not state.get("has_rotation") or not legs:
        state["clock_mismatch"] = {
            "has_mismatch": False, "severity": "none", "code": "", "diff_min": 0,
            "message": "", "can_sync_to_sim": False, "can_set_sim_clock": False,
        }
        state["live_punctuality"] = {}
        return state

    time_mode = str(state.get("time_mode") or "REAL").strip().upper()
    turn_min = int(state.get("turnaround_min") or DEFAULT_TURNAROUND_MIN)

    oooi_map = _oooi_anchor_schedule(
        in_cockpit=in_cockpit,
        is_sim_clock=is_sim_clock,
        legs=legs,
        ref_dt=ref_dt,
        sim_zulu_min=sim_zulu_min,
        state=state,
        sys_now=sys_now,
        sys_utc_min=sys_utc_min,
        time_mode=time_mode,
        turn_min=turn_min,
    )

    (
        act_flt_idx,
        cur_lg,
        cur_oooi,
    ) = _oooi_select_active_leg(
        in_cockpit=in_cockpit,
        legs=legs,
        oooi_map=oooi_map,
        state=state,
        telem=telem,
    )

    (
        active_sim_rate_now,
        delta_sim_sec,
        dz_zulu_tick,
        eff_sim_rate,
        effective_paused,
        explicit_paused,
        on_ground,
        raw_sim_rate_val,
    ) = _oooi_read_sim_rate_and_guard_disconnect(
        cur_oooi=cur_oooi,
        in_cockpit=in_cockpit,
        state=state,
        telem=telem,
    )

    if is_sim_clock and sim_zulu_min is not None and in_cockpit:
        (
            active_sim_rate_now,
            cur_abs_sec,
            cur_z_sec,
            delta_sim_sec,
            dt_real,
            dz_zulu_tick,
            effective_paused,
            is_clock_jump_spike,
            now_mono,
        ) = _oooi_measure_sim_time(
            active_sim_rate_now=active_sim_rate_now,
            cur_oooi=cur_oooi,
            delta_sim_sec=delta_sim_sec,
            dz_zulu_tick=dz_zulu_tick,
            eff_sim_rate=eff_sim_rate,
            effective_paused=effective_paused,
            explicit_paused=explicit_paused,
            in_cockpit=in_cockpit,
            raw_sim_rate_val=raw_sim_rate_val,
            state=state,
            telem=telem,
        )

        if effective_paused:
            # MSFS PAUSED (ESC Menu / Active Pause / frozen Zulu clock):
            # Advance last_tick_ts so unpausing later NEVER counts wall-clock pause duration,
            # and freeze airborne_sec, pbrake_stop_sim_sec, anti-slew, and OOOI transitions cleanly!
            cur_oooi["last_tick_ts"] = now_mono
            if cur_z_sec is not None:
                cur_oooi["last_zulu_sec"] = cur_z_sec
            if cur_abs_sec is not None:
                cur_oooi["last_abs_time_sec"] = cur_abs_sec
            cur_oooi["last_zulu_min"] = sim_zulu_min
            cur_oooi["last_sim_date_str"] = sim_date_str
        else:
            _oooi_apply_resume_snap_and_compression(
                act_flt_idx=act_flt_idx,
                active_sim_rate_now=active_sim_rate_now,
                cur_abs_sec=cur_abs_sec,
                cur_oooi=cur_oooi,
                cur_z_sec=cur_z_sec,
                delta_sim_sec=delta_sim_sec,
                dt_real=dt_real,
                dz_zulu_tick=dz_zulu_tick,
                is_clock_jump_spike=is_clock_jump_spike,
                ref_dt=ref_dt,
                state=state,
            )
            (
                agl,
                cur_lat,
                cur_lon,
                eng_run,
                gs,
                is_airborne_tick,
                is_teleport,
                on_ground,
                pbrake,
                prev_on_ground_tick,
            ) = _oooi_read_physical_tick(
                cur_oooi=cur_oooi,
                cur_z_sec=cur_z_sec,
                delta_sim_sec=delta_sim_sec,
                dt_real=dt_real,
                eff_sim_rate=eff_sim_rate,
                now_mono=now_mono,
                on_ground=on_ground,
                sim_date_str=sim_date_str,
                sim_zulu_min=sim_zulu_min,
                state=state,
                telem=telem,
            )

            _oooi_detect_out(
                act_flt_idx=act_flt_idx,
                agl=agl,
                cur_oooi=cur_oooi,
                eng_run=eng_run,
                gs=gs,
                is_teleport=is_teleport,
                on_ground=on_ground,
                pbrake=pbrake,
                ref_dt=ref_dt,
                sim_zulu_min=sim_zulu_min,
                state=state,
            )

            _oooi_detect_off(
                act_flt_idx=act_flt_idx,
                agl=agl,
                cur_lat=cur_lat,
                cur_lon=cur_lon,
                cur_oooi=cur_oooi,
                delta_sim_sec=delta_sim_sec,
                gs=gs,
                is_airborne_tick=is_airborne_tick,
                is_teleport=is_teleport,
                now_mono=now_mono,
                on_ground=on_ground,
                ref_dt=ref_dt,
                sim_zulu_min=sim_zulu_min,
                state=state,
                telem=telem,
            )

            _oooi_detect_on(
                act_flt_idx=act_flt_idx,
                agl=agl,
                cur_lat=cur_lat,
                cur_lg=cur_lg,
                cur_lon=cur_lon,
                cur_oooi=cur_oooi,
                delta_sim_sec=delta_sim_sec,
                eng_run=eng_run,
                gs=gs,
                is_teleport=is_teleport,
                now_mono=now_mono,
                on_ground=on_ground,
                prev_on_ground_tick=prev_on_ground_tick,
                ref_dt=ref_dt,
                sim_zulu_min=sim_zulu_min,
                state=state,
                telem=telem,
            )

            (
                act_flt_idx,
                cur_lg,
                cur_oooi,
            ) = _oooi_detect_in(
                act_flt_idx=act_flt_idx,
                cur_lg=cur_lg,
                cur_oooi=cur_oooi,
                delta_sim_sec=delta_sim_sec,
                eng_run=eng_run,
                gs=gs,
                legs=legs,
                on_ground=on_ground,
                oooi_map=oooi_map,
                pbrake=pbrake,
                ref_dt=ref_dt,
                sim_zulu_min=sim_zulu_min,
                state=state,
                telem=telem,
                turn_min=turn_min,
            )

    _oooi_rebalance_next_leg_and_fuel(
        act_flt_idx=act_flt_idx,
        active_sim_rate_now=active_sim_rate_now,
        cur_lg=cur_lg,
        cur_oooi=cur_oooi,
        effective_paused=effective_paused,
        in_cockpit=in_cockpit,
        is_sim_clock=is_sim_clock,
        on_ground=on_ground,
        ref_dt=ref_dt,
        sim_zulu_min=sim_zulu_min,
        state=state,
        sys_utc_min=sys_utc_min,
        telem=telem,
        turn_min=turn_min,
    )

    (
        can_sync_clock_now,
        mismatch,
        sim_rate_active,
        time_mode,
    ) = _rotation_detect_clock_mismatch(
        active_sim_rate_now=active_sim_rate_now,
        in_cockpit=in_cockpit,
        is_sim_clock=is_sim_clock,
        legs=legs,
        ref_dt=ref_dt,
        sim_zulu_min=sim_zulu_min,
        state=state,
        sys_utc_min=sys_utc_min,
        time_mode=time_mode,
        turn_min=turn_min,
    )

    _rotation_compensate_native_pause(
        act_flt_idx=act_flt_idx,
        cur_oooi=cur_oooi,
        ref_dt=ref_dt,
        state=state,
        telem=telem,
        is_sim_clock=is_sim_clock,
        delta_sim_sec=delta_sim_sec,
    )

    (
        active_delta,
        active_phase,
        active_prep_remaining_min,
        air_remaining_min,
        approach_decel_min,
        clock_source,
        countdown_min,
        eff_zulu_min,
        est_gate_hhmm,
        eta_hhmm,
        eta_live_weight,
        gate_remaining_min_int,
        is_on_break,
        leg_sta,
        leg_std,
        now_epoch_live,
        pause_ctx_cur,
        pause_mode_cur,
        planned_cruise_gs_kt,
        planned_ete_min,
        projected_eobt_hhmm,
        rem_taxi_in_min,
        rem_turn_min,
        remaining_nm,
        taxi_in_min,
        taxi_out_min,
        total_leg_dist_nm,
    ) = _punctuality_prepare_countdown(
        act_flt_idx=act_flt_idx,
        cur_lg=cur_lg,
        cur_oooi=cur_oooi,
        is_sim_clock=is_sim_clock,
        ref_dt=ref_dt,
        sim_zulu_min=sim_zulu_min,
        state=state,
        sys_utc_min=sys_utc_min,
        telem=telem,
        time_mode=time_mode,
    )

    (
        active_delta,
        active_phase,
        air_remaining_min,
        approach_decel_min,
        countdown_min,
        est_gate_hhmm,
        eta_hhmm,
        eta_live_weight,
        gate_remaining_min_int,
        planned_cruise_gs_kt,
        projected_eobt_hhmm,
        rem_taxi_in_min,
        rem_turn_min,
        remaining_nm,
    ) = _punctuality_estimate_active_leg(
        act_flt_idx=act_flt_idx,
        active_delta=active_delta,
        active_phase=active_phase,
        active_prep_remaining_min=active_prep_remaining_min,
        air_remaining_min=air_remaining_min,
        approach_decel_min=approach_decel_min,
        countdown_min=countdown_min,
        cur_lg=cur_lg,
        cur_oooi=cur_oooi,
        eff_zulu_min=eff_zulu_min,
        est_gate_hhmm=est_gate_hhmm,
        eta_hhmm=eta_hhmm,
        eta_live_weight=eta_live_weight,
        gate_remaining_min_int=gate_remaining_min_int,
        is_on_break=is_on_break,
        leg_sta=leg_sta,
        leg_std=leg_std,
        planned_cruise_gs_kt=planned_cruise_gs_kt,
        planned_ete_min=planned_ete_min,
        projected_eobt_hhmm=projected_eobt_hhmm,
        rem_taxi_in_min=rem_taxi_in_min,
        rem_turn_min=rem_turn_min,
        remaining_nm=remaining_nm,
        state=state,
        taxi_in_min=taxi_in_min,
        taxi_out_min=taxi_out_min,
        telem=telem,
        total_leg_dist_nm=total_leg_dist_nm,
    )

    (
        active_p,
        cum_p,
        next_eobt_info,
    ) = _punctuality_per_leg_snapshot(
        act_flt_idx=act_flt_idx,
        active_delta=active_delta,
        active_prep_remaining_min=active_prep_remaining_min,
        countdown_min=countdown_min,
        cur_oooi=cur_oooi,
        eta_hhmm=eta_hhmm,
        is_on_break=is_on_break,
        legs=legs,
        oooi_map=oooi_map,
        state=state,
        sys_now=sys_now,
        telem=telem,
    )

    (
        clock_badge_label,
        context_text,
        countdown_min,
        est_gate_hhmm,
        est_label,
        est_time_hhmm,
        hero_mode,
        hero_remaining_min,
        hero_title,
        hero_title_short,
        in_sim_zulu_tracking,
        overdue_min,
        sched_sta_hhmm,
        sched_time_hhmm,
        sim_rate_label,
        target_pushback_hhmm,
        turnaround_between_index,
    ) = _punctuality_hero_context(
        act_flt_idx=act_flt_idx,
        active_phase=active_phase,
        active_prep_remaining_min=active_prep_remaining_min,
        active_sim_rate_now=active_sim_rate_now,
        can_sync_clock_now=can_sync_clock_now,
        countdown_min=countdown_min,
        cur_oooi=cur_oooi,
        eff_zulu_min=eff_zulu_min,
        est_gate_hhmm=est_gate_hhmm,
        eta_hhmm=eta_hhmm,
        gate_remaining_min_int=gate_remaining_min_int,
        is_on_break=is_on_break,
        is_sim_clock=is_sim_clock,
        leg_sta=leg_sta,
        leg_std=leg_std,
        legs=legs,
        pause_ctx_cur=pause_ctx_cur,
        pause_mode_cur=pause_mode_cur,
        projected_eobt_hhmm=projected_eobt_hhmm,
        rem_taxi_in_min=rem_taxi_in_min,
        remaining_nm=remaining_nm,
        sim_rate_active=sim_rate_active,
        state=state,
        taxi_in_min=taxi_in_min,
        time_mode=time_mode,
    )

    leg_progress_pct = _punctuality_progress_and_connector_pills(
        act_flt_idx=act_flt_idx,
        active_phase=active_phase,
        active_prep_remaining_min=active_prep_remaining_min,
        cur_lg=cur_lg,
        cur_oooi=cur_oooi,
        eff_zulu_min=eff_zulu_min,
        is_on_break=is_on_break,
        is_sim_clock=is_sim_clock,
        legs=legs,
        oooi_map=oooi_map,
        ref_dt=ref_dt,
        rem_turn_min=rem_turn_min,
        remaining_nm=remaining_nm,
        state=state,
        telem=telem,
        total_leg_dist_nm=total_leg_dist_nm,
        turn_min=turn_min,
    )

    state["live_punctuality"] = {
        "active_leg_index": act_flt_idx,
        "phase": active_phase,
        "leg_progress_pct": leg_progress_pct,
        "hero_mode": hero_mode,
        "hero_title": hero_title,
        "hero_title_short": hero_title_short,
        "est_label": est_label,
        "status": active_p["status"],
        "delta_min": active_p["delta_min"],
        "label": active_p["label"],
        "cumulative_delta_min": cum_p["delta_min"],
        "cumulative_status": cum_p["status"],
        "cumulative_label": cum_p["label"],
        "countdown_min": countdown_min,
        "remaining_min": hero_remaining_min,
        "overdue_min": overdue_min,
        "target_pushback_hhmm": target_pushback_hhmm,
        "sched_std_hhmm": target_pushback_hhmm,
        "sched_sta_hhmm": sched_sta_hhmm,
        "effective_std_hhmm": target_pushback_hhmm,
        "effective_sta_hhmm": sched_sta_hhmm,
        "planned_block_min": _parse_duration_min(cur_lg),
        "planned_block_formatted": _fmt_dur_hm(_parse_duration_min(cur_lg)),
        "out_anchor_mode": str(cur_oooi.get("out_anchor_mode") or ""),
        "est_time_hhmm": est_time_hhmm,
        "est_gate_hhmm": est_gate_hhmm,
        "sched_time_hhmm": sched_time_hhmm,
        "taxi_out_min": taxi_out_min,
        "taxi_in_min": taxi_in_min,
        "approach_decel_min": approach_decel_min,
        "air_remaining_min": air_remaining_min,
        "gate_remaining_min": gate_remaining_min_int,
        "planned_ete_min": planned_ete_min,
        "planned_cruise_gs_kt": planned_cruise_gs_kt,
        "eta_live_weight": eta_live_weight,
        "turnaround_between_index": turnaround_between_index,
        "effective_zulu_hhmm": _fmt_hhmm(eff_zulu_min) if eff_zulu_min is not None else "",
        "clock_source": clock_source,
        "effective_clock_mode": "SIM" if in_sim_zulu_tracking else time_mode,
        "clock_badge_label": clock_badge_label,
        "can_sync_to_sim": bool(can_sync_clock_now and mismatch.get("has_mismatch") and mismatch.get("can_sync_to_sim")),
        "is_paused": bool(effective_paused or is_on_break),
        "rotation_paused": bool(is_on_break),
        "pause_mode": pause_mode_cur,
        "pause_context": pause_ctx_cur,
        "active_prep_remaining_min": active_prep_remaining_min,
        "sim_rate": round(eff_sim_rate, 2),
        "active_sim_rate": int(active_sim_rate_now),
        "max_sim_rate_used": int(cur_oooi.get("max_sim_rate_used") or 1),
        "leg_compressed_min": round(float(cur_oooi.get("leg_compressed_sec") or 0.0) / 60.0, 1),
        "sim_zulu_formatted": (f"{_fmt_hhmm(sim_zulu_min)}Z" if sim_zulu_min is not None else ""),
        "sim_rate_active": sim_rate_active,
        "sim_rate_label": sim_rate_label,
        "context_text": context_text,
        "remaining_turnaround_min": rem_turn_min,
        "projected_eobt_hhmm": projected_eobt_hhmm,
        "eta_hhmm": eta_hhmm,
        "remaining_nm": remaining_nm,
        "next_simbrief_eobt_hhmm": next_eobt_info["dep_hhmm"],
        "next_simbrief_eobt_date": next_eobt_info["dep_date"],
        "next_simbrief_clock_source": next_eobt_info["clock_source"],
    }
    return state


def refresh_dispatch_rotation_live_clock(
    sim_telem: Optional[Dict[str, Any]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    with _DISPATCH_ROTATION_LOCK:
        _refresh_rotation_clock_and_oooi_unlocked(_DISPATCH_ROTATION_STATE, sim_telem=sim_telem, now_utc=now_utc)
        return dict(_DISPATCH_ROTATION_STATE)


def sync_dispatch_rotation_to_sim_clock(
    sim_telem: Optional[Dict[str, Any]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """1-click Sync Rotation to Sim Clock: strictly pre-departure before Leg 1 pushes back/takes off."""
    with _DISPATCH_ROTATION_LOCK:
        if not _DISPATCH_ROTATION_STATE.get("has_rotation") or not _DISPATCH_ROTATION_STATE.get("legs"):
            return {"status": "error", "message": "No active rotation."}
        if not _is_rotation_clock_sync_allowed_unlocked(_DISPATCH_ROTATION_STATE):
            return {
                "status": "error",
                "code": "LEG_ALREADY_DEPARTED",
                "message": "SYNC TO SIM is locked once the flight has pushed back or is airborne.",
            }
        ref_dt, is_sim_clock, sim_zulu_min, _ = _resolve_sim_zulu_clock(sim_telem, now_utc)
        if not is_sim_clock or sim_zulu_min is None:
            return {"status": "error", "message": "SimConnect Zulu clock unavailable."}
        _DISPATCH_ROTATION_STATE["time_mode"] = "SIM"
        _DISPATCH_ROTATION_STATE["user_pinned_real_clock"] = False
        _DISPATCH_ROTATION_STATE["auto_synced_to_sim_hhmm"] = ""
        _anchor_rotation_legs_unlocked(
            _DISPATCH_ROTATION_STATE,
            base_utc_min=(sim_zulu_min + DEFAULT_EOBT_BUFFER_MIN) % 1440,
            ref_dt=ref_dt,
            source_mode="SIM",
            turnaround_min=int(_DISPATCH_ROTATION_STATE.get("turnaround_min") or DEFAULT_TURNAROUND_MIN),
            anchored=True,
            sim_clock_pending=False,
        )
        _set_aside_mismatched_ofp_departures_unlocked(_DISPATCH_ROTATION_STATE)
        _refresh_rotation_clock_and_oooi_unlocked(_DISPATCH_ROTATION_STATE, sim_telem=sim_telem, now_utc=now_utc)
        _save_active_rotation_to_disk_unlocked(_DISPATCH_ROTATION_STATE)
    return {"status": "ok", "rotation": get_dispatch_rotation_telemetry_snapshot(sim_telem=sim_telem, now_utc=now_utc)}


def snap_current_leg_ready_now(
    sim_telem: Optional[Dict[str, Any]] = None,
    now_utc: Optional[datetime] = None,
    lead_min: int = READY_NOW_LEAD_MIN,
) -> Dict[str, Any]:
    """
    1-click READY NOW: immediately snaps the current unflown leg's effective_std to Current Active Clock
    (default lead_min = 0, i.e., now) and effective_sta = now + planned_block_min, cascades subsequent legs
    with the aircraft turnaround buffer (45m/60m), aligns SimBrief EOBT, resets punctuality to ON TIME,
    and broadcasts immediately via /api/telemetry. Only permitted on ground before OUT/OFF.
    """
    with _DISPATCH_ROTATION_LOCK:
        legs = _DISPATCH_ROTATION_STATE.get("legs") or []
        if not _DISPATCH_ROTATION_STATE.get("has_rotation") or not legs:
            return {"status": "error", "message": "No active rotation."}
        act_flt_idx = max(0, min(len(legs) - 1, int(_DISPATCH_ROTATION_STATE.get("active_flight_leg_index", 0) or 0)))
        first_un = _first_uncompleted_leg_index_unlocked(_DISPATCH_ROTATION_STATE)
        if _is_leg_completed_unlocked(_DISPATCH_ROTATION_STATE, act_flt_idx) and not _is_leg_completed_unlocked(_DISPATCH_ROTATION_STATE, first_un):
            act_flt_idx = first_un
            _DISPATCH_ROTATION_STATE["active_flight_leg_index"] = act_flt_idx
        oooi_map = _DISPATCH_ROTATION_STATE.get("oooi_by_leg") or {}
        cur_oooi = _ensure_oooi_entry(oooi_map, act_flt_idx)
        if cur_oooi.get("out_min") is not None or cur_oooi.get("off_min") is not None or cur_oooi.get("in_min") is not None:
            return {"status": "error", "message": "Current leg already departed or completed."}

        ref_dt, is_sim_clock, sim_zulu_min, _ = _resolve_sim_zulu_clock(sim_telem, now_utc)
        cur_zulu_min = sim_zulu_min if (is_sim_clock and sim_zulu_min is not None) else (ref_dt.hour * 60 + ref_dt.minute)
        safe_lead = max(0, min(60, int(READY_NOW_LEAD_MIN if lead_min is None else lead_min)))
        new_std_min = (cur_zulu_min + safe_lead) % 1440

        turn_m = int(
            _DISPATCH_ROTATION_STATE.get("turnaround_min")
            or get_default_turnaround_min(
                _DISPATCH_ROTATION_STATE.get("icao_type", ""),
                _DISPATCH_ROTATION_STATE.get("basetype", ""),
                _DISPATCH_ROTATION_STATE.get("aircraft_name", ""),
            )
        )
        _DISPATCH_ROTATION_STATE["turnaround_started_zulu_min"] = None
        _DISPATCH_ROTATION_STATE["turnaround_for_leg_index"] = -1
        _DISPATCH_ROTATION_STATE["ready_now_snapped_leg_index"] = act_flt_idx
        if "on_break" in _DISPATCH_ROTATION_STATE:
            _DISPATCH_ROTATION_STATE["on_break"] = False
            _DISPATCH_ROTATION_STATE["break_started_ts"] = None
        ov_map = dict(_DISPATCH_ROTATION_STATE.get("leg_overrides") or {})
        ov_map.pop(str(act_flt_idx), None)
        _DISPATCH_ROTATION_STATE["leg_overrides"] = ov_map

        _reanchor_from_leg_unlocked(_DISPATCH_ROTATION_STATE, act_flt_idx, new_std_min, ref_dt, turnaround_min=turn_m)
        _refresh_rotation_clock_and_oooi_unlocked(_DISPATCH_ROTATION_STATE, sim_telem=sim_telem, now_utc=now_utc)
        _save_active_rotation_to_disk_unlocked(_DISPATCH_ROTATION_STATE)
        snapped_hhmm = _fmt_hhmm(new_std_min)
    return {
        "status": "ok",
        "leg_index": act_flt_idx,
        "snapped_std_hhmm": snapped_hhmm,
        "rotation": get_dispatch_rotation_telemetry_snapshot(sim_telem=sim_telem, now_utc=now_utc),
    }


def pause_dispatch_rotation(
    mode: str = "timer_only",
    sim_telem: Optional[Dict[str, Any]] = None,
    now_utc: Optional[datetime] = None,
    isolation_state: Optional[Dict[str, Any]] = None,
    path_override: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Unified PAUSE ROTATION controller supporting both Ground (3 options) & Airborne (Freeze Sim):
      - mode="timer_only" (Ground): Freezes Scenery X timers without pausing MSFS (GSX/FMS continue).
      - mode="full_sim" (Ground or Airborne): Triggers SimConnect PAUSE_ON/PAUSE_SET(1) (NEVER modifies MSFS clock!) + freezes timers.
      - mode="save_end_duty" (Ground): Saves full ground snapshot to saved_rotation_hold.json to resume in a future session.
    """
    clean_mode = str(mode or "timer_only").strip().lower()
    if clean_mode not in ("timer_only", "full_sim", "save_end_duty"):
        clean_mode = "timer_only"

    sim_pause_res = None
    hold_snap_res = None

    with _DISPATCH_ROTATION_LOCK:
        legs = _DISPATCH_ROTATION_STATE.get("legs") or []
        if not _DISPATCH_ROTATION_STATE.get("has_rotation") or not legs:
            return {"status": "error", "message": "No active rotation."}
        act_flt_idx = max(0, min(len(legs) - 1, int(_DISPATCH_ROTATION_STATE.get("active_flight_leg_index", 0) or 0)))
        first_un = _first_uncompleted_leg_index_unlocked(_DISPATCH_ROTATION_STATE)
        if _is_leg_completed_unlocked(_DISPATCH_ROTATION_STATE, act_flt_idx) and not _is_leg_completed_unlocked(_DISPATCH_ROTATION_STATE, first_un):
            act_flt_idx = first_un
            _DISPATCH_ROTATION_STATE["active_flight_leg_index"] = act_flt_idx
        if _is_leg_completed_unlocked(_DISPATCH_ROTATION_STATE, act_flt_idx):
            return {"status": "error", "message": "Rotation already completed."}

        telem = sim_telem if isinstance(sim_telem, dict) else (_get_live_simconnect_data() or {})
        # Refresh OOOI & clock FIRST so is_airborne & active_prep_remaining_min reflect fresh ground/air state
        _refresh_rotation_clock_and_oooi_unlocked(_DISPATCH_ROTATION_STATE, sim_telem=telem, now_utc=now_utc)
        oooi_map = _DISPATCH_ROTATION_STATE.get("oooi_by_leg") or {}
        cur_oooi = _ensure_oooi_entry(oooi_map, act_flt_idx)
        cur_phase = str((_DISPATCH_ROTATION_STATE.get("live_punctuality") or {}).get("phase") or cur_oooi.get("phase") or "").upper()
        is_airborne = bool(
            cur_phase == "AIRBORNE"
            or (cur_oooi.get("off_min") is not None and cur_oooi.get("on_min") is None)
            or (bool(telem.get("connected")) and telem.get("on_ground") is False and float(telem.get("agl_ft") or 0.0) > 50.0)
        )
        if is_airborne and clean_mode != "full_sim":
            return {"status": "error", "message": "Hold Timer Only and Save & End Duty are available on the ground between legs."}

        ref_dt, is_sim_clock, _sz, _ = _resolve_sim_zulu_clock(telem, now_utc)
        now_ep = float(ref_dt.timestamp())
        if is_sim_clock and telem.get("zulu_time_sec") is not None:
            try:
                now_ep = ref_dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() + float(telem["zulu_time_sec"])
            except Exception:
                now_ep = float(ref_dt.timestamp())

        frozen_prep = _DISPATCH_ROTATION_STATE.get("active_prep_remaining_min")

        _DISPATCH_ROTATION_STATE["on_break"] = True
        _DISPATCH_ROTATION_STATE["break_started_ts"] = time.time()
        _DISPATCH_ROTATION_STATE["pause_mode"] = clean_mode
        _DISPATCH_ROTATION_STATE["pause_context"] = "airborne" if is_airborne else "ground"
        _DISPATCH_ROTATION_STATE["paused_at_epoch"] = now_ep
        _DISPATCH_ROTATION_STATE["paused_prep_remaining_min"] = int(frozen_prep) if (not is_airborne and frozen_prep is not None) else None
        _DISPATCH_ROTATION_STATE["post_resume_grace_until_ts"] = None
        _DISPATCH_ROTATION_STATE["post_resume_zulu_anchor_sec"] = None
        _DISPATCH_ROTATION_STATE["post_resume_wall_elapsed_sec"] = 0.0
        _DISPATCH_ROTATION_STATE["schedule_revision"] = int(_DISPATCH_ROTATION_STATE.get("schedule_revision", 0) or 0) + 1
        _refresh_rotation_clock_and_oooi_unlocked(_DISPATCH_ROTATION_STATE, sim_telem=telem, now_utc=now_utc)
        _save_active_rotation_to_disk_unlocked(_DISPATCH_ROTATION_STATE)

    # Perform SimConnect PAUSE_ON or ground snapshot write OUTSIDE the lock to avoid ever blocking /api/telemetry!
    if clean_mode == "full_sim":
        sc_client = _get_simconnect_client()
        if sc_client is not None and hasattr(sc_client, "set_sim_pause"):
            sim_pause_res = sc_client.set_sim_pause(True)
    elif clean_mode == "save_end_duty":
        hold_snap_res = save_rotation_hold_snapshot(
            sim_telem=sim_telem,
            now_utc=now_utc,
            path_override=path_override,
            isolation_state=isolation_state,
            reason="save_end_duty",
        )

    return {
        "status": "ok",
        "on_break": True,
        "paused": True,
        "pause_mode": clean_mode,
        "pause_context": "airborne" if is_airborne else "ground",
        "leg_index": act_flt_idx,
        "sim_pause": sim_pause_res,
        "snapshot": hold_snap_res,
        "aircraft_snapshot": hold_snap_res.get("aircraft_snapshot") if isinstance(hold_snap_res, dict) else None,
        "rotation": get_dispatch_rotation_telemetry_snapshot(sim_telem=sim_telem, now_utc=now_utc),
    }


def resume_dispatch_rotation(
    sim_telem: Optional[Dict[str, Any]] = None,
    now_utc: Optional[datetime] = None,
    lead_min: int = RESUME_LEAD_MIN,
    auto_regen_ofp: bool = True,
) -> Dict[str, Any]:
    """
    Unified RESUME ROTATION controller:
      - If paused with `full_sim`, sends SimConnect PAUSE_OFF / PAUSE_SET(0) (never alters MSFS clock!).
      - For live pauses (`timer_only` / `full_sim`), shifts effective STD/STA (ground) or STA + legs k+1..N (airborne)
        forward by exact `paused_duration_sec` -> ZERO artificial delay penalty!
      - For `save_end_duty` / disk-restored sessions, re-anchors Leg k to Now + 30 min, cascades legs k+1..N,
        and triggers automatic SimBrief OFP regeneration!
    """
    send_sim_unpause = False
    trigger_ofp_regen = False
    act_flt_idx = 0
    resumed_hhmm = ""
    shifted_sec = 0.0
    was_mode = ""
    was_ctx = ""

    with _DISPATCH_ROTATION_LOCK:
        legs = _DISPATCH_ROTATION_STATE.get("legs") or []
        if not _DISPATCH_ROTATION_STATE.get("has_rotation") or not legs:
            return {"status": "error", "message": "No active rotation."}
        act_flt_idx = max(0, min(len(legs) - 1, int(_DISPATCH_ROTATION_STATE.get("active_flight_leg_index", 0) or 0)))
        first_un = _first_uncompleted_leg_index_unlocked(_DISPATCH_ROTATION_STATE)
        if _is_leg_completed_unlocked(_DISPATCH_ROTATION_STATE, act_flt_idx) and not _is_leg_completed_unlocked(_DISPATCH_ROTATION_STATE, first_un):
            act_flt_idx = first_un
            _DISPATCH_ROTATION_STATE["active_flight_leg_index"] = act_flt_idx
        if _is_leg_completed_unlocked(_DISPATCH_ROTATION_STATE, act_flt_idx):
            return {"status": "error", "message": "Rotation already completed."}

        telem = sim_telem if isinstance(sim_telem, dict) else (_get_live_simconnect_data() or {})
        was_mode = str(_DISPATCH_ROTATION_STATE.get("pause_mode") or "").strip().lower()
        was_ctx = str(_DISPATCH_ROTATION_STATE.get("pause_context") or "").strip().lower()
        paused_at = _DISPATCH_ROTATION_STATE.get("paused_at_epoch")
        prev_break_ts = _DISPATCH_ROTATION_STATE.get("break_started_ts")
        restored_disk = bool(_DISPATCH_ROTATION_STATE.get("restored_from_disk", False))
        send_sim_unpause = bool(was_mode == "full_sim" or telem.get("is_paused"))

        ref_dt, is_sim_clock, sim_zulu_min, _ = _resolve_sim_zulu_clock(telem, now_utc)
        cur_zulu_min = sim_zulu_min if (is_sim_clock and sim_zulu_min is not None) else (ref_dt.hour * 60 + ref_dt.minute)
        now_ep = float(ref_dt.timestamp())
        if is_sim_clock and telem.get("zulu_time_sec") is not None:
            try:
                now_ep = ref_dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() + float(telem["zulu_time_sec"])
            except Exception:
                now_ep = float(ref_dt.timestamp())

        _DISPATCH_ROTATION_STATE["on_break"] = False
        _DISPATCH_ROTATION_STATE["break_started_ts"] = None
        _DISPATCH_ROTATION_STATE["pause_mode"] = ""
        _DISPATCH_ROTATION_STATE["pause_context"] = ""
        _DISPATCH_ROTATION_STATE["paused_at_epoch"] = None
        _DISPATCH_ROTATION_STATE["paused_prep_remaining_min"] = None
        _DISPATCH_ROTATION_STATE["restored_from_disk"] = False

        # Sync passive native pause baseline so we never double-count our own full_sim pause!
        if telem.get("native_pause_accum_sec") is not None:
            try:
                _DISPATCH_ROTATION_STATE["last_native_pause_accum_sec"] = float(telem["native_pause_accum_sec"])
                _DISPATCH_ROTATION_STATE["native_pause_pending_sec"] = 0.0
            except Exception:
                pass

        clock_held = bool(was_mode == "full_sim" and _DISPATCH_ROTATION_STATE.get("native_pause_anchor"))
        if clock_held and not restored_disk:
            # MSFS reported the pause, so the rotation clock was held (_rotation_freeze_clock_during_pause):
            # once MSFS runs again its clock is set back to the start of the pause, or the schedule moves by
            # the time it ran if it cannot be set back. Nothing to shift here.
            act_lg = legs[act_flt_idx]
            resumed_hhmm = str(act_lg.get("effective_std_hhmm") or act_lg.get("scheduled_std_hhmm") or "")
        elif was_mode in ("timer_only", "full_sim") and paused_at is not None and not restored_disk:
            shifted_sec = max(0.0, now_ep - float(paused_at))
            if shifted_sec >= 1.0:
                _shift_schedule_forward_unlocked(
                    _DISPATCH_ROTATION_STATE,
                    act_flt_idx,
                    shifted_sec,
                    shift_std=(was_ctx != "airborne"),
                    ref_dt=ref_dt,
                )
                _DISPATCH_ROTATION_STATE["total_paused_sec"] = float(_DISPATCH_ROTATION_STATE.get("total_paused_sec") or 0.0) + shifted_sec
                _DISPATCH_ROTATION_STATE["post_resume_grace_until_ts"] = None
                _DISPATCH_ROTATION_STATE["post_resume_zulu_anchor_sec"] = None
                _DISPATCH_ROTATION_STATE["post_resume_wall_elapsed_sec"] = 0.0
            elif was_mode == "full_sim" and is_sim_clock and telem.get("zulu_time_sec") is not None:
                # Arm one-shot 15s Live-Time snap guard in case MSFS Live Time jumps forward right after unpausing
                _wall_el = max(0.0, time.time() - float(prev_break_ts)) if prev_break_ts is not None else 0.0
                _DISPATCH_ROTATION_STATE["post_resume_zulu_anchor_sec"] = float(telem["zulu_time_sec"]) % 86400.0
                _DISPATCH_ROTATION_STATE["post_resume_wall_elapsed_sec"] = _wall_el
                _DISPATCH_ROTATION_STATE["post_resume_grace_until_ts"] = time.time() + 15.0
                _DISPATCH_ROTATION_STATE["post_resume_was_airborne"] = (was_ctx == "airborne")
            act_lg = legs[act_flt_idx]
            resumed_hhmm = str(act_lg.get("effective_std_hhmm") or act_lg.get("scheduled_std_hhmm") or "")
        else:
            # Saved duty / disk restore -> re-anchor to Now + 30m, cascade, auto-regen SimBrief OFP
            safe_lead = max(5, min(120, int(lead_min or RESUME_LEAD_MIN)))
            new_std_min = (cur_zulu_min + safe_lead) % 1440
            turn_m = int(
                _DISPATCH_ROTATION_STATE.get("turnaround_min")
                or get_default_turnaround_min(
                    _DISPATCH_ROTATION_STATE.get("icao_type", ""),
                    _DISPATCH_ROTATION_STATE.get("basetype", ""),
                    _DISPATCH_ROTATION_STATE.get("aircraft_name", ""),
                    _DISPATCH_ROTATION_STATE.get("aircraft_category", ""),
                )
            )
            _DISPATCH_ROTATION_STATE["turnaround_started_zulu_min"] = cur_zulu_min if act_flt_idx > 0 else None
            _DISPATCH_ROTATION_STATE["turnaround_for_leg_index"] = act_flt_idx if act_flt_idx > 0 else -1
            _DISPATCH_ROTATION_STATE["ready_now_snapped_leg_index"] = act_flt_idx
            _DISPATCH_ROTATION_STATE["schedule_anchored"] = True
            _DISPATCH_ROTATION_STATE["sim_clock_pending"] = False
            _DISPATCH_ROTATION_STATE["generation_status"] = "idle"
            _DISPATCH_ROTATION_STATE["generating_leg_index"] = -1
            ov_map = dict(_DISPATCH_ROTATION_STATE.get("leg_overrides") or {})
            ov_map.pop(str(act_flt_idx), None)
            _DISPATCH_ROTATION_STATE["leg_overrides"] = ov_map
            _reanchor_from_leg_unlocked(_DISPATCH_ROTATION_STATE, act_flt_idx, new_std_min, ref_dt, turnaround_min=turn_m)
            resumed_hhmm = _fmt_hhmm(new_std_min)
            trigger_ofp_regen = bool(auto_regen_ofp)

        _refresh_rotation_clock_and_oooi_unlocked(_DISPATCH_ROTATION_STATE, sim_telem=telem, now_utc=now_utc)
        _delete_saved_rotation_hold_file(state=_DISPATCH_ROTATION_STATE)
        _save_active_rotation_to_disk_unlocked(_DISPATCH_ROTATION_STATE)

    sim_unpause_res = None
    if send_sim_unpause:
        sc_client = _get_simconnect_client()
        if sc_client is not None and hasattr(sc_client, "set_sim_pause"):
            sim_unpause_res = sc_client.set_sim_pause(False)

    ofp_regen_triggered = False
    if trigger_ofp_regen and callable(_DISPATCH_BG_OFP_HANDLER):
        r_ofp = begin_dispatch_rotation_ofp_generation(req_idx=act_flt_idx, raw_overrides={"eobt_mode": "SCHED"})
        ofp_regen_triggered = bool(isinstance(r_ofp, dict) and r_ofp.get("success"))

    return {
        "status": "ok",
        "on_break": False,
        "paused": False,
        "was_pause_mode": was_mode,
        "was_pause_context": was_ctx,
        "shifted_sec": round(shifted_sec, 1),
        "shifted_min": int(round(shifted_sec / 60.0)),
        "leg_index": act_flt_idx,
        "resumed_std_hhmm": resumed_hhmm,
        "sim_unpause": sim_unpause_res,
        "ofp_regen_triggered": ofp_regen_triggered,
        "rotation": get_dispatch_rotation_telemetry_snapshot(sim_telem=sim_telem, now_utc=now_utc),
    }


def hold_dispatch_rotation_turnaround(
    sim_telem: Optional[Dict[str, Any]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Backward-compatible alias delegating to unified pause_dispatch_rotation(mode='timer_only')."""
    return pause_dispatch_rotation(mode="timer_only", sim_telem=sim_telem, now_utc=now_utc)


def resume_dispatch_rotation_turnaround(
    sim_telem: Optional[Dict[str, Any]] = None,
    now_utc: Optional[datetime] = None,
    lead_min: int = RESUME_LEAD_MIN,
    auto_regen_ofp: bool = True,
) -> Dict[str, Any]:
    """Backward-compatible alias delegating to unified resume_dispatch_rotation()."""
    return resume_dispatch_rotation(sim_telem=sim_telem, now_utc=now_utc, lead_min=lead_min, auto_regen_ofp=auto_regen_ofp)


def _finalize_incomplete_rotation_if_needed_unlocked(state: Dict[str, Any], db_path: Optional[str] = None):
    """If an active multi-leg rotation had 1 <= completed < planned legs, finalize it as INCOMPLETE in rotations_log."""
    if not isinstance(state, dict) or not state.get("has_rotation"):
        return
    rot_id = str(state.get("rotation_id") or "").strip()
    legs_list = state.get("legs") or []
    planned = len(legs_list)
    completed = _count_completed_legs_unlocked(state)
    if not rot_id or planned <= 1 or completed <= 0 or completed >= planned:
        return
    try:
        import logbook_db
        chain_icaos = [str(legs_list[0].get("dep_icao") or "").upper()] + [
            str(l.get("arr_icao") or "").upper() for l in legs_list
        ]
        route_chain = " -> ".join(c for c in chain_icaos if c)
        logbook_db.finalize_incomplete_rotation(
            rotation_id=rot_id,
            planned_legs=planned,
            route_chain=route_chain,
            airline_icao=str(state.get("airline_icao") or ""),
            aircraft_icao=str(state.get("icao_type") or state.get("basetype") or ""),
            aircraft_title=str(state.get("aircraft_name") or ""),
            registration=str(state.get("livery_registration") or ""),
            db_path=db_path or state.get("_test_logbook_db_path"),
        )
    except Exception as e:
        print(f"[Logbook] Incomplete rotation finalize notice: {e}")


def discard_active_rotation(path_override: Optional[str] = None, db_path: Optional[str] = None) -> Dict[str, Any]:
    """Discards the active or restored rotation, finalizes incomplete duty if needed, and removes active_rotation.json, saved_rotation_hold.json & last_dispatch_selection.json."""
    with _DISPATCH_ROTATION_LOCK:
        _finalize_incomplete_rotation_if_needed_unlocked(_DISPATCH_ROTATION_STATE, db_path=db_path)
        _delete_active_rotation_file(path_override=path_override, state=_DISPATCH_ROTATION_STATE)
        _delete_saved_rotation_hold_file(state=_DISPATCH_ROTATION_STATE)
        delete_last_dispatch_selection()
        _reset_rotation_state_unlocked()
    try:
        import flight_resume
        flight_resume.discard()
    except Exception as _fr_err:
        sx_log.swallowed("flight_remote_server.discard_active_rotation.flight_resume", _fr_err)
    return {"status": "ok", "has_rotation": False}


def set_sim_clock_to_custom_std(now_utc: Optional[datetime] = None) -> Dict[str, Any]:
    """Attempts to set the MSFS Zulu clock via SimConnect before the first departure. Locked once departed.

    REAL mode: MSFS goes to the real UTC, so the schedule (real UTC + 30 min) and the sim clock agree.
    CUSTOM mode: MSFS goes to Leg 1 STD - 30 min (boarding window).
    """
    with _DISPATCH_ROTATION_LOCK:
        legs = _DISPATCH_ROTATION_STATE.get("legs") or []
        if not legs:
            return {"status": "error", "message": "No active rotation."}
        if not _is_rotation_clock_sync_allowed_unlocked(_DISPATCH_ROTATION_STATE):
            return {
                "status": "error",
                "code": "LEG_ALREADY_DEPARTED",
                "message": "Sim clock sync is locked once the flight has pushed back or is airborne.",
            }
        if str(_DISPATCH_ROTATION_STATE.get("time_mode") or "REAL").strip().upper() == "REAL":
            sys_now = now_utc if isinstance(now_utc, datetime) else datetime.now(timezone.utc)
            target_min = sys_now.hour * 60 + sys_now.minute
        else:
            l0_std = legs[0].get("scheduled_std_min")
            if l0_std is None:
                return {"status": "error", "message": "No Custom STD anchored."}
            target_min = (int(l0_std) - DEFAULT_EOBT_BUFFER_MIN) % 1440
    try:
        import sys as _sys
        fpt = _sys.modules.get("flight_perf_tracker")
        if fpt is None:
            import flight_perf_tracker as fpt
        sc_client = getattr(fpt, "SIMCONNECT_CLIENT", None)
        if sc_client is None or not hasattr(sc_client, "set_sim_zulu_time"):
            return {"status": "unsupported", "message": "SimConnect client unavailable."}
        ok = bool(sc_client.set_sim_zulu_time(target_min // 60, target_min % 60))
        if ok:
            return {"status": "ok", "set_hhmm": _fmt_hhmm(target_min)}
        return {"status": "unsupported", "message": "MSFS did not accept SimConnect clock write."}
    except Exception as e:
        return {"status": "error", "message": str(e)}


def set_dispatch_bg_ofp_callback(fn):
    global _DISPATCH_BG_OFP_HANDLER
    _DISPATCH_BG_OFP_HANDLER = fn


def _sanitize_dispatch_ofp_overrides(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    clean: Dict[str, Any] = {}
    eobt_mode = str(raw.get("eobt_mode") or "").strip().upper()
    if eobt_mode in ("SCHED", "PLUS_30", "PLUS_45", "PLUS_60", "READY_NOW", "CUSTOM", "AUTO"):
        clean["eobt_mode"] = eobt_mode

    dep_hhmm = str(raw.get("dep_hhmm") or "").strip()
    if dep_hhmm:
        parts = dep_hhmm.replace("Z", "").replace("z", "").strip().split(":")
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            hh = max(0, min(23, int(parts[0])))
            mm = max(0, min(59, int(parts[1])))
            clean["dep_hhmm"] = f"{hh:02d}:{mm:02d}"

    if raw.get("turnaround_mins") is not None:
        try:
            tm = int(float(raw.get("turnaround_mins")))
            if 5 <= tm <= 360:
                clean["turnaround_mins"] = tm
        except Exception:
            pass

    altn = "".join([c for c in str(raw.get("altn") or "").strip().upper() if c.isalnum()])
    if altn == "AUTO" or altn == "NONE":
        clean["altn"] = altn
    elif len(altn) == 4 and altn.isalpha():
        clean["altn"] = altn

    ci_raw = str(raw.get("ci") if raw.get("ci") is not None else "").strip().upper()
    if ci_raw == "AUTO":
        clean["ci"] = "AUTO"
    elif ci_raw.isdigit():
        clean["ci"] = str(max(0, min(999, int(ci_raw))))

    fl_raw = str(raw.get("fl") if raw.get("fl") is not None else "").strip().upper().replace("FL", "").strip()
    if fl_raw == "AUTO":
        clean["fl"] = "AUTO"
    elif fl_raw.isdigit():
        fl_num = int(fl_raw)
        if 40 <= fl_num <= 600:
            clean["fl"] = str(fl_num * 100)
        elif 4000 <= fl_num <= 60000:
            clean["fl"] = str((fl_num // 100) * 100)
    return clean


def _initial_bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Computes great-circle initial true bearing in degrees [0, 360)."""
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def _bearing_delta_deg(b1: float, b2: float) -> float:
    """Smallest angular difference in degrees [0, 180] between two bearings."""
    d = abs((b2 - b1 + 180.0) % 360.0 - 180.0)
    return d


def extract_simbrief_navlog_waypoints(raw_ofp_data: Any) -> List[Dict[str, Any]]:
    """
    Extracts structured, ordered waypoint chain from SimBrief XML/JSON OFP (`origin -> navlog.fix -> destination`)
    or normalizes an already-structured waypoint list. Classifies each fix into ORIGIN / DESTINATION / TOC / TOD /
    PIVOT (track change >= 18 deg AND >= 80 NM from previous labeled fix) / STANDARD.
    """
    if not raw_ofp_data:
        return []

    raw_fixes: List[Dict[str, Any]] = []
    orig_pt: Optional[Dict[str, Any]] = None
    dest_pt: Optional[Dict[str, Any]] = None
    orig_icao = ""
    dest_icao = ""

    def _safe_float(v: Any) -> Optional[float]:
        try:
            f = float(v)
            return f if math.isfinite(f) else None
        except Exception:
            return None

    def _safe_int_val(v: Any, default: int = 0) -> int:
        try:
            return int(round(float(v or 0)))
        except Exception:
            return default

    if isinstance(raw_ofp_data, list):
        raw_fixes = [dict(x) for x in raw_ofp_data if isinstance(x, dict)]
    elif isinstance(raw_ofp_data, dict):
        origin = raw_ofp_data.get("origin") if isinstance(raw_ofp_data.get("origin"), dict) else {}
        dest = raw_ofp_data.get("destination") if isinstance(raw_ofp_data.get("destination"), dict) else {}
        orig_icao = str(origin.get("icao_code") or origin.get("icao") or raw_ofp_data.get("orig_icao") or "").strip().upper()
        dest_icao = str(dest.get("icao_code") or dest.get("icao") or raw_ofp_data.get("dest_icao") or "").strip().upper()

        o_lat = _safe_float(origin.get("pos_lat") if origin.get("pos_lat") is not None else origin.get("lat"))
        o_lon = _safe_float(origin.get("pos_long") if origin.get("pos_long") is not None else origin.get("lon"))
        if orig_icao and o_lat is not None and o_lon is not None:
            orig_pt = {
                "ident": orig_icao,
                "name": str(origin.get("name") or orig_icao).strip(),
                "type": "apt",
                "stage": "CLB",
                "lat": round(o_lat, 5),
                "lon": round(o_lon, 5),
                "altitude_ft": _safe_int_val(origin.get("elevation"), 0),
                "flight_level": "",
                "via_airway": "DEP",
                "wind_dir": None,
                "wind_spd": None,
                "wind": "",
                "ete_min": 0,
                "is_toc": False,
                "is_tod": False,
                "fix_role": "ORIGIN",
            }

        d_lat = _safe_float(dest.get("pos_lat") if dest.get("pos_lat") is not None else dest.get("lat"))
        d_lon = _safe_float(dest.get("pos_long") if dest.get("pos_long") is not None else dest.get("lon"))
        if dest_icao and d_lat is not None and d_lon is not None:
            dest_pt = {
                "ident": dest_icao,
                "name": str(dest.get("name") or dest_icao).strip(),
                "type": "apt",
                "stage": "DSC",
                "lat": round(d_lat, 5),
                "lon": round(d_lon, 5),
                "altitude_ft": _safe_int_val(dest.get("elevation"), 0),
                "flight_level": "",
                "via_airway": "ARR",
                "wind_dir": None,
                "wind_spd": None,
                "wind": "",
                "ete_min": 0,
                "is_toc": False,
                "is_tod": False,
                "fix_role": "DESTINATION",
            }

        if isinstance(raw_ofp_data.get("navlog_waypoints"), list):
            raw_fixes = [dict(x) for x in raw_ofp_data["navlog_waypoints"] if isinstance(x, dict)]
        else:
            navlog = raw_ofp_data.get("navlog")
            fixes = navlog.get("fix", []) if isinstance(navlog, dict) else (navlog if isinstance(navlog, list) else [])
            if isinstance(fixes, dict):
                fixes = [fixes]
            if isinstance(fixes, list):
                raw_fixes = [dict(x) for x in fixes if isinstance(x, dict)]

    # Normalize intermediate fixes
    middle: List[Dict[str, Any]] = []
    for fx in raw_fixes:
        lat = _safe_float(fx.get("pos_lat") if fx.get("pos_lat") is not None else fx.get("lat"))
        lon = _safe_float(fx.get("pos_long") if fx.get("pos_long") is not None else fx.get("lon"))
        if lat is None or lon is None or abs(lat) > 90.0 or abs(lon) > 180.0:
            continue
        ident = str(fx.get("ident") or "").strip().upper()
        if not ident:
            continue
        f_type = str(fx.get("type") or "wpt").strip().lower()
        role_in = str(fx.get("fix_role") or "").strip().upper()
        if f_type == "apt" and ident in (orig_icao, dest_icao):
            continue
        if role_in == "ORIGIN" and orig_pt is not None:
            continue
        if role_in == "DESTINATION" and dest_pt is not None:
            continue

        name = str(fx.get("name") or ident).strip()
        stage = str(fx.get("stage") or "").strip().upper()
        if stage not in ("CLB", "CRZ", "DSC"):
            stage = "CRZ"
        alt_ft = _safe_int_val(fx.get("altitude_feet") if fx.get("altitude_feet") is not None else fx.get("altitude_ft"), 0)
        if alt_ft >= 10000:
            fl_str = f"FL{int(round(alt_ft / 100.0)):03d}"
        elif alt_ft > 0:
            fl_str = f"{alt_ft} FT"
        else:
            fl_str = str(fx.get("flight_level") or "").strip().upper()

        via = str(fx.get("via_airway") or "DCT").strip().upper() or "DCT"
        w_dir_raw = fx.get("wind_dir")
        w_spd_raw = fx.get("wind_spd")
        w_dir = _safe_int_val(w_dir_raw, -1) if w_dir_raw not in (None, "") else None
        w_spd = _safe_int_val(w_spd_raw, -1) if w_spd_raw not in (None, "") else None
        if w_dir is not None and w_dir < 0:
            w_dir = None
        if w_spd is not None and w_spd < 0:
            w_spd = None
        if w_dir is not None and w_spd is not None:
            wind_str = f"{w_dir % 360:03d}/{w_spd:02d}KT"
        else:
            wind_str = str(fx.get("wind") or "").strip().upper()

        if fx.get("ete_min") is not None:
            ete_min = max(0, _safe_int_val(fx.get("ete_min"), 0))
        else:
            tt_sec = _safe_int_val(fx.get("time_total"), 0)
            ete_min = max(0, int(round(tt_sec / 60.0))) if tt_sec > 0 else 0

        is_toc = bool(fx.get("is_toc")) or ident in ("TOC", "T/C") or name.upper() == "TOP OF CLIMB"
        is_tod = bool(fx.get("is_tod")) or ident in ("TOD", "T/D") or name.upper() == "TOP OF DESCENT"

        # Deduplicate exact consecutive identical coords/ident
        if middle and middle[-1]["ident"] == ident and abs(middle[-1]["lat"] - round(lat, 5)) < 0.0002 and abs(middle[-1]["lon"] - round(lon, 5)) < 0.0002:
            continue

        middle.append({
            "ident": "T/C" if is_toc else ("T/D" if is_tod else ident),
            "raw_ident": ident,
            "name": name,
            "type": f_type,
            "stage": stage,
            "lat": round(lat, 5),
            "lon": round(lon, 5),
            "altitude_ft": alt_ft,
            "flight_level": fl_str,
            "via_airway": via,
            "wind_dir": w_dir,
            "wind_spd": w_spd,
            "wind": wind_str,
            "ete_min": ete_min,
            "is_toc": is_toc,
            "is_tod": is_tod,
            "fix_role": "TOC" if is_toc else ("TOD" if is_tod else (role_in if role_in in ("ORIGIN", "DESTINATION") else "STANDARD")),
        })

    # If SimBrief omitted explicit TOC/TOD fixes, infer cleanly from stage transitions CLB->CRZ and CRZ->DSC
    if middle:
        if not any(x["is_toc"] for x in middle):
            for idx_m in range(1, len(middle)):
                if middle[idx_m - 1]["stage"] == "CLB" and middle[idx_m]["stage"] == "CRZ":
                    middle[idx_m]["is_toc"] = True
                    middle[idx_m]["fix_role"] = "TOC"
                    break
        if not any(x["is_tod"] for x in middle):
            for idx_m in range(len(middle) - 2, -1, -1):
                if middle[idx_m]["stage"] == "CRZ" and middle[idx_m + 1]["stage"] == "DSC":
                    middle[idx_m]["is_tod"] = True
                    middle[idx_m]["fix_role"] = "TOD"
                    break

    chain: List[Dict[str, Any]] = []
    if orig_pt is not None:
        chain.append(orig_pt)
    chain.extend(middle)
    if dest_pt is not None:
        if middle and middle[-1].get("ete_min"):
            dest_pt["ete_min"] = max(dest_pt["ete_min"], middle[-1]["ete_min"])
        chain.append(dest_pt)

    if len(chain) < 2:
        return chain

    # Classify major PIVOT turn fixes: track change >= 18 deg AND spaced >= 80 NM from previous labeled fix
    last_labeled_lat = chain[0]["lat"]
    last_labeled_lon = chain[0]["lon"]
    for i in range(1, len(chain) - 1):
        cur = chain[i]
        if cur["fix_role"] in ("TOC", "TOD", "ORIGIN", "DESTINATION"):
            last_labeled_lat = cur["lat"]
            last_labeled_lon = cur["lon"]
            continue
        prev_fx = chain[i - 1]
        next_fx = chain[i + 1]
        d_prev = _haversine_nm(prev_fx["lat"], prev_fx["lon"], cur["lat"], cur["lon"])
        d_next = _haversine_nm(cur["lat"], cur["lon"], next_fx["lat"], next_fx["lon"])
        if d_prev < 2.0 or d_next < 2.0:
            continue
        b_in = _initial_bearing_deg(prev_fx["lat"], prev_fx["lon"], cur["lat"], cur["lon"])
        b_out = _initial_bearing_deg(cur["lat"], cur["lon"], next_fx["lat"], next_fx["lon"])
        turn_deg = _bearing_delta_deg(b_in, b_out)
        dist_from_last_lbl = _haversine_nm(last_labeled_lat, last_labeled_lon, cur["lat"], cur["lon"])
        dist_to_dest = _haversine_nm(cur["lat"], cur["lon"], chain[-1]["lat"], chain[-1]["lon"])
        if turn_deg >= 18.0 and dist_from_last_lbl >= 80.0 and dist_to_dest >= 35.0:
            cur["fix_role"] = "PIVOT"
            cur["turn_deg"] = round(turn_deg, 1)
            last_labeled_lat = cur["lat"]
            last_labeled_lon = cur["lon"]

    return chain


def get_active_leg_navlog_snapshot() -> Dict[str, Any]:
    """
    Returns ONLY the currently active leg's exact SimBrief navlog waypoint chain for FLIGHT PLAN map mode.
    Strictly isolated to active_flight_leg_index so completed/future legs never bleed into FLIGHT PLAN view.
    """
    with _DISPATCH_ROTATION_LOCK:
        legs = _DISPATCH_ROTATION_STATE.get("legs") or []
        if not _DISPATCH_ROTATION_STATE.get("has_rotation") or not legs:
            return {"has_navlog": False, "leg_index": -1, "orig_icao": "", "dest_icao": "", "route": "", "waypoint_count": 0, "waypoints": []}
        total = len(legs)
        act_flt_idx = max(0, min(total - 1, int(_DISPATCH_ROTATION_STATE.get("active_flight_leg_index", 0) or 0)))
        first_un = _first_uncompleted_leg_index_unlocked(_DISPATCH_ROTATION_STATE)
        if _is_leg_completed_unlocked(_DISPATCH_ROTATION_STATE, act_flt_idx) and not _is_leg_completed_unlocked(_DISPATCH_ROTATION_STATE, first_un):
            act_flt_idx = first_un
        act_lg = legs[act_flt_idx]
        act_dep = str(act_lg.get("dep_icao") or "").strip().upper()
        act_arr = str(act_lg.get("arr_icao") or "").strip().upper()

        ofp_obj = _resolve_leg_ofp_dict(_DISPATCH_ROTATION_STATE, act_flt_idx)
        if isinstance(ofp_obj, dict):
            ofp_orig = str(ofp_obj.get("orig_icao") or ofp_obj.get("origin_icao") or ofp_obj.get("dep_icao") or "").strip().upper()
            ofp_dest = str(ofp_obj.get("dest_icao") or ofp_obj.get("arr_icao") or "").strip().upper()
            if ofp_orig == act_dep and ofp_dest == act_arr:
                raw_wps = ofp_obj.get("navlog_waypoints")
                if isinstance(raw_wps, list) and len(raw_wps) >= 2:
                    route_val = str(ofp_obj.get("route") or ofp_obj.get("route_string") or "")
                    return {
                        "has_navlog": True,
                        "leg_index": act_flt_idx,
                        "orig_icao": ofp_orig,
                        "dest_icao": ofp_dest,
                        "dep_icao": ofp_orig,
                        "arr_icao": ofp_dest,
                        "route": route_val,
                        "route_string": route_val,
                        "cruise_fl": str(ofp_obj.get("cruise_fl") or ""),
                        "time_generated": int(ofp_obj.get("time_generated") or 0),
                        "waypoint_count": len(raw_wps),
                        "waypoints": [dict(w) for w in raw_wps if isinstance(w, dict)],
                    }
        return {
            "has_navlog": False,
            "leg_index": act_flt_idx,
            "orig_icao": act_dep,
            "dest_icao": act_arr,
            "dep_icao": act_dep,
            "arr_icao": act_arr,
            "route": "",
            "route_string": "",
            "waypoint_count": 0,
            "waypoints": [],
        }


def _match_ofp_to_rotation_leg_unlocked(ofp_briefing: Optional[Dict[str, Any]], preferred_leg_idx: Optional[int] = None) -> int:
    if not isinstance(ofp_briefing, dict):
        return -1
    orig = str(ofp_briefing.get("orig_icao") or "").strip().upper()
    dest = str(ofp_briefing.get("dest_icao") or "").strip().upper()
    if not orig or not dest:
        return -1
    legs = _DISPATCH_ROTATION_STATE.get("legs") or []
    if not legs:
        return -1
    if preferred_leg_idx is not None and 0 <= int(preferred_leg_idx) < len(legs):
        plg = legs[int(preferred_leg_idx)]
        if str(plg.get("dep_icao") or "").strip().upper() == orig and str(plg.get("arr_icao") or "").strip().upper() == dest:
            return int(preferred_leg_idx)
    act_idx = int(_DISPATCH_ROTATION_STATE.get("active_ofp_leg_index", -1))
    if 0 <= act_idx < len(legs):
        alg = legs[act_idx]
        if str(alg.get("dep_icao") or "").strip().upper() == orig and str(alg.get("arr_icao") or "").strip().upper() == dest:
            return act_idx
    for idx, lg in enumerate(legs):
        if str(lg.get("dep_icao") or "").strip().upper() == orig and str(lg.get("arr_icao") or "").strip().upper() == dest:
            return idx
    return -1


def _set_efb_reimport_notice_unlocked(
    state: Dict[str, Any],
    leg_idx: int,
    ofp_briefing: Optional[Dict[str, Any]] = None,
    sim_telem: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Sets the conditional EFB / MCDU SimBrief reimport reminder banner ONLY when:
      1. SimConnect shows an active MSFS cockpit session (`sim_connected == True`), AND
      2. Target leg is on the ground pre-departure (`out_min/off_min/in_min` all None).
    Auto-clears automatically on pushback (OUT) or explicit user OK dismissal.
    """
    telem = sim_telem if isinstance(sim_telem, dict) else (_get_live_simconnect_data() or {})
    sim_conn = bool(state.get("simconnect_connected") or telem.get("connected"))
    if not sim_conn:
        return None
    legs = state.get("legs") or []
    if not (0 <= int(leg_idx) < len(legs)):
        return None
    oooi = (state.get("oooi_by_leg") or {}).get(str(int(leg_idx))) or {}
    if oooi.get("out_min") is not None or oooi.get("off_min") is not None or oooi.get("in_min") is not None:
        state["efb_reimport_notice"] = None
        return None
    lg = legs[int(leg_idx)]
    std_hhmm = ""
    if isinstance(ofp_briefing, dict) and ofp_briefing.get("sched_out_utc"):
        raw_t = str(ofp_briefing.get("sched_out_utc") or "").strip().upper().rstrip("Z").strip()
        if ":" in raw_t:
            std_hhmm = raw_t[:5]
    if not std_hhmm:
        std_hhmm = str(lg.get("effective_std_hhmm") or lg.get("scheduled_std_hhmm") or "").strip().upper().rstrip("Z").strip()
    txt = (
        f"NEW SIMBRIEF OFP READY ({std_hhmm}Z) - REIMPORT IN AIRCRAFT EFB / MCDU"
        if std_hhmm
        else "NEW SIMBRIEF OFP READY - REIMPORT IN AIRCRAFT EFB / MCDU"
    )
    notice = {
        "id": f"L{int(leg_idx)}_{std_hhmm}_{int(time.time() * 1000)}",
        "leg_index": int(leg_idx),
        "std_hhmm": std_hhmm,
        "text": txt,
        "created_at": time.time(),
    }
    state["efb_reimport_notice"] = notice
    return notice


def dismiss_efb_reimport_notice() -> Dict[str, Any]:
    """Clears the EFB/MCDU SimBrief reimport reminder banner in sync across Cockpit & Desktop."""
    global _LATEST_TELEMETRY_BYTES
    with _DISPATCH_ROTATION_LOCK:
        _DISPATCH_ROTATION_STATE["efb_reimport_notice"] = None
    # Immediately patch atomic RAM snapshot (<0.5ms, zero blocking) so BOTH Cockpit & Desktop clear on the very next poll!
    cur_bytes = _LATEST_TELEMETRY_BYTES
    if cur_bytes:
        try:
            snap_obj = json.loads(cur_bytes.decode("utf-8"))
            if isinstance(snap_obj, dict):
                snap_obj["efb_reimport_notice"] = None
                if isinstance(snap_obj.get("dispatch_rotation"), dict):
                    snap_obj["dispatch_rotation"]["efb_reimport_notice"] = None
                _LATEST_TELEMETRY_BYTES = json.dumps(snap_obj, ensure_ascii=True).encode("utf-8")
        except Exception:
            pass
    _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
    return {"status": "ok", "dismissed": True}


def sync_latest_simbrief_ofp_briefing(ofp_briefing: Optional[Dict[str, Any]], preferred_leg_idx: Optional[int] = None):
    global _LATEST_SIMBRIEF_OFP_BRIEFING
    if not isinstance(ofp_briefing, dict) or not ofp_briefing.get("orig_icao") or not ofp_briefing.get("dest_icao"):
        return
    clean_ofp = dict(ofp_briefing)
    with _DISPATCH_ROTATION_LOCK:
        _LATEST_SIMBRIEF_OFP_BRIEFING = clean_ofp
        if _DISPATCH_ROTATION_STATE.get("has_rotation") and _DISPATCH_ROTATION_STATE.get("legs"):
            matched_idx = _match_ofp_to_rotation_leg_unlocked(clean_ofp, preferred_leg_idx=preferred_leg_idx)
            if matched_idx >= 0:
                by_leg = dict(_DISPATCH_ROTATION_STATE.get("ofp_by_leg") or {})
                by_leg[str(matched_idx)] = dict(clean_ofp)
                _DISPATCH_ROTATION_STATE["ofp_by_leg"] = by_leg
                _DISPATCH_ROTATION_STATE["active_ofp"] = dict(clean_ofp)
                _DISPATCH_ROTATION_STATE["active_ofp_leg_index"] = matched_idx
                disp = list(_DISPATCH_ROTATION_STATE.get("dispatched_legs") or [])
                if matched_idx not in disp:
                    disp.append(matched_idx)
                _DISPATCH_ROTATION_STATE["dispatched_legs"] = disp
                if _apply_simbrief_ofp_block_time_unlocked(_DISPATCH_ROTATION_STATE, matched_idx, clean_ofp):
                    _refresh_rotation_clock_and_oooi_unlocked(_DISPATCH_ROTATION_STATE)
                    _save_active_rotation_to_disk_unlocked(_DISPATCH_ROTATION_STATE)
                _set_efb_reimport_notice_unlocked(_DISPATCH_ROTATION_STATE, matched_idx, ofp_briefing=clean_ofp)
    _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)


def update_dispatch_rotation_state(payload: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    with _DISPATCH_ROTATION_LOCK:
        if not isinstance(payload, dict) or not payload.get("has_rotation") or not payload.get("legs"):
            _delete_active_rotation_file(state=_DISPATCH_ROTATION_STATE)
            _reset_rotation_state_unlocked()
            out_empty = dict(_DISPATCH_ROTATION_STATE)
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
            return out_empty

        legs = [dict(lg) for lg in (payload.get("legs") or []) if isinstance(lg, dict)]
        is_generating = (_DISPATCH_ROTATION_STATE.get("generation_status") == "generating")

        prev_legs = list(_DISPATCH_ROTATION_STATE.get("legs") or [])
        prev_chain = [(str(x.get("dep_icao") or "").upper(), str(x.get("arr_icao") or "").upper()) for x in prev_legs]
        new_chain = [(str(x.get("dep_icao") or "").upper(), str(x.get("arr_icao") or "").upper()) for x in legs]
        prev_mode = str(_DISPATCH_ROTATION_STATE.get("time_mode") or "REAL").strip().upper()
        new_mode = str(payload.get("time_mode") or "REAL").strip().upper()
        prev_custom = str(_DISPATCH_ROTATION_STATE.get("custom_hhmm") or "").strip()
        new_custom = str(payload.get("custom_hhmm") or "").strip()
        resolved_turn_min = int(
            payload.get("turnaround_min")
            or get_default_turnaround_min(
                str(payload.get("icao_type") or ""),
                str(payload.get("basetype") or ""),
                str(payload.get("aircraft_name") or ""),
                str(payload.get("aircraft_category") or ""),
            )
        )
        prev_turn_min = int(_DISPATCH_ROTATION_STATE.get("turnaround_min") or DEFAULT_TURNAROUND_MIN)
        any_leg_started = any(
            isinstance(v, dict) and (v.get("out_min") is not None or v.get("off_min") is not None or v.get("in_min") is not None)
            for v in (_DISPATCH_ROTATION_STATE.get("oooi_by_leg") or {}).values()
        )
        turnaround_changed_predeparture = (not any_leg_started and resolved_turn_min != prev_turn_min)
        force_reanchor = bool(payload.get("force_reanchor", False)) or turnaround_changed_predeparture
        prev_rot_id = str(_DISPATCH_ROTATION_STATE.get("rotation_id") or "").strip()
        incoming_rot_id = str(payload.get("rotation_id") or "").strip()
        prev_completed_cnt = _count_completed_legs_unlocked(_DISPATCH_ROTATION_STATE)

        # CRITICAL MULTI-DAY HOLD INVARIANT:
        # Distinguish "same physical rotation" (same route chain & rotation_id) from "schedule/time-mode unchanged".
        # Changing time_mode, custom_hhmm, turnaround, or regenerating Leg k OFP the next day on the SAME rotation
        # MUST NEVER wipe completed OOOI/FOQA state or reset active_flight_leg_index back to 0!
        same_physical_rotation = (
            bool(prev_chain)
            and prev_chain == new_chain
            and (not incoming_rot_id or not prev_rot_id or incoming_rot_id == prev_rot_id)
        )
        same_rotation_identity = (
            same_physical_rotation
            and prev_mode == new_mode
            and (new_mode != "CUSTOM" or prev_custom == new_custom)
            and not force_reanchor
        )
        was_anchored = bool(_DISPATCH_ROTATION_STATE.get("schedule_anchored"))

        prev_by_leg = dict(_DISPATCH_ROTATION_STATE.get("ofp_by_leg") or {})
        incoming_by_leg = payload.get("ofp_by_leg") if isinstance(payload.get("ofp_by_leg"), dict) else {}
        merged_by_leg: Dict[str, Any] = {}
        for idx, lg in enumerate(legs):
            k = str(idx)
            dep_u = str(lg.get("dep_icao") or "").strip().upper()
            arr_u = str(lg.get("arr_icao") or "").strip().upper()
            prev_ofp_k = prev_by_leg.get(k) if isinstance(prev_by_leg.get(k), dict) else None
            inc_ofp_k = incoming_by_leg.get(k) if isinstance(incoming_by_leg.get(k), dict) else None
            cand_ofp = inc_ofp_k or prev_ofp_k
            if isinstance(cand_ofp, dict):
                if str(cand_ofp.get("orig_icao") or "").strip().upper() == dep_u and str(cand_ofp.get("dest_icao") or "").strip().upper() == arr_u:
                    merged_ent = dict(cand_ofp)
                    if (
                        not (isinstance(merged_ent.get("navlog_waypoints"), list) and len(merged_ent["navlog_waypoints"]) >= 2)
                        and isinstance(prev_ofp_k, dict)
                        and str(prev_ofp_k.get("orig_icao") or "").strip().upper() == dep_u
                        and str(prev_ofp_k.get("dest_icao") or "").strip().upper() == arr_u
                        and isinstance(prev_ofp_k.get("navlog_waypoints"), list)
                        and len(prev_ofp_k["navlog_waypoints"]) >= 2
                    ):
                        merged_ent["navlog_waypoints"] = list(prev_ofp_k["navlog_waypoints"])
                    merged_by_leg[k] = merged_ent

        prev_overrides = dict(_DISPATCH_ROTATION_STATE.get("leg_overrides") or {})
        kept_overrides: Dict[str, Any] = {}
        for idx in range(len(legs)):
            k = str(idx)
            if k in prev_overrides and isinstance(prev_overrides[k], dict):
                kept_overrides[k] = dict(prev_overrides[k])

        incoming_act_idx = int(payload.get("active_ofp_leg_index", -1) if payload.get("active_ofp_leg_index") is not None else -1)
        incoming_disp = [int(x) for x in (payload.get("dispatched_legs") or []) if isinstance(x, (int, float))]

        # GOLDEN RULE: Never overwrite frozen scheduled_std / scheduled_sta or completed OOOI/FOQA state on same physical rotation!
        if same_physical_rotation and len(prev_legs) == len(legs):
            for idx, lg in enumerate(legs):
                plg = prev_legs[idx]
                leg_is_done = _is_leg_completed_unlocked(_DISPATCH_ROTATION_STATE, idx)
                if leg_is_done or (same_rotation_identity and was_anchored):
                    for fk in (
                        "original_scheduled_std_min", "original_scheduled_sta_min",
                        "original_scheduled_std_hhmm", "original_scheduled_sta_hhmm",
                        "simbrief_std_min", "simbrief_std_hhmm", "ofp_std_stale_hhmm",
                        "effective_std_min", "effective_sta_min",
                        "effective_std_hhmm", "effective_sta_hhmm",
                        "scheduled_std_min", "scheduled_sta_min", "scheduled_std_hhmm", "scheduled_sta_hhmm",
                        "scheduled_dep_day_offset", "sched_dep_hh", "sched_dep_mm", "sched_dep_hhmm",
                        "sched_date_str", "sched_std_epoch", "sched_sta_epoch", "turnaround_min",
                        "duration_min", "duration_str", "planned_block_min", "planned_block_formatted",
                        "airborne_ete_min", "taxi_out_min", "taxi_in_min", "block_source",
                        "status", "foqa_telemetry", "foqa_result",
                    ):
                        if plg.get(fk) is not None and plg.get(fk) != "":
                            lg[fk] = plg[fk]
                if leg_is_done:
                    lg["status"] = "COMPLETED"
            # Merge dispatched_legs monotonically
            for pd_idx in (_DISPATCH_ROTATION_STATE.get("dispatched_legs") or []):
                if isinstance(pd_idx, int) and pd_idx not in incoming_disp:
                    incoming_disp.append(pd_idx)
        else:
            # Finalize any previously partially-completed multi-leg rotation as ENDED before switching to a DIFFERENT rotation
            if not same_physical_rotation:
                _finalize_incomplete_rotation_if_needed_unlocked(_DISPATCH_ROTATION_STATE)
            # Brand-new rotation -> reset OOOI, FOQA, debrief & anchor cleanly (15S: zero stale LAST L<k> bleed!)
            _DISPATCH_ROTATION_STATE["oooi_by_leg"] = {}
            _DISPATCH_ROTATION_STATE["foqa_by_leg"] = {}
            _DISPATCH_ROTATION_STATE["foqa_result_by_leg"] = {}
            _DISPATCH_ROTATION_STATE["points_result_by_leg"] = {}
            _DISPATCH_ROTATION_STATE["foqa_debrief_by_leg"] = {}
            _DISPATCH_ROTATION_STATE["last_completed_foqa"] = None
            _DISPATCH_ROTATION_STATE["last_completed_foqa_result"] = None
            _DISPATCH_ROTATION_STATE["last_completed_leg_debrief"] = None
            _DISPATCH_ROTATION_STATE["duty_summary"] = None
            _DISPATCH_ROTATION_STATE["active_flight_leg_index"] = 0
            _DISPATCH_ROTATION_STATE["turnaround_started_zulu_min"] = None
            _DISPATCH_ROTATION_STATE["turnaround_for_leg_index"] = -1
            _DISPATCH_ROTATION_STATE["ready_now_snapped_leg_index"] = -1
            _DISPATCH_ROTATION_STATE["on_break"] = False
            _DISPATCH_ROTATION_STATE["break_started_ts"] = None
            _DISPATCH_ROTATION_STATE["restored_from_disk"] = False
            _DISPATCH_ROTATION_STATE["desktop_rotation_blob"] = None
            _DISPATCH_ROTATION_STATE["user_pinned_real_clock"] = False
            _DISPATCH_ROTATION_STATE["auto_synced_to_sim_hhmm"] = ""

        if same_physical_rotation and prev_rot_id:
            resolved_rot_id = prev_rot_id
        else:
            resolved_rot_id = incoming_rot_id or f"rot_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{int(time.time() * 1000) % 10000:04d}"
        resolved_surprise = (
            bool(payload.get("was_surprise_me"))
            if "was_surprise_me" in payload
            else (bool(_DISPATCH_ROTATION_STATE.get("was_surprise_me", False)) if same_physical_rotation else False)
        )

        prev_act_flt_idx = int(_DISPATCH_ROTATION_STATE.get("active_flight_leg_index", 0) or 0) if same_physical_rotation else 0
        _DISPATCH_ROTATION_STATE.update({
            "has_rotation": True,
            "rotation_id": resolved_rot_id,
            "was_surprise_me": resolved_surprise,
            "total_legs": len(legs),
            "focused_leg_index": int(payload.get("focused_leg_index", prev_act_flt_idx) or 0),
            "active_ofp_leg_index": incoming_act_idx if incoming_act_idx >= 0 else (int(_DISPATCH_ROTATION_STATE.get("active_ofp_leg_index", -1)) if same_physical_rotation else -1),
            "dispatched_legs": incoming_disp,
            "aircraft_id": str(payload.get("aircraft_id") or ""),
            "aircraft_name": str(payload.get("aircraft_name") or ""),
            "aircraft_category": str(payload.get("aircraft_category") or ""),
            "airline_icao": str(payload.get("airline_icao") or (legs[0].get("airline_icao") if legs else "") or "").strip().upper(),
            "airline_iata": str(payload.get("airline_iata") or (legs[0].get("airline_iata") if legs else "") or "").strip().upper(),
            "airline_name": str(payload.get("airline_name") or (legs[0].get("airline_name") if legs else "") or "").strip(),
            "icao_type": str(payload.get("icao_type") or ""),
            "basetype": str(payload.get("basetype") or ""),
            "simbrief_type": str(payload.get("simbrief_type") or ""),
            "livery_registration": str(payload.get("livery_registration") or ""),
            "livery_selcal": str(payload.get("livery_selcal") or ""),
            "time_mode": new_mode,
            "custom_hhmm": new_custom,
            "turnaround_min": resolved_turn_min,
            "legs": legs,
            "ofp_by_leg": merged_by_leg,
            "leg_overrides": kept_overrides,
        })
        if "user_pinned_real_clock" in payload:
            _DISPATCH_ROTATION_STATE["user_pinned_real_clock"] = bool(payload.get("user_pinned_real_clock"))
        elif new_mode == "SIM":
            _DISPATCH_ROTATION_STATE["user_pinned_real_clock"] = False
        if new_mode != "SIM":
            _DISPATCH_ROTATION_STATE["auto_synced_to_sim_hhmm"] = ""
        if isinstance(payload.get("desktop_rotation_blob"), dict):
            _DISPATCH_ROTATION_STATE["desktop_rotation_blob"] = dict(payload["desktop_rotation_blob"])

        # Cross-check logbook.db by rotation_id so completed legs are NEVER lost even after restart/sync
        _hydrate_completed_legs_from_logbook_unlocked(_DISPATCH_ROTATION_STATE)
        completed_after_hydrate = _count_completed_legs_unlocked(_DISPATCH_ROTATION_STATE)
        first_uncomp_after = _first_uncompleted_leg_index_unlocked(_DISPATCH_ROTATION_STATE)
        if completed_after_hydrate > 0 or same_physical_rotation:
            if _is_leg_completed_unlocked(_DISPATCH_ROTATION_STATE, prev_act_flt_idx) or prev_act_flt_idx < first_uncomp_after:
                _DISPATCH_ROTATION_STATE["active_flight_leg_index"] = first_uncomp_after
            else:
                _DISPATCH_ROTATION_STATE["active_flight_leg_index"] = min(len(legs) - 1, prev_act_flt_idx)

        if not (same_rotation_identity and was_anchored):
            sim_telem = _get_live_simconnect_data()
            ref_dt, is_sim_clock, sim_zulu_min, _ = _resolve_sim_zulu_clock(sim_telem)
            sys_now = datetime.now(timezone.utc)
            sys_min = sys_now.hour * 60 + sys_now.minute
            turn_m = resolved_turn_min

            if completed_after_hydrate > 0 and completed_after_hydrate < len(legs):
                # Same rotation with completed earlier legs: NEVER re-anchor completed legs 0..k-1!
                # Re-anchor ONLY from first_uncompleted onward on today's session clock.
                if new_mode == "CUSTOM" and ":" in new_custom:
                    c_m = _parse_hhmm_to_min_opt(new_custom)
                    re_base = c_m if c_m is not None else ((sim_zulu_min if (is_sim_clock and sim_zulu_min is not None) else sys_min) + DEFAULT_EOBT_BUFFER_MIN) % 1440
                    re_ref = ref_dt if is_sim_clock else sys_now
                elif new_mode == "SIM" and is_sim_clock and sim_zulu_min is not None:
                    re_base = (sim_zulu_min + DEFAULT_EOBT_BUFFER_MIN) % 1440
                    re_ref = ref_dt
                else:
                    re_base = (sys_min + DEFAULT_EOBT_BUFFER_MIN) % 1440
                    re_ref = sys_now
                _reanchor_from_leg_unlocked(_DISPATCH_ROTATION_STATE, first_uncomp_after, re_base, re_ref, turnaround_min=turn_m)
            elif completed_after_hydrate == 0:
                if new_mode == "SIM":
                    if is_sim_clock and sim_zulu_min is not None:
                        _anchor_rotation_legs_unlocked(
                            _DISPATCH_ROTATION_STATE, (sim_zulu_min + DEFAULT_EOBT_BUFFER_MIN) % 1440,
                            ref_dt, "SIM", turn_m, anchored=True, sim_clock_pending=False,
                        )
                    else:
                        # MSFS offline during planning: keep SIM CLOCK (+30M) pending until cockpit spawn!
                        _anchor_rotation_legs_unlocked(
                            _DISPATCH_ROTATION_STATE, (sys_min + DEFAULT_EOBT_BUFFER_MIN) % 1440,
                            sys_now, "SIM", turn_m, anchored=False, sim_clock_pending=True,
                        )
                elif new_mode == "CUSTOM":
                    c_base = None
                    if ":" in new_custom:
                        c_base = _parse_hhmm_to_min_opt(new_custom)
                    if c_base is None and legs and legs[0].get("scheduled_std_min") is not None:
                        c_base = int(legs[0]["scheduled_std_min"]) % 1440
                    if c_base is None and legs and legs[0].get("sched_dep_hh") and legs[0].get("sched_dep_mm"):
                        try:
                            c_base = (int(legs[0]["sched_dep_hh"]) * 60 + int(legs[0]["sched_dep_mm"])) % 1440
                        except Exception:
                            c_base = None
                    if c_base is None:
                        c_base = (sys_min + DEFAULT_EOBT_BUFFER_MIN) % 1440
                    _anchor_rotation_legs_unlocked(
                        _DISPATCH_ROTATION_STATE, c_base, sys_now, "CUSTOM", turn_m, anchored=True, sim_clock_pending=False,
                    )
                else:
                    r_base = None
                    if payload.get("schedule_anchored") and legs and legs[0].get("scheduled_std_min") is not None:
                        cand_base = int(legs[0]["scheduled_std_min"]) % 1440
                        # v2.0.1: Never recycle a stale overnight/previous-session timestamp (> 90m past or > 6h ahead)
                        # into tomorrow (+993m); freshly anchor on current UTC + 30m instead.
                        cand_diff = _circular_min_diff(cand_base, sys_min)
                        if -90 <= cand_diff <= 360:
                            r_base = cand_base
                    if r_base is None:
                        r_base = (sys_min + DEFAULT_EOBT_BUFFER_MIN) % 1440
                    _anchor_rotation_legs_unlocked(
                        _DISPATCH_ROTATION_STATE, r_base, sys_now, "REAL", turn_m, anchored=True, sim_clock_pending=False,
                    )
            if bool(payload.get("force_reanchor", False)):
                # The pilot picked another departure clock: an OFP planned for another time no longer wins.
                _set_aside_mismatched_ofp_departures_unlocked(
                    _DISPATCH_ROTATION_STATE,
                    extra_ofps=(payload.get("active_ofp"),) if isinstance(payload.get("active_ofp"), dict) else (),
                )

        _refresh_rotation_clock_and_oooi_unlocked(_DISPATCH_ROTATION_STATE)

        incoming_active_ofp = payload.get("active_ofp") if isinstance(payload.get("active_ofp"), dict) else None
        ref_ofp = incoming_active_ofp or _LATEST_SIMBRIEF_OFP_BRIEFING
        if isinstance(ref_ofp, dict):
            m_idx = _match_ofp_to_rotation_leg_unlocked(ref_ofp, preferred_leg_idx=(incoming_act_idx if incoming_act_idx >= 0 else None))
            if m_idx >= 0:
                merged_by_leg[str(m_idx)] = dict(ref_ofp)
                _DISPATCH_ROTATION_STATE["ofp_by_leg"] = merged_by_leg
                _DISPATCH_ROTATION_STATE["active_ofp"] = dict(ref_ofp)
                if _DISPATCH_ROTATION_STATE["active_ofp_leg_index"] < 0:
                    _DISPATCH_ROTATION_STATE["active_ofp_leg_index"] = m_idx
                if m_idx not in _DISPATCH_ROTATION_STATE["dispatched_legs"]:
                    _DISPATCH_ROTATION_STATE["dispatched_legs"].append(m_idx)
                _apply_simbrief_ofp_block_time_unlocked(_DISPATCH_ROTATION_STATE, m_idx, ref_ofp)
            else:
                _DISPATCH_ROTATION_STATE["active_ofp"] = None
        else:
            _DISPATCH_ROTATION_STATE["active_ofp"] = merged_by_leg.get(str(incoming_act_idx)) if incoming_act_idx >= 0 else None

        # Sync any cached SimBrief OFP block durations across all unflown legs
        for m_k, m_ofp in merged_by_leg.items():
            try:
                m_i = int(m_k)
            except Exception:
                continue
            if 0 <= m_i < len(_DISPATCH_ROTATION_STATE.get("legs") or []):
                if _DISPATCH_ROTATION_STATE["legs"][m_i].get("block_source") != "SIMBRIEF_OFP":
                    _apply_simbrief_ofp_block_time_unlocked(_DISPATCH_ROTATION_STATE, m_i, m_ofp)
        _refresh_rotation_clock_and_oooi_unlocked(_DISPATCH_ROTATION_STATE)

        if not is_generating and _DISPATCH_ROTATION_STATE.get("generation_status") not in ("ready", "error"):
            _DISPATCH_ROTATION_STATE["generation_status"] = "idle"
            _DISPATCH_ROTATION_STATE["generating_leg_index"] = -1
        _save_active_rotation_to_disk_unlocked(_DISPATCH_ROTATION_STATE)
        # Kick off non-blocking autonomous METAR pre-fetch for all rotation ICAOs
        try:
            _rot_lgs = _DISPATCH_ROTATION_STATE.get("legs") or []
            _rot_ics = []
            for _rl in _rot_lgs:
                _di = str(_rl.get("dep_icao") or "").strip().upper()
                _ai = str(_rl.get("arr_icao") or "").strip().upper()
                if _di:
                    _rot_ics.append(_di)
                    if isinstance(_rl.get("dep_weather"), dict):
                        _seed_metar_cache_from_dispatch_weather_dict(_di, _rl["dep_weather"])
                if _ai:
                    _rot_ics.append(_ai)
                    if isinstance(_rl.get("weather"), dict):
                        _seed_metar_cache_from_dispatch_weather_dict(_ai, _rl["weather"])
            if _rot_ics:
                _ensure_leg_metars_cached(_rot_ics[0], _rot_ics[1] if len(_rot_ics) > 1 else "", extra_icaos=_rot_ics)
        except Exception:
            pass
        out_state = dict(_DISPATCH_ROTATION_STATE)
    _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
    return out_state


def get_dispatch_rotation_raw_state() -> Dict[str, Any]:
    with _DISPATCH_ROTATION_LOCK:
        snap = dict(_DISPATCH_ROTATION_STATE)
        snap["legs"] = [dict(lg) for lg in (_DISPATCH_ROTATION_STATE.get("legs") or [])]
        snap["dispatched_legs"] = list(_DISPATCH_ROTATION_STATE.get("dispatched_legs") or [])
        snap["ofp_by_leg"] = {k: dict(v) for k, v in (_DISPATCH_ROTATION_STATE.get("ofp_by_leg") or {}).items() if isinstance(v, dict)}
        snap["leg_overrides"] = {k: dict(v) for k, v in (_DISPATCH_ROTATION_STATE.get("leg_overrides") or {}).items() if isinstance(v, dict)}
        if isinstance(_DISPATCH_ROTATION_STATE.get("active_ofp"), dict):
            snap["active_ofp"] = dict(_DISPATCH_ROTATION_STATE["active_ofp"])
        return snap


def get_dispatch_rotation_telemetry_snapshot(
    sim_telem: Optional[Dict[str, Any]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    import time as _t
    with _DISPATCH_ROTATION_LOCK:
        if not _DISPATCH_ROTATION_STATE.get("has_rotation") or not _DISPATCH_ROTATION_STATE.get("legs"):
            return {"has_rotation": False}
        _refresh_rotation_clock_and_oooi_unlocked(_DISPATCH_ROTATION_STATE, sim_telem=sim_telem, now_utc=now_utc)
        legs = [dict(lg) for lg in (_DISPATCH_ROTATION_STATE.get("legs") or [])]
        foqa_by_leg = _DISPATCH_ROTATION_STATE.get("foqa_by_leg") or {}
        foqa_res_by_leg = _DISPATCH_ROTATION_STATE.get("foqa_result_by_leg") or {}
        pts_res_by_leg = _DISPATCH_ROTATION_STATE.get("points_result_by_leg") or {}
        debrief_by_leg_raw = _DISPATCH_ROTATION_STATE.get("foqa_debrief_by_leg") or {}
        foqa_debrief_by_leg_out: Dict[str, Any] = {}
        for f_idx, f_lg in enumerate(legs):
            sk = str(f_idx)
            f_snap = foqa_by_leg.get(sk)
            if isinstance(f_snap, dict):
                f_lg["foqa_telemetry"] = dict(f_snap)
            f_res = foqa_res_by_leg.get(sk)
            if isinstance(f_res, dict):
                f_lg["foqa_result"] = dict(f_res)
            p_res = pts_res_by_leg.get(sk)
            if isinstance(p_res, dict):
                f_lg["points_result"] = dict(p_res)
            d_ent = debrief_by_leg_raw.get(sk)
            if isinstance(d_ent, dict):
                foqa_debrief_by_leg_out[sk] = dict(d_ent)
            elif isinstance(f_lg.get("foqa_result"), dict) or isinstance(f_lg.get("points_result"), dict):
                fr_d = f_lg.get("foqa_result") if isinstance(f_lg.get("foqa_result"), dict) else None
                pr_d = f_lg.get("points_result") if isinstance(f_lg.get("points_result"), dict) else None
                foqa_debrief_by_leg_out[sk] = {
                    "leg_index": f_idx,
                    "dep_icao": str(f_lg.get("dep_icao") or ""),
                    "arr_icao": str(f_lg.get("arr_icao") or ""),
                    "earned_pts": int((pr_d or {}).get("earned_pts") or (fr_d or {}).get("earned_pts") or 0),
                    "foqa_result": dict(fr_d) if fr_d else None,
                }
        total = len(legs)
        act_idx = int(_DISPATCH_ROTATION_STATE.get("active_ofp_leg_index", -1))
        if act_idx < 0:
            next_idx = 0
        elif act_idx + 1 < total:
            next_idx = act_idx + 1
        else:
            next_idx = -1

        gen_status = str(_DISPATCH_ROTATION_STATE.get("generation_status") or "idle")
        last_ts = float(_DISPATCH_ROTATION_STATE.get("last_generated_ts") or 0.0)
        if gen_status == "ready" and last_ts > 0 and (_t.time() - last_ts) > 180.0:
            gen_status = "idle"

        active_ofp = dict(_DISPATCH_ROTATION_STATE["active_ofp"]) if isinstance(_DISPATCH_ROTATION_STATE.get("active_ofp"), dict) else None
        if isinstance(active_ofp, dict) and "navlog_waypoints" in active_ofp:
            # Keep /api/telemetry lean for CoherentGT (full active-leg navlog served via active_leg_navlog & /api/rotation/navlog)
            active_ofp = {k: v for k, v in active_ofp.items() if k != "navlog_waypoints"}
        ofp_by_leg = {
            str(k): {fk: fv for fk, fv in v.items() if fk != "navlog_waypoints"}
            for k, v in (_DISPATCH_ROTATION_STATE.get("ofp_by_leg") or {}).items()
            if isinstance(v, dict)
        }
        active_leg_navlog_snap = get_active_leg_navlog_snapshot()
        leg_overrides = {str(k): dict(v) for k, v in (_DISPATCH_ROTATION_STATE.get("leg_overrides") or {}).items() if isinstance(v, dict)}

        gsx_snap = get_gsx_live_state()
        guard_target_idx = next_idx if (next_idx > 0) else (int(_DISPATCH_ROTATION_STATE.get("active_flight_leg_index", 0)) if int(_DISPATCH_ROTATION_STATE.get("active_flight_leg_index", 0)) > 0 else 0)
        gsx_guard_by_leg = {}
        for l_i in range(total):
            gsx_guard_by_leg[str(l_i)] = evaluate_gsx_turnaround_guard(_DISPATCH_ROTATION_STATE, l_i, gsx_state=gsx_snap)
        gsx_turnaround = gsx_guard_by_leg.get(str(guard_target_idx)) or evaluate_gsx_turnaround_guard(_DISPATCH_ROTATION_STATE, guard_target_idx, gsx_state=gsx_snap)

        act_flt_now = max(0, min(total - 1, int(_DISPATCH_ROTATION_STATE.get("active_flight_leg_index", 0) or 0)))
        act_oooi_now = (_DISPATCH_ROTATION_STATE.get("oooi_by_leg") or {}).get(str(act_flt_now)) or {}
        completed_legs_cnt = _count_completed_legs_unlocked(_DISPATCH_ROTATION_STATE)
        all_legs_completed = bool(total > 0 and completed_legs_cnt >= total)
        on_break_now = bool(_DISPATCH_ROTATION_STATE.get("on_break", False)) and not all_legs_completed
        can_ground_adjust = bool(
            not all_legs_completed
            and act_oooi_now.get("out_min") is None
            and act_oooi_now.get("off_min") is None
            and act_oooi_now.get("in_min") is None
        )
        sim_telem_live = sim_telem if isinstance(sim_telem, dict) else (_get_live_simconnect_data() or {})
        is_leg_done_now = bool(all_legs_completed or _is_leg_completed_unlocked(_DISPATCH_ROTATION_STATE, act_flt_now))
        lp_phase_now = str((_DISPATCH_ROTATION_STATE.get("live_punctuality") or {}).get("phase") or act_oooi_now.get("phase") or "").upper()
        is_airborne_now = bool(
            not is_leg_done_now
            and (
                lp_phase_now == "AIRBORNE"
                or (act_oooi_now.get("off_min") is not None and act_oooi_now.get("on_min") is None)
                or (bool(sim_telem_live.get("connected")) and sim_telem_live.get("on_ground") is False and float(sim_telem_live.get("agl_ft") or 0.0) > 50.0)
            )
        )
        can_ready_now = bool(can_ground_adjust and not on_break_now)
        can_pause = bool(not is_leg_done_now and not on_break_now and (can_ground_adjust or is_airborne_now))
        can_hold = can_pause
        can_resume = bool(not is_leg_done_now and on_break_now)
        clock_sync_allowed = _is_rotation_clock_sync_allowed_unlocked(_DISPATCH_ROTATION_STATE)
        raw_mismatch = dict(_DISPATCH_ROTATION_STATE.get("clock_mismatch") or {})
        if not clock_sync_allowed:
            raw_mismatch = {
                "has_mismatch": False,
                "severity": "none",
                "code": "",
                "diff_min": 0,
                "message": "",
                "can_sync_to_sim": False,
                "can_set_sim_clock": False,
            }
        can_sync_to_sim_now = bool(clock_sync_allowed and raw_mismatch.get("has_mismatch") and raw_mismatch.get("can_sync_to_sim"))

        live_fuel_kg_snap = None
        if bool(sim_telem_live.get("connected")):
            _raw_fk = sim_telem_live.get("fuel_total_kg")
            if _raw_fk is None and sim_telem_live.get("FUEL TOTAL QUANTITY WEIGHT") is not None:
                try:
                    _raw_fk = float(sim_telem_live["FUEL TOTAL QUANTITY WEIGHT"]) * 0.45359237
                except Exception:
                    _raw_fk = None
            if _raw_fk is not None:
                try:
                    _fkv = float(_raw_fk)
                    if _fkv >= 0.0:
                        live_fuel_kg_snap = int(round(_fkv))
                except Exception:
                    live_fuel_kg_snap = None

        try:
            import flight_resume
            flight_resume_status = flight_resume.get_status()
        except Exception as _fr_err:
            sx_log.swallowed("flight_remote_server.snapshot.flight_resume", _fr_err)
            flight_resume_status = {"notice": None, "pending": None}

        return {
            "has_rotation": True,
            "flight_resume": flight_resume_status,
            "total_legs": total,
            "completed_legs_count": completed_legs_cnt,
            "focused_leg_index": int(_DISPATCH_ROTATION_STATE.get("focused_leg_index", 0)),
            "active_ofp_leg_index": act_idx,
            "active_flight_leg_index": act_flt_now,
            "next_leg_index": next_idx,
            "dispatched_legs": list(_DISPATCH_ROTATION_STATE.get("dispatched_legs") or []),
            "aircraft_name": str(_DISPATCH_ROTATION_STATE.get("aircraft_name") or ""),
            "airline_icao": str(_DISPATCH_ROTATION_STATE.get("airline_icao") or ""),
            "airline_iata": str(_DISPATCH_ROTATION_STATE.get("airline_iata") or ""),
            "airline_name": str(_DISPATCH_ROTATION_STATE.get("airline_name") or ""),
            "icao_type": str(_DISPATCH_ROTATION_STATE.get("icao_type") or ""),
            "livery_registration": str(_DISPATCH_ROTATION_STATE.get("livery_registration") or ""),
            "time_mode": str(_DISPATCH_ROTATION_STATE.get("time_mode") or "REAL"),
            "custom_hhmm": str(_DISPATCH_ROTATION_STATE.get("custom_hhmm") or ""),
            "user_pinned_real_clock": bool(_DISPATCH_ROTATION_STATE.get("user_pinned_real_clock", False)),
            "auto_synced_to_sim_hhmm": str(_DISPATCH_ROTATION_STATE.get("auto_synced_to_sim_hhmm") or ""),
            "turnaround_min": int(_DISPATCH_ROTATION_STATE.get("turnaround_min") or DEFAULT_TURNAROUND_MIN),
            "schedule_anchored": bool(_DISPATCH_ROTATION_STATE.get("schedule_anchored", False)),
            "schedule_revision": int(_DISPATCH_ROTATION_STATE.get("schedule_revision", 0) or 0),
            "ready_now_snapped_leg_index": int(_DISPATCH_ROTATION_STATE.get("ready_now_snapped_leg_index", -1)),
            "on_break": on_break_now,
            "rotation_paused": on_break_now,
            "pause_mode": str(_DISPATCH_ROTATION_STATE.get("pause_mode") or ""),
            "pause_context": str(_DISPATCH_ROTATION_STATE.get("pause_context") or ""),
            "active_prep_remaining_min": _DISPATCH_ROTATION_STATE.get("active_prep_remaining_min"),
            "is_airborne_now": is_airborne_now,
            "restored_from_disk": bool(_DISPATCH_ROTATION_STATE.get("restored_from_disk", False)),
            "can_ready_now": can_ready_now,
            "can_pause": can_pause,
            "can_hold": can_hold,
            "can_resume": can_resume,
            "can_sync_to_sim": can_sync_to_sim_now,
            "sim_clock_pending": bool(_DISPATCH_ROTATION_STATE.get("sim_clock_pending", False)),
            "anchored_source": str(_DISPATCH_ROTATION_STATE.get("anchored_source") or "REAL"),
            "total_block_min": int(_DISPATCH_ROTATION_STATE.get("total_block_min") or 0),
            "total_turnaround_min": int(_DISPATCH_ROTATION_STATE.get("total_turnaround_min") or 0),
            "total_rotation_min": int(_DISPATCH_ROTATION_STATE.get("total_rotation_min") or 0),
            "total_rotation_str": str(_DISPATCH_ROTATION_STATE.get("total_rotation_str") or ""),
            "simconnect_connected": bool(_DISPATCH_ROTATION_STATE.get("simconnect_connected", False)),
            "sim_connected": bool(_DISPATCH_ROTATION_STATE.get("simconnect_connected", False)),
            "sim_zulu_minutes": _DISPATCH_ROTATION_STATE.get("sim_zulu_minutes"),
            "sim_zulu_hhmm": _DISPATCH_ROTATION_STATE.get("sim_zulu_hhmm"),
            "sim_zulu_formatted": (f"{_DISPATCH_ROTATION_STATE['sim_zulu_hhmm']}Z" if _DISPATCH_ROTATION_STATE.get("sim_zulu_hhmm") else ""),
            "sim_zulu_date_str": str(_DISPATCH_ROTATION_STATE.get("sim_zulu_date_str") or ""),
            "active_sim_rate": int(_DISPATCH_ROTATION_STATE.get("active_sim_rate") or 1),
            "clock_mismatch": raw_mismatch,
            "live_punctuality": dict(_DISPATCH_ROTATION_STATE.get("live_punctuality") or {}),
            "connector_pills": [dict(cp) for cp in (_DISPATCH_ROTATION_STATE.get("connector_pills") or [])],
            "leg_progress_pct": float(_DISPATCH_ROTATION_STATE.get("leg_progress_pct") or 0.0),
            "aircraft_live": _build_aircraft_live_snapshot(sim_telem=sim_telem),
            "live_fuel_kg": live_fuel_kg_snap,
            "saved_fuel_kg": _DISPATCH_ROTATION_STATE.get("saved_fuel_kg"),
            "end_of_leg_fuel_kg": _DISPATCH_ROTATION_STATE.get("end_of_leg_fuel_kg"),
            "fuel_restored_status": str(_DISPATCH_ROTATION_STATE.get("fuel_restored_status") or ""),
            "live_foqa_phase": _get_live_foqa_phase(),
            "last_completed_foqa": (
                dict(_DISPATCH_ROTATION_STATE["last_completed_foqa"])
                if (_count_completed_legs_unlocked(_DISPATCH_ROTATION_STATE) > 0 and isinstance(_DISPATCH_ROTATION_STATE.get("last_completed_foqa"), dict))
                else None
            ),
            "last_completed_foqa_result": (
                dict(_DISPATCH_ROTATION_STATE["last_completed_foqa_result"])
                if (_count_completed_legs_unlocked(_DISPATCH_ROTATION_STATE) > 0 and isinstance(_DISPATCH_ROTATION_STATE.get("last_completed_foqa_result"), dict))
                else None
            ),
            "last_completed_leg_debrief": (
                dict(_DISPATCH_ROTATION_STATE["last_completed_leg_debrief"])
                if (_count_completed_legs_unlocked(_DISPATCH_ROTATION_STATE) > 0 and isinstance(_DISPATCH_ROTATION_STATE.get("last_completed_leg_debrief"), dict))
                else None
            ),
            "foqa_debrief_by_leg": foqa_debrief_by_leg_out,
            "duty_summary": (
                dict(_DISPATCH_ROTATION_STATE["duty_summary"])
                if (_count_completed_legs_unlocked(_DISPATCH_ROTATION_STATE) > 0 and isinstance(_DISPATCH_ROTATION_STATE.get("duty_summary"), dict))
                else None
            ),
            "gsx_state": gsx_snap,
            "gsx_turnaround": gsx_turnaround,
            "gsx_guard_by_leg": gsx_guard_by_leg,
            "rotation_id": str(_DISPATCH_ROTATION_STATE.get("rotation_id") or ""),
            "was_surprise_me": bool(_DISPATCH_ROTATION_STATE.get("was_surprise_me", False)),
            "last_logbook_event_ts": float(_DISPATCH_ROTATION_STATE.get("last_logbook_event_ts") or 0.0),
            "generation_status": gen_status,
            "generating_leg_index": int(_DISPATCH_ROTATION_STATE.get("generating_leg_index", -1)),
            "generation_message": str(_DISPATCH_ROTATION_STATE.get("generation_message") or ""),
            "efb_reimport_notice": (
                dict(_DISPATCH_ROTATION_STATE["efb_reimport_notice"])
                if isinstance(_DISPATCH_ROTATION_STATE.get("efb_reimport_notice"), dict)
                else None
            ),
            "active_ofp": active_ofp,
            "ofp_by_leg": ofp_by_leg,
            "active_leg_navlog": active_leg_navlog_snap,
            "leg_overrides": leg_overrides,
            "saved_stand_reposition": _evaluate_saved_stand_reposition_hint_unlocked(_DISPATCH_ROTATION_STATE, sim_telem=sim_telem),
            "legs": legs,
        }


def begin_dispatch_rotation_ofp_generation(
    req_idx: Optional[int] = None,
    raw_overrides: Optional[Dict[str, Any]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    clean_ov = _sanitize_dispatch_ofp_overrides(raw_overrides)
    with _DISPATCH_ROTATION_LOCK:
        if not _DISPATCH_ROTATION_STATE.get("has_rotation") or not _DISPATCH_ROTATION_STATE.get("legs"):
            return {
                "success": False,
                "status": "no_rotation",
                "message": "No active Dispatch rotation found in Scenery X.",
            }

        if _DISPATCH_ROTATION_STATE.get("generation_status") == "generating":
            cur_g = int(_DISPATCH_ROTATION_STATE.get("generating_leg_index", 0))
            return {
                "success": True,
                "status": "generating",
                "leg_index": cur_g,
                "message": str(_DISPATCH_ROTATION_STATE.get("generation_message") or "Generating SimBrief OFP..."),
            }

        legs = _DISPATCH_ROTATION_STATE.get("legs") or []
        total = len(legs)
        first_uncomp = _first_uncompleted_leg_index_unlocked(_DISPATCH_ROTATION_STATE)
        if req_idx is not None:
            try:
                target_idx = max(0, min(total - 1, int(req_idx)))
            except Exception:
                target_idx = first_uncomp
        else:
            target_idx = first_uncomp

        # Next-day overnight HOLD rollover guard when regenerating OFP for an unflown leg:
        # If target_idx is unflown and its sched_date_str is from an earlier calendar day, re-anchor ONLY from target_idx onward!
        if not _is_leg_completed_unlocked(_DISPATCH_ROTATION_STATE, target_idx):
            try:
                sim_telem_now = _get_live_simconnect_data()
                ref_dt_now, is_sim_now, sim_z_now, _ = _resolve_sim_zulu_clock(sim_telem_now, now_utc)
                valid_days = {_fmt_sb_date(ref_dt_now).upper(), _fmt_sb_date(ref_dt_now + timedelta(days=1)).upper()}
                cur_d_str = str(legs[target_idx].get("sched_date_str") or "").strip().upper()
                if cur_d_str and cur_d_str not in valid_days:
                    cur_z = sim_z_now if (is_sim_now and sim_z_now is not None) else (ref_dt_now.hour * 60 + ref_dt_now.minute)
                    _reanchor_from_leg_unlocked(
                        _DISPATCH_ROTATION_STATE,
                        target_idx,
                        (cur_z + DEFAULT_EOBT_BUFFER_MIN) % 1440,
                        ref_dt_now,
                    )
                    _save_active_rotation_to_disk_unlocked(_DISPATCH_ROTATION_STATE)
            except Exception:
                pass

        if clean_ov:
            ov_map = dict(_DISPATCH_ROTATION_STATE.get("leg_overrides") or {})
            ov_map[str(target_idx)] = dict(clean_ov)
            _DISPATCH_ROTATION_STATE["leg_overrides"] = ov_map
        elif isinstance(raw_overrides, dict) and raw_overrides.get("reset_overrides"):
            ov_map = dict(_DISPATCH_ROTATION_STATE.get("leg_overrides") or {})
            ov_map.pop(str(target_idx), None)
            _DISPATCH_ROTATION_STATE["leg_overrides"] = ov_map

        lg = legs[target_idx]
        dep_ic = lg.get("dep_icao", "")
        arr_ic = lg.get("arr_icao", "")
        _DISPATCH_ROTATION_STATE["generation_status"] = "generating"
        _DISPATCH_ROTATION_STATE["generating_leg_index"] = target_idx
        _DISPATCH_ROTATION_STATE["generation_message"] = f"Generating Leg {target_idx + 1} ({dep_ic} -> {arr_ic}) on SimBrief..."

    cb = _DISPATCH_BG_OFP_HANDLER
    if callable(cb):
        threading.Thread(
            target=cb,
            args=(target_idx, clean_ov),
            daemon=True,
            name=f"SceneryX-BgSimBriefLeg{target_idx + 1}",
        ).start()
    else:
        complete_dispatch_rotation_ofp_generation(target_idx, False, "Background SimBrief worker unavailable.")
        return {"success": False, "status": "error", "message": "Background SimBrief worker unavailable."}

    return {
        "success": True,
        "status": "generating",
        "leg_index": target_idx,
        "dispatch_rotation": get_dispatch_rotation_telemetry_snapshot(),
    }


def complete_dispatch_rotation_ofp_generation(
    leg_idx: int,
    success: bool,
    message: str = "",
    ofp_briefing: Optional[Dict[str, Any]] = None,
):
    global _LATEST_SIMBRIEF_OFP_BRIEFING
    import time as _t
    with _DISPATCH_ROTATION_LOCK:
        _DISPATCH_ROTATION_STATE["generating_leg_index"] = -1
        if success:
            _DISPATCH_ROTATION_STATE["active_ofp_leg_index"] = int(leg_idx)
            _DISPATCH_ROTATION_STATE["focused_leg_index"] = int(leg_idx)
            disp = list(_DISPATCH_ROTATION_STATE.get("dispatched_legs") or [])
            if int(leg_idx) not in disp:
                disp.append(int(leg_idx))
            _DISPATCH_ROTATION_STATE["dispatched_legs"] = disp
            if isinstance(ofp_briefing, dict) and ofp_briefing.get("orig_icao"):
                clean_ofp = dict(ofp_briefing)
                _LATEST_SIMBRIEF_OFP_BRIEFING = clean_ofp
                by_leg = dict(_DISPATCH_ROTATION_STATE.get("ofp_by_leg") or {})
                by_leg[str(int(leg_idx))] = dict(clean_ofp)
                _DISPATCH_ROTATION_STATE["ofp_by_leg"] = by_leg
                _DISPATCH_ROTATION_STATE["active_ofp"] = dict(clean_ofp)
                _apply_simbrief_ofp_block_time_unlocked(_DISPATCH_ROTATION_STATE, int(leg_idx), clean_ofp)
                _refresh_rotation_clock_and_oooi_unlocked(_DISPATCH_ROTATION_STATE)
            _DISPATCH_ROTATION_STATE["generation_status"] = "ready"
            _DISPATCH_ROTATION_STATE["generation_message"] = message or f"Leg {int(leg_idx) + 1} OFP Active / Import in EFB, MCDU & GSX"
            _DISPATCH_ROTATION_STATE["last_generated_ts"] = _t.time()
            _set_efb_reimport_notice_unlocked(
                _DISPATCH_ROTATION_STATE,
                int(leg_idx),
                ofp_briefing=(ofp_briefing if isinstance(ofp_briefing, dict) else None),
            )
            _save_active_rotation_to_disk_unlocked(_DISPATCH_ROTATION_STATE)
        else:
            _DISPATCH_ROTATION_STATE["generation_status"] = "error"
            _DISPATCH_ROTATION_STATE["generation_message"] = message or "Could not generate SimBrief OFP in background."
            _DISPATCH_ROTATION_STATE["last_generated_ts"] = _t.time()
    _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)


_AIRLINE_LOGO_MISS_CACHE: Dict[str, float] = {}
_AIRLINE_LOGO_MEM_CACHE: Dict[str, bytes] = {}
_AIRLINE_LOGO_CACHE_LOCK = threading.RLock()
_AIRLINE_LOGO_MISS_TTL_SEC = 600.0


def resolve_airline_logo_png_bytes(
    icao: str,
    iata: str = "",
    cache_dir: Optional[str] = None,
    allow_network: bool = True,
) -> Optional[bytes]:
    """
    Resolves an airline PNG logo by ICAO/IATA for the local HTTP endpoint (/api/airline_logo/<ICAO>):
      1. In-memory PNG cache (0ms, only when using default cache_dir).
      2. Disk cache in %APPDATA%\\SceneryX\\airline_logos (0ms offline).
      3. Multi-source remote fetch & atomic cache via hangar_scanner (with 10-min negative miss TTL).
    """
    import base64
    import re as _re
    import time as _t

    clean_ic = _re.sub(r"[^A-Z0-9]", "", str(icao or "").strip().upper())
    clean_ia = _re.sub(r"[^A-Z0-9]", "", str(iata or "").strip().upper())
    if not clean_ic or len(clean_ic) < 2 or len(clean_ic) > 4:
        return None

    use_default_cache = (cache_dir is None)
    if use_default_cache:
        with _AIRLINE_LOGO_CACHE_LOCK:
            cached_mem = _AIRLINE_LOGO_MEM_CACHE.get(clean_ic)
            if cached_mem:
                return cached_mem

    try:
        import hangar_scanner as _hs
    except Exception:
        _hs = None

    if not clean_ia and _hs is not None:
        try:
            kb_entry = getattr(_hs, "AIRLINE_KNOWLEDGE_BASE", {}).get(clean_ic)
            if isinstance(kb_entry, dict) and kb_entry.get("iata"):
                clean_ia = str(kb_entry.get("iata") or "").strip().upper()
        except Exception:
            pass

    target_dir = cache_dir if cache_dir is not None else (
        getattr(_hs, "AIRLINE_LOGOS_CACHE_DIR", None)
        or os.path.join(os.environ.get("APPDATA", ""), "SceneryX", "airline_logos")
    )

    # 1. Local disk lookup (ICAO.png then IATA.png)
    cand_names = [clean_ic]
    if clean_ia and clean_ia not in cand_names:
        cand_names.append(clean_ia)
    for stem in cand_names:
        disk_path = os.path.join(target_dir, f"{stem}.png")
        if os.path.isfile(disk_path) and os.path.getsize(disk_path) > 100:
            try:
                with open(disk_path, "rb") as f:
                    raw = f.read()
                if raw[:4] == b"\x89PNG":
                    if use_default_cache:
                        with _AIRLINE_LOGO_CACHE_LOCK:
                            _AIRLINE_LOGO_MEM_CACHE[clean_ic] = raw
                            _AIRLINE_LOGO_MISS_CACHE.pop(clean_ic, None)
                    return raw
            except Exception:
                pass

    if not allow_network or _hs is None:
        return None

    now_ts = _t.time()
    if use_default_cache:
        with _AIRLINE_LOGO_CACHE_LOCK:
            miss_ts = _AIRLINE_LOGO_MISS_CACHE.get(clean_ic)
            if miss_ts and (now_ts - miss_ts) < _AIRLINE_LOGO_MISS_TTL_SEC:
                return None

    # 2. Fetch & cache via hangar_scanner multi-source provider chain
    try:
        if use_default_cache and hasattr(_hs, "_fetch_and_cache_single_airline_logo"):
            data_uri = _hs._fetch_and_cache_single_airline_logo(clean_ic, icao=clean_ic, iata=clean_ia)
            if data_uri and data_uri.startswith("data:image/png;base64,"):
                raw = base64.b64decode(data_uri.split(",", 1)[1])
                if raw[:4] == b"\x89PNG":
                    with _AIRLINE_LOGO_CACHE_LOCK:
                        _AIRLINE_LOGO_MEM_CACHE[clean_ic] = raw
                        _AIRLINE_LOGO_MISS_CACHE.pop(clean_ic, None)
                    return raw
        elif hasattr(_hs, "_build_remote_logo_candidate_urls"):
            import urllib.request as _ureq
            os.makedirs(target_dir, exist_ok=True)
            disk_path = os.path.join(target_dir, f"{clean_ic}.png")
            for url in _hs._build_remote_logo_candidate_urls(icao=clean_ic, iata=clean_ia):
                try:
                    req = _ureq.Request(url, headers={"User-Agent": "Mozilla/5.0 SceneryX/2.0"})
                    with _ureq.urlopen(req, timeout=3.5) as resp:
                        raw = resp.read()
                    if resp.status == 200 and len(raw) > 350 and raw[:4] == b"\x89PNG":
                        with open(disk_path, "wb") as wf:
                            wf.write(raw)
                        return raw
                except Exception:
                    continue
    except Exception:
        pass

    if use_default_cache:
        with _AIRLINE_LOGO_CACHE_LOCK:
            _AIRLINE_LOGO_MISS_CACHE[clean_ic] = now_ts
    return None


def set_remote_panel_language(lang: str):
    global _CURRENT_LANGUAGE
    _CURRENT_LANGUAGE = "fr" if str(lang).lower().startswith("fr") else "en"


def invalidate_active_highlights_cache():
    """Invalidates cached profile highlights so Desktop graphic changes reflect immediately in-sim."""
    global _CACHED_ACTIVE_HIGHLIGHTS
    _CACHED_ACTIVE_HIGHLIGHTS = {}


def _compute_active_highlights_snapshot() -> Dict[str, Dict[str, str]]:
    """Extracts 2D and VR active settings highlights (Display/Headset, AA/DLSS, Max FPS, Textures, Clouds)
    from UserCfg.opt / active profile and VR headset software without blocking the HTTP thread."""
    res_2d = {
        "display": "2D : 2560x1440",
        "aa": "DLSS Quality",
        "max_fps": "Max FPS : OFF",
        "textures": "Textures : High",
        "clouds": "Clouds : High"
    }
    res_vr = {
        "display": "Headset : 1.00 90Hz",
        "aa": "DLSS Balanced",
        "max_fps": "Max FPS : OFF",
        "textures": "Textures : Medium",
        "clouds": "Clouds : High"
    }
    try:
        import os
        import flight_rig_optimizer as fro
        content = ""
        path = fro.get_user_cfg_path()
        ucfg_mtime = os.path.getmtime(path) if (path and os.path.exists(path)) else 0.0

        appdata = os.environ.get("APPDATA", "")
        ws_dir = os.path.join(appdata, "SceneryX", "custom_profiles")
        state_file = os.path.join(ws_dir, "active_profile.json")
        pfile_mtime = 0.0
        if os.path.exists(state_file):
            try:
                with open(state_file, "r", encoding="utf-8") as sf:
                    aid = (json.load(sf) or {}).get("active_id")
                if aid:
                    pfile = os.path.join(ws_dir, f"{aid}.profile.json")
                    if os.path.exists(pfile):
                        pfile_mtime = os.path.getmtime(pfile)
                        with open(pfile, "r", encoding="utf-8") as pf:
                            content = (json.load(pf) or {}).get("content", "")
            except Exception:
                content = ""

        # Prefer UserCfg.opt when no profile is active or Desktop updated UserCfg.opt after profile save
        if (not content or ucfg_mtime > pfile_mtime + 0.25) and path and os.path.exists(path):
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()

        if content:
            staged_dict = getattr(fro, "_staged_user_cfg_settings", {})
            for m, staged in staged_dict.items():
                for k, v in staged.items():
                    content = fro.apply_setting_to_content(content, m, k, v)

        if content:
            video = fro.extract_block(content, "{Video")
            g2d = fro.extract_block(content, "{Graphics\n") or fro.extract_block(content, "{Graphics\r\n")
            gvr = fro.extract_block(content, "{GraphicsVR")

            # 1. 2D Display Resolution
            res_raw = fro.get_block_val(r"FullScreenResolution\s+([\d\s]+)", video, "2560 1440")
            parts = res_raw.split() if res_raw else ["2560", "1440"]
            if len(parts) >= 2:
                res_2d["display"] = f"2D : {parts[0]}x{parts[1]}"

            # 2. VR Headset Scale & Refresh Rate
            vr_info = {}
            try:
                vr_info = fro.detect_vr_headset() or {}
            except Exception:
                pass
            sw_scale = vr_info.get("software_render_scale")
            if sw_scale is None:
                ps_vr = fro.get_block_val(r"PrimaryScalingVR\s+([\d\.]+)", gvr, "1.0")
                try:
                    sw_scale = float(ps_vr)
                    if sw_scale > 5.0:
                        sw_scale = sw_scale / 100.0
                except Exception:
                    sw_scale = 1.0
            vr_hz = vr_info.get("refresh_rate_hz") or 90
            try:
                res_vr["display"] = f"Headset : {float(sw_scale):.2f} {int(vr_hz)}Hz"
            except Exception:
                res_vr["display"] = "Headset : 1.00 90Hz"

            # 3. Anti-Aliasing / DLSS (Minimal tags: TAA, DLAA, DLSS Quality, DLSS Balanced, DLSS Performance)
            def _fmt_minimal_aa(aa_raw: str, dlss_raw: str) -> str:
                aa_up = (aa_raw or "TAA").strip().upper()
                dlss_up = (dlss_raw or "QUALITY").strip().upper()
                if "DLAA" in aa_up:
                    return "DLAA"
                if "DLSS" in aa_up:
                    if "ULTRA" in dlss_up:
                        return "DLSS Ultra Perf"
                    if "PERF" in dlss_up:
                        return "DLSS Performance"
                    if "BAL" in dlss_up:
                        return "DLSS Balanced"
                    if "DLAA" in dlss_up:
                        return "DLAA"
                    return "DLSS Quality"
                if "FSR" in aa_up:
                    return "FSR 2"
                if "FXAA" in aa_up:
                    return "FXAA"
                if "OFF" in aa_up or aa_up == "NONE":
                    return "AA : OFF"
                return "TAA"

            aa_2d_raw = fro.get_block_val(r"AntiAliasing\s+([^\r\n]+)", video, "TAA")
            dlss_2d_raw = fro.get_block_val(r"DLSSMode\s+(\w+)", video, "QUALITY")
            aa_vr_raw = fro.get_block_val(r"AntiAliasingVR\s+([^\r\n]+)", video, "TAA")
            dlss_vr_raw = fro.get_block_val(r"DLSSModeVR\s+(\w+)", video, "QUALITY")
            res_2d["aa"] = _fmt_minimal_aa(aa_2d_raw, dlss_2d_raw)
            res_vr["aa"] = _fmt_minimal_aa(aa_vr_raw, dlss_vr_raw)

            # 4. Max Frame Rate
            fps_2d = fro.get_block_val(r"TargetFrameRate\s+(\d+)", video, "0").strip()
            fps_vr = fro.get_block_val(r"TargetFrameRateVR\s+(\d+)", video, "0").strip()
            res_2d["max_fps"] = f"Max FPS : {fps_2d}" if (fps_2d.isdigit() and int(fps_2d) > 0) else "Max FPS : OFF"
            res_vr["max_fps"] = f"Max FPS : {fps_vr}" if (fps_vr.isdigit() and int(fps_vr) > 0) else "Max FPS : OFF"

            # 5. Texture Resolution (0=Ultra, 1=High, 2=Medium, 3=Low)
            tex_q_map = {"0": "Ultra", "1": "High", "2": "Medium", "3": "Low"}
            tex_2d_raw = fro.get_block_val(r"Quality\s+(\d+)", fro.extract_block(g2d, "{Texture"), "1")
            tex_vr_raw = fro.get_block_val(r"Quality\s+(\d+)", fro.extract_block(gvr, "{Texture"), "2")
            res_2d["textures"] = f"Textures : {tex_q_map.get(tex_2d_raw, 'High')}"
            res_vr["textures"] = f"Textures : {tex_q_map.get(tex_vr_raw, 'Medium')}"

            # 6. Volumetric Clouds (0=Low, 1=Medium, 2=High, 3=Ultra)
            q_map = {"0": "Low", "1": "Medium", "2": "High", "3": "Ultra"}
            cld_2d_raw = fro.get_block_val(r"Quality\s+(\d+)", fro.extract_block(g2d, "{VolumetricClouds"), "2")
            cld_vr_raw = fro.get_block_val(r"Quality\s+(\d+)", fro.extract_block(gvr, "{VolumetricClouds"), "2")
            res_2d["clouds"] = f"Clouds : {q_map.get(cld_2d_raw, 'High')}"
            res_vr["clouds"] = f"Clouds : {q_map.get(cld_vr_raw, 'High')}"
    except Exception:
        pass
    return {"2d": res_2d, "vr": res_vr}


_LATEST_TELEMETRY_BYTES: Optional[bytes] = None
_LATEST_TELEMETRY_TS: float = 0.0
_TELEMETRY_SNAPSHOT_EVENT = threading.Event()
_TELEMETRY_ONESHOT_ACTIVE: bool = False
_FALLBACK_TELEMETRY_BYTES: bytes = json.dumps({
    "app_running": True,
    "connected": True,
    "sim_connected": False,
    "msfs_active": False,
    "is_vr": False,
    "agl_ft": 0,
    "perf": {"displayed_fps": None, "fps": None, "main_thread_ms": None, "frame_pacing": "OPTIMAL"},
    "smart_lod": {"active": False, "enabled": False, "running": False, "current_tlod": 100, "current_olod": 100, "cloud_recovery": False, "cloud_label": "HIGH"},
    "displayed_fps": None,
    "base_fps": None,
    "main_thread_ms": None,
    "gpu_temp_c": 0,
    "cpu_temp_c": 0,
    "smart_lod_enabled": False,
    "smart_lod_running": False,
    "smart_lod_tlod": 100,
    "smart_lod_olod": 100,
    "smart_lod_tlod_manual": False,
    "smart_lod_olod_manual": False,
    "smart_lod_status": "Ready (Standby)",
    "cloud_recovery": False,
    "smart_lod_cloud_recovery": False,
    "cloud_label": "HIGH",
    "aircraft_live": {
        "connected": False,
        "lat": None,
        "lon": None,
        "heading_true": None,
        "altitude_ft": None,
        "ground_speed_kt": None,
        "ias_kt": None,
        "on_ground": None,
    },
    "leg_progress_pct": 0.0,
    "live_fuel_kg": None,
    "efb_reimport_notice": None,
    "dispatch_rotation": {"has_rotation": False},
}, ensure_ascii=True).encode("utf-8")


def _refresh_telemetry_snapshot_bytes() -> bytes:
    """Builds the full /api/telemetry JSON payload in the background and atomically swaps
    the pre-encoded UTF-8 bytes in RAM so HTTP GET /api/telemetry is 100% LOCK-FREE (<0.2ms)."""
    global _LATEST_TELEMETRY_BYTES, _LATEST_TELEMETRY_TS
    try:
        payload = RemoteApiHandler._build_telemetry_payload_dict()
        raw_bytes = json.dumps(payload, ensure_ascii=True).encode("utf-8")
        _LATEST_TELEMETRY_BYTES = raw_bytes
        _LATEST_TELEMETRY_TS = time.monotonic()
        return raw_bytes
    except Exception as e:
        print(f"[RemoteServer] Background telemetry snapshot error: {e}")
        if _LATEST_TELEMETRY_BYTES is None:
            _LATEST_TELEMETRY_BYTES = _FALLBACK_TELEMETRY_BYTES
            _LATEST_TELEMETRY_TS = time.monotonic()
        return _LATEST_TELEMETRY_BYTES


def _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller: bool = True) -> None:
    """Signals the 0.5s background telemetry snapshot builder to rebuild immediately.
    Never blocks the caller HTTP thread."""
    global _TELEMETRY_ONESHOT_ACTIVE
    _TELEMETRY_SNAPSHOT_EVENT.set()
    if run_inline_if_no_poller and (_telemetry_poller_thread is None or not _telemetry_poller_thread.is_alive()):
        if not _TELEMETRY_ONESHOT_ACTIVE:
            _TELEMETRY_ONESHOT_ACTIVE = True

            def _oneshot():
                global _TELEMETRY_ONESHOT_ACTIVE
                try:
                    _refresh_telemetry_snapshot_bytes()
                finally:
                    _TELEMETRY_ONESHOT_ACTIVE = False

            threading.Thread(
                target=_oneshot,
                daemon=True,
                name="SceneryXTelemetryOneShotRefresh",
            ).start()


def _panel_telemetry_background_loop():
    """Dedicated resilient background thread (2 Hz / 0.5s cadence) that refreshes hardware,
    SimConnect, Smart LOD, rotation clock, METAR enrichment, and pre-serializes the exact
    /api/telemetry JSON bytes into RAM so HTTP GET /api/telemetry NEVER acquires a lock and
    ALWAYS responds in <1ms even if SimConnect/WMI/METAR stalls."""
    global _CACHED_PANEL_TELEMETRY, _CACHED_LOD_STATUS, _CACHED_ACTIVE_HIGHLIGHTS, _CACHED_ROLLING_CACHE_GB, _server_thread
    tick_count = 0
    while not _telemetry_poller_stop.is_set():
        try:
            try:
                import flight_perf_tracker
                if hasattr(flight_perf_tracker, "BLACKBOX") and flight_perf_tracker.BLACKBOX:
                    if hasattr(flight_perf_tracker.BLACKBOX, "get_panel_telemetry"):
                        snap = flight_perf_tracker.BLACKBOX.get_panel_telemetry()
                    else:
                        snap = flight_perf_tracker.BLACKBOX.get_telemetry()
                    if snap:
                        _CACHED_PANEL_TELEMETRY = dict(snap)
            except Exception:
                pass
            try:
                import flight_lod_controller
                lod_ctrl = flight_lod_controller.get_smart_lod_controller()
                if lod_ctrl:
                    st = lod_ctrl.get_status()
                    if st:
                        _CACHED_LOD_STATUS = dict(st)
            except Exception:
                pass
            try:
                refresh_dispatch_rotation_live_clock()
            except Exception:
                pass
            try:
                import flight_resume
                flight_resume.tick()
            except Exception as _fr_err:
                sx_log.swallowed("flight_remote_server.poller.flight_resume", _fr_err)
            if tick_count % 10 == 0:
                try:
                    import flight_memory_engine
                    import flight_rig_optimizer as _fro_bg
                    mem_bg = flight_memory_engine.get_memory_engine()
                    if mem_bg and not mem_bg.is_attached and _fro_bg._is_msfs_running_now():
                        mem_bg.attach(read_only_handle=True)
                except Exception:
                    pass
            if tick_count % 5 == 0 or not _CACHED_ACTIVE_HIGHLIGHTS or _CACHED_ROLLING_CACHE_GB is None:
                try:
                    _CACHED_ACTIVE_HIGHLIGHTS = _compute_active_highlights_snapshot()
                except Exception:
                    pass
                try:
                    import flight_rig_optimizer as _fro_rc
                    _CACHED_ROLLING_CACHE_GB = _fro_rc.get_active_rolling_cache_size_gib()
                except Exception:
                    pass
                try:
                    import scanner
                    st_cfg = scanner.get_settings()
                    if isinstance(st_cfg, dict) and st_cfg.get("language") in ("en", "fr"):
                        global _CURRENT_LANGUAGE
                        _CURRENT_LANGUAGE = st_cfg["language"]
                except Exception:
                    pass

            # Atomic lock-free telemetry JSON byte snapshot refresh (never blocks HTTP threads!)
            _refresh_telemetry_snapshot_bytes()

            # Server thread self-healing watchdog
            if (
                _server_instance is not None
                and _server_thread is not None
                and not _server_thread.is_alive()
                and not _telemetry_poller_stop.is_set()
            ):
                try:
                    print("[RemoteServer] Watchdog detected stopped HTTP server thread - restarting serve_forever")
                    _server_thread = threading.Thread(
                        target=_server_instance.serve_forever,
                        daemon=True,
                        name="SceneryXRemoteServer",
                    )
                    _server_thread.start()
                except Exception as _wd_err:
                    print(f"[RemoteServer] Watchdog restart notice: {_wd_err}")
        except Exception as _loop_err:
            print(f"[RemoteServer] Telemetry background loop guard: {_loop_err}")

        tick_count += 1
        _TELEMETRY_SNAPSHOT_EVENT.wait(0.5)
        _TELEMETRY_SNAPSHOT_EVENT.clear()


import socket


class LoopbackThreadingServer(socketserver.ThreadingMixIn, HTTPServer):
    """Multi-threaded HTTP server bound to the IPv4 loopback only (never reachable from the LAN)."""
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128


class LoopbackV6ThreadingServer(LoopbackThreadingServer):
    """Same server on the IPv6 loopback (::1) so that `http://localhost:8383` works when localhost resolves to ::1."""
    address_family = socket.AF_INET6


# Backward-compatible aliases (the server used to be dual-stack on all interfaces; it is now loopback only).
DualStackThreadingServer = LoopbackThreadingServer
ThreadingSimpleServer = LoopbackThreadingServer

MAX_REQUEST_BODY_BYTES = 16 * 1024 * 1024  # > MAX_DUTY_CARD_PNG_BYTES (12 MB) once base64-encoded


import urllib.parse

class RemoteApiHandler(SimpleHTTPRequestHandler):
    """Handler HTTP REST multi-thread avec support CORS complet pour CoherentGT."""

    def setup(self):
        try:
            if self.request is not None:
                self.request.settimeout(4.0)
        except Exception:
            pass
        super().setup()

    def log_message(self, format, *args):
        # Silence standard HTTP logs to avoid cluttering console
        pass

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", _las.cors_allow_origin(self.headers.get("Origin") if self.headers else None))
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Requested-With, Accept, Origin, Range, " + _las.TOKEN_HEADER)
        self.send_header("Access-Control-Max-Age", "86400")
        self.send_header("Connection", "close")
        super().end_headers()

    def _guard(self, method: str) -> bool:
        """Applies local_api_security policy; answers 403 and returns False when the request is refused."""
        allowed, reason = _las.evaluate_request(method, self.path, self.headers)
        if allowed:
            return True
        try:
            print(
                f"[RemoteServer] Blocked {method} {urllib.parse.urlparse(self.path).path} "
                f"({reason}; origin={self.headers.get('Origin')!r})"
            )
        except Exception:
            pass
        self._send_json(403, {"status": "error", "error": "forbidden", "reason": reason})
        return False

    def _body_length(self) -> int:
        """Content-Length bounded to MAX_REQUEST_BODY_BYTES (raises ValueError, handled by callers' try/except)."""
        length = int(self.headers.get("Content-Length") or 0)
        if length < 0 or length > MAX_REQUEST_BODY_BYTES:
            raise ValueError("Request body too large")
        return length

    def do_OPTIONS(self):
        if not _las.host_is_loopback(self.headers.get("Host")):
            self.close_connection = True
            self._send_json(403, {"status": "error", "error": "forbidden", "reason": "bad_host"})
            return
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        if not self._guard("GET"):
            return
        parsed = urllib.parse.urlparse(self.path)
        clean_path = parsed.path
        if clean_path in ("/api/telemetry", "/telemetry"):
            self._handle_get_telemetry()
        elif clean_path in ("/api/status", "/status"):
            self._send_json(200, {"status": "ok", "app": "SceneryX"})
        elif clean_path in ("/api/foqa/runway_health", "/foqa/runway_health"):
            try:
                import foqa_capture
                diag = foqa_capture.get_runway_thresholds_diagnostic(("LSGG", "LFPO", "KJFK"))
                self._send_json(200, {"status": "ok", **diag})
            except Exception as e:
                self._send_json(500, {"status": "error", "error": str(e)})
        elif clean_path in ("/api/smart_lod/set_lod", "/smart_lod/set_lod"):
            query_params = urllib.parse.parse_qs(parsed.query)
            params = {}
            if "tlod" in query_params:
                try:
                    params["tlod"] = float(query_params["tlod"][0])
                except ValueError:
                    pass
            if "olod" in query_params:
                try:
                    params["olod"] = float(query_params["olod"][0])
                except ValueError:
                    pass
            self._handle_smart_lod_set_lod(params)
        elif clean_path in ("/api/smart_lod/reset_override", "/smart_lod/reset_override", "/api/smart_lod/reset_to_profile", "/smart_lod/reset_to_profile"):
            query_params = urllib.parse.parse_qs(parsed.query)
            axis = query_params.get("axis", ["all"])[0]
            self._handle_smart_lod_reset_to_profile({"axis": axis})
        elif clean_path in ("/api/smart_lod/axis_config", "/smart_lod/axis_config"):
            query_params = urllib.parse.parse_qs(parsed.query)
            mode = query_params.get("mode", ["2D"])[0]
            try:
                import flight_lod_controller
                st = flight_lod_controller.get_smart_lod_axis_state(mode)
                self._send_json(200, st)
            except Exception as e:
                self._send_json(500, {"error": str(e)})
        elif clean_path in ("/api/smart_lod/toggle", "/smart_lod/toggle"):
            query_params = urllib.parse.parse_qs(parsed.query)
            params = {}
            if "enabled" in query_params:
                params["enabled"] = query_params["enabled"][0].lower() in ("1", "true", "yes", "on")
            self._handle_smart_lod_toggle(params)
        elif clean_path in ("/api/smart_lod/cloud_recovery", "/smart_lod/cloud_recovery"):
            query_params = urllib.parse.parse_qs(parsed.query)
            params = {}
            if "enabled" in query_params:
                params["enabled"] = query_params["enabled"][0].lower() in ("1", "true", "yes", "on")
            self._handle_smart_lod_cloud_recovery(params)
        elif clean_path in ("/api/dispatch/challenging_airports", "/dispatch/challenging_airports"):
            try:
                import challenging_airports
                data = challenging_airports.get_all_challenging_airports()
                self._send_json(200, {"status": "ok", "count": len(data), "airports": data})
            except Exception as e:
                self._send_json(500, {"status": "error", "error": str(e)})
        elif clean_path in ("/api/dispatch/weather_batch", "/dispatch/weather_batch"):
            query_params = urllib.parse.parse_qs(parsed.query)
            raw_icaos = query_params.get("icaos", [""])[0]
            icaos = [x.strip().upper() for x in raw_icaos.split(",") if x.strip()]
            try:
                import dispatch_engine
                wx = dispatch_engine.get_cached_or_fetch_weather_batch(
                    icaos[:40],
                    force_refresh=False,
                    network_fetch=True,
                )
                if isinstance(wx, dict):
                    for _wic, _wobj in wx.items():
                        _seed_metar_cache_from_dispatch_weather_dict(_wic, _wobj)
                self._send_json(200, {"status": "ok", "weather": wx})
            except Exception as e:
                self._send_json(500, {"status": "error", "error": str(e)})
        elif clean_path in ("/api/dispatch/sync_sim_clock", "/dispatch/sync_sim_clock"):
            res = sync_dispatch_rotation_to_sim_clock()
            self._send_json(200, res)
        elif clean_path in ("/api/dispatch/ready_now", "/dispatch/ready_now", "/api/rotation/ready_now", "/rotation/ready_now"):
            res = snap_current_leg_ready_now()
            self._send_json(200, res)
        elif clean_path in ("/api/dispatch/pause", "/dispatch/pause", "/api/rotation/pause", "/rotation/pause"):
            q_p = urllib.parse.parse_qs(parsed.query)
            p_mode = str((q_p.get("mode") or ["timer_only"])[0] or "timer_only").strip().lower()
            res = pause_dispatch_rotation(mode=p_mode)
            self._send_json(200, res)
        elif clean_path in ("/api/dispatch/hold", "/dispatch/hold"):
            res = hold_dispatch_rotation_turnaround()
            self._send_json(200, res)
        elif clean_path in ("/api/dispatch/resume", "/dispatch/resume", "/api/rotation/resume", "/rotation/resume"):
            res = resume_dispatch_rotation()
            self._send_json(200, res)
        elif clean_path in ("/api/rotation/saved_hold", "/rotation/saved_hold"):
            res = load_saved_rotation_hold()
            self._send_json(200, res)
        elif clean_path in ("/api/dispatch/persistence", "/dispatch/persistence"):
            res = load_last_dispatch_selection()
            self._send_json(200, res)
        elif clean_path in ("/api/rotation/navlog", "/rotation/navlog"):
            res = get_active_leg_navlog_snapshot()
            self._send_json(200, res)
        elif clean_path in ("/api/rotation/reposition_saved_stand", "/rotation/reposition_saved_stand"):
            res = reposition_to_saved_stand()
            self._send_json(200, res)
        elif clean_path in ("/api/dispatch/discard", "/dispatch/discard"):
            res = discard_active_rotation()
            self._send_json(200, res)
        elif clean_path in ("/api/dispatch/set_sim_clock", "/dispatch/set_sim_clock"):
            res = set_sim_clock_to_custom_std()
            self._send_json(200, res)
        elif clean_path in ("/api/dispatch/generate_leg_ofp", "/dispatch/generate_leg_ofp", "/api/dispatch/next_leg_ofp", "/dispatch/next_leg_ofp"):
            query_params = urllib.parse.parse_qs(parsed.query)
            params = {}
            if "leg_index" in query_params:
                try:
                    params["leg_index"] = int(query_params["leg_index"][0])
                except ValueError:
                    pass
            for qk in ("eobt_mode", "dep_hhmm", "turnaround_mins", "altn", "ci", "fl", "reset_overrides"):
                if qk in query_params and query_params[qk]:
                    params[qk] = query_params[qk][0]
            self._handle_dispatch_generate_leg_ofp(params)
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
        elif clean_path in ("/api/pilot_hub/analytics", "/pilot_hub/analytics"):
            query_params = urllib.parse.parse_qs(parsed.query)
            q_period = query_params.get("period", ["ALL"])[0]
            try:
                import logbook_db
                import flight_points_engine
                import pilot_badges_engine
                payload = logbook_db.get_pilot_hub_analytics(period=q_period)
                payload = flight_points_engine.enrich_analytics_payload(payload)
                payload = pilot_badges_engine.enrich_analytics_with_badges(payload)
                self._send_json(200, payload)
            except Exception as e:
                self._send_json(500, {"status": "error", "error": str(e)})
        elif clean_path.startswith("/assets/badges/") or clean_path.startswith("/api/pilot_hub/badge_asset/"):
            raw_seg = clean_path.rsplit("/", 1)[-1]
            self._handle_serve_badge_asset(raw_seg)
        elif clean_path in ("/api/pilot_hub/community_profile", "/pilot_hub/community_profile"):
            try:
                import leaderboard_sync
                ident = leaderboard_sync.load_local_identity()
                self._send_json(200, {
                    "status": "ok",
                    "profile": ident,
                    "cloud_configured": True,
                })
            except Exception as e:
                self._send_json(500, {"status": "error", "error": str(e)})
        elif clean_path in ("/api/pilot_hub/leaderboard", "/pilot_hub/leaderboard"):
            query_params = urllib.parse.parse_qs(parsed.query)
            q_cat = query_params.get("category", ["career_points"])[0]
            try:
                q_lim = int(query_params.get("limit", ["50"])[0])
            except (TypeError, ValueError):
                q_lim = 50
            try:
                import leaderboard_sync
                payload = leaderboard_sync.get_community_leaderboard(category=q_cat, limit=q_lim)
                self._send_json(200, payload)
            except Exception as e:
                self._send_json(500, {"status": "error", "error": str(e)})
        elif clean_path in ("/api/logbook", "/logbook"):
            query_params = urllib.parse.parse_qs(parsed.query)
            q_search = query_params.get("search", [""])[0]
            q_status = query_params.get("status", ["ALL"])[0]
            q_sort = query_params.get("sort", ["newest"])[0]
            try:
                q_limit = int(query_params.get("limit", ["500"])[0])
            except Exception:
                q_limit = 500
            try:
                import logbook_db
                import flight_points_engine
                import pilot_badges_engine
                flights = logbook_db.list_flights(search=q_search, status_filter=q_status, sort=q_sort, limit=q_limit)
                kpis = logbook_db.get_logbook_kpis()
                rotations = logbook_db.list_rotations()
                enriched = flight_points_engine.enrich_logbook_payload(flights, kpis=kpis, rotations=rotations)
                enriched = pilot_badges_engine.enrich_logbook_with_badges(enriched)
                self._send_json(200, enriched)
            except Exception as e:
                self._send_json(500, {"status": "error", "error": str(e)})
        elif clean_path.startswith("/api/airline_logo/") or clean_path.startswith("/airline_logo/"):
            raw_seg = clean_path.rsplit("/", 1)[-1]
            query_params = urllib.parse.parse_qs(parsed.query)
            q_iata = query_params.get("iata", [""])[0]
            self._handle_get_airline_logo(raw_seg, iata=q_iata)
        elif clean_path in ("/panel", "/panel/", "/preview", "/preview/"):
            self._handle_serve_panel_file("index.html")
        elif clean_path.startswith("/panel/"):
            rel = clean_path[len("/panel/"):]
            self._handle_serve_panel_file(rel)
        elif clean_path.startswith("/in_game_panel/"):
            rel = clean_path[len("/in_game_panel/"):]
            self._handle_serve_panel_file(rel)
        else:
            self._send_json(404, {"error": "Not found", "path": self.path})

    def do_DELETE(self):
        if not self._guard("DELETE"):
            return
        parsed = urllib.parse.urlparse(self.path)
        clean_path = parsed.path.rstrip("/")
        if clean_path in ("/api/dispatch/persistence", "/dispatch/persistence"):
            res = delete_last_dispatch_selection()
            update_dispatch_rotation_state({"has_rotation": False, "legs": []})
            self._send_json(200, res)
        elif clean_path.startswith("/api/logbook/") or clean_path.startswith("/logbook/"):
            tail = clean_path.rsplit("/", 1)[-1]
            try:
                fid = int(tail)
                import logbook_db
                deleted = logbook_db.delete_flight(fid)
                kpis = logbook_db.get_logbook_kpis()
                self._send_json(200, {"status": "ok", "deleted": deleted, "id": fid, "kpis": kpis})
            except ValueError:
                self._send_json(400, {"status": "error", "error": "Invalid flight id"})
            except Exception as e:
                self._send_json(500, {"status": "error", "error": str(e)})
        else:
            self._send_json(404, {"error": "Not found", "path": self.path})

    def do_POST(self):
        if not self._guard("POST"):
            return
        parsed = urllib.parse.urlparse(self.path)
        clean_path = parsed.path
        if clean_path in ("/api/smart_lod/toggle", "/smart_lod/toggle"):
            query_params = urllib.parse.parse_qs(parsed.query)
            params = {}
            if "enabled" in query_params:
                params["enabled"] = query_params["enabled"][0].lower() in ("1", "true", "yes", "on")
            self._handle_smart_lod_toggle(params)
        elif clean_path in ("/api/smart_lod/set_lod", "/smart_lod/set_lod"):
            try:
                length = self._body_length()
                body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
                params = json.loads(body)
            except Exception:
                params = {}
            self._handle_smart_lod_set_lod(params)
        elif clean_path in ("/api/smart_lod/reset_override", "/smart_lod/reset_override", "/api/smart_lod/reset_to_profile", "/smart_lod/reset_to_profile"):
            try:
                length = self._body_length()
                body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
                params = json.loads(body)
            except Exception:
                params = {}
            if "axis" not in params:
                parsed = urllib.parse.urlparse(self.path)
                query_params = urllib.parse.parse_qs(parsed.query)
                params["axis"] = query_params.get("axis", ["all"])[0]
            self._handle_smart_lod_reset_to_profile(params)
        elif clean_path in ("/api/smart_lod/axis_config", "/smart_lod/axis_config"):
            try:
                length = self._body_length()
                body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
                params = json.loads(body)
            except Exception:
                params = {}
            try:
                import flight_lod_controller
                st = flight_lod_controller.set_smart_lod_axis_state(
                    params.get("mode", "2D"),
                    params.get("axis", "tlod"),
                    enabled=params.get("enabled"),
                    target=params.get("target"),
                    altitude=params.get("altitude"),
                    base=params.get("base")
                )
                try:
                    global _CACHED_LOD_STATUS
                    _CACHED_LOD_STATUS = dict(flight_lod_controller.get_smart_lod_controller().get_status())
                except Exception:
                    pass
                self._send_json(200, st)
            except Exception as e:
                self._send_json(500, {"error": str(e)})
        elif clean_path in ("/api/smart_lod/cloud_recovery", "/smart_lod/cloud_recovery"):
            try:
                length = self._body_length()
                body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
                params = json.loads(body)
            except Exception:
                params = {}
            self._handle_smart_lod_cloud_recovery(params)
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
        elif clean_path in ("/api/smart_lod/apply_live_graphics", "/smart_lod/apply_live_graphics"):
            try:
                length = self._body_length()
                body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
                params = json.loads(body)
            except Exception:
                params = {}
            self._handle_apply_live_graphics(params)
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
        elif clean_path in ("/api/smart_lod/save_pins", "/smart_lod/save_pins"):
            try:
                length = self._body_length()
                body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
                params = json.loads(body)
            except Exception:
                params = {}
            self._handle_save_pins(params)
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
        elif clean_path in ("/api/panel/ui_prefs", "/panel/ui_prefs"):
            try:
                length = self._body_length()
                body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
                params = json.loads(body)
            except Exception:
                params = {}
            saved_sec = save_vr_panel_sections(params)
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
            self._send_json(200, {"success": True, "panel_sections": saved_sec})
        elif clean_path in ("/api/gsx/state", "/gsx/state"):
            try:
                length = self._body_length()
                body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
                params = json.loads(body)
            except Exception:
                params = {}
            gsx_st = update_gsx_live_state(params)
            self._send_json(200, {"success": True, "gsx_state": gsx_st})
        elif clean_path in ("/api/blackbox/toggle", "/blackbox/toggle"):
            self._handle_blackbox_toggle()
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
        elif clean_path in ("/api/dispatch/estimate_points", "/dispatch/estimate_points"):
            try:
                length = self._body_length()
                body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
                params = json.loads(body)
            except Exception:
                params = {}
            try:
                import flight_points_engine
                res = flight_points_engine.estimate_rotation_points(
                    legs=params.get("legs") or [],
                    visited_icaos=params.get("visited_icaos"),
                    mode=str(params.get("mode") or "ESTIMATED").upper(),
                )
                self._send_json(200, res)
            except Exception as e:
                self._send_json(500, {"status": "error", "error": str(e)})
        elif clean_path in ("/api/dispatch/sync_sim_clock", "/dispatch/sync_sim_clock"):
            res = sync_dispatch_rotation_to_sim_clock()
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
            self._send_json(200, res)
        elif clean_path in ("/api/dispatch/ready_now", "/dispatch/ready_now", "/api/rotation/ready_now", "/rotation/ready_now"):
            res = snap_current_leg_ready_now()
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
            self._send_json(200, res)
        elif clean_path in (
            "/api/rotation/dismiss_reimport_notice",
            "/rotation/dismiss_reimport_notice",
            "/api/dispatch/dismiss_reimport_notice",
            "/dispatch/dismiss_reimport_notice",
        ):
            res = dismiss_efb_reimport_notice()
            self._send_json(200, res)
        elif clean_path in ("/api/dispatch/sync_ofp", "/dispatch/sync_ofp"):
            try:
                length = self._body_length()
                body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
                params = json.loads(body)
            except Exception:
                params = {}
            ofp_obj = params.get("ofp_briefing") if isinstance(params.get("ofp_briefing"), dict) else (params if isinstance(params, dict) and params.get("orig_icao") else None)
            pref_idx = params.get("leg_index") if isinstance(params, dict) else None
            if ofp_obj:
                sync_latest_simbrief_ofp_briefing(ofp_obj, preferred_leg_idx=pref_idx)
                self._send_json(200, {"status": "ok", "rotation": get_dispatch_rotation_telemetry_snapshot()})
            else:
                self._send_json(400, {"status": "error", "message": "Missing valid ofp_briefing payload."})
        elif clean_path in ("/api/dispatch/pause", "/dispatch/pause", "/api/rotation/pause", "/rotation/pause"):
            try:
                length = self._body_length()
                body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
                params = json.loads(body) if body else {}
            except Exception:
                params = {}
            p_mode = str((params or {}).get("mode") or "timer_only").strip().lower()
            res = pause_dispatch_rotation(mode=p_mode)
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
            self._send_json(200, res)
        elif clean_path in ("/api/dispatch/hold", "/dispatch/hold"):
            res = hold_dispatch_rotation_turnaround()
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
            self._send_json(200, res)
        elif clean_path in ("/api/dispatch/resume", "/dispatch/resume", "/api/rotation/resume", "/rotation/resume"):
            res = resume_dispatch_rotation()
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
            self._send_json(200, res)
        elif clean_path in ("/api/rotation/save_hold", "/rotation/save_hold"):
            res = save_rotation_hold_snapshot(reason="api_save_hold")
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
            self._send_json(200, res)
        elif clean_path in ("/api/rotation/resume_hold", "/rotation/resume_hold"):
            res = resume_saved_rotation_hold(auto_regen_ofp=True)
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
            self._send_json(200, res)
        elif clean_path in ("/api/rotation/discard_hold", "/rotation/discard_hold"):
            res = discard_active_rotation()
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
            self._send_json(200, res)
        elif clean_path in ("/api/rotation/reposition_saved_stand", "/rotation/reposition_saved_stand"):
            res = reposition_to_saved_stand()
            self._send_json(200, res)
        elif clean_path in ("/api/dispatch/persistence", "/dispatch/persistence"):
            try:
                length = self._body_length()
                body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
                params = json.loads(body) if body else {}
            except Exception:
                params = {}
            res = save_last_dispatch_selection(params, sync_runtime=True)
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
            self._send_json(200, res)
        elif clean_path in ("/api/dispatch/persistence/clear", "/dispatch/persistence/clear"):
            res = delete_last_dispatch_selection()
            update_dispatch_rotation_state({"has_rotation": False, "legs": []})
            self._send_json(200, res)
        elif clean_path in ("/api/dispatch/discard", "/dispatch/discard"):
            res = discard_active_rotation()
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
            self._send_json(200, res)
        elif clean_path in ("/api/dispatch/set_sim_clock", "/dispatch/set_sim_clock"):
            res = set_sim_clock_to_custom_std()
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
            self._send_json(200, res)
        elif clean_path in ("/api/dispatch/generate_leg_ofp", "/dispatch/generate_leg_ofp", "/api/dispatch/next_leg_ofp", "/dispatch/next_leg_ofp"):
            try:
                length = self._body_length()
                body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
                params = json.loads(body)
            except Exception:
                params = {}
            if "leg_index" not in params:
                query_params = urllib.parse.parse_qs(parsed.query)
                if "leg_index" in query_params:
                    try:
                        params["leg_index"] = int(query_params["leg_index"][0])
                    except ValueError:
                        pass
            self._handle_dispatch_generate_leg_ofp(params)
            _request_immediate_telemetry_snapshot_refresh(run_inline_if_no_poller=True)
        elif clean_path in ("/api/pilot_hub/community_profile", "/pilot_hub/community_profile"):
            try:
                length = self._body_length()
                body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
                params = json.loads(body)
            except Exception:
                params = {}
            try:
                import leaderboard_sync
                upd = params if isinstance(params, dict) else {}
                raw_cs = upd.get("callsign") if "callsign" in upd else upd.get("pilot_handle", "")
                res = leaderboard_sync.save_local_callsign(raw_cs)
                if res.get("status") == "ok":
                    leaderboard_sync.sync_leaderboard_profile_async()
                code = 200 if res.get("status") == "ok" else 400
                self._send_json(code, res)
            except Exception as e:
                self._send_json(500, {"status": "error", "error": str(e)})
        elif clean_path in ("/api/pilot_hub/leaderboard/sync", "/pilot_hub/leaderboard/sync"):
            try:
                import leaderboard_sync
                res = leaderboard_sync.sync_leaderboard_profile()
                self._send_json(200, res)
            except Exception as e:
                self._send_json(500, {"status": "error", "error": str(e)})
        elif clean_path in ("/api/pilot_hub/reset_logbook", "/pilot_hub/reset_logbook"):
            try:
                import leaderboard_sync
                res = leaderboard_sync.reset_pilot_logbook(sync_supabase=True, sync_async=True)
                code = 200 if res.get("ok") else 500
                self._send_json(code, res)
            except Exception as e:
                self._send_json(500, {"ok": False, "status": "error", "message": str(e)})
        elif clean_path in ("/api/pilot_hub/save_duty_card", "/pilot_hub/save_duty_card"):
            try:
                length = self._body_length()
                body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
                params = json.loads(body)
            except Exception:
                params = {}
            try:
                import duty_share_client
                action = str(params.get("action") or "save").strip().lower()
                png_b64 = str(params.get("png_base64") or "")
                fname_hint = str(params.get("filename") or "")
                if action == "copy":
                    res = duty_share_client.copy_duty_card_png_to_clipboard(png_b64)
                else:
                    res = duty_share_client.save_duty_card_png(png_b64, filename_hint=fname_hint)
                code = 200 if res.get("status") == "ok" else 400
                self._send_json(code, res)
            except ValueError as ve:
                self._send_json(400, {"status": "error", "error": str(ve)})
            except Exception as e:
                self._send_json(500, {"status": "error", "error": str(e)})
        else:
            self._send_json(404, {"error": "Not found", "path": self.path})

    def _send_raw_json_bytes(self, status_code: int, body: bytes):
        try:
            self.close_connection = True
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, OSError):
            # Client (e.g. CoherentGT panel hide/abort) closed socket cleanly; never hang or spam!
            pass
        except Exception as e:
            print(f"[RemoteServer] Error sending raw JSON: {e}")

    def _send_json(self, status_code: int, data: Dict[str, Any]):
        try:
            body = json.dumps(data, ensure_ascii=True).encode("utf-8")
            self._send_raw_json_bytes(status_code, body)
        except Exception as e:
            print(f"[RemoteServer] Error serializing JSON: {e}")

    def _handle_get_airline_logo(self, raw_icao: str, iata: str = ""):
        import re as _re
        clean_seg = urllib.parse.unquote(str(raw_icao or "")).strip()
        if clean_seg.lower().endswith(".png"):
            clean_seg = clean_seg[:-4]
        if not _re.fullmatch(r"[A-Za-z0-9]{2,4}", clean_seg):
            self._send_json(400, {"status": "invalid_icao"})
            return
        icao_u = clean_seg.upper()
        iata_u = _re.sub(r"[^A-Za-z0-9]", "", str(iata or "")).upper()[:2]
        override_dir = getattr(self.server, "airline_logo_cache_dir", None)
        allow_net = getattr(self.server, "airline_logo_allow_network", True)
        raw_png = resolve_airline_logo_png_bytes(
            icao_u,
            iata=iata_u,
            cache_dir=override_dir,
            allow_network=bool(allow_net),
        )
        if not raw_png:
            self._send_json(404, {"status": "not_found", "icao": icao_u})
            return
        try:
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(raw_png)))
            self.send_header("Connection", "close")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.end_headers()
            self.wfile.write(raw_png)
            self.wfile.flush()
        except Exception as e:
            print(f"[RemoteServer] Error sending airline logo {icao_u}: {e}")

    def _handle_serve_badge_asset(self, raw_name: str):
        try:
            import pilot_badges_engine
            seg = urllib.parse.unquote(str(raw_name or "")).strip()
            if not seg or "/" in seg or "\\" in seg or ".." in seg:
                self._send_json(400, {"error": "Invalid badge asset name"})
                return
            lower_seg = seg.lower()
            if lower_seg.endswith(".png") or lower_seg.endswith(".svg"):
                stem = lower_seg.rsplit(".", 1)[0]
                ext = lower_seg.rsplit(".", 1)[1]
                # Try exact requested extension first, then fall back to auto .png -> .svg resolver
                found = None
                if ext == "png":
                    resolved = pilot_badges_engine.resolve_badge_asset_file(stem)
                    if resolved and resolved[0].lower().endswith(".png"):
                        found = resolved
                if not found:
                    found = pilot_badges_engine.resolve_badge_asset_file(stem)
            else:
                found = pilot_badges_engine.resolve_badge_asset_file(lower_seg)

            if not found or not os.path.isfile(found[0]):
                self._send_json(404, {"error": "Badge asset not found", "asset": seg})
                return

            file_path, content_type = found
            with open(file_path, "rb") as f:
                data = f.read()
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)
            self.wfile.flush()
        except Exception as e:
            self._send_json(500, {"error": str(e)})

    def _handle_serve_panel_file(self, rel_path: str):
        import os
        base_dir = os.path.normpath(os.path.join(os.path.dirname(__file__), "web", "in_game_panel"))
        file_path = os.path.normpath(os.path.join(base_dir, rel_path.lstrip("/\\")))
        if not (file_path == base_dir or file_path.startswith(base_dir + os.sep)) or not os.path.exists(file_path) or os.path.isdir(file_path):
            self._send_json(404, {"error": "File not found", "path": rel_path})
            return
        content_type = "text/plain"
        if file_path.endswith(".html"):
            content_type = "text/html; charset=utf-8"
        elif file_path.endswith(".css"):
            content_type = "text/css; charset=utf-8"
        elif file_path.endswith(".js"):
            content_type = "application/javascript; charset=utf-8"
        elif file_path.endswith(".svg"):
            content_type = "image/svg+xml"
        try:
            with open(file_path, "rb") as f:
                data = f.read()
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.end_headers()
            self.wfile.write(data)
            self.wfile.flush()
        except Exception as e:
            self._send_json(500, {"error": str(e)})

    def _handle_get_telemetry(self):
        """100% LOCK-FREE HTTP GET /api/telemetry handler.
        Reads the pre-serialized UTF-8 snapshot bytes directly from RAM (<0.2 ms)
        without acquiring ANY lock or calling SimConnect/WMI/RAM/SQLite/METAR."""
        raw_bytes = _LATEST_TELEMETRY_BYTES
        if raw_bytes is None:
            if _telemetry_poller_thread is not None and _telemetry_poller_thread.is_alive():
                raw_bytes = _FALLBACK_TELEMETRY_BYTES
                _TELEMETRY_SNAPSHOT_EVENT.set()
            else:
                raw_bytes = _refresh_telemetry_snapshot_bytes()
        self._send_raw_json_bytes(200, raw_bytes)

    @staticmethod
    def _build_telemetry_payload_dict() -> Dict[str, Any]:
        try:
            import sys
            # 1. Performance Tracker Telemetry (non-blocking from background thread snapshot)
            telem = dict(_CACHED_PANEL_TELEMETRY) if _CACHED_PANEL_TELEMETRY else {}
            try:
                fpt = sys.modules.get("flight_perf_tracker")
                if fpt and hasattr(fpt, "BLACKBOX") and fpt.BLACKBOX:
                    telem["is_tracking"] = bool(fpt.BLACKBOX.is_running)
                    sc_client = getattr(fpt, "SIMCONNECT_CLIENT", None)
                    sc_data = sc_client.get_data() if sc_client else {}
                    if sc_data.get("connected"):
                        telem["simconnect_connected"] = True
                        if sc_data.get("active_sim_rate") is not None:
                            telem["active_sim_rate"] = int(sc_data.get("active_sim_rate") or 1)
                        if sc_data.get("fuel_total_kg") is not None:
                            try:
                                _sc_fk = float(sc_data.get("fuel_total_kg"))
                                if _sc_fk >= 0.0:
                                    telem["live_fuel_kg"] = int(round(_sc_fk))
                            except Exception:
                                pass
                    if sc_data.get("connected") and sc_data.get("base_fps") is not None:
                        telem["displayed_fps"] = sc_data.get("displayed_fps")
                        telem["base_fps"] = sc_data.get("base_fps")
                        telem["fg_mode"] = sc_data.get("fg_mode", "NATIVE")
                        telem["fg_multiplier"] = sc_data.get("fg_multiplier", 1)
                        telem["main_thread_ms"] = sc_data.get("frame_time_ms")
                        telem["agl_ft"] = sc_data.get("agl_ft")
                        telem["simconnect_connected"] = True
            except Exception as e:
                print(f"[RemoteServer] Telemetry error: {e}")

            # 2. Smart LOD Status (non-blocking from background thread snapshot + live RAM state)
            lod_status = dict(_CACHED_LOD_STATUS) if _CACHED_LOD_STATUS else {}
            cur_tlod = lod_status.get("current_tlod_setpoint")
            cur_olod = lod_status.get("current_olod_setpoint")
            lod_ctrl = None
            mem = None
            try:
                flc = sys.modules.get("flight_lod_controller")
                if flc and getattr(flc, "_global_controller", None) is not None:
                    lod_ctrl = flc._global_controller
                    is_ext = bool(lod_ctrl.config.get("external_autofps", False) or (lod_ctrl.config.get("source") == "external_autofps") or lod_status.get("autofps_conflict", False))
                    lod_status["enabled"] = bool(lod_ctrl.config.get("enabled", False) and not is_ext)
                    lod_status["is_running"] = bool(lod_ctrl.is_running and not is_ext)
                    lod_status["external_autofps"] = is_ext
                    cur_tlod = round(lod_ctrl.current_tlod_setpoint, 1)
                    cur_olod = round(lod_ctrl.current_olod_setpoint, 1)
                    lod_status["current_tlod_setpoint"] = cur_tlod
                    lod_status["current_olod_setpoint"] = cur_olod
                    if getattr(lod_ctrl, "manual_olod", None) is not None:
                        cur_olod = lod_ctrl.manual_olod
                    if getattr(lod_ctrl, "manual_tlod", None) is not None:
                        cur_tlod = lod_ctrl.manual_tlod
            except Exception:
                pass

            # Check module-level manual LOD cache as persistent safety net
            if _LAST_MANUAL_LOD.get("tlod") is not None:
                cur_tlod = _LAST_MANUAL_LOD["tlod"]
            if _LAST_MANUAL_LOD.get("olod") is not None:
                cur_olod = _LAST_MANUAL_LOD["olod"]

            # Try direct memory engine read if available and not actively regulated
            try:
                fme = sys.modules.get("flight_memory_engine")
                if fme and getattr(fme, "_global_memory_engine", None) is not None:
                    mem = fme._global_memory_engine
                    if mem.is_attached and not mem.safe_read_only:
                        mem_tlod = mem.read_tlod()
                        mem_olod = mem.read_olod()
                        if mem_tlod is not None and "tlod" not in _LAST_MANUAL_LOD and not (lod_status.get("enabled") and lod_status.get("is_running")):
                            cur_tlod = mem_tlod
                        if mem_olod is not None and "olod" not in _LAST_MANUAL_LOD and not (lod_status.get("enabled") and lod_status.get("is_running")):
                            cur_olod = mem_olod
            except Exception:
                pass

            # Fallback to telemetry LOD if available
            if cur_tlod is None and telem.get("tlod") is not None:
                cur_tlod = telem.get("tlod")
            if cur_olod is None and telem.get("olod") is not None:
                cur_olod = telem.get("olod")

            disp_fps = telem.get("displayed_fps")
            base_fps = telem.get("base_fps")
            mt_ms = telem.get("main_thread_ms")

            # Frame pacing evaluation synchronized with desktop app and tracker
            if (base_fps is not None and base_fps >= 35) or (mt_ms is not None and mt_ms < 25.0):
                pacing = "OPTIMAL"
            elif (base_fps is not None and base_fps >= 24) or (mt_ms is not None and mt_ms <= 35.0):
                pacing = "ACCEPTABLE"
            elif base_fps is not None or mt_ms is not None:
                pacing = "HEAVY"
            else:
                pacing = "OPTIMAL"

            is_vr_mode = False
            live_sim_vr = None
            try:
                if mem:
                    if hasattr(mem, "read_live_vr_state"):
                        live_sim_vr = mem.read_live_vr_state()
                    is_vr_mode = live_sim_vr if live_sim_vr is not None else mem.is_vr_active()
            except Exception:
                pass

            nom_prof_vals = {}
            overrides = {}
            try:
                import flight_lod_controller as _flc_mod
                nom_prof_vals = _flc_mod.get_active_profile_nominal_values(is_vr=is_vr_mode) or {}
                overrides = _flc_mod.get_live_graphics_overrides() or {}
                if live_sim_vr is None and nom_prof_vals.get("is_vr"):
                    is_vr_mode = True
            except Exception:
                nom_prof_vals = {}
                overrides = {}

            axis_state = {}
            try:
                if lod_ctrl:
                    axis_state = lod_ctrl.get_axis_state("VR" if is_vr_mode else "2D")
            except Exception:
                pass

            is_ext_af = bool(lod_status.get("external_autofps", False))
            smart_lod_enabled = bool(lod_status.get("enabled", False)) and not is_ext_af
            smart_lod_running = bool(lod_status.get("is_running", False)) and not is_ext_af
            nom_tlod = float(nom_prof_vals.get("tlod", lod_status.get("nominal_tlod", 100.0)))
            nom_olod = float(nom_prof_vals.get("olod", lod_status.get("nominal_olod", 100.0)))
            nom_profile = str(nom_prof_vals.get("name", lod_status.get("nominal_profile", "Active Profile")))

            if is_ext_af:
                cur_tlod = _LAST_MANUAL_LOD.get("tlod", nom_tlod)
                cur_olod = _LAST_MANUAL_LOD.get("olod", nom_olod)
                tlod_floor = axis_state.get("tlod_base", cur_tlod)
                tlod_cruise = axis_state.get("tlod_target", min(400.0, cur_tlod + 50.0))
                olod_floor = axis_state.get("olod_base", cur_olod)
                olod_cruise = axis_state.get("olod_target", min(300.0, cur_olod + 50.0))
                tlod_is_manual = True
                olod_is_manual = True
                status_msg = "LOCKED (AUTOFPS)"
            elif not smart_lod_enabled:
                cur_tlod = _LAST_MANUAL_LOD.get("tlod", nom_tlod)
                cur_olod = _LAST_MANUAL_LOD.get("olod", nom_olod)
                tlod_floor = axis_state.get("tlod_base", cur_tlod)
                tlod_cruise = axis_state.get("tlod_target", min(400.0, cur_tlod + 50.0))
                olod_floor = axis_state.get("olod_base", cur_olod)
                olod_cruise = axis_state.get("olod_target", min(300.0, cur_olod + 50.0))
                tlod_is_manual = True
                olod_is_manual = True
                status_msg = "MAN"
            else:
                cur_tlod = lod_status.get("current_tlod_setpoint")
                cur_olod = lod_status.get("current_olod_setpoint")
                tlod_floor = axis_state.get("tlod_base", 100)
                tlod_cruise = axis_state.get("tlod_target", 200)
                olod_floor = axis_state.get("olod_base", 100)
                olod_cruise = axis_state.get("olod_target", 100)
                tlod_is_manual = bool((lod_ctrl and getattr(lod_ctrl, "manual_tlod", None) is not None) or "tlod" in _LAST_MANUAL_LOD)
                olod_is_manual = bool((lod_ctrl and getattr(lod_ctrl, "manual_olod", None) is not None) or "olod" in _LAST_MANUAL_LOD)
                status_msg = str(lod_status.get("status_message", "Ready (Standby)"))
                if "Inactif" in status_msg or "Pr" in status_msg:
                    status_msg = "Ready (Standby)"

            msfs_vram_mb = telem.get("msfs_vram_mb") or 0.0
            vram_used_mb = telem.get("vram_used_mb") or 0
            vram_total_mb = telem.get("vram_total_mb") or 16376
            vram_used_gb = round(vram_used_mb / 1024.0, 1) if vram_used_mb else 0.0
            vram_total_gb = round(vram_total_mb / 1024.0, 1) if vram_total_mb else 0.0
            cache_mbps = telem.get("cache_read_mbps", 0.0) or 0.0
            is_tracking = bool(telem.get("is_tracking", False))

            gpu_util = telem.get("gpu_util_pct", 0) or 0
            gpu_temp = telem.get("gpu_temp_c", 0) or 0
            cpu_util = telem.get("cpu_pct") or telem.get("msfs_cpu_pct") or 0
            cpu_temp = telem.get("cpu_temp_c") or 45.0

            hl_snap = _CACHED_ACTIVE_HIGHLIGHTS or _compute_active_highlights_snapshot()
            active_highlights = dict(hl_snap.get("vr" if is_vr_mode else "2d") or {
                "display": "Headset : 1.00 90Hz" if is_vr_mode else "2D : 2560x1440",
                "aa": "DLSS Balanced" if is_vr_mode else "DLSS Quality",
                "max_fps": "Max FPS : OFF",
                "textures": "Textures : Medium" if is_vr_mode else "Textures : High",
                "clouds": "Clouds : High"
            })

            # 8 Live-Editable Graphics Settings + Active Profile Reference + Pinned Keys
            # Live Cloud Quality (0=Low, 1=Medium, 2=High, 3=Ultra)
            cloud_title_map = {0: "Low", 1: "Medium", 2: "High", 3: "Ultra"}
            cloud_upper_map = {0: "LOW", 1: "MEDIUM", 2: "HIGH", 3: "ULTRA"}
            nom_cloud_q = int(nom_prof_vals.get("clouds", lod_status.get("nominal_cloud_quality", 2)))
            cur_cloud_q = None
            if "clouds" in overrides:
                cur_cloud_q = int(overrides["clouds"])
            elif lod_ctrl and getattr(lod_ctrl, "current_cloud_quality", None) is not None:
                cur_cloud_q = int(lod_ctrl.current_cloud_quality)
            else:
                cur_cloud_q = int(lod_status.get("current_cloud_quality", nom_cloud_q))
            cur_cloud_q = max(0, min(3, int(cur_cloud_q)))
            nom_cloud_q = max(0, min(3, int(nom_cloud_q)))
            cur_cloud_label = cloud_upper_map.get(cur_cloud_q, "HIGH")
            nom_cloud_label = cloud_upper_map.get(nom_cloud_q, "HIGH")
            in_cloud_reduction = bool(cur_cloud_q < nom_cloud_q)
            in_cloud_boost = bool(cur_cloud_q > nom_cloud_q)
            active_highlights["clouds"] = f"Clouds : {cloud_title_map.get(cur_cloud_q, 'High')}"

            nom_max_fps = int(nom_prof_vals["max_fps"]) if nom_prof_vals.get("max_fps") is not None else 0
            profile_graphics = {
                "max_fps": max(0, nom_max_fps),
                "clouds": int(nom_prof_vals.get("clouds", nom_cloud_q)),
                "precaching": int(nom_prof_vals.get("precaching", 2)),
                "terrain_shadows": int(nom_prof_vals.get("terrain_shadows", 256 if is_vr_mode else 512)),
                "buildings": int(nom_prof_vals.get("buildings", 2)),
                "trees": int(nom_prof_vals.get("trees", 2)),
                "plants": int(nom_prof_vals.get("plants", 1 if is_vr_mode else 2)),
                "grass": int(nom_prof_vals.get("grass", 0 if is_vr_mode else 2)),
            }

            live_graphics = dict(profile_graphics)
            for ok, ov in overrides.items():
                if ov is not None:
                    live_graphics[ok] = int(ov)
            live_graphics["clouds"] = int(cur_cloud_q)
            try:
                if mem and mem.is_attached and not mem.safe_read_only:
                    ram_gfx = mem.read_live_graphics(for_vr=is_vr_mode)
                    if ram_gfx:
                        to_sync = {}
                        for gk, gv in ram_gfx.items():
                            if gv is not None and gk in live_graphics and int(gv) != int(live_graphics[gk]):
                                to_sync[gk] = int(live_graphics[gk])
                        if to_sync:
                            mem.write_live_graphics(to_sync)
            except Exception:
                pass
            if "max_fps" in live_graphics:
                fps_disp = int(live_graphics["max_fps"])
                active_highlights["max_fps"] = f"Max FPS : {fps_disp}" if fps_disp > 0 else "Max FPS : OFF"

            pinned_keys = ["max_fps", "clouds", "precaching", "buildings", "trees"]
            try:
                if lod_ctrl and hasattr(lod_ctrl, "get_ingame_pinned_settings"):
                    pinned_keys = lod_ctrl.get_ingame_pinned_settings()
            except Exception:
                pass

            global _CACHED_ROLLING_CACHE_GB
            if _CACHED_ROLLING_CACHE_GB is None:
                try:
                    import flight_rig_optimizer as _fro_init_rc
                    _CACHED_ROLLING_CACHE_GB = _fro_init_rc.get_active_rolling_cache_size_gib()
                except Exception:
                    _CACHED_ROLLING_CACHE_GB = 0.0
            rc_gb_val = float(_CACHED_ROLLING_CACHE_GB or 0.0)

            _rot_snap_telem = get_dispatch_rotation_telemetry_snapshot()
            _aircraft_live_telem = (
                dict(_rot_snap_telem["aircraft_live"])
                if isinstance(_rot_snap_telem, dict) and isinstance(_rot_snap_telem.get("aircraft_live"), dict)
                else _build_aircraft_live_snapshot()
            )
            _leg_progress_telem = float(
                _rot_snap_telem.get("leg_progress_pct")
                if isinstance(_rot_snap_telem, dict) and _rot_snap_telem.get("leg_progress_pct") is not None
                else 0.0
            )

            telemetry_data = {
                "app_running": True,
                "connected": True,
                "language": _CURRENT_LANGUAGE,
                "sim_connected": bool(telem.get("simconnect_connected", False)),
                "msfs_active": bool(telem.get("msfs_active", False)),
                "is_vr": is_vr_mode,
                "agl_ft": telem.get("agl_ft") or 0,
                "active_highlights": active_highlights,
                "live_graphics": live_graphics,
                "profile_graphics": profile_graphics,
                "pinned_keys": pinned_keys,
                "panel_sections": get_vr_panel_sections(),
                "perf": {
                    "displayed_fps": disp_fps,
                    "fps": base_fps,
                    "fg_mode": telem.get("fg_mode", "NATIVE"),
                    "fg_multiplier": telem.get("fg_multiplier", 1),
                    "main_thread_ms": mt_ms,
                    "frame_pacing": pacing
                },
                "smart_lod": {
                    "active": smart_lod_enabled and smart_lod_running,
                    "enabled": smart_lod_enabled,
                    "running": smart_lod_running,
                    "external_autofps": is_ext_af,
                    "current_tlod": cur_tlod if cur_tlod is not None else 100,
                    "current_olod": cur_olod if cur_olod is not None else 100,
                    "nominal_tlod": nom_tlod,
                    "nominal_olod": nom_olod,
                    "nominal_profile": nom_profile,
                    "tlod_manual": tlod_is_manual,
                    "olod_manual": olod_is_manual,
                    "is_vr": is_vr_mode,
                    "status": status_msg,
                    "axis_state": axis_state,
                    "tlod_base": tlod_floor,
                    "tlod_target": tlod_cruise,
                    "tlod_altitude": axis_state.get("tlod_altitude", 3000),
                    "olod_base": olod_floor,
                    "olod_target": olod_cruise,
                    "olod_altitude": axis_state.get("olod_altitude", 3000),
                    "cloud_recovery": bool(lod_ctrl.config.get("cloud_recovery", False)) if lod_ctrl else False,
                    "cloud_quality": cur_cloud_q,
                    "cloud_label": cur_cloud_label,
                    "nominal_cloud_quality": nom_cloud_q,
                    "nominal_cloud_label": nom_cloud_label,
                    "in_cloud_reduction": in_cloud_reduction,
                    "in_cloud_boost": in_cloud_boost,
                },
                "external_autofps": is_ext_af,
                "vram_used_gb": vram_used_gb,
                "vram_total_gb": vram_total_gb,
                "gpu_util_pct": gpu_util,
                "gpu_temp_c": gpu_temp,
                "cpu_pct": cpu_util,
                "cpu_temp_c": cpu_temp,
                "rolling_cache_gb": round(rc_gb_val, 1),
                "cache_read_mbps": round(cache_mbps, 1),
                "blackbox_recording": is_tracking,
                "gpu_temp": gpu_temp,
                "cpu_temp": cpu_temp,
                # Flat fields for direct compatibility
                "displayed_fps": disp_fps,
                "base_fps": base_fps,
                "main_thread_ms": mt_ms,
                "smart_lod_enabled": smart_lod_enabled,
                "smart_lod_running": smart_lod_running,
                "smart_lod_tlod": cur_tlod if cur_tlod is not None else 100,
                "smart_lod_olod": cur_olod if cur_olod is not None else 100,
                "nominal_tlod": nom_tlod,
                "nominal_olod": nom_olod,
                "nominal_profile": nom_profile,
                "smart_lod_tlod_manual": tlod_is_manual,
                "smart_lod_olod_manual": olod_is_manual,
                "smart_lod_status": status_msg,
                "cloud_recovery": bool(lod_ctrl.config.get("cloud_recovery", True)) if lod_ctrl else True,
                "smart_lod_cloud_recovery": bool(lod_ctrl.config.get("cloud_recovery", True)) if lod_ctrl else True,
                "cloud_quality": cur_cloud_q,
                "cloud_label": cur_cloud_label,
                "nominal_cloud_quality": nom_cloud_q,
                "nominal_cloud_label": nom_cloud_label,
                "in_cloud_reduction": in_cloud_reduction,
                "in_cloud_boost": in_cloud_boost,
                "live_foqa_phase": _get_live_foqa_phase(),
                "last_completed_foqa": dict(_DISPATCH_ROTATION_STATE["last_completed_foqa"]) if isinstance(_DISPATCH_ROTATION_STATE.get("last_completed_foqa"), dict) else None,
                "dispatch_rotation": _rot_snap_telem,
                "active_sim_rate": int(
                    (_rot_snap_telem.get("active_sim_rate") if isinstance(_rot_snap_telem, dict) and _rot_snap_telem.get("has_rotation") else None)
                    or telem.get("active_sim_rate")
                    or 1
                ),
                "sim_zulu_formatted": (
                    str(_rot_snap_telem.get("sim_zulu_formatted") or "")
                    if isinstance(_rot_snap_telem, dict) and _rot_snap_telem.get("has_rotation")
                    else ""
                ),
                "efb_reimport_notice": (
                    dict(_rot_snap_telem["efb_reimport_notice"])
                    if isinstance(_rot_snap_telem, dict) and isinstance(_rot_snap_telem.get("efb_reimport_notice"), dict)
                    else None
                ),
                "aircraft_live": _aircraft_live_telem,
                "saved_fuel_kg": (
                    _rot_snap_telem.get("saved_fuel_kg")
                    if isinstance(_rot_snap_telem, dict) and _rot_snap_telem.get("has_rotation")
                    else None
                ),
                "fuel_restored_status": (
                    str(_rot_snap_telem.get("fuel_restored_status") or "")
                    if isinstance(_rot_snap_telem, dict) and _rot_snap_telem.get("has_rotation")
                    else ""
                ),
                "live_fuel_kg": (
                    telem.get("live_fuel_kg")
                    if telem.get("live_fuel_kg") is not None
                    else (_rot_snap_telem.get("live_fuel_kg") if isinstance(_rot_snap_telem, dict) else None)
                ),
                "leg_progress_pct": _leg_progress_telem,
            }

            # Batch 15B-1: Attach /api/telemetry parity payload (clean space/slash formatting, zero '·' middle dots)
            try:
                import flight_points_engine
                _last_debrief_raw = (
                    dict(_DISPATCH_ROTATION_STATE["last_completed_leg_debrief"])
                    if isinstance(_DISPATCH_ROTATION_STATE.get("last_completed_leg_debrief"), dict)
                    else None
                )
                _parity = flight_points_engine.build_telemetry_dispatch_parity_fields(
                    _rot_snap_telem if isinstance(_rot_snap_telem, dict) else None,
                    last_debrief=_last_debrief_raw,
                )
                _career_clean = _parity["career_summary"]
                _debrief_clean = _parity["last_completed_leg_debrief"]
                try:
                    import pilot_badges_engine
                    _now_b_ts = time.monotonic()
                    _ev_ts = float(_DISPATCH_ROTATION_STATE.get("last_logbook_event_ts") or 0.0)
                    _bc = getattr(RemoteApiHandler, "_BADGES_TTL_CACHE", None)
                    if (
                        isinstance(_bc, dict)
                        and (_now_b_ts - float(_bc.get("ts") or 0.0)) < 10.0
                        and float(_bc.get("ev_ts") or -1.0) == _ev_ts
                        and isinstance(_bc.get("sum"), dict)
                    ):
                        _bdg_sum = dict(_bc["sum"])
                    else:
                        _bdg_eval = pilot_badges_engine.evaluate_pilot_badges()
                        _bdg_sum = dict(_bdg_eval["badges_summary"])
                        RemoteApiHandler._BADGES_TTL_CACHE = {"ts": _now_b_ts, "ev_ts": _ev_ts, "sum": _bdg_sum}
                    if isinstance(_career_clean, dict):
                        _career_clean = pilot_badges_engine.strip_artificial_rank_fields(_career_clean)
                        _career_clean["badges_unlocked_count"] = _bdg_sum["unlocked_count"]
                        _career_clean["badges_total_count"] = _bdg_sum["total_count"]
                    if isinstance(_debrief_clean, dict):
                        _debrief_clean = dict(_debrief_clean)
                        if isinstance(_debrief_clean.get("career_summary"), dict):
                            _debrief_clean["career_summary"] = pilot_badges_engine.strip_artificial_rank_fields(
                                _debrief_clean["career_summary"]
                            )
                        _debrief_clean.setdefault("badges_summary", _bdg_sum)
                    telemetry_data["badges_summary"] = _bdg_sum
                except Exception:
                    pass
                _metar_enr = build_telemetry_metar_enrichment(
                    _rot_snap_telem if isinstance(_rot_snap_telem, dict) else None,
                    base_dep_pills=_parity.get("dep_pills"),
                    base_arr_pills=_parity.get("arr_pills"),
                )
                telemetry_data["dep_times_formatted"] = _parity["dep_times_formatted"]
                telemetry_data["arr_times_formatted"] = _parity["arr_times_formatted"]
                telemetry_data["planned_block_min"] = _parity["planned_block_min"]
                telemetry_data["planned_block_formatted"] = _parity["planned_block_formatted"]
                telemetry_data["effective_std_hhmm"] = _parity["effective_std_hhmm"]
                telemetry_data["effective_sta_hhmm"] = _parity["effective_sta_hhmm"]
                telemetry_data["dep_metar_raw"] = _metar_enr["dep_metar_raw"]
                telemetry_data["arr_metar_raw"] = _metar_enr["arr_metar_raw"]
                telemetry_data["dep_wx_pill"] = _metar_enr["dep_wx_pill"]
                telemetry_data["arr_wx_pill"] = _metar_enr["arr_wx_pill"]
                telemetry_data["dep_pills"] = _metar_enr["dep_pills"]
                telemetry_data["arr_pills"] = _metar_enr["arr_pills"]
                telemetry_data["connector_pills"] = (
                    list(_rot_snap_telem.get("connector_pills") or [])
                    if isinstance(_rot_snap_telem, dict) else []
                )
                telemetry_data["points_estimate"] = _parity["points_estimate"]
                telemetry_data["career_summary"] = _career_clean
                telemetry_data["last_completed_leg_debrief"] = _debrief_clean
                if isinstance(_rot_snap_telem, dict) and _rot_snap_telem.get("has_rotation"):
                    _rot_snap_telem["dep_times_formatted"] = _parity["dep_times_formatted"]
                    _rot_snap_telem["arr_times_formatted"] = _parity["arr_times_formatted"]
                    _rot_snap_telem["planned_block_min"] = _parity["planned_block_min"]
                    _rot_snap_telem["planned_block_formatted"] = _parity["planned_block_formatted"]
                    _rot_snap_telem["effective_std_hhmm"] = _parity["effective_std_hhmm"]
                    _rot_snap_telem["effective_sta_hhmm"] = _parity["effective_sta_hhmm"]
                    _rot_snap_telem["dep_metar_raw"] = _metar_enr["dep_metar_raw"]
                    _rot_snap_telem["arr_metar_raw"] = _metar_enr["arr_metar_raw"]
                    _rot_snap_telem["dep_wx_pill"] = _metar_enr["dep_wx_pill"]
                    _rot_snap_telem["arr_wx_pill"] = _metar_enr["arr_wx_pill"]
                    _rot_snap_telem["dep_pills"] = _metar_enr["dep_pills"]
                    _rot_snap_telem["arr_pills"] = _metar_enr["arr_pills"]
                    _rot_snap_telem["points_estimate"] = _parity["points_estimate"]
                    _rot_snap_telem["career_summary"] = _career_clean
                    _rot_snap_telem["last_completed_leg_debrief"] = _debrief_clean
                    _rot_legs_par = _rot_snap_telem.get("legs") or []
                    for _lp_row in (_parity.get("per_leg_schedule_parity") or []):
                        _li = int(_lp_row.get("leg_index", -1))
                        if 0 <= _li < len(_rot_legs_par) and isinstance(_rot_legs_par[_li], dict):
                            _rot_legs_par[_li]["dep_times_formatted"] = _lp_row["dep_times_formatted"]
                            _rot_legs_par[_li]["arr_times_formatted"] = _lp_row["arr_times_formatted"]
                            _rot_legs_par[_li]["planned_block_min"] = _lp_row["planned_block_min"]
                            _rot_legs_par[_li]["planned_block_formatted"] = _lp_row["planned_block_formatted"]
                            _rot_legs_par[_li]["effective_std_hhmm"] = _lp_row["effective_std_hhmm"]
                            _rot_legs_par[_li]["effective_sta_hhmm"] = _lp_row["effective_sta_hhmm"]
            except Exception as _par_err:
                print(f"[RemoteServer] Telemetry parity enrichment notice: {_par_err}")

            # v2.0.3: Compact live post-landing debrief payload for VR/2D In-Game Panel (triggers once slowed <= 35 kt or 12s post-TD)
            live_ld_brief = None
            try:
                _fpt_mod = sys.modules.get("flight_perf_tracker")
                _sc_cli = getattr(_fpt_mod, "SIMCONNECT_CLIENT", None) if _fpt_mod is not None else None
                _fmon = getattr(_sc_cli, "foqa_monitor", None) if _sc_cli is not None else None
                if (
                    _fmon is not None
                    and getattr(_fmon, "touchdown_captured", False)
                    and str(getattr(_fmon, "phase", "")).upper() != "COMPLETED"
                ):
                    _cur_og = bool(
                        getattr(_sc_cli, "on_ground", False)
                        or getattr(_fmon, "prev_on_ground", False)
                        or getattr(_fmon, "rollout_30kt_captured", False)
                    )
                    _cur_gs = float(getattr(_sc_cli, "ground_speed_kts", 0.0) or 0.0)
                    _r30_done = bool(getattr(_fmon, "rollout_30kt_captured", False))
                    _td_g_el = float(getattr(_fmon, "_td_ground_elapsed_sec", 0.0) or 0.0)
                    if _cur_og and (_r30_done or _cur_gs <= 35.0 or _td_g_el >= 12.0):
                        _fsnap = _sc_cli.get_foqa_snapshot()
                        if isinstance(_fsnap, dict) and _fsnap.get("touchdown_fpm") is not None:
                            import foqa_scoring as _fs_live
                            _lr = _fs_live.evaluate_landing_report(_fsnap, landing_fps=_fsnap.get("landing_fps"))
                            if isinstance(_lr, dict):
                                _td = _lr.get("touchdown") or {}
                                _wx = _lr.get("weather") or {}
                                _ro = _lr.get("rollout") or {}
                                _app = _lr.get("approach") or {}
                                _incs = _fs_live.detect_structural_incidents(_fsnap)
                                _alert = _incs[0]["label"] if _incs else (
                                    "UNSTABILIZED APPROACH" if _app.get("stabilized_1000ft") is False else ""
                                )
                                _rwy_txt = str(_lr.get("runway_ident") or "").strip()
                                _arr_txt = str(_fsnap.get("arr_icao") or "").strip().upper()
                                if not _arr_txt and isinstance(_fsnap.get("runway_geometry"), dict):
                                    _arr_txt = str(_fsnap["runway_geometry"].get("matched_airport_icao") or "").upper()
                                _td_key = f"{_arr_txt}_{_rwy_txt}_{_lr.get('touchdown_zulu_str') or ''}_{_td.get('fpm')}"
                                live_ld_brief = {
                                    "id": _td_key,
                                    "arr_icao": _arr_txt,
                                    "runway_ident": _rwy_txt,
                                    "score": _lr.get("landing_score"),
                                    "grade": _lr.get("landing_grade"),
                                    "label": _lr.get("landing_label"),
                                    "td_quality": _lr.get("td_quality"),
                                    "fpm": _td.get("fpm"),
                                    "g_force": _td.get("g_force"),
                                    "tdz_distance_m": _td.get("tdz_distance_m"),
                                    "centerline_offset_m": _td.get("centerline_offset_m"),
                                    "centerline_side": _td.get("centerline_side"),
                                    "bounce_count": _td.get("bounce_count", 0),
                                    "rollout_dist_m": _ro.get("to_30kt_dist_m"),
                                    "weather_label": _wx.get("label") or "CALM",
                                    "weather_color": _wx.get("color") or "#94A3B8",
                                    "weather_bonus": _wx.get("bonus_awarded") or 0,
                                    "stabilized_1000ft": _app.get("stabilized_1000ft"),
                                    "approach_status": _app.get("status") or "",
                                    "primary_alert": _alert,
                                }
            except Exception as _ld_err:
                print(f"[RemoteServer] live_landing_debrief notice: {_ld_err}")
                live_ld_brief = None
            telemetry_data["live_landing_debrief"] = live_ld_brief

            return telemetry_data
        except Exception as e:
            print(f"[RemoteServer] Fallback telemetry triggered: {e}")
            return {
                "app_running": True,
                "connected": True,
                "sim_connected": False,
                "msfs_active": True,
                "is_vr": False,
                "agl_ft": 0,
                "perf": {"displayed_fps": None, "fps": None, "main_thread_ms": None, "frame_pacing": "OPTIMAL"},
                "smart_lod": {"active": False, "enabled": False, "running": False, "current_tlod": 100, "current_olod": 100, "cloud_recovery": False, "cloud_label": "HIGH"},
                "displayed_fps": None,
                "base_fps": None,
                "main_thread_ms": None,
                "gpu_temp_c": 0,
                "cpu_temp_c": 0,
                "smart_lod_enabled": False,
                "smart_lod_running": False,
                "smart_lod_tlod": 100,
                "smart_lod_olod": 100,
                "smart_lod_tlod_manual": False,
                "smart_lod_olod_manual": False,
                "smart_lod_status": "Ready (Standby)",
                "cloud_recovery": False,
                "smart_lod_cloud_recovery": False,
                "cloud_label": "HIGH",
                "aircraft_live": {
                    "connected": False,
                    "lat": None,
                    "lon": None,
                    "heading_true": None,
                    "altitude_ft": None,
                    "ground_speed_kt": None,
                    "ias_kt": None,
                    "on_ground": None,
                },
                "leg_progress_pct": 0.0,
                "efb_reimport_notice": None,
                "error": str(e)
            }

    def _handle_smart_lod_toggle(self, params: Optional[Dict[str, Any]] = None):
        global _LAST_MANUAL_LOD, _CACHED_LOD_STATUS
        try:
            import flight_lod_controller
            lod_ctrl = flight_lod_controller.get_smart_lod_controller()
            current_status = lod_ctrl.get_status()
            if current_status.get("external_autofps"):
                self._send_json(200, {
                    "success": False,
                    "enabled": False,
                    "locked": True,
                    "external_autofps": True,
                    "message": "Smart LOD locked: MSFS AutoFPS is running in the background."
                })
                return
            _LAST_MANUAL_LOD.clear()

            new_state = None
            if params and "enabled" in params:
                new_state = bool(params["enabled"])
            else:
                parsed = urllib.parse.urlparse(self.path)
                query_params = urllib.parse.parse_qs(parsed.query)
                if "enabled" in query_params:
                    new_state = query_params["enabled"][0].lower() in ("1", "true", "yes", "on")

            if new_state is None:
                # Read optional body or toggle current state
                length = self._body_length()
                if length > 0:
                    try:
                        body = self.rfile.read(length).decode("utf-8")
                        data = json.loads(body)
                        if "enabled" in data:
                            new_state = bool(data["enabled"])
                    except Exception:
                        pass
            if new_state is None:
                new_state = not bool(current_status.get("enabled", False))

            res = lod_ctrl.set_enabled(new_state, force_kill_autofps=False)
            if not new_state:
                nom_vals = flight_lod_controller.get_active_profile_nominal_values()
                nom_tlod = float(nom_vals.get("tlod", 100.0))
                nom_olod = float(nom_vals.get("olod", 100.0))
                cruise_tlod = min(400.0, nom_tlod + 50.0)
                cruise_olod = min(300.0, nom_olod + 50.0)
                _LAST_MANUAL_LOD["tlod"] = nom_tlod
                _LAST_MANUAL_LOD["olod"] = nom_olod
                res["tlod"] = nom_tlod
                res["olod"] = nom_olod
                res["nominal_tlod"] = nom_tlod
                res["nominal_olod"] = nom_olod
                res["tlod_base"] = nom_tlod
                res["tlod_target"] = cruise_tlod
                res["olod_base"] = nom_olod
                res["olod_target"] = cruise_olod
                res["nominal_profile"] = nom_vals.get("name", "Active Profile")
            try:
                _CACHED_LOD_STATUS = dict(lod_ctrl.get_status())
            except Exception:
                pass
            print(f"[RemoteServer] Smart LOD Toggle: set_enabled({new_state}) -> {res}")
            self._send_json(200, res)
        except Exception as e:
            print(f"[RemoteServer] Smart LOD Toggle Error: {e}")
            self._send_json(500, {"success": False, "error": str(e)})

    def _handle_dispatch_generate_leg_ofp(self, params: Optional[Dict[str, Any]] = None):
        try:
            req_idx = params.get("leg_index") if isinstance(params, dict) else None
            ov_dict = params.get("overrides") if (isinstance(params, dict) and isinstance(params.get("overrides"), dict)) else params
            res = begin_dispatch_rotation_ofp_generation(req_idx=req_idx, raw_overrides=ov_dict)
            self._send_json(200, res)
        except Exception as e:
            print(f"[RemoteServer] Dispatch Generate Leg OFP Error: {e}")
            self._send_json(500, {"success": False, "error": str(e)})

    def _handle_smart_lod_set_lod(self, params: Dict[str, Any]):
        global _LAST_MANUAL_LOD, _CACHED_LOD_STATUS
        try:
            tlod = params.get("tlod")
            olod = params.get("olod")
            disengage_auto = bool(params.get("disengage_auto", False))
            base_param = params.get("base")
            target_param = params.get("target")
            alt_param = params.get("altitude")
            axis_param = str(params.get("axis", "")).lower()
            res = {"success": True}

            import flight_memory_engine
            mem = flight_memory_engine.get_memory_engine()
            if not mem.is_attached or mem.safe_read_only:
                mem.attach()

            if tlod is not None:
                tlod_val = float(tlod)
                _LAST_MANUAL_LOD["tlod"] = tlod_val
                if mem.is_attached and not mem.safe_read_only:
                    mem.write_tlod(tlod_val)
                res["tlod"] = tlod_val

            if olod is not None:
                olod_val = float(olod)
                _LAST_MANUAL_LOD["olod"] = olod_val
                if mem.is_attached and not mem.safe_read_only:
                    mem.write_olod(olod_val)
                res["olod"] = olod_val

            # Also update Smart LOD controller setpoints, manual slider bounds, and persist config
            try:
                import flight_lod_controller
                lod_ctrl = flight_lod_controller.get_smart_lod_controller()
                ax = "olod" if (olod is not None or "olod" in axis_param) else "tlod"
                max_v = 300 if ax == "olod" else 400
                config_changed = False

                with lod_ctrl._lock:
                    if disengage_auto:
                        lod_ctrl.config["enabled"] = False
                        lod_ctrl.config["2d_tlod_active"] = False
                        lod_ctrl.config["2d_olod_active"] = False
                        lod_ctrl.config["vr_tlod_active"] = False
                        lod_ctrl.config["vr_olod_active"] = False
                        lod_ctrl.status_message = "MAN"
                        config_changed = True

                    if base_param is not None:
                        b_val = max(0, min(int(round(float(base_param))), max_v))
                        lod_ctrl.config[f"2d_{ax}_base"] = b_val
                        lod_ctrl.config[f"vr_{ax}_base"] = b_val
                        if ax == "tlod":
                            lod_ctrl.dynamic_tlod_floor = float(b_val)
                        else:
                            lod_ctrl.dynamic_olod_floor = float(b_val)
                        config_changed = True

                    if target_param is not None:
                        t_val = max(0, min(int(round(float(target_param))), max_v))
                        lod_ctrl.config[f"2d_{ax}_target"] = t_val
                        lod_ctrl.config[f"vr_{ax}_target"] = t_val
                        if ax == "tlod":
                            lod_ctrl.dynamic_tlod_cruise = float(t_val)
                        else:
                            lod_ctrl.dynamic_olod_cruise = float(t_val)
                        config_changed = True

                    if alt_param is not None:
                        a_val = max(500, min(45000, int(round(float(alt_param)))))
                        lod_ctrl.config[f"2d_{ax}_altitude"] = a_val
                        lod_ctrl.config[f"vr_{ax}_altitude"] = a_val
                        config_changed = True

                    if tlod is not None:
                        lod_ctrl.manual_tlod = float(tlod)
                        lod_ctrl.current_tlod_setpoint = float(tlod)
                        if base_param is None:
                            b_fallback = max(0, min(int(round(float(tlod))), 400))
                            lod_ctrl.config["2d_tlod_base"] = b_fallback
                            lod_ctrl.config["vr_tlod_base"] = b_fallback
                            lod_ctrl.dynamic_tlod_floor = float(b_fallback)
                            config_changed = True

                    if olod is not None:
                        lod_ctrl.manual_olod = float(olod)
                        lod_ctrl.current_olod_setpoint = float(olod)
                        if base_param is None:
                            b_fallback = max(0, min(int(round(float(olod))), 300))
                            lod_ctrl.config["2d_olod_base"] = b_fallback
                            lod_ctrl.config["vr_olod_base"] = b_fallback
                            lod_ctrl.dynamic_olod_floor = float(b_fallback)
                            config_changed = True

                    if config_changed:
                        try:
                            with open(flight_lod_controller.CONFIG_FILE_PATH, "w", encoding="utf-8") as cf:
                                json.dump(lod_ctrl.config, cf, indent=4)
                        except Exception:
                            pass

                if disengage_auto and not lod_ctrl.config.get("cloud_recovery", True):
                    lod_ctrl.stop(detach=False)

                _CACHED_LOD_STATUS = dict(lod_ctrl.get_status())
            except Exception:
                pass

            self._send_json(200, res)
        except Exception as e:
            self._send_json(500, {"success": False, "error": str(e)})

    def _handle_smart_lod_reset_to_profile(self, params: Dict[str, Any]):
        global _LAST_MANUAL_LOD
        try:
            axis = params.get("axis", "all")
            if axis in ("tlod", "all"):
                _LAST_MANUAL_LOD.pop("tlod", None)
            if axis in ("olod", "all"):
                _LAST_MANUAL_LOD.pop("olod", None)

            res = {"success": True, "axis": axis}
            try:
                import flight_lod_controller
                lod_ctrl = flight_lod_controller.get_smart_lod_controller()
                res = lod_ctrl.reset_to_active_profile(axis)
            except Exception as e:
                print(f"[RemoteServer] Reset to profile error: {e}")

            self._send_json(200, res)
        except Exception as e:
            self._send_json(500, {"success": False, "error": str(e)})

    def _handle_smart_lod_reset_override(self, params: Dict[str, Any]):
        return self._handle_smart_lod_reset_to_profile(params)

    def _handle_smart_lod_cloud_recovery(self, params: Dict[str, Any]):
        global _CACHED_LOD_STATUS, _CACHED_ACTIVE_HIGHLIGHTS
        try:
            enabled = None
            if params and "enabled" in params:
                enabled = bool(params["enabled"])
            else:
                parsed = urllib.parse.urlparse(self.path)
                query_params = urllib.parse.parse_qs(parsed.query)
                if "enabled" in query_params:
                    enabled = query_params["enabled"][0].lower() in ("1", "true", "yes", "on")

            if enabled is None:
                length = self._body_length()
                if length > 0:
                    try:
                        body = self.rfile.read(length).decode("utf-8")
                        data = json.loads(body)
                        if "enabled" in data:
                            enabled = bool(data["enabled"])
                    except Exception:
                        pass

            import flight_lod_controller
            lod_ctrl = flight_lod_controller.get_smart_lod_controller()
            if enabled is None:
                enabled = not bool(lod_ctrl.config.get("cloud_recovery", True))

            lod_ctrl.set_cloud_recovery(enabled)
            _CACHED_LOD_STATUS = lod_ctrl.get_status()
            _CACHED_ACTIVE_HIGHLIGHTS = _compute_active_highlights_snapshot()
            calc_q = int(lod_ctrl.current_cloud_quality)
            calc_label = flight_lod_controller.CLOUD_QUALITY_LABELS.get(calc_q, "HIGH")
            print(f"[RemoteServer] Cloud Recovery Toggle: set_cloud_recovery({enabled}) -> cloud_quality={calc_q} ({calc_label})")
            self._send_json(200, {
                "success": True,
                "enabled": enabled,
                "cloud_recovery": enabled,
                "cloud_quality": calc_q,
                "cloud_label": calc_label
            })
        except Exception as e:
            self._send_json(500, {"success": False, "error": str(e)})

    def _handle_apply_live_graphics(self, params: Dict[str, Any]):
        global _CACHED_ACTIVE_HIGHLIGHTS, _CACHED_LOD_STATUS
        try:
            import flight_lod_controller
            import flight_memory_engine

            lod_ctrl = flight_lod_controller.get_smart_lod_controller()
            mem = flight_memory_engine.get_memory_engine()
            if mem and not mem.is_attached:
                mem.attach()

            is_vr = bool(mem.is_vr_active()) if (mem and mem.is_attached) else bool(params.get("is_vr", False))
            settings = params.get("settings") if isinstance(params.get("settings"), dict) else params
            if not isinstance(settings, dict):
                settings = {}

            raw_reset = params.get("reset_keys", [])
            if isinstance(raw_reset, str):
                raw_reset = [raw_reset]
            reset_keys = [str(rk) for rk in raw_reset if rk in ("max_fps", "clouds", "precaching", "terrain_shadows", "buildings", "trees", "plants", "grass")]

            clean_settings: Dict[str, int] = {}
            for k in ("max_fps", "clouds", "precaching", "terrain_shadows", "buildings", "trees", "plants", "grass"):
                if k in settings and settings[k] is not None and k not in reset_keys:
                    try:
                        clean_settings[k] = int(settings[k])
                    except Exception:
                        pass

            # Detect whether clouds was modified by the user
            clouds_changed = bool(params.get("clouds_changed", False))
            if not clouds_changed and "clouds" in clean_settings:
                prev_cloud_q = None
                if lod_ctrl and getattr(lod_ctrl, "current_cloud_quality", None) is not None:
                    prev_cloud_q = int(lod_ctrl.current_cloud_quality)
                if prev_cloud_q is None:
                    try:
                        if mem and mem.is_attached and not mem.safe_read_only:
                            prev_cloud_q = mem.read_cloud_quality()
                    except Exception:
                        pass
                if prev_cloud_q is not None and int(prev_cloud_q) != clean_settings["clouds"]:
                    clouds_changed = True

            # 1. Persist live overrides & sync to UserCfg.opt (preserving .profile.json reference for Reset)
            effective_settings = flight_lod_controller.apply_live_graphics_to_profile(
                clean_settings,
                is_vr=is_vr,
                reset_keys=reset_keys,
            )

            # 2. If clouds was changed and Smart LOD Cloud Recovery is active -> automatically turn Cloud Recovery OFF
            cloud_recovery_disabled = False
            if clouds_changed and lod_ctrl:
                lod_ctrl.set_cloud_recovery(False, restore_nominal=False)
                lod_ctrl.current_cloud_quality = max(0, min(3, effective_settings.get("clouds", 2)))
                cloud_recovery_disabled = True
            elif "clouds" in effective_settings and lod_ctrl:
                lod_ctrl.current_cloud_quality = max(0, min(3, effective_settings["clouds"]))

            # 3. Update target FPS in SmartLodController config if a positive max_fps was supplied or reset
            if "max_fps" in effective_settings and lod_ctrl and int(effective_settings["max_fps"]) > 0:
                fps_val = max(15, min(240, int(effective_settings["max_fps"])))
                with lod_ctrl._lock:
                    if is_vr:
                        lod_ctrl.config["vr_target_fps"] = fps_val
                    else:
                        lod_ctrl.config["ifr_target_fps"] = fps_val
                        lod_ctrl.config["vfr_target_fps"] = fps_val
                    try:
                        with open(flight_lod_controller.CONFIG_FILE_PATH, "w", encoding="utf-8") as cf:
                            json.dump(lod_ctrl.config, cf, indent=4)
                    except Exception:
                        pass

            # 4. Write directly to MSFS RAM (Dual-Write 2D + VR)
            ram_results = {}
            if mem and mem.is_attached and not mem.safe_read_only and effective_settings:
                ram_results = mem.write_live_graphics(effective_settings)

            try:
                _CACHED_ACTIVE_HIGHLIGHTS = _compute_active_highlights_snapshot()
                if lod_ctrl:
                    _CACHED_LOD_STATUS = dict(lod_ctrl.get_status())
            except Exception:
                pass

            cur_cr = bool(lod_ctrl.config.get("cloud_recovery", False)) if lod_ctrl else False
            print(f"[RemoteServer] Applied live graphics ({'VR' if is_vr else '2D'}): set={clean_settings} reset={reset_keys} eff={effective_settings} | RAM={ram_results} | CloudRec={cur_cr}")
            self._send_json(200, {
                "success": True,
                "applied": effective_settings,
                "reset_keys": reset_keys,
                "ram_written": ram_results,
                "cloud_recovery": cur_cr,
                "cloud_recovery_auto_disabled": cloud_recovery_disabled
            })
        except Exception as e:
            print(f"[RemoteServer] Error applying live graphics: {e}")
            self._send_json(500, {"success": False, "error": str(e)})

    def _handle_save_pins(self, params: Dict[str, Any]):
        try:
            import flight_lod_controller
            lod_ctrl = flight_lod_controller.get_smart_lod_controller()
            pins = params.get("pins", []) if isinstance(params, dict) else []
            saved = lod_ctrl.set_ingame_pinned_settings(pins) if lod_ctrl else pins[:5]
            resp = {"success": True, "pinned_keys": saved}
            if isinstance(params, dict) and isinstance(params.get("panel_sections"), dict):
                resp["panel_sections"] = save_vr_panel_sections(params.get("panel_sections"))
            self._send_json(200, resp)
        except Exception as e:
            self._send_json(500, {"success": False, "error": str(e)})

    def _handle_blackbox_toggle(self):
        try:
            import flight_perf_tracker
            if flight_perf_tracker.BLACKBOX.is_running:
                res = flight_perf_tracker.BLACKBOX.stop()
                report_path = (res or {}).get("report_path")
                if report_path and os.path.exists(report_path):
                    try:
                        import webbrowser
                        webbrowser.open(f"file:///{os.path.abspath(report_path)}")
                    except Exception as err:
                        print(f"[RemoteServer] Browser open report notice: {err}")
                self._send_json(200, {"recording": False, "status": "stopped", "res": res})
            else:
                bb_dep, bb_arr, bb_ac, bb_name = None, None, None, "flight"
                try:
                    with _DISPATCH_ROTATION_LOCK:
                        if _DISPATCH_ROTATION_STATE.get("has_rotation") and _DISPATCH_ROTATION_STATE.get("legs"):
                            _legs_bb = _DISPATCH_ROTATION_STATE["legs"]
                            _idx_bb = max(0, min(len(_legs_bb) - 1, int(_DISPATCH_ROTATION_STATE.get("active_flight_leg_index", 0) or 0)))
                            _lg_bb = _legs_bb[_idx_bb]
                            bb_dep = str(_lg_bb.get("dep_icao") or "").strip().upper() or None
                            bb_arr = str(_lg_bb.get("arr_icao") or "").strip().upper() or None
                            bb_ac = str(_DISPATCH_ROTATION_STATE.get("aircraft_name") or _DISPATCH_ROTATION_STATE.get("icao_type") or "").strip() or None
                            if bb_dep and bb_arr:
                                bb_name = f"{bb_dep}_{bb_arr}_{bb_ac or 'Aircraft'}"
                except Exception:
                    pass
                res = flight_perf_tracker.BLACKBOX.start(flight_name=bb_name, dep=bb_dep, arr=bb_arr, aircraft=bb_ac)
                self._send_json(200, {"recording": True, "status": "started", "res": res})
        except Exception as e:
            print(f"[RemoteServer] Blackbox toggle error: {e}")
            self._send_json(500, {"success": False, "error": str(e)})


def start_remote_server(port: int = SERVER_PORT) -> bool:
    """Démarre le micro-serveur REST multi-thread dans un thread d'arrière-plan."""
    global _server_instance, _server_thread, _telemetry_poller_thread
    if _server_instance is not None:
        return True

    try:
        # Batch 15B-1: Idempotent logbook.db points schema migration & chronological backfill on startup
        try:
            import flight_points_engine
            _bf_res = flight_points_engine.backfill_logbook_points(create_backup_tag="bak_15B1")
            if _bf_res.get("updated_flights") or _bf_res.get("updated_rotations"):
                print(
                    f"[FlightPoints] Backfilled logbook.db: {_bf_res.get('updated_flights', 0)} flights, "
                    f"{_bf_res.get('updated_rotations', 0)} rotations (Career Total: {_bf_res.get('total_points', 0)} PTS)"
                )
        except Exception as _bf_err:
            print(f"[FlightPoints] Startup migration/backfill notice: {_bf_err}")

        # v2.0.1: Idempotent retroactive cleanup of legacy false-positive Tail Strike / Wingtip Scrape reports
        try:
            import logbook_db as _lb_ts_clean
            _ts_res = _lb_ts_clean.cleanup_false_positive_tail_strikes(create_backup_tag="bak_201_ts")
            if _ts_res.get("updated"):
                print(
                    f"[FOQA] Retroactive v2.0.1 cleanup updated {_ts_res.get('updated', 0)} flight(s): "
                    f"cleared {_ts_res.get('cleared_tail_strikes', 0)} false tail-strike(s), "
                    f"{_ts_res.get('cleared_wingtip_scrapes', 0)} false wingtip-scrape(s)"
                )
        except Exception as _ts_err:
            print(f"[FOQA] Retroactive tail-strike cleanup notice: {_ts_err}")

        # Mini-Batch 15Q: Immediately restore last_dispatch_selection.json into /api/telemetry on startup
        # (unless a higher-priority saved_rotation_hold.json mid-duty hold is active)
        try:
            _dp_res = restore_last_dispatch_selection_on_startup()
            if _dp_res.get("restored"):
                print(f"[DispatchPersist] Restored persisted Dispatch rotation ({_dp_res.get('legs_count', 0)} legs) into /api/telemetry")
        except Exception as _dp_err:
            print(f"[DispatchPersist] Startup restore notice: {_dp_err}")

        global _LATEST_TELEMETRY_BYTES
        if _LATEST_TELEMETRY_BYTES is None:
            _LATEST_TELEMETRY_BYTES = _FALLBACK_TELEMETRY_BYTES
        _telemetry_poller_stop.clear()
        _TELEMETRY_SNAPSHOT_EVENT.set()
        if _telemetry_poller_thread is None or not _telemetry_poller_thread.is_alive():
            _telemetry_poller_thread = threading.Thread(
                target=_panel_telemetry_background_loop,
                daemon=True,
                name="SceneryXPanelTelemetryPoller"
            )
            _telemetry_poller_thread.start()

        # Security: loopback only. Never bind "::" / "" (reachable from the LAN).
        _server_instance = LoopbackThreadingServer(("127.0.0.1", port), RemoteApiHandler)
        _server_thread = threading.Thread(target=_server_instance.serve_forever, daemon=True, name="SceneryXRemoteServer")
        _server_thread.start()
        global _server_instance_v6, _server_thread_v6
        try:
            _server_instance_v6 = LoopbackV6ThreadingServer(("::1", port), RemoteApiHandler)
            _server_thread_v6 = threading.Thread(target=_server_instance_v6.serve_forever, daemon=True, name="SceneryXRemoteServerV6")
            _server_thread_v6.start()
        except Exception as _v6_err:
            _server_instance_v6 = None
            _server_thread_v6 = None
            print(f"[RemoteServer] IPv6 loopback listener unavailable (IPv4 only): {_v6_err}")
        print(f"[RemoteServer] Micro-serveur In-Game multi-thread démarré sur 127.0.0.1:{port} (loopback uniquement)")
        return True
    except Exception as e:
        print(f"[RemoteServer] Erreur lors du démarrage du micro-serveur: {e}")
        _server_instance = None
        _server_thread = None
        return False


def stop_remote_server():
    """Arrête le micro-serveur REST."""
    global _server_instance, _server_thread, _telemetry_poller_thread, _LATEST_TELEMETRY_BYTES
    try:
        cleanup_active_rotation_on_exit()
    except Exception as _rot_err:
        print(f"[ActiveRotation] Shutdown cleanup notice: {_rot_err}")
    _telemetry_poller_stop.set()
    _TELEMETRY_SNAPSHOT_EVENT.set()
    _LATEST_TELEMETRY_BYTES = None
    global _server_instance_v6, _server_thread_v6
    if _server_instance_v6:
        try:
            _server_instance_v6.shutdown()
            _server_instance_v6.server_close()
        except Exception:
            pass
        _server_instance_v6 = None
        _server_thread_v6 = None
    if _server_instance:
        try:
            _server_instance.shutdown()
            _server_instance.server_close()
        except Exception:
            pass
        _server_instance = None
        _server_thread = None
        print("[RemoteServer] Micro-serveur arrêté.")


if __name__ == "__main__":
    import time
    start_remote_server()
    print("Serveur en cours d'exécution. Appuyez sur Ctrl+C pour stopper.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        stop_remote_server()
