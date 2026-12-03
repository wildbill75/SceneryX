"""
Scenery X 2.0 — Pilot Achievement Badges Engine (24 Curated Airline & Exploration Badges).

Evaluates all completed flights in %APPDATA%/SceneryX/logbook.db chronologically (ORDER BY id ASC)
so historical flights immediately unlock earned badges with their real unlock date and route context.
Supports modular drop-in custom artwork under web/assets/badges/<badge_id>.png (priority) or .svg.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

import challenging_airports

# ============================================================================
# CURATED MEDITERRANEAN / ISLAND VISUAL AIRFIELDS (Badge #13)
# ============================================================================
MED_ISLAND_TRICKY_ICAOS: Set[str] = {
    "LFKJ", "LFKC", "LFMN", "LGSM", "LGSK", "LYTV", "LICR", "LDDU", "LPMA", "LXGB",
}

# Rank fields stripped cleanly from all Pilot Hub & Telemetry payloads (Batch 15E)
_ARTIFICIAL_RANK_KEYS = (
    "rank_title",
    "next_rank_title",
    "pts_to_next_rank",
    "rank_progress_pct",
    "rank_floor_pts",
    "next_rank_at",
    "rank_index",
)

# ============================================================================
# 24 CURATED ACHIEVEMENT BADGE DEFINITIONS (AUTHORITATIVE ORDER & METADATA)
# ============================================================================
BADGE_DEFINITIONS: Tuple[Dict[str, Any], ...] = (
    # --- Precision & Airmanship (5) ---
    {
        "id": "greased_it",
        "title": "Silk Touchdown",
        "category": "Precision",
        "description": "Land softer than -110 fpm on a stabilized approach",
        "target": 1,
        "secret": False,
    },
    {
        "id": "centerline_laser",
        "title": "Centerline Laser",
        "category": "Precision",
        "description": "Touch down within 1.0 m of runway centerline",
        "target": 1,
        "secret": False,
    },
    {
        "id": "stabilized_streak",
        "title": "By The Book",
        "category": "Precision",
        "description": "Complete 5 consecutive stabilized approaches at the 1,000 ft gate",
        "target": 5,
        "secret": False,
    },
    {
        "id": "grade_s_hat_trick",
        "title": "Gold Standard",
        "category": "Precision",
        "description": "Earn FOQA Grade S (>= 95%) on 3 flights",
        "target": 3,
        "secret": False,
    },
    {
        "id": "swiss_watch",
        "title": "Slot Master",
        "category": "Precision",
        "description": "Arrive at gate within +/- 5 min of scheduled STA on 5 flights",
        "target": 5,
        "secret": False,
    },
    # --- Multi-Leg & Line Duty (4) ---
    {
        "id": "turnaround_pro",
        "title": "Quick Turn",
        "category": "Line Duty",
        "description": "Complete your first full 2-Leg rotation",
        "target": 1,
        "secret": False,
    },
    {
        "id": "triple_sector",
        "title": "Three-Sector Day",
        "category": "Line Duty",
        "description": "Complete a full 3-Leg rotation",
        "target": 1,
        "secret": False,
    },
    {
        "id": "iron_duty_4leg",
        "title": "Four-Sector Ironman",
        "category": "Line Duty",
        "description": "Complete a full 4-Leg rotation",
        "target": 1,
        "secret": False,
    },
    {
        "id": "line_veteran_25",
        "title": "Line Regular",
        "category": "Line Duty",
        "description": "Log 25 completed flights",
        "target": 25,
        "secret": False,
    },
    # --- Challenging Approaches Cat B/C (4) ---
    {
        "id": "cat_b_initiate",
        "title": "Technical Approach",
        "category": "Challenging",
        "description": "Land at a CAT B challenging airport",
        "target": 1,
        "secret": False,
    },
    {
        "id": "cat_c_captain",
        "title": "Special PIC Qualified",
        "category": "Challenging",
        "description": "Land at a CAT C Special PIC airport (LPMA, LOWI, LFKC, EGLC, SBRJ, NZQN)",
        "target": 1,
        "secret": False,
    },
    {
        "id": "mountain_island_5",
        "title": "Terrain & Windshear",
        "category": "Challenging",
        "description": "Land at 5 distinct CAT B or CAT C airports",
        "target": 5,
        "secret": False,
    },
    {
        "id": "corsica_med_ace",
        "title": "Mediterranean Visuals",
        "category": "Challenging",
        "description": "Land at 3 distinct tricky Med or Island airfields (LFKJ, LFKC, LFMN, LGSM, LGSK, LYTV, LICR, LDDU, LPMA, LXGB)",
        "target": 3,
        "secret": False,
    },
    # --- Weather & Night Operations (4) ---
    {
        "id": "night_owl",
        "title": "Red-Eye Crew",
        "category": "Weather & Night",
        "description": "Complete 5 night arrivals (NIGHT solar elevation < -6 deg)",
        "target": 5,
        "secret": False,
    },
    {
        "id": "crosswind_15",
        "title": "Rudder Work",
        "category": "Weather & Night",
        "description": "Land safely with >= 15 kt crosswind or >= 22 kt surface wind",
        "target": 1,
        "secret": False,
    },
    {
        "id": "ifr_soup",
        "title": "Low Visibility",
        "category": "Weather & Night",
        "description": "Complete 3 approaches in IFR or LIFR conditions",
        "target": 3,
        "secret": False,
    },
    {
        "id": "golden_hour",
        "title": "Chasing Dusk",
        "category": "Weather & Night",
        "description": "Complete 3 SUNRISE or SUNSET flights",
        "target": 3,
        "secret": False,
    },
    # --- Scenery Discovery (5) ---
    {
        "id": "first_unboxed",
        "title": "Box Opener",
        "category": "Discovery",
        "description": "Touch down at a previously unvisited installed Payware airport",
        "target": 1,
        "secret": False,
    },
    {
        "id": "payware_explorer_10",
        "title": "Library Explorer",
        "category": "Discovery",
        "description": "Visit 10 distinct installed Payware airports",
        "target": 10,
        "secret": False,
    },
    {
        "id": "payware_connoisseur_25",
        "title": "Addon Connoisseur",
        "category": "Discovery",
        "description": "Visit 25 distinct installed Payware airports",
        "target": 25,
        "secret": False,
    },
    {
        "id": "globe_hopper_10",
        "title": "Border Crosser",
        "category": "Discovery",
        "description": "Land in 10 distinct countries",
        "target": 10,
        "secret": False,
    },
    {
        "id": "fleet_versatile",
        "title": "Multi-Rated",
        "category": "Discovery",
        "description": "Log flights across 3 different aircraft types",
        "target": 3,
        "secret": False,
    },
    # --- Secret / Airman Wit Badges (2) ---
    {
        "id": "wise_go_around",
        "title": "Good Airman Decision",
        "locked_title": "Secret Airman Badge",
        "category": "Secret",
        "description": "Execute a safe Go-Around instead of forcing an unstable approach, then land safely",
        "locked_description": "Pride is temporary; airmanship is forever.",
        "target": 1,
        "secret": True,
    },
    {
        "id": "midnight_cat_c",
        "title": "Into The Dark Abyss",
        "locked_title": "Secret Airman Badge",
        "category": "Secret",
        "description": "Land at a CAT C Special PIC airport at NIGHT with Grade A or S",
        "locked_description": "Special PIC qualification meets civil night.",
        "target": 1,
        "secret": True,
    },
)

BADGE_IDS: Tuple[str, ...] = tuple(b["id"] for b in BADGE_DEFINITIONS)
BADGE_ORDER_INDEX: Dict[str, int] = {b["id"]: idx for idx, b in enumerate(BADGE_DEFINITIONS)}


def _resolve_db_path(db_path: Optional[str] = None) -> str:
    if db_path:
        return db_path
    try:
        import logbook_db
        return logbook_db.get_logbook_db_path()
    except Exception:
        appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(appdata, "SceneryX", "logbook.db")


def get_badges_assets_dir() -> str:
    """Resolves web/assets/badges across source checkout, local EXE override, and PyInstaller _MEIPASS."""
    candidates: List[str] = []
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        candidates.append(os.path.join(exe_dir, "web", "assets", "badges"))
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.join(meipass, "web", "assets", "badges"))
    candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "assets", "badges"))
    for c in candidates:
        if os.path.isdir(c):
            return c
    return candidates[-1]


def resolve_badge_asset_file(badge_id: str) -> Optional[Tuple[str, str]]:
    """
    Returns (absolute_file_path, content_type) for a badge artwork asset.
    Prioritizes custom drop-in <badge_id>.png over bundled <badge_id>.svg!
    """
    clean_id = "".join(ch for ch in str(badge_id or "").strip().lower() if ch.isalnum() or ch in ("_", "-"))
    if not clean_id:
        return None
    # Check local exe override directory first so users can drop custom .png/.svg beside SceneryX.exe too
    search_dirs: List[str] = []
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        search_dirs.append(os.path.join(exe_dir, "web", "assets", "badges"))
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        search_dirs.append(os.path.join(meipass, "web", "assets", "badges"))
    search_dirs.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "assets", "badges"))

    # Priority 1: .png in any search dir (custom artwork override)
    for d in search_dirs:
        p_png = os.path.join(d, f"{clean_id}.png")
        if os.path.isfile(p_png):
            return p_png, "image/png"
    # Priority 2: .svg in any search dir (default geometric vector emblem)
    for d in search_dirs:
        p_svg = os.path.join(d, f"{clean_id}.svg")
        if os.path.isfile(p_svg):
            return p_svg, "image/svg+xml"
    return None


def resolve_badge_asset_map() -> Dict[str, str]:
    """Builds relative URL map { badge_id: 'assets/badges/<id>.png|svg' } preferring .png overrides."""
    out: Dict[str, str] = {}
    for bid in list(BADGE_IDS) + ["secret_locked"]:
        found = resolve_badge_asset_file(bid)
        if found:
            fname = os.path.basename(found[0])
            out[bid] = f"assets/badges/{fname}"
        else:
            out[bid] = f"assets/badges/{bid}.svg"
    return out


def _safe_json_dict(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        parsed = json.loads(str(raw))
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _safe_json_list(raw: Any) -> List[Any]:
    if isinstance(raw, list):
        return raw
    if not raw:
        return []
    try:
        parsed = json.loads(str(raw))
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def _format_flight_date(row: Dict[str, Any]) -> str:
    iso = str(row.get("completed_utc_iso") or "").strip()
    if len(iso) >= 10 and iso[4:5] == "-" and iso[7:8] == "-":
        return iso[:10]
    return iso[:10] if iso else ""


def _format_route_context(row: Dict[str, Any]) -> str:
    dep = str(row.get("dep_icao") or "").strip().upper()
    arr = str(row.get("arr_icao") or "").strip().upper()
    if dep and arr:
        return f"{dep} -> {arr}"
    return arr or dep or ""


def _load_installed_payware_icaos() -> Set[str]:
    """Best-effort read-only lookup of currently installed Payware ICAOs from installed_airports.json."""
    out: Set[str] = set()
    candidates: List[str] = []
    appdata = os.environ.get("APPDATA") or ""
    if appdata:
        candidates.append(os.path.join(appdata, "SceneryX", "installed_airports.json"))
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.join(meipass, "installed_airports.json"))
    candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "installed_airports.json"))

    for path in candidates:
        if not os.path.isfile(path):
            continue
        try:
            data = json.load(open(path, "r", encoding="utf-8"))
            items = data.values() if isinstance(data, dict) else (data if isinstance(data, list) else [])
            for item in items:
                if not isinstance(item, dict):
                    continue
                ic = str(item.get("icao") or item.get("ident") or "").strip().upper()
                cat = str(item.get("category") or item.get("pricing") or "").strip().upper()
                if ic and cat == "PAYWARE":
                    out.add(ic)
            if out:
                break
        except Exception:
            continue
    return out


def _load_flights_chronological(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    target_db = _resolve_db_path(db_path)
    if not os.path.isfile(target_db):
        return []
    try:
        conn = sqlite3.connect(f"file:{target_db}?mode=ro", uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute("SELECT * FROM flights ORDER BY id ASC").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
    except Exception:
        return []


def _extract_flight_signals(row: Dict[str, Any], installed_payware: Set[str]) -> Dict[str, Any]:
    """Extracts normalized aviation telemetry, FOQA, weather, solar & scenery signals for one flight row."""
    foqa = _safe_json_dict(row.get("foqa_details_json"))
    pts_bd = _safe_json_dict(row.get("points_breakdown_json"))
    flags_list = _safe_json_list(row.get("foqa_flags_json"))
    flags_upper = {str(x).strip().upper() for x in flags_list}
    if isinstance(foqa.get("flags"), list):
        flags_upper.update(str(x).strip().upper() for x in foqa["flags"])

    dep_icao = str(row.get("dep_icao") or "").strip().upper()
    arr_icao = str(row.get("arr_icao") or "").strip().upper()
    dep_cat = str(row.get("dep_category") or "").strip().upper()
    arr_cat = str(row.get("arr_category") or "").strip().upper()
    if dep_icao and dep_icao in installed_payware:
        dep_cat = "PAYWARE"
    if arr_icao and arr_icao in installed_payware:
        arr_cat = "PAYWARE"

    arr_country = str(row.get("arr_country") or "").strip().upper()
    ac_icao = str(row.get("aircraft_icao") or "").strip().upper()
    diverted = bool(row.get("diverted"))

    # Touchdown & FOQA
    td_fpm_raw = row.get("touchdown_fpm")
    if td_fpm_raw is None:
        td_fpm_raw = foqa.get("touchdown_fpm")
    td_fpm = float(td_fpm_raw) if td_fpm_raw is not None else None

    cl_raw = row.get("centerline_m")
    if cl_raw is None:
        cl_raw = foqa.get("centerline_m")
    rwy_geom_ok = foqa.get("runway_geometry_available", True)
    centerline_m = float(cl_raw) if (cl_raw is not None and rwy_geom_ok is not False) else None

    stab_raw = row.get("stabilized_1000ft")
    if stab_raw is None and "stabilized_1000ft" in foqa:
        stab_raw = foqa.get("stabilized_1000ft")
    has_stab_eval = stab_raw is not None
    is_stabilized = bool(stab_raw) and ("UNSTABILIZED FORCED LANDING" not in flags_upper)

    leg_grade = str(row.get("leg_grade") or foqa.get("leg_grade") or "").strip().upper()
    leg_score_raw = row.get("leg_score") if row.get("leg_score") is not None else foqa.get("leg_score")
    leg_score = float(leg_score_raw) if leg_score_raw is not None else None

    # Punctuality delta (+/- 5 min)
    delta_raw = row.get("punctuality_delta_min")
    if delta_raw is None:
        delta_raw = row.get("arr_delay_min")
    punct_delta = float(delta_raw) if delta_raw is not None else None

    # Go-arounds
    ga_cnt = int(row.get("go_arounds") or foqa.get("go_arounds") or 0)
    good_ga = bool(foqa.get("good_decision_go_around")) or ga_cnt >= 1

    # Wind / Crosswind
    xwind_raw = row.get("max_crosswind_kt")
    if xwind_raw is None:
        xwind_raw = foqa.get("max_crosswind_kt")
    if xwind_raw is None:
        xwind_raw = pts_bd.get("arr_crosswind_kts")
    max_xwind = float(xwind_raw) if xwind_raw is not None else 0.0

    surf_wind = 0.0
    for wk in ("arr_wind_kts", "arr_wind_gust_kts", "max_wind_kts"):
        wv = pts_bd.get(wk)
        if wv is not None:
            try:
                surf_wind = max(surf_wind, float(wv))
            except (TypeError, ValueError):
                pass
    # Also inspect breakdown weather tags for >= 22 kt / 29 kt wind mentions
    bd_items = pts_bd.get("breakdown") if isinstance(pts_bd.get("breakdown"), list) else []
    bd_labels_upper = " ".join(str(x.get("label") or "").upper() for x in bd_items if isinstance(x, dict))

    # Weather / IFR-LIFR detection
    wx_tags_str = str(row.get("weather_tags") or "").upper()
    if isinstance(foqa.get("weather_tags"), list):
        wx_tags_str += " " + " ".join(str(t).upper() for t in foqa["weather_tags"])
    arr_wx_cat = str(pts_bd.get("arr_wx_category") or pts_bd.get("flight_category") or "").strip().upper()
    is_ifr_or_lifr = (
        arr_wx_cat in ("IFR", "LIFR")
        or any(tok in wx_tags_str for tok in ("LOW VIS", "IMC", "LIFR", "IFR"))
        or any(tok in bd_labels_upper for tok in ("ARR IFR", "ARR LIFR", "VIS <1500M", "LOW VIS"))
    )

    # Solar lighting phases
    dep_solar = str(pts_bd.get("dep_solar_phase") or "").strip().upper()
    arr_solar = str(pts_bd.get("arr_solar_phase") or "").strip().upper()

    # Challenging airports (live lookup via authoritative challenging_airports DB)
    arr_chal_info = challenging_airports.CHALLENGING_AIRPORTS.get(arr_icao) if arr_icao else None
    arr_chal_tier = str((arr_chal_info or {}).get("tier") or "").strip().upper()

    return {
        "id": int(row.get("id") or 0),
        "completed_unix_ts": int(row.get("completed_unix_ts") or 0),
        "date_str": _format_flight_date(row),
        "route_ctx": _format_route_context(row),
        "rotation_id": str(row.get("rotation_id") or "").strip(),
        "leg_index": int(row.get("leg_index") or 0),
        "planned_legs": max(1, int(row.get("planned_legs") or 1)),
        "rotation_complete": bool(row.get("rotation_complete")),
        "diverted": diverted,
        "dep_icao": dep_icao,
        "arr_icao": arr_icao,
        "dep_cat": dep_cat,
        "arr_cat": arr_cat,
        "arr_country": arr_country,
        "ac_icao": ac_icao,
        "td_fpm": td_fpm,
        "centerline_m": centerline_m,
        "has_stab_eval": has_stab_eval,
        "is_stabilized": is_stabilized,
        "leg_grade": leg_grade,
        "leg_score": leg_score,
        "punct_delta": punct_delta,
        "good_ga": good_ga,
        "max_xwind": max_xwind,
        "surf_wind": surf_wind,
        "is_ifr_or_lifr": is_ifr_or_lifr,
        "dep_solar": dep_solar,
        "arr_solar": arr_solar,
        "arr_chal_tier": arr_chal_tier,
        "discovery_pts": int(pts_bd.get("discovery_pts") or 0),
    }


def evaluate_pilot_badges(
    flights: Optional[List[Dict[str, Any]]] = None,
    db_path: Optional[str] = None,
    installed_payware_icaos: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """
    Evaluates all 24 Pilot Achievement Badges chronologically.

    Returns:
      {
        "badges": [ ... 24 badge dicts sorted: unlocked first -> in-progress/locked -> locked secrets ... ],
        "badges_summary": { "unlocked_count": int, "total_count": 24, "unlocked_ids": [...] },
        "badge_assets": { badge_id: "assets/badges/<id>.png|svg", ... },
        "unlock_flight_map": { badge_id: flight_id, ... }
      }
    """
    raw_flights = list(flights) if flights is not None else _load_flights_chronological(db_path=db_path)
    # Ensure strict chronological evaluation (id ASC, fallback unix_ts ASC)
    raw_flights.sort(key=lambda r: (int(r.get("id") or 0), int(r.get("completed_unix_ts") or 0)))

    payware_set = installed_payware_icaos if installed_payware_icaos is not None else _load_installed_payware_icaos()
    asset_map = resolve_badge_asset_map()

    signals = [_extract_flight_signals(r, payware_set) for r in raw_flights]

    # Pre-group rotation legs to detect full 2-leg / 3-leg / 4-leg completed rotations accurately
    rot_total_legs: Dict[str, int] = {}
    rot_max_planned: Dict[str, int] = {}
    rot_any_complete: Dict[str, bool] = {}
    for sg in signals:
        rid = sg["rotation_id"]
        if not rid:
            continue
        rot_total_legs[rid] = rot_total_legs.get(rid, 0) + 1
        rot_max_planned[rid] = max(rot_max_planned.get(rid, 1), sg["planned_legs"])
        if sg["rotation_complete"]:
            rot_any_complete[rid] = True

    # Running accumulators + first unlock capture per badge_id
    unlock_meta: Dict[str, Dict[str, Any]] = {}

    def record_unlock(bid: str, sg: Dict[str, Any], detail_override: Optional[str] = None) -> None:
        if bid not in unlock_meta:
            unlock_meta[bid] = {
                "flight_id": sg["id"],
                "unix_ts": sg["completed_unix_ts"],
                "date": sg["date_str"] or None,
                "context": detail_override if detail_override is not None else (sg["route_ctx"] or None),
            }

    cur_stab_streak = 0
    best_stab_streak = 0
    grade_s_count = 0
    swiss_watch_count = 0
    total_completed = 0
    rot_seen_so_far: Dict[str, int] = {}

    challenging_arr_set: Set[str] = set()
    med_arr_set: Set[str] = set()
    night_arr_count = 0
    ifr_count = 0
    golden_hour_count = 0
    visited_payware_arr_before: Set[str] = set()
    visited_payware_all: Set[str] = set()
    landed_countries: Set[str] = set()
    aircraft_types: Set[str] = set()

    for sg in signals:
        total_completed += 1

        # 1. Silk Touchdown: softer than -110 fpm on stabilized approach
        if sg["td_fpm"] is not None and -110.0 < sg["td_fpm"] < 0.0 and sg["is_stabilized"]:
            record_unlock("greased_it", sg, f"{sg['route_ctx']} ({round(sg['td_fpm'])} fpm)")

        # 2. Centerline Laser: <= 1.0 m of centerline
        if sg["centerline_m"] is not None and abs(sg["centerline_m"]) <= 1.0:
            record_unlock("centerline_laser", sg, f"{sg['route_ctx']} ({abs(sg['centerline_m']):.1f} m)")

        # 3. By The Book: 5 consecutive stabilized approaches
        if sg["has_stab_eval"]:
            if sg["is_stabilized"]:
                cur_stab_streak += 1
                if cur_stab_streak > best_stab_streak:
                    best_stab_streak = cur_stab_streak
                if cur_stab_streak >= 5:
                    record_unlock("stabilized_streak", sg)
            else:
                cur_stab_streak = 0

        # 4. Gold Standard: FOQA Grade S (>= 95%) on 3 flights
        if sg["leg_grade"] == "S":
            grade_s_count += 1
            if grade_s_count >= 3:
                record_unlock("grade_s_hat_trick", sg)

        # 5. Slot Master: Gate arrival within +/- 5 min of STA on 5 flights
        if not sg["diverted"] and sg["punct_delta"] is not None and abs(sg["punct_delta"]) <= 5.0:
            swiss_watch_count += 1
            if swiss_watch_count >= 5:
                record_unlock("swiss_watch", sg)

        # 6, 7, 8. Multi-Leg Rotations (2-Leg, 3-Leg, 4-Leg)
        rid = sg["rotation_id"]
        if rid:
            rot_seen_so_far[rid] = rot_seen_so_far.get(rid, 0) + 1
            seen_now = rot_seen_so_far[rid]
            final_cnt = rot_total_legs.get(rid, seen_now)
            planned_req = rot_max_planned.get(rid, 1)
            is_final_complete = (
                seen_now == final_cnt
                and (sg["rotation_complete"] or rot_any_complete.get(rid, False))
                and final_cnt >= planned_req
            )
            if is_final_complete:
                if final_cnt >= 2:
                    record_unlock("turnaround_pro", sg)
                if final_cnt >= 3:
                    record_unlock("triple_sector", sg)
                if final_cnt >= 4:
                    record_unlock("iron_duty_4leg", sg)

        # 9. Line Regular: 25 completed flights
        if total_completed >= 25:
            record_unlock("line_veteran_25", sg)

        # 10, 11, 12, 13. Challenging Approaches (Cat B / Cat C / Med)
        if sg["arr_chal_tier"] == "CAT_B":
            record_unlock("cat_b_initiate", sg)
        if sg["arr_chal_tier"] == "CAT_C":
            record_unlock("cat_c_captain", sg)
        if sg["arr_chal_tier"] in ("CAT_B", "CAT_C") and sg["arr_icao"]:
            challenging_arr_set.add(sg["arr_icao"])
            if len(challenging_arr_set) >= 5:
                record_unlock("mountain_island_5", sg)
        if sg["arr_icao"] in MED_ISLAND_TRICKY_ICAOS:
            med_arr_set.add(sg["arr_icao"])
            if len(med_arr_set) >= 3:
                record_unlock("corsica_med_ace", sg)

        # 14. Red-Eye Crew: 5 night arrivals
        if sg["arr_solar"] == "NIGHT":
            night_arr_count += 1
            if night_arr_count >= 5:
                record_unlock("night_owl", sg)

        # 15. Rudder Work: >= 15 kt crosswind or >= 22 kt surface wind
        if sg["max_xwind"] >= 15.0 or sg["surf_wind"] >= 22.0:
            wind_desc = f"{sg['max_xwind']:.0f} kt xwind" if sg["max_xwind"] >= 15.0 else f"{sg['surf_wind']:.0f} kt wind"
            record_unlock("crosswind_15", sg, f"{sg['route_ctx']} ({wind_desc})")

        # 16. Low Visibility: 3 IFR or LIFR approaches
        if sg["is_ifr_or_lifr"]:
            ifr_count += 1
            if ifr_count >= 3:
                record_unlock("ifr_soup", sg)

        # 17. Chasing Dusk: 3 SUNRISE or SUNSET flights
        if sg["dep_solar"] in ("SUNRISE", "SUNSET") or sg["arr_solar"] in ("SUNRISE", "SUNSET"):
            golden_hour_count += 1
            if golden_hour_count >= 3:
                record_unlock("golden_hour", sg)

        # 18, 19, 20. Scenery Discovery (Payware)
        if sg["arr_icao"] and sg["arr_cat"] == "PAYWARE":
            if sg["arr_icao"] not in visited_payware_arr_before or sg["discovery_pts"] >= 15:
                record_unlock("first_unboxed", sg)
            visited_payware_arr_before.add(sg["arr_icao"])
            visited_payware_all.add(sg["arr_icao"])
        if sg["dep_icao"] and sg["dep_cat"] == "PAYWARE":
            visited_payware_all.add(sg["dep_icao"])
        if len(visited_payware_all) >= 10:
            record_unlock("payware_explorer_10", sg)
        if len(visited_payware_all) >= 25:
            record_unlock("payware_connoisseur_25", sg)

        # 21. Border Crosser: 10 distinct landing countries
        if sg["arr_country"]:
            landed_countries.add(sg["arr_country"])
            if len(landed_countries) >= 10:
                record_unlock("globe_hopper_10", sg)

        # 22. Multi-Rated: 3 distinct aircraft types
        if sg["ac_icao"]:
            aircraft_types.add(sg["ac_icao"])
            if len(aircraft_types) >= 3:
                record_unlock("fleet_versatile", sg)

        # 23. Secret: Good Airman Decision (safe Go-Around)
        if sg["good_ga"]:
            record_unlock("wise_go_around", sg)

        # 24. Secret: Into The Dark Abyss (CAT C at NIGHT with Grade A or S)
        if sg["arr_chal_tier"] == "CAT_C" and sg["arr_solar"] == "NIGHT" and sg["leg_grade"] in ("A", "S"):
            record_unlock("midnight_cat_c", sg)

    # Progress current value lookup for all 24 badges
    progress_by_id: Dict[str, int] = {
        "greased_it": 1 if "greased_it" in unlock_meta else 0,
        "centerline_laser": 1 if "centerline_laser" in unlock_meta else 0,
        "stabilized_streak": min(5, best_stab_streak),
        "grade_s_hat_trick": min(3, grade_s_count),
        "swiss_watch": min(5, swiss_watch_count),
        "turnaround_pro": 1 if "turnaround_pro" in unlock_meta else 0,
        "triple_sector": 1 if "triple_sector" in unlock_meta else 0,
        "iron_duty_4leg": 1 if "iron_duty_4leg" in unlock_meta else 0,
        "line_veteran_25": min(25, total_completed),
        "cat_b_initiate": 1 if "cat_b_initiate" in unlock_meta else 0,
        "cat_c_captain": 1 if "cat_c_captain" in unlock_meta else 0,
        "mountain_island_5": min(5, len(challenging_arr_set)),
        "corsica_med_ace": min(3, len(med_arr_set)),
        "night_owl": min(5, night_arr_count),
        "crosswind_15": 1 if "crosswind_15" in unlock_meta else 0,
        "ifr_soup": min(3, ifr_count),
        "golden_hour": min(3, golden_hour_count),
        "first_unboxed": 1 if "first_unboxed" in unlock_meta else 0,
        "payware_explorer_10": min(10, len(visited_payware_all)),
        "payware_connoisseur_25": min(25, len(visited_payware_all)),
        "globe_hopper_10": min(10, len(landed_countries)),
        "fleet_versatile": min(3, len(aircraft_types)),
        "wise_go_around": 1 if "wise_go_around" in unlock_meta else 0,
        "midnight_cat_c": 1 if "midnight_cat_c" in unlock_meta else 0,
    }

    badge_items: List[Dict[str, Any]] = []
    unlock_flight_map: Dict[str, int] = {}

    for bdef in BADGE_DEFINITIONS:
        bid = bdef["id"]
        target = int(bdef["target"])
        is_secret = bool(bdef["secret"])
        um = unlock_meta.get(bid)
        unlocked = um is not None
        cur_val = target if unlocked else min(target, int(progress_by_id.get(bid, 0)))

        if unlocked:
            unlock_flight_map[bid] = int(um["flight_id"])

        display_title = bdef["title"] if (unlocked or not is_secret) else bdef.get("locked_title", "Secret Airman Badge")
        display_desc = bdef["description"] if (unlocked or not is_secret) else bdef.get("locked_description", "Complete a rare airmanship feat to reveal this badge.")
        asset_key = bid if (unlocked or not is_secret) else "secret_locked"

        if unlocked:
            prog_label = "Unlocked"
        elif is_secret:
            prog_label = "Hidden"
        elif target == 1:
            prog_label = "0 / 1"
        else:
            prog_label = f"{cur_val} / {target} completed"

        badge_items.append({
            "id": bid,
            "title": display_title,
            "category": bdef["category"],
            "description": display_desc,
            "secret": is_secret,
            "unlocked": unlocked,
            "progress_current": cur_val,
            "progress_target": target,
            "progress_pct": round((cur_val / target) * 100.0, 1) if target > 0 else 0.0,
            "progress_label": prog_label,
            "unlocked_date": um["date"] if um else None,
            "unlocked_context": um["context"] if um else None,
            "asset_url": asset_map.get(asset_key, f"assets/badges/{asset_key}.svg"),
            "_sort_ts": int(um["unix_ts"]) if um else 0,
            "_sort_idx": BADGE_ORDER_INDEX[bid],
        })

    # Required Sort Order:
    # 1. Unlocked badges FIRST (most recently unlocked first, tie-break curated index)
    # 2. Locked standard badges NEXT (highest completion % DESC, then progress_current DESC, then curated index)
    # 3. Locked Secret badges LAST (curated order)
    def _sort_key(item: Dict[str, Any]) -> Tuple[int, float, int, int]:
        if item["unlocked"]:
            return (0, -float(item["_sort_ts"]), item["_sort_idx"], 0)
        if not item["secret"]:
            ratio = (item["progress_current"] / item["progress_target"]) if item["progress_target"] > 0 else 0.0
            return (1, -ratio, -int(item["progress_current"]), item["_sort_idx"])
        return (2, 0.0, 0, item["_sort_idx"])

    badge_items.sort(key=_sort_key)

    unlocked_ids: List[str] = []
    clean_badges: List[Dict[str, Any]] = []
    for it in badge_items:
        if it["unlocked"]:
            unlocked_ids.append(it["id"])
        it_clean = {k: v for k, v in it.items() if not k.startswith("_")}
        clean_badges.append(it_clean)

    return {
        "badges": clean_badges,
        "badges_summary": {
            "unlocked_count": len(unlocked_ids),
            "total_count": len(BADGE_DEFINITIONS),
            "unlocked_ids": unlocked_ids,
        },
        "badge_assets": asset_map,
        "unlock_flight_map": unlock_flight_map,
    }


def compute_newly_unlocked_badges_for_flight(
    flight_id: int,
    db_path: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Returns (newly_unlocked_badges_list, badges_summary) for a just-recorded flight_id.
    """
    res = evaluate_pilot_badges(db_path=db_path)
    ufm = res.get("unlock_flight_map") or {}
    newly: List[Dict[str, Any]] = []
    for b in (res.get("badges") or []):
        if b.get("unlocked") and int(ufm.get(b["id"], -1)) == int(flight_id):
            newly.append({
                "id": b["id"],
                "title": b["title"],
                "category": b["category"],
                "description": b["description"],
                "asset_url": b["asset_url"],
                "unlocked_date": b.get("unlocked_date"),
                "unlocked_context": b.get("unlocked_context"),
            })
    return newly, res["badges_summary"]


def strip_artificial_rank_fields(obj: Any) -> Any:
    """Returns a shallow copy of dict with all artificial career rank keys removed."""
    if not isinstance(obj, dict):
        return obj
    cleaned = {k: v for k, v in obj.items() if k not in _ARTIFICIAL_RANK_KEYS}
    return cleaned


def enrich_analytics_with_badges(payload: Dict[str, Any], db_path: Optional[str] = None) -> Dict[str, Any]:
    """Attaches 24-badge evaluation + badges_summary and purges artificial career rank fields."""
    out = dict(payload) if isinstance(payload, dict) else {"status": "ok"}
    eval_res = evaluate_pilot_badges(db_path=db_path)
    out["badges"] = eval_res["badges"]
    out["badges_summary"] = eval_res["badges_summary"]
    out["badge_assets"] = eval_res["badge_assets"]

    if isinstance(out.get("career_summary"), dict):
        cs = strip_artificial_rank_fields(out["career_summary"])
        cs["badges_unlocked_count"] = eval_res["badges_summary"]["unlocked_count"]
        cs["badges_total_count"] = eval_res["badges_summary"]["total_count"]
        out["career_summary"] = cs
    if isinstance(out.get("summary"), dict):
        summ = strip_artificial_rank_fields(out["summary"])
        summ["badges_unlocked_count"] = eval_res["badges_summary"]["unlocked_count"]
        summ["badges_total_count"] = eval_res["badges_summary"]["total_count"]
        out["summary"] = summ
    return out


def enrich_logbook_with_badges(payload: Dict[str, Any], db_path: Optional[str] = None) -> Dict[str, Any]:
    """Attaches badges_summary & badges to /api/logbook and purges artificial career rank fields."""
    out = dict(payload) if isinstance(payload, dict) else {"status": "ok"}
    eval_res = evaluate_pilot_badges(db_path=db_path)
    out["badges"] = eval_res["badges"]
    out["badges_summary"] = eval_res["badges_summary"]
    out["badge_assets"] = eval_res["badge_assets"]

    if isinstance(out.get("career_summary"), dict):
        cs = strip_artificial_rank_fields(out["career_summary"])
        cs["badges_unlocked_count"] = eval_res["badges_summary"]["unlocked_count"]
        cs["badges_total_count"] = eval_res["badges_summary"]["total_count"]
        out["career_summary"] = cs
    if isinstance(out.get("kpis"), dict):
        kp = strip_artificial_rank_fields(out["kpis"])
        kp["badges_unlocked_count"] = eval_res["badges_summary"]["unlocked_count"]
        kp["badges_total_count"] = eval_res["badges_summary"]["total_count"]
        out["kpis"] = kp
    return out
