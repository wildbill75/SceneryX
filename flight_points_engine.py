#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Scenery X 2.0 — Flight Points Engine (Estimation Mode 15A + Actual Post-Flight Mode 15B).
Zero external dependencies; pure deterministic math matching web/app.js 1-to-1.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

import challenging_airports

try:
    import logbook_db
except Exception:
    logbook_db = None

try:
    import foqa_scoring
except Exception:
    foqa_scoring = None

_POINTS_DB_LOCK = threading.RLock()

ROTATION_MULTIPLIERS: Dict[int, float] = {
    1: 1.00,
    2: 1.10,
    3: 1.20,
    4: 1.30,
}

POINTS_SCALE_MIGRATION_NAME = "schema_migration_15p_points_scale"


def compute_base_leg_points(duration_min: float) -> int:
    """
    Mini-Batch 15P rescaled single-leg base flight points (tens & hundreds):
      - Short Hop (< 1h15):        60 - 110 PTS
      - Medium Sector (1h15-3h30): 120 - 220 PTS (e.g. LGIR->LSZH 2h50 => ~187 PTS)
      - Long Sector (3h30-7h00):   230 - 360 PTS
      - Ultra / Long-Haul (7h+):   380 - 550 PTS (cap 550 PTS)
    """
    try:
        dur = max(0.0, float(duration_min or 0.0))
    except (TypeError, ValueError):
        dur = 0.0
    h = max(0.25, dur / 60.0)
    if h <= 1.25:
        pts = 48.0 + 48.0 * h
    elif h <= 3.50:
        pts = 108.0 + 49.78 * (h - 1.25)
    elif h <= 7.00:
        pts = 220.0 + 40.0 * (h - 3.50)
    else:
        pts = min(550.0, 360.0 + 27.0 * (h - 7.00))
    return int(_round_half_up(pts))

# Active significant weather phenomena regex (rain, snow, thunderstorm, fog, freezing precip, hail)
_PRECIP_WX_RE = re.compile(r"(?:^|\s|[-+])(?:VC)?(?:SH|FZ|TS|BL|DR|MI|BC|PR)?(?:RA|SN|TS|FG|GR|GS|PL|DZ|SQ)(?:[A-Z]{0,4})(?:\s|$)")


def _round_half_up(value: float) -> int:
    """Deterministic half-up integer rounding matching JavaScript Math.round() for non-negative numbers."""
    return int(math.floor(float(value) + 0.5))


def get_rotation_multiplier(legs_count: int) -> float:
    n = max(1, min(4, int(legs_count or 1)))
    return float(ROTATION_MULTIPLIERS.get(n, 1.00))


def compute_solar_phase(lat: float, lon: float, utc_ts: Optional[float] = None) -> Dict[str, Any]:
    """
    Computes exact astronomical solar elevation (Spencer equation) for DEP/ARR Solar Pills & Night Points.
    Thresholds (Batch 15A):
      - alt_sun_deg < -6.0°          -> NIGHT (civil night)
      - -6.0° <= alt_sun_deg <= 4.0° -> SUNSET (hour_angle >= 0) / SUNRISE (hour_angle < 0)
      - alt_sun_deg > 4.0°           -> DAY (no solar pill / no night bonus)
    """
    try:
        lat_f = float(lat)
        lon_f = float(lon)
    except (TypeError, ValueError):
        return {
            "sun_alt_deg": 20.0,
            "hour_angle_deg": 0.0,
            "phase": "DAY",
            "label": "",
            "tooltip": "",
        }

    ts = float(utc_ts) if utc_ts is not None else time.time()
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    day_of_year = dt.timetuple().tm_yday
    utc_hours = dt.hour + (dt.minute / 60.0) + (dt.second / 3600.0)

    gamma = (2.0 * math.pi / 365.0) * (day_of_year - 1 + (utc_hours - 12.0) / 24.0)
    decl_rad = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2.0 * gamma)
        + 0.000907 * math.sin(2.0 * gamma)
    )
    eqtime_min = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2.0 * gamma)
        - 0.040849 * math.sin(2.0 * gamma)
    )

    true_solar_min = ((utc_hours * 60.0) + (4.0 * lon_f) + eqtime_min) % 1440.0
    hour_angle_deg = (true_solar_min / 4.0) - 180.0
    hour_angle_rad = math.radians(hour_angle_deg)
    lat_rad = math.radians(lat_f)

    sin_alt = (
        math.sin(lat_rad) * math.sin(decl_rad)
        + math.cos(lat_rad) * math.cos(decl_rad) * math.cos(hour_angle_rad)
    )
    sun_alt_deg = round(math.degrees(math.asin(max(-1.0, min(1.0, sin_alt)))), 1)
    ha_rounded = round(hour_angle_deg, 1)

    if sun_alt_deg < -6.0:
        return {
            "sun_alt_deg": sun_alt_deg,
            "hour_angle_deg": ha_rounded,
            "phase": "NIGHT",
            "label": "NIGHT",
            "tooltip": f"Night operations at scheduled time (solar elevation {sun_alt_deg:.1f}°)",
        }
    if sun_alt_deg <= 4.0:
        is_sunset = hour_angle_deg >= 0.0
        phase = "SUNSET" if is_sunset else "SUNRISE"
        word = "Sunset" if is_sunset else "Sunrise"
        return {
            "sun_alt_deg": sun_alt_deg,
            "hour_angle_deg": ha_rounded,
            "phase": phase,
            "label": phase,
            "tooltip": f"{word} twilight operations at scheduled time (solar elevation {sun_alt_deg:.1f}°)",
        }
    return {
        "sun_alt_deg": sun_alt_deg,
        "hour_angle_deg": ha_rounded,
        "phase": "DAY",
        "label": "",
        "tooltip": "",
    }


def get_visited_icaos_from_logbook(db_path: Optional[str] = None) -> Set[str]:
    """Read-only lookup of all unique airports already visited in logbook.db & scenery_visits.json."""
    visited: Set[str] = set()
    try:
        target_db = db_path or (
            logbook_db.get_default_logbook_path()
            if (logbook_db is not None and hasattr(logbook_db, "get_default_logbook_path"))
            else os.path.join(os.environ.get("APPDATA", ""), "SceneryX", "logbook.db")
        )
        if target_db and os.path.isfile(target_db):
            conn = sqlite3.connect(f"file:{target_db}?mode=ro", uri=True, timeout=2.0)
            try:
                cur = conn.execute(
                    "SELECT DISTINCT UPPER(TRIM(dep_icao)) FROM flights WHERE dep_icao IS NOT NULL AND TRIM(dep_icao) != '' "
                    "UNION "
                    "SELECT DISTINCT UPPER(TRIM(arr_icao)) FROM flights WHERE arr_icao IS NOT NULL AND TRIM(arr_icao) != ''"
                )
                for (ic,) in cur.fetchall():
                    if ic:
                        visited.add(str(ic).strip().upper())
            finally:
                conn.close()
    except Exception:
        pass

    try:
        appdata = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA") or ""
        visits_path = os.path.join(appdata, "SceneryX", "scenery_visits.json")
        if visits_path and os.path.isfile(visits_path):
            with open(visits_path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            if isinstance(raw, dict):
                for ic, meta in raw.items():
                    if isinstance(meta, dict):
                        if int(meta.get("visit_count") or 0) > 0:
                            visited.add(str(ic).strip().upper())
                    elif isinstance(meta, (int, float)) and meta > 0:
                        visited.add(str(ic).strip().upper())
    except Exception:
        pass

    return visited


def _has_active_precip(wx: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(wx, dict):
        return False
    wx_str = str(wx.get("wx_string") or "").strip().upper()
    if wx_str and _PRECIP_WX_RE.search(f" {wx_str} "):
        return True
    raw = str(wx.get("raw_metar") or "").strip().upper()
    if raw:
        # Exclude RMK section to prevent remark false positives
        main_part = raw.split(" RMK ")[0]
        if _PRECIP_WX_RE.search(f" {main_part} "):
            return True
    return False


def _eval_wx_category_pts(wx: Optional[Dict[str, Any]], is_arr: bool) -> Tuple[int, str]:
    if not isinstance(wx, dict):
        return 0, ""
    cat = str(wx.get("flight_category") or "").strip().upper()
    badge = str(wx.get("weather_badge") or "").strip().upper()
    if not cat:
        if badge == "BAD_IFR":
            cat = "IFR"
        elif badge == "MVFR":
            cat = "MVFR"
        else:
            cat = "VFR"

    vis_sm = wx.get("vis_sm")
    is_low_vis_1500m = False
    if vis_sm is not None:
        try:
            # 1500 meters ~= 0.932 statute miles
            is_low_vis_1500m = float(vis_sm) < 0.932
        except (TypeError, ValueError):
            is_low_vis_1500m = False

    if cat == "LIFR" or is_low_vis_1500m:
        return (150 if is_arr else 60), ("LIFR" if cat == "LIFR" else "VIS <1500M")
    if cat == "IFR" or badge == "BAD_IFR":
        return (95 if is_arr else 40), "IFR"
    if cat == "MVFR":
        return (40 if is_arr else 20), "MVFR"
    return 0, ""


def _eval_wind_pts(dep_wx: Optional[Dict[str, Any]], arr_wx: Optional[Dict[str, Any]]) -> Tuple[int, str]:
    max_eff = 0.0
    max_spread = 0.0
    label_part = ""
    for wx in (arr_wx, dep_wx):
        if not isinstance(wx, dict):
            continue
        try:
            w = float(wx.get("wind_kts") or 0.0)
        except (TypeError, ValueError):
            w = 0.0
        try:
            g = float(wx.get("wind_gust_kts") or 0.0)
        except (TypeError, ValueError):
            g = 0.0
        try:
            xw = float(wx.get("max_crosswind_kts") or 0.0)
        except (TypeError, ValueError):
            xw = 0.0
        eff = max(w, g, xw)
        spread = (g - w) if (g > w and w > 0) else 0.0
        if eff > max_eff or (eff == max_eff and spread > max_spread):
            max_eff = eff
            # _round_half_up, not round(): Python rounds 12.5 to 12, JavaScript Math.round gives 13
            if g > w and w > 0:
                label_part = f"{_round_half_up(w)}G{_round_half_up(g)}KT"
            elif eff > 0:
                label_part = f"{_round_half_up(eff)}KT"
        if spread > max_spread:
            max_spread = spread

    if max_eff >= 29.0 or max_spread >= 10.0:
        return 180, (label_part or "GUSTS")
    if max_eff >= 22.0:
        return 120, (label_part or "22+KT")
    if max_eff >= 15.0:
        return 60, (label_part or "15+KT")
    return 0, ""


def _format_dur_hm(duration_min: float) -> str:
    m_tot = max(0, int(_round_half_up(duration_min)))
    return f"{m_tot // 60}h{m_tot % 60:02d}"


def estimate_leg_points(
    leg: Dict[str, Any],
    visited_icaos: Optional[Set[str]] = None,
    discovered_in_rotation: Optional[Set[str]] = None,
    mode: str = "ESTIMATED",
    foqa_grade_mult: float = 1.0,
) -> Dict[str, Any]:
    """
    Computes Flight Points for a single leg (Estimation Mode or Actual Post-Flight Mode).
    Mutates `discovered_in_rotation` if provided so each unique arr_icao only earns
    Unexplored Addon Scenery Discovery Bonus ONCE per rotation.
    """
    dep_icao = str(leg.get("dep_icao") or "").strip().upper()
    arr_icao = str(leg.get("arr_icao") or "").strip().upper()
    try:
        duration_min = max(0.0, float(leg.get("duration_min") or 0.0))
    except (TypeError, ValueError):
        duration_min = 0.0

    # 1. Base Active Flying Score (Mini-Batch 15P tens/hundreds scale)
    base_pts = compute_base_leg_points(duration_min)

    dep_phase = str(leg.get("dep_solar_phase") or "").strip().upper()
    arr_phase = str(leg.get("arr_solar_phase") or "").strip().upper()
    if not dep_phase and leg.get("dep_utc_ts") is not None and leg.get("dep_lat") is not None and leg.get("dep_lon") is not None:
        dep_phase = compute_solar_phase(leg["dep_lat"], leg["dep_lon"], leg["dep_utc_ts"])["phase"]
    if not arr_phase and leg.get("arr_utc_ts") is not None and leg.get("arr_lat") is not None and leg.get("arr_lon") is not None:
        arr_phase = compute_solar_phase(leg["arr_lat"], leg["arr_lon"], leg["arr_utc_ts"])["phase"]

    # Mini-Batch 15P: Pre-flight ESTIMATED mode NEVER spoils or includes contextual tag/weather challenge bonuses!
    # Those operational briefing challenges are evaluated strictly post-flight at Gate IN (PASSED +PTS / FAILED -PTS).
    weather_pts = 0
    solar_pts = 0
    chal_pts = 0
    discovery_pts = 0

    subtotal_pts = base_pts
    eff_grade_mult = float(foqa_grade_mult) if str(mode or "").upper() == "ACTUAL" else 1.0
    leg_total_pts = _round_half_up(subtotal_pts * eff_grade_mult)

    breakdown: List[Dict[str, Any]] = [
        {"key": "base", "label": f"Base Flight Ops ({_format_dur_hm(duration_min)})", "pts": base_pts},
    ]

    return {
        "dep_icao": dep_icao,
        "arr_icao": arr_icao,
        "duration_min": int(_round_half_up(duration_min)),
        "base_pts": base_pts,
        "weather_pts": weather_pts,
        "solar_pts": solar_pts,
        "challenging_pts": chal_pts,
        "discovery_pts": discovery_pts,
        "subtotal_pts": subtotal_pts,
        "leg_total_pts": leg_total_pts,
        "dep_solar_phase": dep_phase or "DAY",
        "arr_solar_phase": arr_phase or "DAY",
        "breakdown": breakdown,
    }


def estimate_rotation_points(
    legs: Iterable[Dict[str, Any]],
    visited_icaos: Optional[Iterable[str]] = None,
    mode: str = "ESTIMATED",
    foqa_grade_mult: float = 1.0,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Computes clean pre-flight Base Flight Points estimate for a 1..4-leg rotation
    on the Mini-Batch 15P tens/hundreds scale (1L x1.00 .. 4L x1.30, ceiling <= 1,100 PTS).
    Hidden operational briefing tag bonuses are strictly excluded until Gate IN debrief.
    """
    legs_list = list(legs or [])
    if visited_icaos is None:
        visited_set = get_visited_icaos_from_logbook(db_path=db_path)
    else:
        visited_set = {str(ic).strip().upper() for ic in visited_icaos if str(ic or "").strip()}

    discovered_in_rotation: Set[str] = set()
    per_leg: List[Dict[str, Any]] = []
    subtotal_pts = 0
    for lg in legs_list:
        if not isinstance(lg, dict):
            continue
        res = estimate_leg_points(
            lg,
            visited_icaos=visited_set,
            discovered_in_rotation=discovered_in_rotation,
            mode=mode,
            foqa_grade_mult=foqa_grade_mult,
        )
        per_leg.append(res)
        subtotal_pts += int(res["leg_total_pts"])

    legs_count = len(per_leg)
    multiplier = get_rotation_multiplier(legs_count) if legs_count > 0 else 1.00
    raw_total = _round_half_up(subtotal_pts * multiplier) if legs_count > 0 else 0
    total_pts = min(1100, raw_total) if str(mode or "ESTIMATED").upper() == "ESTIMATED" else raw_total

    return {
        "status": "ok",
        "mode": str(mode or "ESTIMATED").upper(),
        "legs_count": legs_count,
        "multiplier": multiplier,
        "subtotal_pts": subtotal_pts,
        "total_pts": total_pts,
        "per_leg": per_leg,
        "note": "Active briefing challenges & weather conditions are scored after Gate IN based on live FOQA execution.",
    }


# ==============================================================================
# MINI-BATCH 15B-1 / 15P: CAREER RANK LADDER (1/10 SCALE), SQLITE MIGRATION,
# ACTUAL POST-FLIGHT POINTS PERSISTENCE & /api/telemetry PARITY PAYLOAD
# ==============================================================================

CAREER_RANKS: Tuple[Tuple[int, str], ...] = (
    (0, "CADET"),
    (250, "SECOND OFFICER"),
    (750, "FIRST OFFICER"),
    (1800, "SENIOR FIRST OFFICER"),
    (3500, "CAPTAIN"),
    (7000, "SENIOR CAPTAIN"),
    (12000, "LINE CHECK CAPTAIN"),
)

_MONTH_ABBR_MAP: Dict[str, int] = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}

# Zero-dependency standard UTC offsets + DST rule groups for exact "HH:MMZ / HH:MML" formatting
_COUNTRY_STD_TZ: Dict[str, Tuple[float, str]] = {
    # EU DST (last Sun Mar 01:00Z -> last Sun Oct 01:00Z)
    "GB": (0.0, "EU"), "IE": (0.0, "EU"), "PT": (0.0, "EU"), "FO": (0.0, "EU"), "JE": (0.0, "EU"), "GG": (0.0, "EU"), "IM": (0.0, "EU"),
    "FR": (1.0, "EU"), "DE": (1.0, "EU"), "IT": (1.0, "EU"), "ES": (1.0, "EU"), "NL": (1.0, "EU"), "BE": (1.0, "EU"),
    "CH": (1.0, "EU"), "AT": (1.0, "EU"), "LU": (1.0, "EU"), "NO": (1.0, "EU"), "SE": (1.0, "EU"), "DK": (1.0, "EU"),
    "PL": (1.0, "EU"), "CZ": (1.0, "EU"), "SK": (1.0, "EU"), "HU": (1.0, "EU"), "HR": (1.0, "EU"), "SI": (1.0, "EU"),
    "RS": (1.0, "EU"), "BA": (1.0, "EU"), "ME": (1.0, "EU"), "MK": (1.0, "EU"), "AL": (1.0, "EU"), "XK": (1.0, "EU"),
    "MT": (1.0, "EU"), "MC": (1.0, "EU"), "AD": (1.0, "EU"), "GI": (1.0, "EU"), "LI": (1.0, "EU"),
    "GR": (2.0, "EU"), "FI": (2.0, "EU"), "RO": (2.0, "EU"), "BG": (2.0, "EU"), "EE": (2.0, "EU"), "LV": (2.0, "EU"),
    "LT": (2.0, "EU"), "CY": (2.0, "EU"), "UA": (2.0, "EU"), "MD": (2.0, "EU"), "IL": (2.0, "EU"),
    # Fixed offsets (no DST)
    "IS": (0.0, "NONE"), "MA": (1.0, "NONE"), "DZ": (1.0, "NONE"), "TN": (1.0, "NONE"),
    "EG": (2.0, "NONE"), "ZA": (2.0, "NONE"), "TR": (3.0, "NONE"), "SA": (3.0, "NONE"), "QA": (3.0, "NONE"),
    "BH": (3.0, "NONE"), "KW": (3.0, "NONE"), "KE": (3.0, "NONE"), "AE": (4.0, "NONE"), "OM": (4.0, "NONE"),
    "MU": (4.0, "NONE"), "RE": (4.0, "NONE"), "IN": (5.5, "NONE"), "NP": (5.75, "NONE"), "BT": (6.0, "NONE"),
    "TH": (7.0, "NONE"), "VN": (7.0, "NONE"), "SG": (8.0, "NONE"), "MY": (8.0, "NONE"), "CN": (8.0, "NONE"),
    "HK": (8.0, "NONE"), "TW": (8.0, "NONE"), "PH": (8.0, "NONE"), "JP": (9.0, "NONE"), "KR": (9.0, "NONE"),
    "BR": (-3.0, "NONE"), "AR": (-3.0, "NONE"), "UY": (-3.0, "NONE"), "CL": (-4.0, "NONE"),
    "CO": (-5.0, "NONE"), "PE": (-5.0, "NONE"), "EC": (-5.0, "NONE"), "PA": (-5.0, "NONE"),
    "DO": (-4.0, "NONE"), "PR": (-4.0, "NONE"), "SX": (-4.0, "NONE"), "BL": (-4.0, "NONE"),
    "CR": (-6.0, "NONE"), "GT": (-6.0, "NONE"), "HN": (-6.0, "NONE"),
    "NZ": (12.0, "NZ"),
}


def get_pilot_career_rank(total_points: int) -> Dict[str, Any]:
    """Computes current Pilot Career Rank and progression toward next rank."""
    pts = max(0, int(_round_half_up(float(total_points or 0))))
    cur_idx = 0
    for idx, (floor_v, _title) in enumerate(CAREER_RANKS):
        if pts >= floor_v:
            cur_idx = idx
        else:
            break

    floor_pts, rank_title = CAREER_RANKS[cur_idx]
    if cur_idx + 1 < len(CAREER_RANKS):
        next_at, next_title = CAREER_RANKS[cur_idx + 1]
        span = max(1, next_at - floor_pts)
        progress = max(0.0, min(100.0, ((pts - floor_pts) / float(span)) * 100.0))
        pts_to_next = max(0, next_at - pts)
    else:
        next_at = None
        next_title = None
        progress = 100.0
        pts_to_next = 0

    return {
        "total_points": pts,
        "rank_title": rank_title,
        "rank_floor_pts": floor_pts,
        "next_rank_title": next_title,
        "next_rank_at_pts": next_at,
        "pts_to_next_rank": pts_to_next,
        "rank_progress_pct": round(progress, 1),
    }


def _resolve_db_path(db_path: Optional[str] = None) -> str:
    if db_path:
        return str(db_path)
    if logbook_db is not None and hasattr(logbook_db, "get_default_logbook_path"):
        return str(logbook_db.get_default_logbook_path())
    appdata = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    user_dir = os.path.join(appdata, "SceneryX")
    os.makedirs(user_dir, exist_ok=True)
    return os.path.join(user_dir, "logbook.db")


def ensure_logbook_points_schema(
    db_path: Optional[str] = None,
    create_backup_tag: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Idempotent SQLite schema migration on flights table:
      - flight_points INTEGER DEFAULT 0
      - rotation_bonus_pts INTEGER DEFAULT 0
      - points_breakdown_json TEXT DEFAULT '{}'
    Optionally creates <db_path>.<create_backup_tag> if missing before writing.
    """
    target_db = _resolve_db_path(db_path)
    if not os.path.isfile(target_db):
        return {"status": "missing_db", "db_path": target_db, "added_columns": []}

    with _POINTS_DB_LOCK:
        backup_path = None
        if create_backup_tag:
            backup_path = f"{target_db}.{str(create_backup_tag).lstrip('.')}"
            if not os.path.exists(backup_path):
                shutil.copy2(target_db, backup_path)

        conn = sqlite3.connect(target_db, timeout=10.0)
        try:
            cols = {row[1] for row in conn.execute("PRAGMA table_info(flights)").fetchall()}
            added: List[str] = []
            migrations = (
                ("flight_points", "INTEGER DEFAULT 0"),
                ("rotation_bonus_pts", "INTEGER DEFAULT 0"),
                ("points_breakdown_json", "TEXT DEFAULT '{}'"),
            )
            for col_name, col_def in migrations:
                if col_name not in cols:
                    conn.execute(f"ALTER TABLE flights ADD COLUMN {col_name} {col_def}")
                    added.append(col_name)
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "name TEXT PRIMARY KEY, "
                "applied_utc TEXT NOT NULL"
                ")"
            )
            conn.commit()
            return {
                "status": "ok",
                "db_path": target_db,
                "backup_path": backup_path,
                "added_columns": added,
            }
        finally:
            conn.close()


def migrate_points_scale_15p(
    db_path: Optional[str] = None,
    create_backup_tag: Optional[str] = "pre_15p_backup",
) -> Dict[str, Any]:
    """
    One-time, strictly idempotent SQLite migration (`schema_migration_15p_points_scale`):
      - Rescales all existing recorded flights' `flight_points`, `rotation_bonus_pts`, and
        numeric breakdown point fields proportionally by `1/10` (`round(old / 10.0)`),
        keeping Pilot Hub career progress 100% consistent with the new tens/hundreds scale.
      - Guarded by `schema_migrations` row so repeated invocations are instant no-ops.
    """
    target_db = _resolve_db_path(db_path)
    if not os.path.isfile(target_db):
        return {"status": "missing_db", "scaled_flights": 0}

    ensure_logbook_points_schema(db_path=target_db, create_backup_tag=create_backup_tag)

    with _POINTS_DB_LOCK:
        conn = sqlite3.connect(target_db, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            already = conn.execute(
                "SELECT applied_utc FROM schema_migrations WHERE name = ?",
                (POINTS_SCALE_MIGRATION_NAME,),
            ).fetchone()
            if already:
                return {"status": "already_migrated", "scaled_flights": 0, "applied_utc": already[0]}

            rows = [dict(r) for r in conn.execute("SELECT id, flight_points, rotation_bonus_pts, points_breakdown_json FROM flights").fetchall()]
            scaled_count = 0
            scale_keys = (
                "base_pts", "weather_pts", "solar_pts", "challenging_pts", "discovery_pts",
                "raw_subtotal_pts", "leg_earned_pts", "rotation_bonus_pts",
                "rotation_legs_subtotal_pts", "rotation_total_points", "challenge_net_pts",
            )
            for r in rows:
                fid = int(r["id"])
                old_fp = int(r.get("flight_points") or 0)
                old_rb = int(r.get("rotation_bonus_pts") or 0)
                if old_fp <= 0 and old_rb <= 0:
                    continue
                new_fp = max(1, _round_half_up(old_fp / 10.0)) if old_fp > 0 else 0
                new_rb = _round_half_up(old_rb / 10.0) if old_rb > 0 else 0

                raw_bd = r.get("points_breakdown_json")
                new_bd_json = raw_bd if isinstance(raw_bd, str) and raw_bd.strip() else "{}"
                try:
                    bd = json.loads(new_bd_json)
                    if isinstance(bd, dict):
                        for k in scale_keys:
                            if k in bd and isinstance(bd[k], (int, float)) and not isinstance(bd[k], bool):
                                v = float(bd[k])
                                bd[k] = _round_half_up(v / 10.0) if v >= 0 else -_round_half_up(abs(v) / 10.0)
                        if isinstance(bd.get("lines"), list):
                            for ln in bd["lines"]:
                                if isinstance(ln, dict) and isinstance(ln.get("pts"), (int, float)):
                                    lv = float(ln["pts"])
                                    ln["pts"] = _round_half_up(lv / 10.0) if lv >= 0 else -_round_half_up(abs(lv) / 10.0)
                        bd["scale_version"] = "15P"
                        new_bd_json = json.dumps(bd, ensure_ascii=False)
                except Exception:
                    pass

                conn.execute(
                    "UPDATE flights SET flight_points = ?, rotation_bonus_pts = ?, points_breakdown_json = ? WHERE id = ?",
                    (new_fp, new_rb, new_bd_json, fid),
                )
                scaled_count += 1

            applied_ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (name, applied_utc) VALUES (?, ?)",
                (POINTS_SCALE_MIGRATION_NAME, applied_ts),
            )
            conn.commit()
            return {"status": "migrated", "scaled_flights": scaled_count, "applied_utc": applied_ts}
        finally:
            conn.close()


def resolve_foqa_points_multiplier(
    leg_score: Optional[float] = None,
    leg_grade: Optional[str] = None,
    stabilized_1000ft: Optional[Any] = None,
    go_arounds: Optional[int] = 0,
    foqa_flags: Optional[Any] = None,
) -> Tuple[float, str, str]:
    """
    Returns (foqa_mult, effective_grade, reason_label) — Mini-Batch 15P scale:
      - S (>= 96%): x1.15
      - A (90-95.9%): x1.05
      - B (80-89.9%): x1.00
      - C (68-79.9%): x0.75
      - D / F (< 68% or forced unstabilized landing): x0.45
      - Legacy NULL FOQA rows: x1.00
    Never penalizes a safe Go-Around (go_arounds > 0 without forced unstabilized flag).
    """
    flags_list: List[str] = []
    if isinstance(foqa_flags, str) and foqa_flags.strip():
        try:
            parsed = json.loads(foqa_flags)
            if isinstance(parsed, list):
                flags_list = [str(x).strip().upper() for x in parsed]
            else:
                flags_list = [foqa_flags.strip().upper()]
        except Exception:
            flags_list = [foqa_flags.strip().upper()]
    elif isinstance(foqa_flags, (list, tuple, set)):
        flags_list = [str(x).strip().upper() for x in foqa_flags]

    ga_cnt = int(go_arounds or 0)
    has_forced_flag = any("UNSTABILIZED FORCED" in fl for fl in flags_list)
    forced_unstab = bool(has_forced_flag or (stabilized_1000ft in (0, False) and ga_cnt == 0))
    has_structural_cap_flag = any(
        ("TAIL STRIKE" in fl or "TAIL_STRIKE" in fl or "WINGTIP" in fl)
        for fl in flags_list
    )

    raw_grade = str(leg_grade or "").strip().upper()
    if leg_score is None and not raw_grade:
        return 1.00, "", "Legacy / Unscored (x1.00)"

    if forced_unstab:
        return 0.45, "D", "FOQA D / Unstabilized Forced (x0.45)"

    if leg_score is not None:
        try:
            sc = float(leg_score)
            if has_structural_cap_flag:
                if sc < 68.0:
                    return 0.45, "D", f"FOQA D {sc:.1f}% (x0.45)"
                return 0.75, "C", f"FOQA C {sc:.1f}% / Structural Incident (x0.75)"
            if sc >= 96.0 or raw_grade == "S":
                return 1.15, "S", f"FOQA S {sc:.1f}% (x1.15)"
            if sc >= 90.0:
                return 1.05, "A", f"FOQA A {sc:.1f}% (x1.05)"
            if sc >= 80.0:
                return 1.00, "B", f"FOQA B {sc:.1f}% (x1.00)"
            if sc >= 68.0:
                return 0.75, "C", f"FOQA C {sc:.1f}% (x0.75)"
            return 0.45, "D", f"FOQA D {sc:.1f}% (x0.45)"
        except (TypeError, ValueError):
            pass

    grade_map = {
        "S": (1.15, "FOQA S (x1.15)"),
        "A": (1.05, "FOQA A (x1.05)"),
        "B": (1.00, "FOQA B (x1.00)"),
        "C": (0.75, "FOQA C (x0.75)"),
        "D": (0.45, "FOQA D (x0.45)"),
        "F": (0.40, "FOQA F (x0.40)"),
    }
    if has_structural_cap_flag and raw_grade in ("S", "A", "B", ""):
        return 0.75, "C", "FOQA C / Structural Incident (x0.75)"
    if raw_grade in grade_map:
        mult, lbl = grade_map[raw_grade]
        return mult, raw_grade, lbl
    return 1.00, raw_grade, "FOQA Standard (x1.00)"


def _parse_hhmm_minutes(hhmm: Any) -> Optional[int]:
    if hhmm is None:
        return None
    m = re.match(r"^\s*(\d{1,2}):(\d{2})", str(hhmm))
    if not m:
        return None
    h, mn = int(m.group(1)), int(m.group(2))
    if 0 <= h <= 23 and 0 <= mn <= 59:
        return h * 60 + mn
    return None


def _parse_reference_utc_date(sim_date_str: Optional[str], completed_utc_iso: Optional[str]) -> Optional[datetime]:
    s = str(sim_date_str or "").strip().upper()
    m = re.match(r"^(\d{1,2})([A-Z]{3})(\d{2,4})$", s)
    if m:
        day = int(m.group(1))
        mon = _MONTH_ABBR_MAP.get(m.group(2))
        yr_raw = int(m.group(3))
        yr = (2000 + yr_raw) if yr_raw < 100 else yr_raw
        if mon and 1 <= day <= 31:
            try:
                return datetime(yr, mon, day, 0, 0, tzinfo=timezone.utc)
            except ValueError:
                pass
    iso = str(completed_utc_iso or "").strip()
    m_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})", iso)
    if m_iso:
        try:
            return datetime(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)), 0, 0, tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


def _lookup_airport_geo_and_cat(icao: str) -> Dict[str, Any]:
    ic = str(icao or "").strip().upper()
    out: Dict[str, Any] = {"icao": ic, "lat": None, "lon": None, "country": "", "category": ""}
    if not ic:
        return out
    try:
        if logbook_db is not None and hasattr(logbook_db, "_load_airports_index"):
            ap = (logbook_db._load_airports_index() or {}).get(ic)
            if isinstance(ap, dict):
                lat_v = ap.get("lat") if ap.get("lat") is not None else ap.get("latitude_deg")
                lon_v = ap.get("lon") if ap.get("lon") is not None else ap.get("longitude_deg")
                if lat_v is not None and lon_v is not None:
                    out["lat"] = float(lat_v)
                    out["lon"] = float(lon_v)
                out["country"] = str(ap.get("country") or ap.get("iso_country") or "").strip().upper()
    except Exception:
        pass
    try:
        if logbook_db is not None and hasattr(logbook_db, "_load_installed_categories"):
            cats = logbook_db._load_installed_categories() or {}
            if ic in cats:
                out["category"] = str(cats[ic] or "").strip().upper()
    except Exception:
        pass
    return out


def _eval_actual_weather_pts(
    flight: Dict[str, Any],
    foqa_telemetry: Optional[Dict[str, Any]] = None,
    dep_weather: Optional[Dict[str, Any]] = None,
    arr_weather: Optional[Dict[str, Any]] = None,
) -> Tuple[int, str]:
    """
    Evaluates real post-flight Weather & Wind Challenge points:
      1. Prefers recorded live SimConnect final-approach sensors (`foqa_telemetry`) when present.
      2. Cleanly merges / falls back to recorded DB `weather_tags` & `max_crosswind_kt` or METARs.
    """
    ft = foqa_telemetry if isinstance(foqa_telemetry, dict) else {}
    dep_wx = dep_weather if isinstance(dep_weather, dict) else (
        flight.get("dep_weather") if isinstance(flight.get("dep_weather"), dict) else None
    )
    arr_wx = arr_weather if isinstance(arr_weather, dict) else (
        flight.get("arr_weather") if isinstance(flight.get("arr_weather"), dict) else (
            flight.get("weather") if isinstance(flight.get("weather"), dict) else None
        )
    )

    # Parse historical weather_tags (string or list)
    raw_tags = flight.get("weather_tags")
    tag_tokens: Set[str] = set()
    if isinstance(raw_tags, str) and raw_tags.strip():
        for part in re.split(r"[,;/|]+", raw_tags):
            p = part.strip().upper()
            if p:
                tag_tokens.add(p)
    elif isinstance(raw_tags, (list, tuple, set)):
        for part in raw_tags:
            p = str(part or "").strip().upper()
            if p:
                tag_tokens.add(p)

    # 1. Arrival visibility / IMC category
    arr_cat_pts = 0
    arr_cat_lbl = ""
    min_vis_m = ft.get("final_min_visibility_m")
    low_imc = bool(ft.get("final_low_ceiling_imc", False))
    if min_vis_m is not None:
        try:
            vis_f = float(min_vis_m)
            if vis_f < 1500.0:
                arr_cat_pts, arr_cat_lbl = 150, "VIS <1500M"
            elif low_imc or vis_f < 5000.0:
                arr_cat_pts, arr_cat_lbl = 95, "LOW VIS IMC"
        except (TypeError, ValueError):
            pass
    elif low_imc:
        arr_cat_pts, arr_cat_lbl = 95, "LOW VIS IMC"

    if arr_cat_pts == 0:
        if any("LIFR" in t or "VIS <1500" in t for t in tag_tokens):
            arr_cat_pts, arr_cat_lbl = 150, "LIFR"
        elif any("LOW VIS" in t or "IMC" in t or t == "IFR" for t in tag_tokens):
            arr_cat_pts, arr_cat_lbl = 95, "LOW VIS IMC"
        elif any("MVFR" in t for t in tag_tokens):
            arr_cat_pts, arr_cat_lbl = 40, "MVFR"
        elif arr_wx:
            arr_cat_pts, arr_cat_lbl = _eval_wx_category_pts(arr_wx, is_arr=True)

    # Departure METAR category if available
    dep_cat_pts, dep_cat_lbl = _eval_wx_category_pts(dep_wx, is_arr=False) if dep_wx else (0, "")

    # 2. Precipitation / active wx phenomena (+45 once per leg)
    precip_active = bool(ft.get("final_precip_active", False))
    if not precip_active:
        precip_active = any(
            tok in t for t in tag_tokens for tok in ("PRECIP", "RAIN", "SNOW", "STORM", "THUNDER", "FOG", "ICE")
        )
    if not precip_active:
        precip_active = _has_active_precip(arr_wx) or _has_active_precip(dep_wx)
    precip_pts = 45 if precip_active else 0

    # 3. Wind / Crosswind / Gusts
    max_eff = 0.0
    max_spread = 0.0
    wind_lbl = ""

    # SimConnect live sensors or recorded DB max_crosswind_kt
    try:
        xw_rec = float(ft.get("final_max_crosswind_kt") if ft.get("final_max_crosswind_kt") is not None else (flight.get("max_crosswind_kt") or 0.0))
    except (TypeError, ValueError):
        xw_rec = 0.0
    try:
        gust_spread_rec = float(ft.get("final_gust_spread_kt") or 0.0)
    except (TypeError, ValueError):
        gust_spread_rec = 0.0

    if xw_rec > max_eff:
        max_eff = xw_rec
        wind_lbl = f"XWIND {int(_round_half_up(xw_rec))}KT"
    if gust_spread_rec > max_spread:
        max_spread = gust_spread_rec
        if gust_spread_rec >= 10.0 and not wind_lbl:
            wind_lbl = f"GUST +{int(_round_half_up(gust_spread_rec))}KT"

    metar_wind_pts, metar_wind_lbl = _eval_wind_pts(dep_wx, arr_wx)

    sensor_wind_pts = 0
    if max_eff >= 29.0 or max_spread >= 10.0:
        sensor_wind_pts = 180
    elif max_eff >= 22.0:
        sensor_wind_pts = 120
    elif max_eff >= 15.0:
        sensor_wind_pts = 60
    elif any("GUST" in t or "SHEAR" in t or "XWIND" in t or "CROSSWIND" in t for t in tag_tokens):
        sensor_wind_pts = 60
        wind_lbl = wind_lbl or "GUSTY"

    if sensor_wind_pts >= metar_wind_pts:
        wind_pts = sensor_wind_pts
        eff_wind_lbl = wind_lbl
    else:
        wind_pts = metar_wind_pts
        eff_wind_lbl = metar_wind_lbl

    total_wx_pts = arr_cat_pts + dep_cat_pts + precip_pts + wind_pts
    parts: List[str] = []
    if arr_cat_lbl:
        parts.append(f"ARR {arr_cat_lbl}")
    if dep_cat_lbl:
        parts.append(f"DEP {dep_cat_lbl}")
    if wind_pts > 0 and eff_wind_lbl:
        parts.append(eff_wind_lbl)
    if precip_pts > 0:
        parts.append("PRECIP")
    return total_wx_pts, " / ".join(parts)


def compute_actual_leg_points(
    flight: Dict[str, Any],
    foqa_telemetry: Optional[Dict[str, Any]] = None,
    dep_weather: Optional[Dict[str, Any]] = None,
    arr_weather: Optional[Dict[str, Any]] = None,
    prior_visited_arr_icaos: Optional[Set[str]] = None,
    foqa_result: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Computes verified Post-Flight Points for a completed Gate IN leg (Mini-Batch 15P scale):
      1. Rescaled tens/hundreds Base Flight Ops (`compute_base_leg_points`) scaled by FOQA execution multiplier.
      2. Real telemetry Pass/Fail evaluation for every active DEP/ARR contextual tag (`PASSED +PTS` / `FAILED -PTS`).
      3. Rescaled First-Visit Addon Scenery Discovery bonus (`+15` Payware / `+8` Freeware).
      4. Multi-leg rotation completion bonus (`1.0 / 1.10 / 1.20 / 1.30`) added when all legs finish.
    """
    dep_icao = str(flight.get("dep_icao") or "").strip().upper()
    arr_icao = str(flight.get("arr_icao") or "").strip().upper()
    diverted = bool(flight.get("diverted"))

    # 1. Base Active Flying Score from actual block time (15P tens/hundreds scale)
    block_min_raw = flight.get("actual_block_min")
    if block_min_raw is None or float(block_min_raw or 0) <= 0:
        block_min_raw = flight.get("scheduled_block_min") or flight.get("airborne_min") or flight.get("duration_min") or 0
    block_min = max(0.0, float(block_min_raw or 0.0))
    base_pts = compute_base_leg_points(block_min)

    # 2. Actual OUT/IN Solar Elevation
    dep_geo = _lookup_airport_geo_and_cat(dep_icao)
    arr_geo = _lookup_airport_geo_and_cat(arr_icao)
    dep_lat = flight.get("dep_lat") if flight.get("dep_lat") is not None else dep_geo["lat"]
    dep_lon = flight.get("dep_lon") if flight.get("dep_lon") is not None else dep_geo["lon"]
    arr_lat = flight.get("arr_lat") if flight.get("arr_lat") is not None else arr_geo["lat"]
    arr_lon = flight.get("arr_lon") if flight.get("arr_lon") is not None else arr_geo["lon"]

    ref_date = _parse_reference_utc_date(flight.get("sim_date_str"), flight.get("completed_utc_iso"))
    out_min = _parse_hhmm_minutes(flight.get("actual_out_utc") or flight.get("scheduled_std_hhmm"))
    in_min = _parse_hhmm_minutes(flight.get("actual_in_utc") or flight.get("scheduled_sta_hhmm"))

    dep_phase = str(flight.get("dep_solar_phase") or "").strip().upper() or "DAY"
    arr_phase = str(flight.get("arr_solar_phase") or "").strip().upper() or "DAY"
    if ref_date is not None and dep_phase == "DAY" and arr_phase == "DAY":
        in_dt = ref_date + timedelta(minutes=in_min) if in_min is not None else None
        if out_min is not None:
            out_dt = ref_date + timedelta(minutes=out_min)
            if in_min is not None and out_min > in_min and block_min > 0:
                out_dt = out_dt - timedelta(days=1)
        elif in_dt is not None and block_min > 0:
            out_dt = in_dt - timedelta(minutes=block_min)
        else:
            out_dt = None

        if out_dt is not None and dep_lat is not None and dep_lon is not None:
            dep_phase = compute_solar_phase(float(dep_lat), float(dep_lon), out_dt.timestamp())["phase"]
        if in_dt is not None and arr_lat is not None and arr_lon is not None:
            arr_phase = compute_solar_phase(float(arr_lat), float(arr_lon), in_dt.timestamp())["phase"]

    # 3. FOQA Execution Quality Multiplier (0.40x..1.15x on Base Flight Ops)
    foqa_mult, eff_grade, foqa_lbl = resolve_foqa_points_multiplier(
        leg_score=flight.get("leg_score"),
        leg_grade=flight.get("leg_grade"),
        stabilized_1000ft=flight.get("stabilized_1000ft"),
        go_arounds=flight.get("go_arounds"),
        foqa_flags=flight.get("foqa_flags_json"),
    )
    scaled_base_pts = _round_half_up(base_pts * foqa_mult)

    # 4. Contextual Tag Challenges (PASSED +PTS vs FAILED -PTS from live FOQA telemetry)
    eff_foqa_res = dict(foqa_result) if isinstance(foqa_result, dict) else {}
    if not eff_foqa_res:
        raw_det = flight.get("foqa_details_json")
        if isinstance(raw_det, dict):
            eff_foqa_res = dict(raw_det)
        elif isinstance(raw_det, str) and raw_det.strip():
            try:
                parsed_det = json.loads(raw_det)
                if isinstance(parsed_det, dict):
                    eff_foqa_res = parsed_det
            except Exception:
                pass
    if "leg_grade" not in eff_foqa_res and eff_grade:
        eff_foqa_res["leg_grade"] = eff_grade
    if "touchdown_fpm" not in eff_foqa_res and flight.get("touchdown_fpm") is not None:
        eff_foqa_res["touchdown_fpm"] = flight.get("touchdown_fpm")
    if "centerline_m" not in eff_foqa_res and flight.get("centerline_m") is not None:
        eff_foqa_res["centerline_m"] = flight.get("centerline_m")
    if "tdz_class" not in eff_foqa_res and flight.get("tdz_class"):
        eff_foqa_res["tdz_class"] = flight.get("tdz_class")
    if "stabilized_1000ft" not in eff_foqa_res and flight.get("stabilized_1000ft") is not None:
        eff_foqa_res["stabilized_1000ft"] = bool(flight.get("stabilized_1000ft"))
    if "max_crosswind_kt" not in eff_foqa_res and flight.get("max_crosswind_kt") is not None:
        eff_foqa_res["max_crosswind_kt"] = flight.get("max_crosswind_kt")

    raw_wx_tags = flight.get("weather_tags")
    wx_tags_list: List[str] = []
    if isinstance(raw_wx_tags, str) and raw_wx_tags.strip():
        try:
            parsed_wt = json.loads(raw_wx_tags)
            if isinstance(parsed_wt, list):
                wx_tags_list = [str(x).strip().upper() for x in parsed_wt if str(x or "").strip()]
            else:
                wx_tags_list = [p.strip().upper() for p in re.split(r"[,;/|]+", raw_wx_tags) if p.strip()]
        except Exception:
            wx_tags_list = [p.strip().upper() for p in re.split(r"[,;/|]+", raw_wx_tags) if p.strip()]
    elif isinstance(raw_wx_tags, (list, tuple, set)):
        wx_tags_list = [str(x).strip().upper() for x in raw_wx_tags if str(x or "").strip()]

    dep_wx_eff = dep_weather if isinstance(dep_weather, dict) else (
        flight.get("dep_weather") if isinstance(flight.get("dep_weather"), dict) else None
    )
    arr_wx_eff = arr_weather if isinstance(arr_weather, dict) else (
        flight.get("arr_weather") if isinstance(flight.get("arr_weather"), dict) else (
            flight.get("weather") if isinstance(flight.get("weather"), dict) else None
        )
    )

    planned_arr_rwy = str(
        (foqa_telemetry.get("planned_arr_runway") if isinstance(foqa_telemetry, dict) else "")
        or eff_foqa_res.get("planned_arr_runway")
        or flight.get("dest_rwy")
        or flight.get("planned_arr_runway")
        or ""
    ).strip().upper() or None

    chal_eval = (
        foqa_scoring.evaluate_operational_tag_challenges(
            dep_icao=dep_icao,
            arr_icao=arr_icao,
            foqa_telemetry=foqa_telemetry,
            foqa_result=eff_foqa_res,
            dep_weather=dep_wx_eff,
            arr_weather=arr_wx_eff,
            dep_solar_phase=dep_phase,
            arr_solar_phase=arr_phase,
            weather_tags=wx_tags_list,
            planned_arr_runway=planned_arr_rwy,
        )
        if (foqa_scoring is not None and hasattr(foqa_scoring, "evaluate_operational_tag_challenges"))
        else {"challenges": [], "net_pts": 0, "passed_count": 0, "failed_count": 0}
    )
    challenge_outcomes: List[Dict[str, Any]] = list(chal_eval.get("challenges") or [])
    challenge_net_pts = int(chal_eval.get("net_pts") or 0)

    # Category rollups for backwards-compatible analytics fields
    chal_pts = sum(int(c["pts_delta"]) for c in challenge_outcomes if c["code"] in ("TERRAIN_SID", "NOISE_ABATE", "SHORT_RWY_DEP", "HIGH_ALT_DEP", "CAT_C_BRIEF", "CAT_B_TECH_APP", "STEEP_APP", "SHORT_LDG", "HIGH_ALT_LDG"))
    weather_pts = sum(int(c["pts_delta"]) for c in challenge_outcomes if c["code"] in ("GUSTY_XWIND", "LOW_VIS", "IFR", "TSRA", "SNOW_ICING"))
    solar_pts = sum(int(c["pts_delta"]) for c in challenge_outcomes if c["code"] == "NIGHT_OPS")

    # 5. First-Visit Addon Scenery Discovery Bonus (15T rescaled: +25 Payware / +15 Freeware)
    prior_seen = prior_visited_arr_icaos if prior_visited_arr_icaos is not None else set()
    arr_cat = str(flight.get("arr_category") or "").strip().upper() or arr_geo["category"]
    discovery_pts = 0
    discovery_label = ""
    if arr_icao and not diverted and arr_icao not in prior_seen:
        if arr_cat == "PAYWARE":
            discovery_pts = 25
            discovery_label = f"First-Visit Payware ({arr_icao})"
        elif arr_cat == "FREEWARE":
            discovery_pts = 15
            discovery_label = f"First-Visit Freeware ({arr_icao})"

    raw_subtotal = base_pts + challenge_net_pts + discovery_pts
    leg_earned_pts = max(10, scaled_base_pts + challenge_net_pts + discovery_pts)

    lines: List[Dict[str, Any]] = [
        {"key": "base", "label": f"Base Flight Ops ({_format_dur_hm(block_min)})", "pts": scaled_base_pts},
    ]
    for co in challenge_outcomes:
        lines.append({
            "key": f"challenge_{str(co['code']).lower()}",
            "label": f"{co['label']} ({co['status']})",
            "pts": int(co["pts_delta"]),
            "passed": bool(co["passed"]),
        })
    if discovery_pts > 0:
        lines.append({"key": "discovery", "label": discovery_label, "pts": discovery_pts})

    breakdown_obj: Dict[str, Any] = {
        "mode": "ACTUAL",
        "scale_version": "15P",
        "block_min": int(_round_half_up(block_min)),
        "base_pts": base_pts,
        "scaled_base_pts": scaled_base_pts,
        "weather_pts": weather_pts,
        "solar_pts": solar_pts,
        "challenging_pts": chal_pts,
        "challenge_net_pts": challenge_net_pts,
        "challenge_outcomes": challenge_outcomes,
        "discovery_pts": discovery_pts,
        "raw_subtotal_pts": raw_subtotal,
        "foqa_multiplier": foqa_mult,
        "foqa_grade": eff_grade,
        "foqa_label": foqa_lbl,
        "leg_earned_pts": leg_earned_pts,
        "rotation_bonus_pts": 0,
        "rotation_multiplier": 1.0,
        "dep_solar_phase": dep_phase,
        "arr_solar_phase": arr_phase,
        "lines": lines,
    }
    return {
        "dep_icao": dep_icao,
        "arr_icao": arr_icao,
        "raw_subtotal_pts": raw_subtotal,
        "foqa_multiplier": foqa_mult,
        "foqa_grade": eff_grade,
        "leg_earned_pts": leg_earned_pts,
        "rotation_bonus_pts": 0,
        "flight_points": leg_earned_pts,
        "challenge_outcomes": challenge_outcomes,
        "challenge_net_pts": challenge_net_pts,
        "breakdown": breakdown_obj,
    }


def backfill_logbook_points(
    db_path: Optional[str] = None,
    create_backup_tag: Optional[str] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """
    Idempotent chronological backfill (ORDER BY id ASC) on logbook.db:
      - Ensures points columns exist
      - Tracks seen_arr_icaos chronologically for First-Visit Payware/Freeware bonuses
      - Computes verified points for any completed flight with flight_points IS NULL OR flight_points = 0
      - Credits exact multi-leg completion bonus (2/2 x1.25, 3/3 x1.55, 4/4 x2.00) on the final leg
        of every completed multi-leg rotation so SUM(flight_points) == exact Career Total Points.
    """
    target_db = _resolve_db_path(db_path)
    if not os.path.isfile(target_db):
        return {"status": "missing_db", "updated_flights": 0, "updated_rotations": 0}

    ensure_logbook_points_schema(db_path=target_db, create_backup_tag=create_backup_tag)
    migrate_points_scale_15p(db_path=target_db, create_backup_tag="pre_15p_backup")

    with _POINTS_DB_LOCK:
        conn = sqlite3.connect(target_db, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            rows = [dict(r) for r in conn.execute("SELECT * FROM flights ORDER BY id ASC").fetchall()]
            if not rows:
                return {"status": "ok", "updated_flights": 0, "updated_rotations": 0, "total_points": 0}

            # Fast no-op check when already backfilled and not forced
            needs_leg_work = force or any((r.get("flight_points") is None or int(r.get("flight_points") or 0) <= 0) for r in rows)

            # Group multi-leg rotations (planned_legs >= 2)
            rot_groups: Dict[str, List[Dict[str, Any]]] = {}
            for r in rows:
                rid = str(r.get("rotation_id") or "").strip()
                pl = int(r.get("planned_legs") or 1)
                if rid and pl >= 2:
                    rot_groups.setdefault(rid, []).append(r)

            needs_rot_work = False
            for rid, g_rows in rot_groups.items():
                planned = max(int(r.get("planned_legs") or 1) for r in g_rows)
                distinct_legs = {int(r.get("leg_index") or i) for i, r in enumerate(g_rows)}
                if planned >= 2 and len(distinct_legs) >= planned:
                    if sum(int(r.get("rotation_bonus_pts") or 0) for r in g_rows) <= 0:
                        needs_rot_work = True
                        break

            if not needs_leg_work and not needs_rot_work:
                tot = sum(int(r.get("flight_points") or 0) for r in rows)
                return {
                    "status": "already_up_to_date",
                    "updated_flights": 0,
                    "updated_rotations": 0,
                    "total_points": tot,
                }

            seen_arr_icaos: Set[str] = set()
            updated_flights = 0
            # Keep in-memory leg_earned_pts (excluding rotation_bonus_pts) per flight id
            base_earned_by_id: Dict[int, int] = {}
            breakdown_by_id: Dict[int, Dict[str, Any]] = {}

            for r in rows:
                fid = int(r["id"])
                arr_ic = str(r.get("arr_icao") or "").strip().upper()
                cur_pts = int(r.get("flight_points") or 0)
                cur_rot_bonus = int(r.get("rotation_bonus_pts") or 0)

                if force or cur_pts <= 0:
                    res = compute_actual_leg_points(r, prior_visited_arr_icaos=seen_arr_icaos)
                    leg_earned = int(res["leg_earned_pts"])
                    bd = dict(res["breakdown"])
                    conn.execute(
                        "UPDATE flights SET flight_points = ?, rotation_bonus_pts = 0, points_breakdown_json = ? WHERE id = ?",
                        (leg_earned, json.dumps(bd, ensure_ascii=False), fid),
                    )
                    base_earned_by_id[fid] = leg_earned
                    breakdown_by_id[fid] = bd
                    r["flight_points"] = leg_earned
                    r["rotation_bonus_pts"] = 0
                    updated_flights += 1
                else:
                    base_earned_by_id[fid] = max(0, cur_pts - cur_rot_bonus)
                    try:
                        parsed_bd = json.loads(r.get("points_breakdown_json") or "{}")
                        breakdown_by_id[fid] = parsed_bd if isinstance(parsed_bd, dict) else {}
                    except Exception:
                        breakdown_by_id[fid] = {}

                if arr_ic and not bool(r.get("diverted")):
                    seen_arr_icaos.add(arr_ic)

            # Award multi-leg completion bonus on completed 2/2, 3/3, 4/4 rotations
            updated_rotations = 0
            for rid, g_rows in rot_groups.items():
                planned = max(int(r.get("planned_legs") or 1) for r in g_rows)
                distinct_legs = {int(r.get("leg_index") or i) for i, r in enumerate(g_rows)}
                if planned < 2 or len(distinct_legs) < planned:
                    continue

                already_bonused = sum(int(r.get("rotation_bonus_pts") or 0) for r in g_rows) > 0
                if already_bonused and not force:
                    continue

                # Pick final leg (highest leg_index, tie-break highest id)
                g_sorted = sorted(g_rows, key=lambda x: (int(x.get("leg_index") or 0), int(x["id"])))
                final_row = g_sorted[-1]
                final_id = int(final_row["id"])

                rot_mult = get_rotation_multiplier(planned)
                sum_legs_base = sum(base_earned_by_id.get(int(x["id"]), 0) for x in g_sorted)
                rot_bonus = _round_half_up(sum_legs_base * (rot_mult - 1.0))
                final_total_pts = base_earned_by_id.get(final_id, 0) + rot_bonus

                bd = dict(breakdown_by_id.get(final_id) or {})
                bd["rotation_bonus_pts"] = rot_bonus
                bd["rotation_multiplier"] = rot_mult
                bd["rotation_planned_legs"] = planned
                bd["rotation_legs_subtotal_pts"] = sum_legs_base
                bd["rotation_total_points"] = sum_legs_base + rot_bonus
                lines = [ln for ln in (bd.get("lines") or []) if ln.get("key") != "rotation_bonus"]
                if rot_bonus > 0:
                    lines.append({
                        "key": "rotation_bonus",
                        "label": f"{planned}/{planned} Rotation Bonus (x{rot_mult:.2f})",
                        "pts": rot_bonus,
                    })
                bd["lines"] = lines

                # Clear any stray bonus on earlier legs when force=True
                for other in g_sorted[:-1]:
                    oid = int(other["id"])
                    if int(other.get("rotation_bonus_pts") or 0) != 0:
                        obd = dict(breakdown_by_id.get(oid) or {})
                        obd["rotation_bonus_pts"] = 0
                        obd["lines"] = [ln for ln in (obd.get("lines") or []) if ln.get("key") != "rotation_bonus"]
                        conn.execute(
                            "UPDATE flights SET flight_points = ?, rotation_bonus_pts = 0, points_breakdown_json = ? WHERE id = ?",
                            (base_earned_by_id.get(oid, 0), json.dumps(obd, ensure_ascii=False), oid),
                        )

                conn.execute(
                    "UPDATE flights SET flight_points = ?, rotation_bonus_pts = ?, points_breakdown_json = ? WHERE id = ?",
                    (final_total_pts, rot_bonus, json.dumps(bd, ensure_ascii=False), final_id),
                )
                updated_rotations += 1

            conn.commit()
            tot_row = conn.execute("SELECT COALESCE(SUM(flight_points), 0) FROM flights").fetchone()
            tot_pts = int(tot_row[0] or 0) if tot_row else 0
            return {
                "status": "ok",
                "updated_flights": updated_flights,
                "updated_rotations": updated_rotations,
                "total_points": tot_pts,
            }
        finally:
            conn.close()


def award_and_persist_completed_leg_points(
    flight_id: int,
    foqa_telemetry: Optional[Dict[str, Any]] = None,
    dep_weather: Optional[Dict[str, Any]] = None,
    arr_weather: Optional[Dict[str, Any]] = None,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Live Gate IN hook: computes & persists verified post-flight points for `flight_id`,
    credits multi-leg completion bonus if this leg completes a 2/2, 3/3, or 4/4 rotation,
    and returns earned points + updated career_summary for immediate debrief display.
    """
    target_db = _resolve_db_path(db_path)
    ensure_logbook_points_schema(db_path=target_db)
    migrate_points_scale_15p(db_path=target_db, create_backup_tag="pre_15p_backup")

    with _POINTS_DB_LOCK:
        conn = sqlite3.connect(target_db, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            row_raw = conn.execute("SELECT * FROM flights WHERE id = ?", (int(flight_id),)).fetchone()
            if not row_raw:
                return {"status": "not_found", "earned_pts": 0, "career_summary": get_career_summary(db_path=target_db)}
            row = dict(row_raw)

            # Strictly prior completed arrivals (id < flight_id)
            prior_rows = conn.execute(
                "SELECT DISTINCT UPPER(TRIM(arr_icao)) FROM flights WHERE id < ? AND diverted = 0 AND arr_icao IS NOT NULL AND TRIM(arr_icao) != ''",
                (int(flight_id),),
            ).fetchall()
            prior_visited = {str(r[0]).strip().upper() for r in prior_rows if r and r[0]}

            res = compute_actual_leg_points(
                row,
                foqa_telemetry=foqa_telemetry,
                dep_weather=dep_weather,
                arr_weather=arr_weather,
                prior_visited_arr_icaos=prior_visited,
            )
            leg_earned = int(res["leg_earned_pts"])
            bd = dict(res["breakdown"])
            rot_bonus = 0
            rot_total_pts = leg_earned

            # Persist base leg points first
            conn.execute(
                "UPDATE flights SET flight_points = ?, rotation_bonus_pts = 0, points_breakdown_json = ? WHERE id = ?",
                (leg_earned, json.dumps(bd, ensure_ascii=False), int(flight_id)),
            )

            # Check multi-leg rotation completion
            rot_id = str(row.get("rotation_id") or "").strip()
            planned = int(row.get("planned_legs") or 1)
            if rot_id and planned >= 2:
                g_rows = [
                    dict(r) for r in conn.execute(
                        "SELECT id, leg_index, planned_legs, flight_points, rotation_bonus_pts FROM flights WHERE rotation_id = ? ORDER BY leg_index ASC, id ASC",
                        (rot_id,),
                    ).fetchall()
                ]
                eff_planned = max([planned] + [int(x.get("planned_legs") or 1) for x in g_rows])
                distinct_legs = {int(x.get("leg_index") or i) for i, x in enumerate(g_rows)}
                already_bonused = sum(int(x.get("rotation_bonus_pts") or 0) for x in g_rows) > 0
                if eff_planned >= 2 and len(distinct_legs) >= eff_planned and not already_bonused:
                    rot_mult = get_rotation_multiplier(eff_planned)
                    sum_legs_base = sum(
                        max(0, int(x.get("flight_points") or 0) - int(x.get("rotation_bonus_pts") or 0))
                        for x in g_rows
                    )
                    rot_bonus = _round_half_up(sum_legs_base * (rot_mult - 1.0))
                    rot_total_pts = sum_legs_base + rot_bonus
                    bd["rotation_bonus_pts"] = rot_bonus
                    bd["rotation_multiplier"] = rot_mult
                    bd["rotation_planned_legs"] = eff_planned
                    bd["rotation_legs_subtotal_pts"] = sum_legs_base
                    bd["rotation_total_points"] = rot_total_pts
                    if rot_bonus > 0:
                        bd["lines"] = list(bd.get("lines") or []) + [{
                            "key": "rotation_bonus",
                            "label": f"{eff_planned}/{eff_planned} Rotation Bonus (x{rot_mult:.2f})",
                            "pts": rot_bonus,
                        }]
                    conn.execute(
                        "UPDATE flights SET flight_points = ?, rotation_bonus_pts = ?, points_breakdown_json = ? WHERE id = ?",
                        (leg_earned + rot_bonus, rot_bonus, json.dumps(bd, ensure_ascii=False), int(flight_id)),
                    )

            conn.commit()
        finally:
            conn.close()

    career = get_career_summary(db_path=target_db)
    return {
        "status": "ok",
        "flight_id": int(flight_id),
        "leg_earned_pts": leg_earned,
        "rotation_bonus_pts": rot_bonus,
        "earned_pts": leg_earned + rot_bonus,
        "rotation_total_points": rot_total_pts,
        "points_breakdown": bd,
        "career_summary": career,
    }


def _score_to_grade_letter(score: Optional[float]) -> str:
    if score is None:
        return ""
    if foqa_scoring is not None and hasattr(foqa_scoring, "score_to_grade"):
        return str(foqa_scoring.score_to_grade(score) or "")
    s = float(score)
    if s >= 96.0:
        return "S"
    if s >= 90.0:
        return "A"
    if s >= 80.0:
        return "B"
    if s >= 68.0:
        return "C"
    return "D"


def get_career_summary(db_path: Optional[str] = None) -> Dict[str, Any]:
    """Reads authoritative Career Total Points, Career Rank progression & mean FOQA from logbook.db."""
    target_db = _resolve_db_path(db_path)
    total_pts = 0
    foqa_scores: List[float] = []
    total_flights = 0
    if os.path.isfile(target_db):
        try:
            conn = sqlite3.connect(f"file:{target_db}?mode=ro", uri=True, timeout=5.0)
            try:
                cols = {r[1] for r in conn.execute("PRAGMA table_info(flights)").fetchall()}
                has_pts = "flight_points" in cols
                q = "SELECT leg_score" + (", flight_points" if has_pts else ", 0 AS flight_points") + " FROM flights"
                for sc, fp in conn.execute(q).fetchall():
                    total_flights += 1
                    total_pts += int(fp or 0)
                    if sc is not None:
                        try:
                            foqa_scores.append(float(sc))
                        except (TypeError, ValueError):
                            pass
            finally:
                conn.close()
        except Exception:
            pass

    rank_info = get_pilot_career_rank(total_pts)
    avg_foqa = round(sum(foqa_scores) / len(foqa_scores), 1) if foqa_scores else None
    avg_grade = _score_to_grade_letter(avg_foqa)
    return {
        **rank_info,
        "avg_foqa_pct": avg_foqa,
        "avg_grade_letter": avg_grade,
        "total_flights": total_flights,
    }


def _load_flight_points_map(db_path: Optional[str] = None) -> Tuple[Dict[int, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """Returns (by_flight_id, by_rotation_id) points dicts from logbook.db (read-only)."""
    target_db = _resolve_db_path(db_path)
    by_fid: Dict[int, Dict[str, Any]] = {}
    by_rot: Dict[str, Dict[str, Any]] = {}
    if not os.path.isfile(target_db):
        return by_fid, by_rot
    try:
        conn = sqlite3.connect(f"file:{target_db}?mode=ro", uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(flights)").fetchall()}
            if "flight_points" not in cols:
                return by_fid, by_rot
            for r in conn.execute(
                "SELECT id, rotation_id, planned_legs, flight_points, rotation_bonus_pts, points_breakdown_json FROM flights ORDER BY id ASC"
            ).fetchall():
                fid = int(r["id"])
                fp = int(r["flight_points"] or 0)
                rb = int(r["rotation_bonus_pts"] or 0)
                try:
                    bd = json.loads(r["points_breakdown_json"] or "{}")
                    if not isinstance(bd, dict):
                        bd = {}
                except Exception:
                    bd = {}
                by_fid[fid] = {
                    "flight_points": fp,
                    "rotation_bonus_pts": rb,
                    "points_breakdown": bd,
                }
                rid = str(r["rotation_id"] or "").strip()
                if rid:
                    agg = by_rot.setdefault(rid, {
                        "rotation_total_points": 0,
                        "rotation_bonus_pts": 0,
                        "legs_count": 0,
                        "planned_legs": int(r["planned_legs"] or 1),
                    })
                    agg["rotation_total_points"] += fp
                    agg["rotation_bonus_pts"] += rb
                    agg["legs_count"] += 1
                    agg["planned_legs"] = max(agg["planned_legs"], int(r["planned_legs"] or 1))
        finally:
            conn.close()
    except Exception:
        pass
    return by_fid, by_rot


def enrich_logbook_payload(
    flights: List[Dict[str, Any]],
    kpis: Optional[Dict[str, Any]] = None,
    rotations: Optional[List[Dict[str, Any]]] = None,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Attaches flight_points, rotation_bonus_pts, points_breakdown & top-level career_summary cleanly."""
    by_fid, by_rot = _load_flight_points_map(db_path=db_path)
    out_flights: List[Dict[str, Any]] = []
    for f in (flights or []):
        item = dict(f)
        fid = int(item.get("id") or 0)
        pinfo = by_fid.get(fid)
        if pinfo:
            item["flight_points"] = pinfo["flight_points"]
            item["rotation_bonus_pts"] = pinfo["rotation_bonus_pts"]
            item["points_breakdown"] = pinfo["points_breakdown"]
        else:
            item.setdefault("flight_points", 0)
            item.setdefault("rotation_bonus_pts", 0)
            item.setdefault("points_breakdown", {})
        rid = str(item.get("rotation_id") or "").strip()
        if rid and rid in by_rot:
            item["rotation_total_points"] = by_rot[rid]["rotation_total_points"]
        out_flights.append(item)

    if isinstance(rotations, dict):
        out_rots: Any = {}
        for rk, rv in rotations.items():
            if isinstance(rv, dict):
                ritem = dict(rv)
                rid = str(ritem.get("rotation_id") or rk or "").strip()
                if rid and rid in by_rot:
                    ritem["rotation_total_points"] = by_rot[rid]["rotation_total_points"]
                    ritem["rotation_bonus_pts"] = by_rot[rid]["rotation_bonus_pts"]
                else:
                    ritem.setdefault("rotation_total_points", 0)
                    ritem.setdefault("rotation_bonus_pts", 0)
                out_rots[rk] = ritem
            else:
                out_rots[rk] = rv
    elif isinstance(rotations, list):
        out_rots = []
        for rot in rotations:
            if isinstance(rot, dict):
                ritem = dict(rot)
                rid = str(ritem.get("rotation_id") or "").strip()
                if rid and rid in by_rot:
                    ritem["rotation_total_points"] = by_rot[rid]["rotation_total_points"]
                    ritem["rotation_bonus_pts"] = by_rot[rid]["rotation_bonus_pts"]
                else:
                    ritem.setdefault("rotation_total_points", 0)
                    ritem.setdefault("rotation_bonus_pts", 0)
                out_rots.append(ritem)
            else:
                out_rots.append(rot)
    else:
        out_rots = {}

    career = get_career_summary(db_path=db_path)
    out_kpis = dict(kpis) if isinstance(kpis, dict) else {}
    out_kpis["total_points"] = career["total_points"]
    out_kpis["rank_title"] = career["rank_title"]
    return {
        "status": "ok",
        "flights": out_flights,
        "kpis": out_kpis,
        "rotations": out_rots,
        "career_summary": career,
    }


def enrich_analytics_payload(payload: Dict[str, Any], db_path: Optional[str] = None) -> Dict[str, Any]:
    """Attaches career_summary and per-rotation summed rotation_total_points to /api/pilot_hub/analytics."""
    out = dict(payload) if isinstance(payload, dict) else {"status": "ok"}
    career = get_career_summary(db_path=db_path)
    _, by_rot = _load_flight_points_map(db_path=db_path)
    out["career_summary"] = career
    out["rotation_points_by_id"] = by_rot
    if isinstance(out.get("summary"), dict):
        summ = dict(out["summary"])
        summ["total_points"] = career["total_points"]
        summ["rank_title"] = career["rank_title"]
        out["summary"] = summ
    return out


def build_highest_points_leaderboard(
    week: str = "current",
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Builds /api/pilot_hub/leaderboard?category=highest_points:
    Ranks top completed multi-leg rotations (by summed rotation_total_points) and single flights
    (by flight_points DESC), using the exact leaderboard schema of duty_share_client.
    """
    target_db = _resolve_db_path(db_path)
    prof: Dict[str, Any] = {}
    cloud_configured = False
    cur_week = datetime.now(timezone.utc).strftime("%G-W%V")
    try:
        import duty_share_client
        prof = duty_share_client.load_community_profile()
        cloud_configured = bool(duty_share_client.get_effective_leaderboard_url(prof))
        cur_week = duty_share_client.get_current_iso_week()
    except Exception:
        pass
    target_week = cur_week if str(week or "current").strip().lower() in ("", "current") else str(week).strip()
    handle = str(prof.get("pilot_handle") or "CAPT. LOCAL").strip() or "CAPT. LOCAL"
    anon_id = str(prof.get("pilot_anon_id") or "")

    entries: List[Dict[str, Any]] = []
    if os.path.isfile(target_db):
        conn = sqlite3.connect(f"file:{target_db}?mode=ro", uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(flights)").fetchall()}
            if "flight_points" in cols:
                rows = [dict(r) for r in conn.execute("SELECT * FROM flights ORDER BY id ASC").fetchall()]
            else:
                rows = []
            rot_meta_map: Dict[str, Dict[str, Any]] = {}
            try:
                for rr in conn.execute("SELECT * FROM rotations_log").fetchall():
                    rd = dict(rr)
                    rot_meta_map[str(rd.get("rotation_id") or "")] = rd
            except Exception:
                pass
        finally:
            conn.close()

        # Group multi-leg rotations (planned_legs >= 2) vs single flights
        grouped_rots: Dict[str, List[Dict[str, Any]]] = {}
        singles: List[Dict[str, Any]] = []
        for r in rows:
            rid = str(r.get("rotation_id") or "").strip()
            pl = int(r.get("planned_legs") or 1)
            if rid and pl >= 2:
                grouped_rots.setdefault(rid, []).append(r)
            else:
                singles.append(r)

        def _iso_week_of(iso_s: str) -> str:
            m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", str(iso_s or ""))
            if not m:
                return cur_week
            try:
                dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=timezone.utc)
                return dt.strftime("%G-W%V")
            except ValueError:
                return cur_week

        for rid, g_rows in grouped_rots.items():
            g_sorted = sorted(g_rows, key=lambda x: (int(x.get("leg_index") or 0), int(x["id"])))
            planned = max(int(x.get("planned_legs") or 1) for x in g_sorted)
            total_pts = sum(int(x.get("flight_points") or 0) for x in g_sorted)
            rot_bonus = sum(int(x.get("rotation_bonus_pts") or 0) for x in g_sorted)
            blk_min = sum(int(x.get("actual_block_min") or 0) for x in g_sorted)
            first = g_sorted[0]
            last = g_sorted[-1]
            rmeta = rot_meta_map.get(rid) or {}
            chain = str(rmeta.get("route_chain") or "").strip()
            if not chain:
                stops = [str(first.get("dep_icao") or "").upper()] + [str(x.get("arr_icao") or "").upper() for x in g_sorted]
                chain = " -> ".join(s for s in stops if s)
            iso = str(last.get("completed_utc_iso") or "")
            iw = _iso_week_of(iso)
            is_comp = len(g_sorted) >= planned
            mult = get_rotation_multiplier(planned) if is_comp else 1.0
            metric = f"+{total_pts:,} PTS ({len(g_sorted)}/{planned} x{mult:.2f})" if is_comp else f"+{total_pts:,} PTS ({len(g_sorted)}/{planned})"
            d_sc = rmeta.get("duty_score") if rmeta.get("duty_score") is not None else last.get("rotation_duty_score")
            d_gr = str(rmeta.get("duty_grade") or last.get("rotation_duty_grade") or "").upper()
            entries.append({
                "pilot_handle": handle,
                "pilot_anon_id": anon_id,
                "is_self": True,
                "submission_type": "ROTATION",
                "rotation_id": rid,
                "route_chain": chain,
                "completed_legs": len(g_sorted),
                "planned_legs": planned,
                "duty_status": "COMPLETE" if is_comp else "INCOMPLETE",
                "aircraft_icao": str(first.get("aircraft_icao") or "").upper(),
                "airline_icao": str(first.get("airline_icao") or "").upper(),
                "airline_name": str(first.get("airline_name") or first.get("airline_icao") or "Charter"),
                "key_metric": metric,
                "flight_points": total_pts,
                "rotation_total_points": total_pts,
                "rotation_bonus_pts": rot_bonus,
                "duty_score": round(float(d_sc), 1) if d_sc is not None else None,
                "duty_grade": d_gr,
                "block_minutes": blk_min,
                "iso_week": iw,
                "completed_utc_iso": iso,
                "scope_tag": "THIS WEEK" if iw == target_week else "ALL-TIME",
            })

        for f in singles:
            fp = int(f.get("flight_points") or 0)
            iso = str(f.get("completed_utc_iso") or "")
            iw = _iso_week_of(iso)
            sc = round(float(f["leg_score"]), 1) if f.get("leg_score") is not None else None
            gr = str(f.get("leg_grade") or "").upper()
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
                "key_metric": f"+{fp:,} PTS",
                "flight_points": fp,
                "rotation_total_points": fp,
                "rotation_bonus_pts": int(f.get("rotation_bonus_pts") or 0),
                "duty_score": sc,
                "duty_grade": gr,
                "block_minutes": int(f.get("actual_block_min") or 0),
                "iso_week": iw,
                "completed_utc_iso": iso,
                "scope_tag": "THIS WEEK" if iw == target_week else "ALL-TIME",
            })

    entries.sort(key=lambda e: (
        -int(e.get("flight_points") or 0),
        -(float(e["duty_score"]) if e.get("duty_score") is not None else -1.0),
        -int(e.get("completed_legs") or 0),
    ))
    ranked: List[Dict[str, Any]] = []
    for idx, item in enumerate(entries[:50], start=1):
        row = dict(item)
        row["rank"] = idx
        ranked.append(row)

    career = get_career_summary(db_path=target_db)
    return {
        "status": "ok",
        "mode": "LOCAL_PREVIEW",
        "mode_banner": "PERSONAL BENCHMARK MODE (COMMUNITY CLOUD COMING SOON)",
        "iso_week": target_week,
        "category": "highest_points",
        "entries": ranked,
        "user_rank": 1 if ranked else None,
        "profile": prof,
        "cloud_configured": cloud_configured,
        "career_summary": career,
    }


# ==============================================================================
# /api/telemetry PARITY FIELDS (ZERO MIDDLE-DOTS, CLEAN SPACE/SLASH FORMATTING)
# ==============================================================================

def _last_sunday_utc(year: int, month: int, hour: int = 1) -> datetime:
    if month == 12:
        nxt = datetime(year + 1, 1, 1, hour, 0, tzinfo=timezone.utc)
    else:
        nxt = datetime(year, month + 1, 1, hour, 0, tzinfo=timezone.utc)
    dt = nxt - timedelta(days=1)
    while dt.weekday() != 6:
        dt -= timedelta(days=1)
    return dt


def _nth_sunday_utc(year: int, month: int, nth: int, hour: int = 2) -> datetime:
    dt = datetime(year, month, 1, hour, 0, tzinfo=timezone.utc)
    while dt.weekday() != 6:
        dt += timedelta(days=1)
    return dt + timedelta(days=7 * (nth - 1))


def _resolve_utc_offset_hours(icao: str, country: str, lon: Optional[float], dt_utc: datetime) -> float:
    ic = str(icao or "").strip().upper()
    ctry = str(country or "").strip().upper()

    # Special Atlantic island overrides (Canaries, Madeira, Azores)
    if ic.startswith(("GCLP", "GCTS", "GCXO", "GCRR", "GCFV", "GCLA", "GCGM", "GCHI", "LPMA", "LPPS")):
        std_off, dst_rule = 0.0, "EU"
    elif ic.startswith(("LPPD", "LPLA", "LPHR", "LPFL", "LPPI", "LPSJ", "LPCR")):
        std_off, dst_rule = -1.0, "EU"
    elif ctry in _COUNTRY_STD_TZ:
        std_off, dst_rule = _COUNTRY_STD_TZ[ctry]
    elif lon is not None:
        # Longitude zone fallback (accurate for US/CA/AU/MX/RU/etc. + US/CA DST)
        std_off = float(max(-12, min(14, int(math.floor((float(lon) / 15.0) + 0.5)))))
        dst_rule = "US" if ctry in ("US", "CA") else "NONE"
    else:
        return 0.0

    if dst_rule == "EU":
        start = _last_sunday_utc(dt_utc.year, 3, 1)
        end = _last_sunday_utc(dt_utc.year, 10, 1)
        if start <= dt_utc < end:
            return std_off + 1.0
    elif dst_rule == "US":
        start = _nth_sunday_utc(dt_utc.year, 3, 2, 7)
        end = _nth_sunday_utc(dt_utc.year, 11, 1, 6)
        if start <= dt_utc < end:
            return std_off + 1.0
    elif dst_rule == "NZ":
        # NZ DST: last Sunday Sep to first Sunday Apr
        end_apr = _nth_sunday_utc(dt_utc.year, 4, 1, 14)
        start_sep = _last_sunday_utc(dt_utc.year, 9, 14)
        if dt_utc < end_apr or dt_utc >= start_sep:
            return std_off + 1.0
    return std_off


def format_airport_zulu_local_str(
    utc_time: Any,
    icao: str = "",
    lon: Optional[float] = None,
    country: str = "",
    ref_date_str: Optional[str] = None,
) -> str:
    """Formats scheduled/actual UTC time into exact unified 'HH:MMZ / HH:MML' string."""
    utc_min: Optional[int] = None
    if isinstance(utc_time, (int, float)) and not isinstance(utc_time, bool):
        utc_min = int(_round_half_up(float(utc_time))) % 1440
    elif isinstance(utc_time, str):
        utc_min = _parse_hhmm_minutes(utc_time)
    if utc_min is None:
        return "--"

    zh, zm = utc_min // 60, utc_min % 60
    zulu_str = f"{zh:02d}:{zm:02d}Z"

    geo = _lookup_airport_geo_and_cat(icao) if icao else {"lon": None, "country": ""}
    eff_lon = lon if lon is not None else geo.get("lon")
    eff_ctry = str(country or geo.get("country") or "").strip().upper()
    if eff_lon is None and not eff_ctry:
        return zulu_str

    ref_dt = _parse_reference_utc_date(ref_date_str, None) or datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    dt_utc = ref_dt + timedelta(minutes=utc_min)
    off_h = _resolve_utc_offset_hours(icao, eff_ctry, eff_lon, dt_utc)
    loc_min = int(_round_half_up(utc_min + off_h * 60.0)) % 1440
    lh, lm = loc_min // 60, loc_min % 60
    return f"{zulu_str} / {lh:02d}:{lm:02d}L"


def _build_clean_telemetry_pills(
    icao: str,
    wx: Optional[Dict[str, Any]],
    solar_phase: Optional[Dict[str, Any]],
    role: str = "ARR",
    elevation_ft: Optional[float] = None,
    max_runway_m: Optional[float] = None,
    active_runway: Optional[str] = None,
) -> List[Dict[str, str]]:
    """
    Builds strict role-aware solid-opaque pill descriptors for /api/telemetry (NO '·' middle-dot separators, ZERO +PTS spoilers!).
      - role == 'DEP': ONLY DEP airport tags (TERRAIN SID, SHORT RWY DEP, HIGH ALT DEP, NOISE ABATE) + DEP wx/solar.
      - role == 'ARR': ONLY ARR airport tags (STEEP APP, CAT C BRIEF, CAT B / TECH APP, SHORT LDG, HIGH ALT LDG) + ARR wx/solar.
    """
    norm_role = "DEP" if str(role or "ARR").strip().upper() == "DEP" else "ARR"
    pills: List[Dict[str, str]] = []
    if isinstance(wx, dict):
        cat = str(wx.get("flight_category") or "").strip().upper()
        badge = str(wx.get("weather_badge") or "").strip().upper()
        if not cat:
            cat = "IFR" if badge == "BAD_IFR" else ("MVFR" if badge == "MVFR" else "VFR")
        w_kts = int(_round_half_up(float(wx["wind_kts"]))) if wx.get("wind_kts") is not None else None
        g_kts = int(_round_half_up(float(wx["wind_gust_kts"]))) if wx.get("wind_gust_kts") is not None else None
        xw_kts = int(_round_half_up(float(wx["max_crosswind_kts"]))) if wx.get("max_crosswind_kts") is not None else None
        wx_str = str(wx.get("wx_string") or "").strip().upper()
        raw_metar = str(wx.get("raw_metar") or "").strip()
        probe = f" {wx_str} {raw_metar.upper().split(' RMK ')[0]} "

        metric = ""
        if w_kts is not None and w_kts > 0:
            metric = f"{w_kts}G{g_kts}KT" if (g_kts is not None and g_kts > w_kts) else f"{w_kts}KT"
        elif w_kts == 0:
            metric = "CALM"
        if cat in ("LIFR", "IFR") and wx_str and (g_kts is None or g_kts < 22):
            m_haz = re.search(r"(TS\w*|FZ\w*|FG|SN|GR)", wx_str)
            if m_haz:
                metric = f"{m_haz.group(1)} {metric}".strip()

        label = f"{cat} {metric}".strip() if metric else cat
        is_windy = bool((w_kts is not None and w_kts >= 18) or (g_kts is not None and g_kts >= 24) or badge == "WINDY")
        if cat in ("LIFR", "IFR") or badge == "BAD_IFR":
            tone = "red"
        elif is_windy:
            tone = "amber"
        elif cat == "MVFR":
            tone = "blue"
        else:
            tone = "green"
        pills.append({
            "kind": "metar",
            "side": norm_role.lower(),
            "label": label,
            "tone": tone,
            "tooltip": f"METAR {raw_metar}" if raw_metar else f"{icao} {label}",
        })

        # Dynamic Wind / Weather Phenomena operational tags (independent DEP vs ARR)
        w_eff = w_kts or 0
        g_eff = g_kts or 0
        xw_eff = xw_kts or 0
        if g_eff >= 25 or (g_eff > w_eff and (g_eff - w_eff) >= 10):
            pills.append({
                "kind": "wx_tag",
                "code": "GUSTY",
                "side": norm_role.lower(),
                "label": f"GUSTY {g_eff}KT" if g_eff > 0 else "GUSTY",
                "tone": "amber",
                "tooltip": f"Gusty wind conditions ({w_eff}G{g_eff}KT)",
            })
        elif w_eff >= 20 or xw_eff >= 20:
            top_w = max(w_eff, xw_eff)
            pills.append({
                "kind": "wx_tag",
                "code": "XWIND",
                "side": norm_role.lower(),
                "label": f"XWIND {top_w}KT",
                "tone": "amber",
                "tooltip": f"Strong wind conditions ({top_w}KT)",
            })

        vis_sm = wx.get("vis_sm")
        is_low_vis = False
        if vis_sm is not None:
            try:
                is_low_vis = float(vis_sm) < 0.932
            except (TypeError, ValueError):
                is_low_vis = False
        if is_low_vis or re.search(r"\s(?:FG|FZFG)\b", probe):
            pills.append({
                "kind": "wx_tag",
                "code": "LOW_VIS",
                "side": norm_role.lower(),
                "label": "LOW VIS",
                "tone": "red",
                "tooltip": "Low visibility / fog conditions",
            })
        if re.search(r"(?:\s|[-+])(?:VC)?TS", probe):
            pills.append({
                "kind": "wx_tag",
                "code": "TSRA",
                "side": norm_role.lower(),
                "label": "TSRA / CONVECTIVE",
                "tone": "red",
                "tooltip": "Convective thunderstorm activity reported near airfield",
            })
        elif re.search(r"(?:\s|[-+])(?:SH|FZ|BL|DR)?(?:SN|PL|GR|GS|FZRA|FZDZ)", probe):
            pills.append({
                "kind": "wx_tag",
                "code": "SNOW_ICING",
                "side": norm_role.lower(),
                "label": "SNOW / ICING",
                "tone": "blue",
                "tooltip": "Winter precipitation / icing conditions reported",
            })

    if isinstance(solar_phase, dict):
        ph = str(solar_phase.get("phase") or "DAY").upper()
        if ph == "NIGHT":
            pills.append({
                "kind": "solar",
                "side": norm_role.lower(),
                "label": "NIGHT",
                "tone": "indigo",
                "tooltip": str(solar_phase.get("tooltip") or "Night operations at scheduled time"),
            })
        elif ph == "SUNSET":
            pills.append({
                "kind": "solar",
                "side": norm_role.lower(),
                "label": "SUNSET / DUSK",
                "tone": "amber",
                "tooltip": str(solar_phase.get("tooltip") or "Sunset / dusk operations at scheduled time"),
            })
        elif ph == "SUNRISE":
            pills.append({
                "kind": "solar",
                "side": norm_role.lower(),
                "label": "DAWN",
                "tone": "amber",
                "tooltip": str(solar_phase.get("tooltip") or "Dawn operations at scheduled time"),
            })

    # Strict role-filtered DEP vs ARR airport tags (NEVER emits CAT B/C approach tags on DEP!)
    role_tags = challenging_airports.get_contextual_airport_tags(
        icao, role=norm_role, elevation_ft=elevation_ft, max_runway_m=max_runway_m, active_runway=active_runway
    )
    for rt in role_tags:
        pills.append({
            "kind": "challenging",
            "code": rt["code"],
            "role": norm_role,
            "side": norm_role.lower(),
            "label": rt["label"],
            "tone": rt["tone"],
            "tooltip": rt["tooltip"],
        })
    return pills


def build_telemetry_dispatch_parity_fields(
    rot_snap: Optional[Dict[str, Any]],
    last_debrief: Optional[Dict[str, Any]] = None,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Computes /api/telemetry parity payload for In-Game Panel (Batch 15B-3 ready):
      - dep_times_formatted ("HH:MMZ / HH:MML")
      - arr_times_formatted ("HH:MMZ / HH:MML")
      - dep_pills, arr_pills (clean space/slash labels, ZERO '·' middle-dots!)
      - points_estimate (total_pts, leg_pts, multiplier, summary_label with ZERO '·'!)
      - last_completed_leg_debrief enriched with earned_pts & career_summary
    Fast (<1ms) and strictly non-blocking (reads cached weather only, zero network calls).
    """
    career = get_career_summary(db_path=db_path)

    debrief_out: Optional[Dict[str, Any]] = None
    if isinstance(last_debrief, dict):
        debrief_out = dict(last_debrief)
        debrief_out.setdefault("earned_pts", int(debrief_out.get("earned_pts") or 0))
        debrief_out["career_summary"] = career

    if not isinstance(rot_snap, dict) or not rot_snap.get("has_rotation") or not rot_snap.get("legs"):
        return {
            "dep_times_formatted": "",
            "arr_times_formatted": "",
            "planned_block_min": 0,
            "planned_block_formatted": "",
            "effective_std_hhmm": "",
            "effective_sta_hhmm": "",
            "per_leg_schedule_parity": [],
            "dep_pills": [],
            "arr_pills": [],
            "points_estimate": None,
            "career_summary": career,
            "last_completed_leg_debrief": debrief_out,
        }

    legs = rot_snap.get("legs") or []
    act_idx = int(rot_snap.get("active_flight_leg_index", rot_snap.get("focused_leg_index", 0)) or 0)
    act_idx = max(0, min(len(legs) - 1, act_idx))
    act_lg = legs[act_idx] if legs else {}
    sim_date = str(rot_snap.get("sim_zulu_date_str") or "")
    ref_dt_base = _parse_reference_utc_date(sim_date, None) or datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    # Cached-only weather lookup (strictly 0ms network blocking in /api/telemetry!)
    wx_cache: Dict[str, Any] = {}
    try:
        import dispatch_engine
        all_icaos = []
        for lg in legs:
            for k_ic in ("dep_icao", "arr_icao"):
                ic = str(lg.get(k_ic) or "").strip().upper()
                if ic and ic not in all_icaos:
                    all_icaos.append(ic)
        if all_icaos:
            wx_cache = dispatch_engine.get_cached_or_fetch_weather_batch(
                all_icaos, force_refresh=False, network_fetch=False
            ) or {}
    except Exception:
        wx_cache = {}

    sim_pending = bool(rot_snap.get("sim_clock_pending", False))
    est_legs_input: List[Dict[str, Any]] = []
    per_leg_schedule_parity: List[Dict[str, Any]] = []
    act_dep_solar: Optional[Dict[str, Any]] = None
    act_arr_solar: Optional[Dict[str, Any]] = None
    act_dep_wx: Optional[Dict[str, Any]] = None
    act_arr_wx: Optional[Dict[str, Any]] = None

    for idx, lg in enumerate(legs):
        dep_ic = str(lg.get("dep_icao") or "").strip().upper()
        arr_ic = str(lg.get("arr_icao") or "").strip().upper()
        dep_geo = _lookup_airport_geo_and_cat(dep_ic)
        arr_geo = _lookup_airport_geo_and_cat(arr_ic)
        dep_lat = lg.get("dep_lat") if lg.get("dep_lat") is not None else dep_geo["lat"]
        dep_lon = lg.get("dep_lon") if lg.get("dep_lon") is not None else dep_geo["lon"]
        arr_lat = lg.get("arr_lat") if lg.get("arr_lat") is not None else arr_geo["lat"]
        arr_lon = lg.get("arr_lon") if lg.get("arr_lon") is not None else arr_geo["lon"]

        std_hhmm_eff = str(
            lg.get("effective_std_hhmm") or lg.get("scheduled_std_hhmm") or lg.get("sched_dep_hhmm") or ""
        ).strip()
        sta_hhmm_eff = str(
            lg.get("effective_sta_hhmm") or lg.get("scheduled_sta_hhmm") or ""
        ).strip()
        std_min = lg.get("effective_std_min")
        if std_min is None:
            std_min = lg.get("scheduled_std_min")
        if std_min is None:
            std_min = _parse_hhmm_minutes(std_hhmm_eff)
        sta_min = lg.get("effective_sta_min")
        if sta_min is None:
            sta_min = lg.get("scheduled_sta_min")
        if sta_min is None:
            sta_min = _parse_hhmm_minutes(sta_hhmm_eff)

        if not std_hhmm_eff and std_min is not None:
            std_hhmm_eff = f"{int(std_min) // 60:02d}:{int(std_min) % 60:02d}"
        if not sta_hhmm_eff and sta_min is not None:
            sta_hhmm_eff = f"{int(sta_min) // 60:02d}:{int(sta_min) % 60:02d}"

        try:
            blk_m_leg = max(15, int(round(float(lg.get("planned_block_min") or lg.get("duration_min") or lg.get("scheduled_block_min") or 60))))
        except Exception:
            blk_m_leg = 60
        blk_fmt_leg = str(lg.get("planned_block_formatted") or lg.get("duration_str") or f"{blk_m_leg // 60}h{blk_m_leg % 60:02d}").strip()

        leg_dep_fmt = "SIM +30M" if sim_pending else format_airport_zulu_local_str(
            std_hhmm_eff or std_min,
            icao=dep_ic,
            lon=dep_lon,
            country=str(lg.get("dep_country") or ""),
            ref_date_str=sim_date,
        )
        leg_arr_fmt = "AUTO" if sim_pending else format_airport_zulu_local_str(
            sta_hhmm_eff or sta_min,
            icao=arr_ic,
            lon=arr_lon,
            country=str(lg.get("arr_country") or ""),
            ref_date_str=sim_date,
        )

        per_leg_schedule_parity.append({
            "leg_index": idx,
            "dep_times_formatted": leg_dep_fmt,
            "arr_times_formatted": leg_arr_fmt,
            "planned_block_min": blk_m_leg,
            "planned_block_formatted": blk_fmt_leg,
            "effective_std_hhmm": std_hhmm_eff,
            "effective_sta_hhmm": sta_hhmm_eff,
        })

        dep_sol = None
        arr_sol = None
        if not sim_pending:
            if std_min is not None and dep_lat is not None and dep_lon is not None:
                dep_sol = compute_solar_phase(float(dep_lat), float(dep_lon), (ref_dt_base + timedelta(minutes=int(std_min))).timestamp())
            if sta_min is not None and arr_lat is not None and arr_lon is not None:
                arr_sol = compute_solar_phase(float(arr_lat), float(arr_lon), (ref_dt_base + timedelta(minutes=int(sta_min))).timestamp())

        d_wx = lg.get("dep_weather") if isinstance(lg.get("dep_weather"), dict) else wx_cache.get(dep_ic)
        a_wx = lg.get("weather") if isinstance(lg.get("weather"), dict) else wx_cache.get(arr_ic)

        if idx == act_idx:
            act_dep_solar = dep_sol
            act_arr_solar = arr_sol
            act_dep_wx = d_wx
            act_arr_wx = a_wx

        est_legs_input.append({
            "dep_icao": dep_ic,
            "arr_icao": arr_ic,
            "duration_min": blk_m_leg,
            "arr_category": str(lg.get("arr_category") or arr_geo["category"] or "").upper(),
            "dep_weather": d_wx,
            "weather": a_wx,
            "dep_solar_phase": (dep_sol or {}).get("phase", "DAY"),
            "arr_solar_phase": (arr_sol or {}).get("phase", "DAY"),
        })

    dep_ic_act = str(act_lg.get("dep_icao") or "").strip().upper()
    arr_ic_act = str(act_lg.get("arr_icao") or "").strip().upper()
    act_par = per_leg_schedule_parity[act_idx] if act_idx < len(per_leg_schedule_parity) else {}
    dep_times_fmt = str(act_par.get("dep_times_formatted") or "")
    arr_times_fmt = str(act_par.get("arr_times_formatted") or "")
    act_blk_min = int(act_par.get("planned_block_min") or 0)
    act_blk_fmt = str(act_par.get("planned_block_formatted") or "")
    act_eff_std_hhmm = str(act_par.get("effective_std_hhmm") or "")
    act_eff_sta_hhmm = str(act_par.get("effective_sta_hhmm") or "")

    act_ofp_map = rot_snap.get("ofp_by_leg") if isinstance(rot_snap.get("ofp_by_leg"), dict) else {}
    act_leg_ofp = act_ofp_map.get(str(act_idx)) if isinstance(act_ofp_map.get(str(act_idx)), dict) else None
    if not act_leg_ofp and isinstance(rot_snap.get("active_ofp"), dict):
        _ao = rot_snap["active_ofp"]
        if str(_ao.get("dest_icao") or "").strip().upper() == arr_ic_act:
            act_leg_ofp = _ao
    act_arr_rwy = str(
        (act_lg.get("foqa_result") or {}).get("matched_runway_ident")
        or (act_leg_ofp or {}).get("dest_rwy")
        or act_lg.get("dest_rwy")
        or ""
    ).strip().upper() or None

    dep_pills = _build_clean_telemetry_pills(dep_ic_act, act_dep_wx, act_dep_solar, role="DEP")
    arr_pills = _build_clean_telemetry_pills(arr_ic_act, act_arr_wx, act_arr_solar, role="ARR", active_runway=act_arr_rwy)

    est = estimate_rotation_points(est_legs_input, db_path=db_path)
    focused_leg_pts = (est["per_leg"][act_idx]["leg_total_pts"] if est.get("per_leg") and act_idx < len(est["per_leg"]) else est.get("total_pts", 0))
    mult = float(est.get("multiplier") or 1.0)
    mult_txt = f"x{mult:.1f}" if mult == int(mult) else f"x{mult:.2f}"
    if est.get("legs_count", 1) > 1:
        summary_lbl = f"LEG +{focused_leg_pts:,} / EST +{est['total_pts']:,} PTS ({mult_txt})"
    else:
        summary_lbl = f"EST +{est['total_pts']:,} PTS"

    # Strip any '·' inside telemetry breakdown labels for VR panel legibility
    clean_breakdown = []
    if est.get("per_leg") and act_idx < len(est["per_leg"]):
        for row in (est["per_leg"][act_idx].get("breakdown") or []):
            clean_breakdown.append({
                "key": row.get("key"),
                "label": str(row.get("label") or "").replace(" · ", " / ").replace("·", "/"),
                "pts": int(row.get("pts") or 0),
            })

    points_estimate = {
        "total_pts": int(est.get("total_pts") or 0),
        "subtotal_pts": int(est.get("subtotal_pts") or 0),
        "leg_pts": int(focused_leg_pts or 0),
        "legs_count": int(est.get("legs_count") or len(legs)),
        "multiplier": mult,
        "summary_label": summary_lbl,
        "breakdown": clean_breakdown,
    }

    return {
        "dep_times_formatted": dep_times_fmt,
        "arr_times_formatted": arr_times_fmt,
        "planned_block_min": act_blk_min,
        "planned_block_formatted": act_blk_fmt,
        "effective_std_hhmm": act_eff_std_hhmm,
        "effective_sta_hhmm": act_eff_sta_hhmm,
        "per_leg_schedule_parity": per_leg_schedule_parity,
        "dep_pills": dep_pills,
        "arr_pills": arr_pills,
        "points_estimate": points_estimate,
        "career_summary": career,
        "last_completed_leg_debrief": debrief_out,
    }
