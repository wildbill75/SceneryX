#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
SceneryX 2.0 — Standalone SQLite Flight Logbook (%APPDATA%\SceneryX\logbook.db)
Records verified SimConnect OOOI completed SceneryX Dispatched legs (WAL mode, zero external deps),
enriches geographic metadata using the canonical 11-region taxonomy, syncs scenery_visits.json,
and provides ultra-fast (<1 ms) history queries for both the Logbook UI and Mini-Batch 4 Surprise Me weights.
"""

import sx_log
import json
import math
import os
import shutil
import sqlite3
import sys
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

_LOGBOOK_LOCK = threading.RLock()

# Canonical 11-region taxonomy (100% aligned with web/index.html & web/app.js REGION_COUNTRY_MAP)
REGION_COUNTRY_MAP: Dict[str, Tuple[str, ...]] = {
    "weurope": (
        "FR", "DE", "GB", "IT", "ES", "NL", "BE", "CH", "AT", "PT", "IE", "NO",
        "SE", "DK", "FI", "LU", "IS", "MT", "MC", "AD", "SM", "VA", "LI", "GI",
        "FO", "GL", "PM", "JE", "GG", "IM",
    ),
    "eeurope": (
        "PL", "GR", "TR", "RO", "CZ", "HU", "BG", "HR", "SK", "UA", "RS", "SI",
        "EE", "LV", "LT", "CY", "AL", "BA", "ME", "MK", "XK", "MD", "BY", "GE",
        "AM", "AZ", "RU",
    ),
    "namerica": ("US", "CA"),
    "camerica_caribbean": (
        "MX", "GT", "BZ", "HN", "SV", "NI", "CR", "PA", "CU", "DO", "JM", "HT",
        "PR", "BS", "TT", "BB", "CW", "AW", "GP", "MQ", "KY", "VG", "VI", "KN",
        "LC", "VC", "AG", "DM", "GD", "TC", "SX", "BL", "BQ", "MF", "AI", "MS",
        "BM",
    ),
    "samerica": (
        "BR", "AR", "CL", "CO", "PE", "VE", "EC", "BO", "PY", "UY", "GY", "SR",
        "GF", "FK", "AQ",
    ),
    "asia": (
        "JP", "CN", "IN", "KR", "KP", "TH", "ID", "MY", "PH", "VN", "SG", "PK",
        "BD", "LK", "NP", "MM", "KH", "LA", "TW", "HK", "MO", "MN", "KZ", "UZ",
        "TM", "KG", "TJ", "AF", "BT", "MV", "IO", "TL", "BN",
    ),
    "middleeast": (
        "AE", "SA", "QA", "KW", "OM", "BH", "JO", "LB", "SY", "IQ", "IR", "IL",
        "PS", "YE",
    ),
    "nafrica": ("EG", "MA", "DZ", "TN", "LY", "SD", "MR", "EH"),
    "ssafrica": (
        "ZA", "KE", "NG", "GH", "TZ", "UG", "ET", "CI", "CM", "SN", "ZW", "MU",
        "RE", "YT", "TF", "SC", "CV", "AO", "MZ", "NA", "BW", "ZM", "MW", "MG",
        "RW", "BI", "DJ", "ER", "SO", "SL", "LR", "GN", "GW", "GM", "TG", "BJ",
        "NE", "BF", "ML", "TD", "CF", "CG", "CD", "GA", "GQ", "ST", "LS", "SZ",
        "SH", "KM", "SS",
    ),
    "oceania": ("AU", "NZ", "PG", "NF", "CC", "CX"),
    "pacific": (
        "PF", "NC", "FJ", "GU", "MP", "WS", "TO", "VU", "SB", "FM", "PW", "MH",
        "KI", "NR", "TV", "CK", "NU", "WF", "AS", "UM",
    ),
}

COUNTRY_TO_REGION: Dict[str, str] = {}
for _reg_code, _isos in REGION_COUNTRY_MAP.items():
    for _iso in _isos:
        COUNTRY_TO_REGION[_iso] = _reg_code


def country_to_region(country_iso2: Optional[str]) -> str:
    code = str(country_iso2 or "").strip().upper()
    return COUNTRY_TO_REGION.get(code, "")


def get_default_logbook_path() -> str:
    appdata = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    user_dir = os.path.join(appdata, "SceneryX")
    os.makedirs(user_dir, exist_ok=True)
    return os.path.join(user_dir, "logbook.db")


def _haversine_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r_nm = 3440.065
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r_nm * math.asin(min(1.0, math.sqrt(max(0.0, a))))


# ==============================================================================
# CACHED AIRPORT METADATA & NEAREST-AIRPORT RESOLVER (airports.json + installed)
# ==============================================================================
_AIRPORTS_META_CACHE: Optional[Dict[str, Dict[str, Any]]] = None
_INSTALLED_CAT_CACHE: Tuple[float, Dict[str, str]] = (0.0, {})
_INSTALLED_FULL_CACHE: Tuple[float, List[Dict[str, Any]]] = (0.0, [])


def _load_installed_scenery_records(installed_override: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Loads deduplicated installed Payware/Freeware/Asobo airport records (cached 30s)."""
    global _INSTALLED_FULL_CACHE
    if isinstance(installed_override, list):
        raw = installed_override
    else:
        now_ts = time.time()
        if (now_ts - _INSTALLED_FULL_CACHE[0]) < 30.0 and _INSTALLED_FULL_CACHE[1]:
            return _INSTALLED_FULL_CACHE[1]
        raw = []
        try:
            appdata = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
            candidates = [
                os.path.join(appdata, "SceneryX", "installed_airports.json"),
                os.path.join(os.path.dirname(os.path.abspath(__file__)), "installed_airports.json"),
            ]
            inst_path = next((p for p in candidates if os.path.isfile(p)), None)
            if inst_path:
                with open(inst_path, "r", encoding="utf-8") as f:
                    parsed = json.load(f)
                if isinstance(parsed, list):
                    raw = parsed
        except Exception:
            raw = []

    rank = {"PAYWARE": 3, "FREEWARE": 2, "ASOBO": 1, "DEFAULT": 0}
    by_icao: Dict[str, Dict[str, Any]] = {}
    for ap in raw:
        if not isinstance(ap, dict):
            continue
        ic = str(ap.get("icao") or "").strip().upper()
        if not ic:
            continue
        override = str(ap.get("user_category_override") or "").strip().upper()
        ptype = str(ap.get("pricing_type") or "").strip().upper()
        if override in ("PAYWARE", "FREEWARE", "ASOBO"):
            cat = override
        elif ap.get("is_payware") or "PAYWARE" in ptype:
            cat = "PAYWARE"
        elif ap.get("is_asobo_official") or "ASOBO" in ptype:
            cat = "ASOBO"
        elif "FREEWARE" in ptype or ap.get("package_path"):
            cat = "FREEWARE"
        else:
            cat = "DEFAULT"

        studio = str(ap.get("vendor") or ap.get("manifest_creator") or ap.get("studio") or "").strip()
        rec = {
            "icao": ic,
            "name": str(ap.get("name") or ic).strip(),
            "city": str(ap.get("city") or "").strip(),
            "country": str(ap.get("country") or "").strip().upper(),
            "category": cat,
            "vendor": studio,
            "lat": ap.get("lat"),
            "lon": ap.get("lon"),
            "type": str(ap.get("type") or "").strip(),
        }
        prev = by_icao.get(ic)
        if prev is None or rank.get(cat, 0) > rank.get(prev["category"], 0) or (rank.get(cat, 0) == rank.get(prev["category"], 0) and studio and not prev["vendor"]):
            by_icao[ic] = rec

    result = list(by_icao.values())
    if installed_override is None:
        _INSTALLED_FULL_CACHE = (time.time(), result)
    return result


def _load_airports_index() -> Dict[str, Dict[str, Any]]:
    global _AIRPORTS_META_CACHE
    if _AIRPORTS_META_CACHE is not None:
        return _AIRPORTS_META_CACHE
    idx: Dict[str, Dict[str, Any]] = {}
    candidate_bases = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate_bases.append(meipass)
    candidate_bases.append(os.path.dirname(os.path.abspath(__file__)))
    ap_path = next(
        (os.path.join(b, "airports.json") for b in candidate_bases if os.path.exists(os.path.join(b, "airports.json"))),
        os.path.join(candidate_bases[-1], "airports.json"),
    )
    if os.path.exists(ap_path):
        try:
            with open(ap_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if isinstance(v, dict):
                        ic = str(v.get("ident") or k).strip().upper()
                        if ic:
                            idx[ic] = v
            elif isinstance(raw, list):
                for v in raw:
                    if isinstance(v, dict):
                        ic = str(v.get("ident") or v.get("icao") or "").strip().upper()
                        if ic:
                            idx[ic] = v
        except Exception as e:
            print(f"[LogbookDB] Warning loading airports.json: {e}")
    _AIRPORTS_META_CACHE = idx
    return idx


def invalidate_analytics_caches() -> None:
    """Clears short-lived scenery/category & leaderboard caches immediately after any logbook mutation."""
    global _INSTALLED_CAT_CACHE, _INSTALLED_FULL_CACHE
    _INSTALLED_CAT_CACHE = (0.0, {})
    _INSTALLED_FULL_CACHE = (0.0, [])
    try:
        import duty_share_client
        duty_share_client.invalidate_leaderboard_cache()
    except Exception:
        pass


def _load_installed_categories() -> Dict[str, str]:
    global _INSTALLED_CAT_CACHE
    now_ts = time.time()
    if (now_ts - _INSTALLED_CAT_CACHE[0]) < 30.0 and _INSTALLED_CAT_CACHE[1]:
        return _INSTALLED_CAT_CACHE[1]
    cats: Dict[str, str] = {}
    try:
        appdata = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        inst_path = os.path.join(appdata, "SceneryX", "installed_airports.json")
        if os.path.exists(inst_path):
            with open(inst_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, list):
                for ap in raw:
                    if not isinstance(ap, dict):
                        continue
                    ic = str(ap.get("icao") or "").strip().upper()
                    if not ic:
                        continue
                    override = str(ap.get("user_category_override") or "").strip().upper()
                    ptype = str(ap.get("pricing_type") or "").strip().upper()
                    if override in ("PAYWARE", "FREEWARE", "ASOBO"):
                        cat = override
                    elif ap.get("is_payware") or "PAYWARE" in ptype:
                        cat = "PAYWARE"
                    elif ap.get("is_asobo_official") or "ASOBO" in ptype:
                        cat = "ASOBO"
                    elif "FREEWARE" in ptype or ap.get("package_path"):
                        cat = "FREEWARE"
                    else:
                        cat = "DEFAULT"
                    # Prefer strongest category if duplicates exist
                    rank = {"PAYWARE": 3, "FREEWARE": 2, "ASOBO": 1, "DEFAULT": 0}
                    if rank.get(cat, 0) >= rank.get(cats.get(ic, "DEFAULT"), 0):
                        cats[ic] = cat
    except Exception:
        pass
    _INSTALLED_CAT_CACHE = (now_ts, cats)
    return cats


def enrich_airport_meta(icao: str) -> Dict[str, Any]:
    ic = str(icao or "").strip().upper()
    if not ic:
        return {"icao": "", "name": "", "country": "", "region": "", "category": "DEFAULT", "lat": None, "lon": None}
    ap_idx = _load_airports_index()
    ap = ap_idx.get(ic) or {}
    country = str(ap.get("country") or "").strip().upper()
    region = country_to_region(country)
    cats = _load_installed_categories()
    category = cats.get(ic, "DEFAULT")
    return {
        "icao": ic,
        "name": str(ap.get("name") or "").strip(),
        "country": country,
        "region": region,
        "category": category,
        "lat": ap.get("lat"),
        "lon": ap.get("lon"),
    }


def find_nearest_airport(lat: float, lon: float, max_nm: float = 10.0) -> Optional[Dict[str, Any]]:
    """Finds the nearest airport within max_nm of (lat, lon) using airports.json."""
    try:
        lat_f = float(lat)
        lon_f = float(lon)
    except Exception:
        return None
    ap_idx = _load_airports_index()
    if not ap_idx:
        return None
    deg_pad = max(0.25, (max_nm / 60.0) + 0.15)
    cos_lat = max(0.15, math.cos(math.radians(lat_f)))
    lon_pad = deg_pad / cos_lat

    best_icao = None
    best_dist = float(max_nm) + 1e-6
    for ic, ap in ap_idx.items():
        alat = ap.get("lat")
        alon = ap.get("lon")
        if alat is None or alon is None:
            continue
        try:
            alat_f = float(alat)
            alon_f = float(alon)
        except Exception:
            continue
        if abs(alat_f - lat_f) > deg_pad or abs(alon_f - lon_f) > lon_pad:
            continue
        d = _haversine_nm(lat_f, lon_f, alat_f, alon_f)
        if d <= max_nm and d < best_dist:
            best_dist = d
            best_icao = ic
    if not best_icao:
        return None
    meta = enrich_airport_meta(best_icao)
    meta["distance_nm"] = round(best_dist, 2)
    return meta


# ==============================================================================
# SQLITE CONNECTION & SCHEMA INITIALIZATION (WAL MODE)
# ==============================================================================
_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS flights (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    leg_uid                 TEXT    NOT NULL UNIQUE,
    source                  TEXT    NOT NULL DEFAULT 'dispatch_rotation',
    completed_utc_iso       TEXT    NOT NULL,
    completed_unix_ts       INTEGER NOT NULL,
    rotation_id             TEXT    NOT NULL DEFAULT '',
    leg_index               INTEGER NOT NULL DEFAULT 0,
    was_surprise_me         INTEGER NOT NULL DEFAULT 0,
    diverted                INTEGER NOT NULL DEFAULT 0,

    dep_icao                TEXT    NOT NULL,
    dep_name                TEXT    NOT NULL DEFAULT '',
    dep_country             TEXT    NOT NULL DEFAULT '',
    dep_region              TEXT    NOT NULL DEFAULT '',
    dep_category            TEXT    NOT NULL DEFAULT '',
    arr_icao                TEXT    NOT NULL,
    arr_name                TEXT    NOT NULL DEFAULT '',
    arr_country             TEXT    NOT NULL DEFAULT '',
    arr_region              TEXT    NOT NULL DEFAULT '',
    arr_category            TEXT    NOT NULL DEFAULT '',
    distance_nm             REAL    NOT NULL DEFAULT 0,

    airline_icao            TEXT    NOT NULL DEFAULT '',
    airline_name            TEXT    NOT NULL DEFAULT '',
    flight_number           TEXT    NOT NULL DEFAULT '',
    callsign                TEXT    NOT NULL DEFAULT '',
    aircraft_icao           TEXT    NOT NULL DEFAULT '',
    aircraft_title          TEXT    NOT NULL DEFAULT '',
    registration            TEXT    NOT NULL DEFAULT '',

    time_mode               TEXT    NOT NULL DEFAULT 'REAL',
    sim_date_str            TEXT    NOT NULL DEFAULT '',
    scheduled_std_hhmm      TEXT    NOT NULL DEFAULT '',
    scheduled_sta_hhmm      TEXT    NOT NULL DEFAULT '',
    actual_out_utc          TEXT    NOT NULL DEFAULT '',
    actual_off_utc          TEXT    NOT NULL DEFAULT '',
    actual_on_utc           TEXT    NOT NULL DEFAULT '',
    actual_in_utc           TEXT    NOT NULL DEFAULT '',
    scheduled_block_min     INTEGER NOT NULL DEFAULT 0,
    actual_block_min        INTEGER NOT NULL DEFAULT 0,
    airborne_min            INTEGER NOT NULL DEFAULT 0,
    punctuality_delta_min   INTEGER,
    punctuality_status      TEXT    NOT NULL DEFAULT 'ON_TIME',

    planned_legs            INTEGER DEFAULT 1,
    rotation_complete       INTEGER DEFAULT 1,
    rotation_duty_score     REAL,
    rotation_duty_grade     TEXT,

    leg_score               REAL,
    leg_grade               TEXT,
    airmanship_score        REAL,
    cabin_comfort_score     REAL,
    touchdown_fpm           REAL,
    touchdown_g             REAL,
    centerline_m            REAL,
    tdz_pct                 REAL,
    tdz_class               TEXT,
    arr_delay_min           INTEGER,
    stabilized_1000ft       INTEGER,
    go_arounds              INTEGER DEFAULT 0,
    max_crosswind_kt        REAL,
    weather_bonus           REAL DEFAULT 0,
    weather_tags            TEXT,
    foqa_flags_json         TEXT,
    foqa_details_json       TEXT
);

CREATE TABLE IF NOT EXISTS rotations_log (
    rotation_id             TEXT PRIMARY KEY,
    created_at              TEXT NOT NULL,
    completed_at            TEXT,
    planned_legs            INTEGER NOT NULL DEFAULT 1,
    completed_legs          INTEGER NOT NULL DEFAULT 0,
    duty_status             TEXT NOT NULL DEFAULT 'ACTIVE',
    avg_leg_score           REAL,
    completion_bonus        REAL NOT NULL DEFAULT 0,
    duty_score              REAL,
    duty_grade              TEXT NOT NULL DEFAULT '',
    route_chain             TEXT NOT NULL DEFAULT '',
    airline_icao            TEXT NOT NULL DEFAULT '',
    aircraft_icao           TEXT NOT NULL DEFAULT '',
    aircraft_title          TEXT NOT NULL DEFAULT '',
    registration            TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_flights_completed_ts ON flights(completed_unix_ts DESC);
CREATE INDEX IF NOT EXISTS idx_flights_dep_arr      ON flights(dep_icao, arr_icao);
CREATE INDEX IF NOT EXISTS idx_flights_airline      ON flights(airline_icao);
CREATE INDEX IF NOT EXISTS idx_flights_aircraft     ON flights(aircraft_icao);
CREATE INDEX IF NOT EXISTS idx_flights_regions      ON flights(dep_region, arr_region);
CREATE INDEX IF NOT EXISTS idx_flights_rotation     ON flights(rotation_id, leg_index);
CREATE INDEX IF NOT EXISTS idx_rotations_created    ON rotations_log(created_at DESC);
"""

_MIGRATION_FLIGHTS_COLUMNS: Tuple[Tuple[str, str], ...] = (
    ("diverted", "INTEGER NOT NULL DEFAULT 0"),
    ("planned_legs", "INTEGER DEFAULT 1"),
    ("rotation_complete", "INTEGER DEFAULT 1"),
    ("rotation_duty_score", "REAL"),
    ("rotation_duty_grade", "TEXT"),
    ("leg_score", "REAL"),
    ("leg_grade", "TEXT"),
    ("airmanship_score", "REAL"),
    ("cabin_comfort_score", "REAL"),
    ("touchdown_fpm", "REAL"),
    ("touchdown_g", "REAL"),
    ("centerline_m", "REAL"),
    ("tdz_pct", "REAL"),
    ("tdz_class", "TEXT"),
    ("arr_delay_min", "INTEGER"),
    ("stabilized_1000ft", "INTEGER"),
    ("go_arounds", "INTEGER DEFAULT 0"),
    ("max_crosswind_kt", "REAL"),
    ("weather_bonus", "REAL DEFAULT 0"),
    ("weather_tags", "TEXT"),
    ("foqa_flags_json", "TEXT"),
    ("foqa_details_json", "TEXT"),
    # Resume (SceneryX closed or MSFS restarted during the leg)
    ("resumed", "INTEGER NOT NULL DEFAULT 0"),
    ("resume_gap_sec", "INTEGER"),
    ("landing_unobserved", "INTEGER NOT NULL DEFAULT 0"),
    ("leaderboard_excluded", "INTEGER NOT NULL DEFAULT 0"),
)

_INITIALIZED_PATHS: set = set()


def _connect(db_path: Optional[str] = None) -> sqlite3.Connection:
    path = db_path or get_default_logbook_path()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    if path not in _INITIALIZED_PATHS:
        conn.executescript(_SCHEMA_SQL)
        # Idempotent forward-safe migration for legacy logbook.db files (zero row loss!)
        cols = {row[1] for row in conn.execute("PRAGMA table_info(flights);").fetchall()}
        for col_name, col_ddl in _MIGRATION_FLIGHTS_COLUMNS:
            if col_name not in cols:
                conn.execute(f"ALTER TABLE flights ADD COLUMN {col_name} {col_ddl};")
        conn.commit()
        _INITIALIZED_PATHS.add(path)
    return conn


def init_db(db_path: Optional[str] = None) -> str:
    path = db_path or get_default_logbook_path()
    with _LOGBOOK_LOCK:
        conn = _connect(path)
        conn.close()
    return path


def record_dispatched_flight(
    entry: Dict[str, Any],
    db_path: Optional[str] = None,
    sync_visits: bool = True,
) -> Dict[str, Any]:
    """
    Idempotently records a verified completed SceneryX Dispatched leg into logbook.db.
    Strictly restricted to source == 'dispatch_rotation'.
    """
    if not isinstance(entry, dict):
        return {"inserted": False, "reason": "invalid_payload"}

    source = str(entry.get("source") or "dispatch_rotation").strip().lower()
    if source != "dispatch_rotation":
        return {"inserted": False, "reason": "non_dispatched_flight"}

    dep_icao = str(entry.get("dep_icao") or "").strip().upper()
    arr_icao = str(entry.get("arr_icao") or "").strip().upper()
    if not dep_icao or not arr_icao:
        return {"inserted": False, "reason": "missing_icao"}

    dep_meta = enrich_airport_meta(dep_icao)
    arr_meta = enrich_airport_meta(arr_icao)

    dep_country = str(entry.get("dep_country") or dep_meta["country"] or "").strip().upper()
    arr_country = str(entry.get("arr_country") or arr_meta["country"] or "").strip().upper()
    dep_region = str(entry.get("dep_region") or country_to_region(dep_country) or dep_meta["region"] or "").strip()
    arr_region = str(entry.get("arr_region") or country_to_region(arr_country) or arr_meta["region"] or "").strip()
    dep_name = str(entry.get("dep_name") or dep_meta["name"] or "").strip()
    arr_name = str(entry.get("arr_name") or arr_meta["name"] or "").strip()
    dep_cat = str(entry.get("dep_category") or dep_meta["category"] or "DEFAULT").strip().upper()
    arr_cat = str(entry.get("arr_category") or arr_meta["category"] or "DEFAULT").strip().upper()

    now_utc = datetime.now(timezone.utc)
    completed_unix_ts = int(entry.get("completed_unix_ts") or int(now_utc.timestamp()))
    completed_utc_iso = str(entry.get("completed_utc_iso") or now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"))

    rotation_id = str(entry.get("rotation_id") or "").strip()
    leg_index = int(entry.get("leg_index") or 0)
    leg_uid = str(entry.get("leg_uid") or "").strip()
    if not leg_uid:
        leg_uid = f"{rotation_id or completed_unix_ts}:L{leg_index}:{dep_icao}:{arr_icao}"

    diverted = 1 if bool(entry.get("diverted", False)) else 0
    was_surprise = 1 if bool(entry.get("was_surprise_me", False)) else 0
    punct_status = str(entry.get("punctuality_status") or ("DIVERTED" if diverted else "ON_TIME")).strip().upper()
    punct_delta = None if diverted else (int(entry["punctuality_delta_min"]) if entry.get("punctuality_delta_min") is not None else None)

    def _opt_float(val):
        if val is None or val == "":
            return None
        try:
            return float(val)
        except Exception:
            return None

    def _opt_int(val):
        if val is None or val == "":
            return None
        try:
            return int(val)
        except Exception:
            return None

    def _opt_bool_int(val):
        if val is None:
            return None
        return 1 if bool(val) else 0

    planned_legs = max(1, min(4, int(entry.get("planned_legs") or 1)))
    rot_complete = 1 if bool(entry.get("rotation_complete", planned_legs <= 1)) else 0
    rot_duty_score = _opt_float(entry.get("rotation_duty_score"))
    rot_duty_grade = str(entry.get("rotation_duty_grade") or "").strip() or None

    leg_score = _opt_float(entry.get("leg_score"))
    leg_grade = str(entry.get("leg_grade") or "").strip() or None
    airmanship_score = _opt_float(entry.get("airmanship_score"))
    cabin_comfort_score = _opt_float(entry.get("cabin_comfort_score"))
    td_fpm = _opt_float(entry.get("touchdown_fpm"))
    td_g = _opt_float(entry.get("touchdown_g"))
    cl_m = _opt_float(entry.get("centerline_m"))
    tdz_pct = _opt_float(entry.get("tdz_pct"))
    tdz_class = str(entry.get("tdz_class") or "").strip() or None
    arr_delay_min = _opt_int(entry.get("arr_delay_min") if entry.get("arr_delay_min") is not None else punct_delta)
    stab_1000 = _opt_bool_int(entry.get("stabilized_1000ft"))
    go_arounds = max(0, int(entry.get("go_arounds") or 0))
    max_xwind = _opt_float(entry.get("max_crosswind_kt"))
    wx_bonus = _opt_float(entry.get("weather_bonus"))
    if wx_bonus is None:
        wx_bonus = 0.0
    raw_wtags = entry.get("weather_tags")
    if isinstance(raw_wtags, list):
        wx_tags_str = ", ".join(str(t).strip() for t in raw_wtags if str(t).strip()) or None
    else:
        wx_tags_str = str(raw_wtags).strip() if raw_wtags else None

    raw_flags = entry.get("foqa_flags_json")
    if isinstance(raw_flags, (list, dict)):
        foqa_flags_json = json.dumps(raw_flags, ensure_ascii=False)
    else:
        foqa_flags_json = str(raw_flags) if raw_flags else None

    raw_details = entry.get("foqa_details_json")
    if isinstance(raw_details, (list, dict)):
        foqa_details_json = json.dumps(raw_details, ensure_ascii=False)
    else:
        foqa_details_json = str(raw_details) if raw_details else None

    row_params = (
        leg_uid,
        "dispatch_rotation",
        completed_utc_iso,
        completed_unix_ts,
        rotation_id,
        leg_index,
        was_surprise,
        diverted,
        dep_icao,
        dep_name,
        dep_country,
        dep_region,
        dep_cat,
        arr_icao,
        arr_name,
        arr_country,
        arr_region,
        arr_cat,
        round(float(entry.get("distance_nm") or 0.0), 1),
        str(entry.get("airline_icao") or "").strip().upper(),
        str(entry.get("airline_name") or "").strip(),
        str(entry.get("flight_number") or "").strip(),
        str(entry.get("callsign") or "").strip(),
        str(entry.get("aircraft_icao") or "").strip().upper(),
        str(entry.get("aircraft_title") or "").strip(),
        str(entry.get("registration") or "").strip().upper(),
        str(entry.get("time_mode") or "REAL").strip().upper(),
        str(entry.get("sim_date_str") or "").strip().upper(),
        str(entry.get("scheduled_std_hhmm") or "").strip(),
        str(entry.get("scheduled_sta_hhmm") or "").strip(),
        str(entry.get("actual_out_utc") or "").strip(),
        str(entry.get("actual_off_utc") or "").strip(),
        str(entry.get("actual_on_utc") or "").strip(),
        str(entry.get("actual_in_utc") or "").strip(),
        max(0, int(entry.get("scheduled_block_min") or 0)),
        max(0, int(entry.get("actual_block_min") or 0)),
        max(0, int(entry.get("airborne_min") or 0)),
        punct_delta,
        punct_status,
        planned_legs,
        rot_complete,
        rot_duty_score,
        rot_duty_grade,
        leg_score,
        leg_grade,
        airmanship_score,
        cabin_comfort_score,
        td_fpm,
        td_g,
        cl_m,
        tdz_pct,
        tdz_class,
        arr_delay_min,
        stab_1000,
        go_arounds,
        max_xwind,
        wx_bonus,
        wx_tags_str,
        foqa_flags_json,
        foqa_details_json,
    )

    inserted = False
    flight_id = None
    with _LOGBOOK_LOCK:
        conn = _connect(db_path)
        try:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO flights (
                    leg_uid, source, completed_utc_iso, completed_unix_ts,
                    rotation_id, leg_index, was_surprise_me, diverted,
                    dep_icao, dep_name, dep_country, dep_region, dep_category,
                    arr_icao, arr_name, arr_country, arr_region, arr_category,
                    distance_nm, airline_icao, airline_name, flight_number, callsign,
                    aircraft_icao, aircraft_title, registration,
                    time_mode, sim_date_str, scheduled_std_hhmm, scheduled_sta_hhmm,
                    actual_out_utc, actual_off_utc, actual_on_utc, actual_in_utc,
                    scheduled_block_min, actual_block_min, airborne_min,
                    punctuality_delta_min, punctuality_status,
                    planned_legs, rotation_complete, rotation_duty_score, rotation_duty_grade,
                    leg_score, leg_grade, airmanship_score, cabin_comfort_score,
                    touchdown_fpm, touchdown_g, centerline_m, tdz_pct, tdz_class,
                    arr_delay_min, stabilized_1000ft, go_arounds,
                    max_crosswind_kt, weather_bonus, weather_tags,
                    foqa_flags_json, foqa_details_json
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?,
                    ?, ?
                )
                """,
                row_params,
            )
            conn.commit()
            if cur.rowcount > 0:
                inserted = True
                flight_id = cur.lastrowid
        finally:
            conn.close()

    if inserted:
        invalidate_analytics_caches()

    if inserted and sync_visits:
        try:
            import dispatch_engine
            dispatch_engine.record_airport_visit([dep_icao, arr_icao], source="simconnect_oooi")
        except Exception as e:
            print(f"[LogbookDB] scenery_visits sync notice: {e}")

    return {
        "inserted": inserted,
        "id": flight_id,
        "leg_uid": leg_uid,
        "dep_icao": dep_icao,
        "arr_icao": arr_icao,
        "diverted": bool(diverted),
        "punctuality_status": punct_status,
    }


def mark_flight_resumed(
    flight_id: int,
    gap_sec: int = 0,
    landing_unobserved: bool = False,
    db_path: Optional[str] = None,
) -> bool:
    """Flags a leg that was picked up again after SceneryX was closed or MSFS restarted.

    A leg whose landing nobody watched (no touchdown rate) is kept out of the online ranking
    (``leaderboard_excluded``); it stays in the local logbook and counts locally.
    """
    with _LOGBOOK_LOCK:
        conn = _connect(db_path)
        try:
            cur = conn.execute(
                "UPDATE flights SET resumed = 1, resume_gap_sec = ?, landing_unobserved = ?, leaderboard_excluded = ? WHERE id = ?",
                (max(0, int(gap_sec or 0)), 1 if landing_unobserved else 0, 1 if landing_unobserved else 0, int(flight_id)),
            )
            conn.commit()
            changed = cur.rowcount > 0
        finally:
            conn.close()
    if changed:
        invalidate_analytics_caches()
    return changed


def list_flights(
    search: str = "",
    status_filter: str = "ALL",
    sort: str = "newest",
    limit: int = 500,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    where_clauses: List[str] = []
    params: List[Any] = []

    st_f = str(status_filter or "ALL").strip().upper()
    if st_f == "ON_TIME":
        where_clauses.append(
            "diverted = 0 AND ("
            "(COALESCE(arr_delay_min, punctuality_delta_min) IS NOT NULL AND COALESCE(arr_delay_min, punctuality_delta_min) <= 15) "
            "OR (COALESCE(arr_delay_min, punctuality_delta_min) IS NULL AND punctuality_status IN ('ON_TIME', 'EARLY'))"
            ")"
        )
    elif st_f in ("DELAY", "DELAYED"):
        where_clauses.append(
            "diverted = 0 AND ("
            "(COALESCE(arr_delay_min, punctuality_delta_min) IS NOT NULL AND COALESCE(arr_delay_min, punctuality_delta_min) > 15) "
            "OR (COALESCE(arr_delay_min, punctuality_delta_min) IS NULL AND punctuality_status = 'DELAY')"
            ")"
        )
    elif st_f == "EARLY":
        where_clauses.append(
            "diverted = 0 AND ("
            "(COALESCE(arr_delay_min, punctuality_delta_min) IS NOT NULL AND COALESCE(arr_delay_min, punctuality_delta_min) < -3) "
            "OR (COALESCE(arr_delay_min, punctuality_delta_min) IS NULL AND punctuality_status = 'EARLY')"
            ")"
        )
    elif st_f == "DIVERTED":
        where_clauses.append("(diverted = 1 OR punctuality_status = 'DIVERTED')")

    q = str(search or "").strip()
    if q:
        like_q = f"%{q}%"
        where_clauses.append(
            "("
            "dep_icao LIKE ? OR arr_icao LIKE ? OR dep_name LIKE ? OR arr_name LIKE ? OR "
            "airline_icao LIKE ? OR airline_name LIKE ? OR callsign LIKE ? OR "
            "aircraft_icao LIKE ? OR aircraft_title LIKE ? OR registration LIKE ?"
            ")"
        )
        params.extend([like_q] * 10)

    order_map = {
        "newest": "completed_unix_ts DESC, id DESC",
        "oldest": "completed_unix_ts ASC, id ASC",
        "longest": "actual_block_min DESC, completed_unix_ts DESC",
        "shortest": "actual_block_min ASC, completed_unix_ts DESC",
        "distance": "distance_nm DESC, completed_unix_ts DESC",
    }
    order_sql = order_map.get(str(sort or "newest").lower(), order_map["newest"])
    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
    lim = max(1, min(2000, int(limit or 500)))

    with _LOGBOOK_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                f"SELECT * FROM flights {where_sql} ORDER BY {order_sql} LIMIT ?",
                (*params, lim),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def get_logbook_kpis(db_path: Optional[str] = None) -> Dict[str, Any]:
    with _LOGBOOK_LOCK:
        conn = _connect(db_path)
        try:
            agg = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_flights,
                    COALESCE(SUM(actual_block_min), 0) AS total_block_min,
                    COALESCE(SUM(distance_nm), 0.0) AS total_distance_nm,
                    SUM(CASE WHEN diverted = 0 AND (
                        (COALESCE(arr_delay_min, punctuality_delta_min) IS NOT NULL AND COALESCE(arr_delay_min, punctuality_delta_min) <= 15)
                        OR (COALESCE(arr_delay_min, punctuality_delta_min) IS NULL AND punctuality_status IN ('ON_TIME', 'EARLY'))
                    ) THEN 1 ELSE 0 END) AS on_time_or_early,
                    SUM(CASE WHEN diverted = 0 THEN 1 ELSE 0 END) AS on_time_eligible,
                    COUNT(DISTINCT CASE WHEN airline_icao != '' THEN airline_icao END) AS unique_airlines,
                    AVG(CASE WHEN leg_score IS NOT NULL THEN leg_score END) AS avg_leg_score,
                    AVG(CASE WHEN cabin_comfort_score IS NOT NULL THEN cabin_comfort_score END) AS avg_cabin_comfort
                FROM flights
                """
            ).fetchone()
            ap_row = conn.execute(
                """
                SELECT COUNT(DISTINCT icao) AS unique_airports FROM (
                    SELECT dep_icao AS icao FROM flights WHERE dep_icao != ''
                    UNION
                    SELECT arr_icao AS icao FROM flights WHERE arr_icao != ''
                )
                """
            ).fetchone()
            ctry_row = conn.execute(
                """
                SELECT COUNT(DISTINCT ctry) AS unique_countries FROM (
                    SELECT UPPER(dep_country) AS ctry FROM flights WHERE dep_country != ''
                    UNION
                    SELECT UPPER(arr_country) AS ctry FROM flights WHERE arr_country != ''
                )
                """
            ).fetchone()
            rot_row = conn.execute(
                """
                SELECT SUM(CASE WHEN UPPER(duty_status) = 'COMPLETE' AND completed_legs >= planned_legs THEN 1 ELSE 0 END) AS complete_rotations
                FROM rotations_log
                WHERE planned_legs > 1
                """
            ).fetchone()

            total_fl = int(agg["total_flights"] or 0)
            total_blk_min = int(agg["total_block_min"] or 0)
            total_nm = round(float(agg["total_distance_nm"] or 0.0))
            ot_ok = int(agg["on_time_or_early"] or 0)
            ot_elig = int(agg["on_time_eligible"] or 0)
            ot_pct = round((ot_ok / ot_elig) * 100.0) if ot_elig > 0 else None
            uniq_ap = int(ap_row["unique_airports"] or 0) if ap_row else 0
            uniq_ctry = int(ctry_row["unique_countries"] or 0) if ctry_row else 0
            uniq_al = int(agg["unique_airlines"] or 0)
            avg_leg = round(float(agg["avg_leg_score"]), 1) if agg["avg_leg_score"] is not None else None
            avg_cab = round(float(agg["avg_cabin_comfort"]), 1) if agg["avg_cabin_comfort"] is not None else None
            comp_rots = int((rot_row["complete_rotations"] if rot_row else 0) or 0)
            return {
                "total_flights": total_fl,
                "total_block_min": total_blk_min,
                "total_block_hours": round(total_blk_min / 60.0, 1),
                "total_distance_nm": total_nm,
                "on_time_count": ot_ok,
                "on_time_eligible": ot_elig,
                "on_time_pct": ot_pct,
                "unique_airports": uniq_ap,
                "unique_countries": uniq_ctry,
                "unique_airlines": uniq_al,
                "complete_rotations": comp_rots,
                "avg_leg_score": avg_leg,
                "mean_leg_grade": _score_to_grade_local(avg_leg),
                "avg_cabin_comfort_pct": avg_cab,
            }
        finally:
            conn.close()


def get_recent_flights_for_weights(limit: int = 200, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Fast (<1 ms) projection ready for Mini-Batch 4 Weighted Surprise Me anti-repetition cooldowns."""
    lim = max(1, min(1000, int(limit or 200)))
    with _LOGBOOK_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                """
                SELECT
                    dep_icao, arr_icao, dep_country, arr_country,
                    dep_region, arr_region, airline_icao, aircraft_icao,
                    completed_unix_ts, was_surprise_me, diverted
                FROM flights
                ORDER BY completed_unix_ts DESC
                LIMIT ?
                """,
                (lim,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def get_flights_for_rotation(
    rotation_id: str,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Returns all logged flights belonging to a rotation_id ordered by leg_index ASC."""
    rid = str(rotation_id or "").strip()
    if not rid:
        return []
    with _LOGBOOK_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                """
                SELECT * FROM flights
                WHERE rotation_id = ?
                ORDER BY leg_index ASC, id ASC
                """,
                (rid,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def upsert_rotation_summary(
    summary: Dict[str, Any],
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Idempotently upserts a rotation summary in rotations_log and propagates
    rotation_complete / rotation_duty_score / rotation_duty_grade to matching flights.
    """
    if not isinstance(summary, dict):
        return {"ok": False, "reason": "invalid_payload"}
    rot_id = str(summary.get("rotation_id") or "").strip()
    if not rot_id:
        return {"ok": False, "reason": "missing_rotation_id"}

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    created_at = str(summary.get("created_at") or now_iso)
    duty_status = str(summary.get("duty_status") or "ACTIVE").strip().upper()
    completed_at = str(summary.get("completed_at") or (now_iso if duty_status in ("COMPLETE", "ENDED", "INCOMPLETE") else "")) or None
    planned = max(1, min(4, int(summary.get("planned_legs") or 1)))
    completed = max(0, int(summary.get("completed_legs") or 0))
    avg_leg = float(summary["avg_leg_score"]) if summary.get("avg_leg_score") is not None else None
    bonus = float(summary.get("completion_bonus") or 0.0)
    duty_score = float(summary["duty_score"]) if summary.get("duty_score") is not None else None
    duty_grade = str(summary.get("duty_grade") or "").strip()
    route_chain = str(summary.get("route_chain") or "").strip()
    airline_icao = str(summary.get("airline_icao") or "").strip().upper()
    aircraft_icao = str(summary.get("aircraft_icao") or "").strip().upper()
    aircraft_title = str(summary.get("aircraft_title") or "").strip()
    registration = str(summary.get("registration") or "").strip().upper()
    rot_complete_int = 1 if (duty_status == "COMPLETE" and completed >= planned) else 0

    with _LOGBOOK_LOCK:
        conn = _connect(db_path)
        try:
            conn.execute(
                """
                INSERT INTO rotations_log (
                    rotation_id, created_at, completed_at, planned_legs, completed_legs,
                    duty_status, avg_leg_score, completion_bonus, duty_score, duty_grade,
                    route_chain, airline_icao, aircraft_icao, aircraft_title, registration
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rotation_id) DO UPDATE SET
                    completed_at     = COALESCE(excluded.completed_at, rotations_log.completed_at),
                    planned_legs     = MAX(excluded.planned_legs, rotations_log.planned_legs),
                    completed_legs   = CASE
                        WHEN rotations_log.duty_status = 'COMPLETE' AND excluded.duty_status != 'COMPLETE'
                            THEN rotations_log.completed_legs
                        ELSE MAX(excluded.completed_legs, rotations_log.completed_legs)
                    END,
                    duty_status      = CASE
                        WHEN rotations_log.duty_status IN ('COMPLETE', 'ENDED') AND excluded.duty_status = 'ACTIVE'
                            THEN rotations_log.duty_status
                        ELSE excluded.duty_status
                    END,
                    avg_leg_score    = CASE
                        WHEN rotations_log.duty_status IN ('COMPLETE', 'ENDED') AND excluded.duty_status = 'ACTIVE'
                            THEN rotations_log.avg_leg_score
                        ELSE excluded.avg_leg_score
                    END,
                    completion_bonus = CASE
                        WHEN rotations_log.duty_status IN ('COMPLETE', 'ENDED') AND excluded.duty_status = 'ACTIVE'
                            THEN rotations_log.completion_bonus
                        ELSE excluded.completion_bonus
                    END,
                    duty_score       = CASE
                        WHEN rotations_log.duty_status IN ('COMPLETE', 'ENDED') AND excluded.duty_status = 'ACTIVE'
                            THEN rotations_log.duty_score
                        ELSE excluded.duty_score
                    END,
                    duty_grade       = CASE
                        WHEN rotations_log.duty_status IN ('COMPLETE', 'ENDED') AND excluded.duty_status = 'ACTIVE'
                            THEN rotations_log.duty_grade
                        ELSE excluded.duty_grade
                    END,
                    route_chain      = CASE WHEN excluded.route_chain != '' THEN excluded.route_chain ELSE rotations_log.route_chain END,
                    airline_icao     = CASE WHEN excluded.airline_icao != '' THEN excluded.airline_icao ELSE rotations_log.airline_icao END,
                    aircraft_icao    = CASE WHEN excluded.aircraft_icao != '' THEN excluded.aircraft_icao ELSE rotations_log.aircraft_icao END,
                    aircraft_title   = CASE WHEN excluded.aircraft_title != '' THEN excluded.aircraft_title ELSE rotations_log.aircraft_title END,
                    registration     = CASE WHEN excluded.registration != '' THEN excluded.registration ELSE rotations_log.registration END
                """,
                (
                    rot_id, created_at, completed_at, planned, completed,
                    duty_status, avg_leg, bonus, duty_score, duty_grade,
                    route_chain, airline_icao, aircraft_icao, aircraft_title, registration,
                ),
            )
            conn.execute(
                """
                UPDATE flights
                SET planned_legs = ?,
                    rotation_complete = ?,
                    rotation_duty_score = ?,
                    rotation_duty_grade = ?
                WHERE rotation_id = ?
                """,
                (planned, rot_complete_int, duty_score, duty_grade or None, rot_id),
            )
            conn.commit()
            invalidate_analytics_caches()
            return {"ok": True, "rotation_id": rot_id, "duty_status": duty_status, "duty_score": duty_score, "duty_grade": duty_grade}
        finally:
            conn.close()


def finalize_incomplete_rotation(
    rotation_id: str,
    planned_legs: int,
    route_chain: str = "",
    airline_icao: str = "",
    aircraft_icao: str = "",
    aircraft_title: str = "",
    registration: str = "",
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Finalizes an early-cancelled multi-leg rotation (0 < completed < planned) as ENDED
    with prorated duty score and grade capped at B, while preserving 100% of completed legs'
    FOQA scores and earned career points in PILOT HUB (never counted as a completed rotation).
    """
    rot_id = str(rotation_id or "").strip()
    planned = max(1, min(4, int(planned_legs or 1)))
    if not rot_id or planned <= 1:
        return {"finalized": False, "reason": "not_multi_leg"}

    with _LOGBOOK_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                "SELECT leg_index, leg_score, leg_grade, cabin_comfort_score, dep_icao, arr_icao, airline_icao, aircraft_icao, aircraft_title, registration FROM flights WHERE rotation_id = ? ORDER BY leg_index ASC",
                (rot_id,),
            ).fetchall()
            completed_rows = [dict(r) for r in rows]
        finally:
            conn.close()

    completed = len(completed_rows)
    if completed <= 0 or completed >= planned:
        return {"finalized": False, "reason": "no_incomplete_legs", "completed_legs": completed}

    try:
        import foqa_scoring
        duty = foqa_scoring.evaluate_rotation_duty(
            completed_rows,
            planned_legs_count=planned,
            is_finalized_incomplete=True,
        )
    except Exception:
        duty = {
            "planned_legs": planned,
            "completed_legs": completed,
            "duty_status": "ENDED",
            "avg_leg_score": None,
            "completion_bonus": 0.0,
            "duty_score": None,
            "duty_grade": "",
        }

    first = completed_rows[0]
    if not route_chain:
        chain_icaos = [first.get("dep_icao") or ""] + [r.get("arr_icao") or "" for r in completed_rows]
        route_chain = " -> ".join(c for c in chain_icaos if c)

    res = upsert_rotation_summary(
        {
            "rotation_id": rot_id,
            "planned_legs": planned,
            "completed_legs": completed,
            "duty_status": "ENDED",
            "avg_leg_score": duty.get("avg_leg_score"),
            "completion_bonus": 0.0,
            "duty_score": duty.get("duty_score"),
            "duty_grade": duty.get("duty_grade") or "",
            "route_chain": route_chain,
            "airline_icao": airline_icao or first.get("airline_icao") or "",
            "aircraft_icao": aircraft_icao or first.get("aircraft_icao") or "",
            "aircraft_title": aircraft_title or first.get("aircraft_title") or "",
            "registration": registration or first.get("registration") or "",
        },
        db_path=db_path,
    )
    return {"finalized": bool(res.get("ok")), **duty, "duty_status": "ENDED"}


def list_rotations(limit: int = 300, db_path: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """Returns rotations_log summary records keyed by rotation_id."""
    lim = max(1, min(2000, int(limit or 300)))
    with _LOGBOOK_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM rotations_log ORDER BY created_at DESC LIMIT ?",
                (lim,),
            ).fetchall()
            return {str(r["rotation_id"]): dict(r) for r in rows if r["rotation_id"]}
        finally:
            conn.close()


def _aircraft_family_label(icao: str, title: str = "") -> str:
    c = str(icao or "").strip().upper()
    t = str(title or "").strip().upper()
    if c.startswith(("A31", "A32", "A20", "A21")) or any(k in t for k in ("A318", "A319", "A320", "A321")):
        return "A320 Family"
    if c.startswith("A35") or "A350" in t:
        return "A350 Family"
    if c.startswith("A33") or "A330" in t:
        return "A330 Family"
    if c.startswith("A38") or "A380" in t:
        return "A380"
    if c.startswith(("B73", "B37", "B38", "B39")) or "737" in t:
        return "B737 Family"
    if c.startswith("B77") or "777" in t:
        return "B777 Family"
    if c.startswith("B78") or "787" in t:
        return "B787 Family"
    if c.startswith("B74") or "747" in t:
        return "B747 Family"
    if c.startswith(("CRJ", "E17", "E19", "E75", "E90", "BCS", "A22", "F70", "F10", "RJ", "B46")):
        return "Regional Jet"
    if c.startswith(("AT4", "AT7", "DH8", "DHC", "SF3", "PC12", "TBM", "C208")) or any(k in t for k in ("ATR", "DASH", "Q400", "TBM")):
        return "Turboprop"
    return c or "Other"


def _score_to_grade_local(score: Optional[float]) -> str:
    if score is None:
        return ""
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


def get_pilot_hub_analytics(
    period: str = "ALL",
    db_path: Optional[str] = None,
    installed_airports_override: Optional[List[Dict[str, Any]]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Fast read-only aggregation for Pilot Hub Analytics & World Footprint (Mini-Batch 12E).
    Joins logbook.db (flights + rotations_log) with installed scenery library metadata.
    100% safe on 0 flights or pre-12D legacy rows (zero ZeroDivisionError / NaN).
    """
    p_norm = str(period or "ALL").strip().upper()
    if p_norm not in ("ALL", "30D", "90D", "YTD"):
        p_norm = "ALL"

    ref_dt = now_utc if isinstance(now_utc, datetime) else datetime.now(timezone.utc)
    if ref_dt.tzinfo is None:
        ref_dt = ref_dt.replace(tzinfo=timezone.utc)
    now_ts = int(ref_dt.timestamp())

    min_ts = 0
    if p_norm == "30D":
        min_ts = now_ts - 30 * 86400
    elif p_norm == "90D":
        min_ts = now_ts - 90 * 86400
    elif p_norm == "YTD":
        min_ts = int(datetime(ref_dt.year, 1, 1, tzinfo=timezone.utc).timestamp())

    with _LOGBOOK_LOCK:
        conn = _connect(db_path)
        try:
            if min_ts > 0:
                f_rows = [
                    dict(r) for r in conn.execute(
                        "SELECT * FROM flights WHERE completed_unix_ts >= ? ORDER BY completed_unix_ts DESC, id DESC",
                        (min_ts,),
                    ).fetchall()
                ]
            else:
                f_rows = [
                    dict(r) for r in conn.execute(
                        "SELECT * FROM flights ORDER BY completed_unix_ts DESC, id DESC"
                    ).fetchall()
                ]
            r_rows = [
                dict(r) for r in conn.execute(
                    "SELECT * FROM rotations_log ORDER BY created_at DESC"
                ).fetchall()
            ]
        finally:
            conn.close()

    rot_ids_in_period = {str(f.get("rotation_id") or "") for f in f_rows if f.get("rotation_id")}
    period_rots = [r for r in r_rows if p_norm == "ALL" or str(r.get("rotation_id") or "") in rot_ids_in_period]

    total_flights = len(f_rows)
    total_block_min = sum(max(0, int(f.get("actual_block_min") or f.get("airborne_min") or 0)) for f in f_rows)
    total_block_hours = round(total_block_min / 60.0, 1)
    total_distance_nm = round(sum(max(0.0, float(f.get("distance_nm") or 0.0)) for f in f_rows))

    # Multi-leg & total rotation stats (15S: ENDED/INCOMPLETE partial rotations NEVER count as completed)
    completed_rots = sum(
        1 for r in period_rots
        if str(r.get("duty_status") or "").upper() == "COMPLETE"
        and int(r.get("completed_legs") or 0) >= int(r.get("planned_legs") or 1)
    )
    incomplete_rots = sum(1 for r in period_rots if str(r.get("duty_status") or "").upper() in ("ENDED", "INCOMPLETE"))
    multi_rots_done = sum(
        1 for r in period_rots
        if int(r.get("planned_legs") or 1) > 1
        and str(r.get("duty_status") or "").upper() == "COMPLETE"
        and int(r.get("completed_legs") or 0) >= int(r.get("planned_legs") or 1)
    )
    multi_rots_inc = sum(
        1 for r in period_rots
        if int(r.get("planned_legs") or 1) > 1
        and str(r.get("duty_status") or "").upper() in ("ENDED", "INCOMPLETE")
    )
    denom_duty = (multi_rots_done + multi_rots_inc) if (multi_rots_done + multi_rots_inc) > 0 else (completed_rots + incomplete_rots)
    duty_comp_rate = round(( (multi_rots_done if (multi_rots_done + multi_rots_inc) > 0 else completed_rots) / float(denom_duty) ) * 100.0, 1) if denom_duty > 0 else None

    # FOQA averages (gracefully ignoring NULL legacy rows!)
    foqa_scores = [float(f["leg_score"]) for f in f_rows if f.get("leg_score") is not None]
    avg_leg_score = round(sum(foqa_scores) / len(foqa_scores), 1) if foqa_scores else None
    duty_scores = [float(r["duty_score"]) for r in period_rots if r.get("duty_score") is not None]
    avg_duty_score = round(sum(duty_scores) / len(duty_scores), 1) if duty_scores else avg_leg_score
    mean_duty_grade = _score_to_grade_local(avg_duty_score)

    cabin_scores = [float(f["cabin_comfort_score"]) for f in f_rows if f.get("cabin_comfort_score") is not None]
    avg_cabin_pct = round(sum(cabin_scores) / len(cabin_scores), 1) if cabin_scores else None

    # Grade distribution
    grade_dist = {"S": 0, "A": 0, "B": 0, "C": 0, "D": 0}
    for f in f_rows:
        g = str(f.get("leg_grade") or "").strip().upper()
        if g in grade_dist:
            grade_dist[g] += 1

    # OTP breakdown (standard: <= +15m = On-Time / Early)
    early_cnt = 0
    ontime_cnt = 0
    delayed_cnt = 0
    diverted_cnt = 0
    for f in f_rows:
        st_u = str(f.get("punctuality_status") or "ON_TIME").strip().upper()
        if f.get("diverted") or st_u == "DIVERTED":
            diverted_cnt += 1
            continue
        dm = f.get("arr_delay_min") if f.get("arr_delay_min") is not None else f.get("punctuality_delta_min")
        if dm is not None:
            dm_f = float(dm)
            if dm_f < -3.0:
                early_cnt += 1
            elif dm_f <= 15.0:
                ontime_cnt += 1
            else:
                delayed_cnt += 1
        else:
            if st_u == "EARLY":
                early_cnt += 1
            elif st_u == "DELAY":
                delayed_cnt += 1
            else:
                ontime_cnt += 1
    otp_elig = early_cnt + ontime_cnt + delayed_cnt
    otp_rate_pct = round(((early_cnt + ontime_cnt) / float(otp_elig)) * 100.0) if otp_elig > 0 else None

    # Touchdown histogram & personal records
    td_buckets = [
        {"label": "<100", "min": 0, "max": 100, "count": 0},
        {"label": "100-180", "min": 100, "max": 180, "count": 0},
        {"label": "180-250", "min": 180, "max": 250, "count": 0},
        {"label": "250-350", "min": 250, "max": 350, "count": 0},
        {"label": ">350", "min": 350, "max": 9999, "count": 0},
    ]
    td_fpms: List[float] = []
    cl_vals: List[float] = []
    best_kiss_valid = None
    best_kiss_fallback = None
    best_centerline_rec = None
    stabilized_yes = 0
    stabilized_total = 0
    max_xwind_rec = None
    longest_fl = None
    shortest_fl = None

    airlines_map: Dict[str, Dict[str, Any]] = {}
    families_map: Dict[str, Dict[str, Any]] = {}
    variants_map: Dict[str, Dict[str, Any]] = {}
    regs_map: Dict[str, Dict[str, Any]] = {}
    routes_map: Dict[str, Dict[str, Any]] = {}

    # Prepare last 12 months timeline keys (YYYY-MM)
    month_keys: List[str] = []
    cur_y, cur_m = ref_dt.year, ref_dt.month
    for offset in range(11, -1, -1):
        m_idx = (cur_y * 12 + (cur_m - 1)) - offset
        yy, mm = m_idx // 12, (m_idx % 12) + 1
        month_keys.append(f"{yy:04d}-{mm:02d}")
    month_abbr = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
    monthly_map: Dict[str, Dict[str, Any]] = {
        mk: {
            "month_ym": mk,
            "label": month_abbr[int(mk[5:7]) - 1],
            "flights": 0,
            "block_min": 0,
            "scores": [],
        }
        for mk in month_keys
    }

    # Pre-index installed sceneries + airport meta
    installed_recs = _load_installed_scenery_records(installed_override=installed_airports_override)
    installed_by_icao = {r["icao"]: r for r in installed_recs}
    visited_ap_map: Dict[str, Dict[str, Any]] = {}
    visited_countries_map: Dict[str, Dict[str, Any]] = {}
    flown_segments_map: Dict[str, Dict[str, Any]] = {}

    def _resolve_ap_coords(ic: str, fallback_name: str = "", fallback_country: str = "", fallback_cat: str = "") -> Dict[str, Any]:
        inst = installed_by_icao.get(ic)
        meta = enrich_airport_meta(ic)
        lat = inst["lat"] if (inst and inst.get("lat") is not None) else meta.get("lat")
        lon = inst["lon"] if (inst and inst.get("lon") is not None) else meta.get("lon")
        return {
            "icao": ic,
            "name": (inst["name"] if inst and inst.get("name") else (meta.get("name") or fallback_name or ic)),
            "country": (inst["country"] if inst and inst.get("country") else (meta.get("country") or fallback_country or "")).upper(),
            "region": meta.get("region") or country_to_region(fallback_country),
            "category": (inst["category"] if inst else (fallback_cat or meta.get("category") or "DEFAULT")).upper(),
            "vendor": inst["vendor"] if inst else "",
            "lat": float(lat) if lat is not None else None,
            "lon": float(lon) if lon is not None else None,
        }

    for f in f_rows:
        blk = max(0, int(f.get("actual_block_min") or f.get("airborne_min") or 0))
        dist = max(0.0, float(f.get("distance_nm") or 0.0))
        l_sc = float(f["leg_score"]) if f.get("leg_score") is not None else None
        iso = str(f.get("completed_utc_iso") or "")
        date_short = iso[:10] if len(iso) >= 10 else str(f.get("sim_date_str") or "")
        dep_ic = str(f.get("dep_icao") or "").strip().upper()
        arr_ic = str(f.get("arr_icao") or "").strip().upper()
        al_ic = str(f.get("airline_icao") or "").strip().upper()
        al_nm = str(f.get("airline_name") or al_ic or "Charter").strip()
        ac_ic = str(f.get("aircraft_icao") or "").strip().upper() or "UNK"
        ac_ti = str(f.get("aircraft_title") or ac_ic).strip()
        reg = str(f.get("registration") or "").strip().upper()

        # Longest & shortest leg
        if dist > 0:
            fl_brief = {
                "dep_icao": dep_ic, "arr_icao": arr_ic,
                "distance_nm": round(dist), "block_hours": round(blk / 60.0, 1),
                "actual_block_min": blk, "aircraft_icao": ac_ic, "date": date_short,
            }
            if longest_fl is None or dist > longest_fl["distance_nm"]:
                longest_fl = fl_brief
            if shortest_fl is None or dist < shortest_fl["distance_nm"]:
                shortest_fl = fl_brief

        # Touchdown metrics & records (strict smallest abs(fpm) among valid 25..800 fpm touchdowns, excluding short/long landings)
        if f.get("touchdown_fpm") is not None:
            fpm_v = float(f["touchdown_fpm"])
            afpm = abs(fpm_v)
            if afpm >= 5.0:
                td_fpms.append(fpm_v)
                for b in td_buckets:
                    if b["min"] <= afpm < b["max"]:
                        b["count"] += 1
                        break
                td_rec = {"fpm": round(fpm_v), "arr_icao": arr_ic, "aircraft_icao": ac_ic, "date": date_short}
                tdz_u = str(f.get("tdz_class") or "").strip().upper()
                if 25.0 <= afpm <= 800.0:
                    if tdz_u not in ("SHORT_LANDING", "LONG_LANDING"):
                        if best_kiss_valid is None or afpm < abs(best_kiss_valid["fpm"]):
                            best_kiss_valid = td_rec
                    if best_kiss_fallback is None or afpm < abs(best_kiss_fallback["fpm"]):
                        best_kiss_fallback = td_rec

        if f.get("centerline_m") is not None:
            cl_v = abs(float(f["centerline_m"]))
            cl_vals.append(cl_v)
            if best_centerline_rec is None or cl_v < best_centerline_rec["m"]:
                best_centerline_rec = {"m": round(cl_v, 1), "arr_icao": arr_ic, "aircraft_icao": ac_ic, "date": date_short}

        if f.get("stabilized_1000ft") is not None:
            stabilized_total += 1
            if int(f["stabilized_1000ft"]) == 1:
                stabilized_yes += 1

        if f.get("max_crosswind_kt") is not None and not f.get("diverted"):
            xw = float(f["max_crosswind_kt"])
            if xw > 0.0 and (max_xwind_rec is None or xw > max_xwind_rec["kt"]):
                max_xwind_rec = {"kt": round(xw, 1), "arr_icao": arr_ic, "aircraft_icao": ac_ic, "date": date_short}

        # Airlines tally
        al_key = al_ic or al_nm.upper()
        al_ent = airlines_map.setdefault(al_key, {"airline_icao": al_ic, "airline_name": al_nm, "flights": 0, "block_min": 0, "distance_nm": 0.0, "scores": []})
        al_ent["flights"] += 1
        al_ent["block_min"] += blk
        al_ent["distance_nm"] += dist
        if l_sc is not None:
            al_ent["scores"].append(l_sc)

        # Aircraft family & variant tally
        fam = _aircraft_family_label(ac_ic, ac_ti)
        fm_ent = families_map.setdefault(fam, {"family": fam, "flights": 0, "block_min": 0, "scores": []})
        fm_ent["flights"] += 1
        fm_ent["block_min"] += blk
        if l_sc is not None:
            fm_ent["scores"].append(l_sc)

        vr_ent = variants_map.setdefault(ac_ic, {"aircraft_icao": ac_ic, "aircraft_title": ac_ti, "flights": 0, "block_min": 0, "scores": []})
        vr_ent["flights"] += 1
        vr_ent["block_min"] += blk
        if l_sc is not None:
            vr_ent["scores"].append(l_sc)

        if reg:
            rg_ent = regs_map.setdefault(reg, {"registration": reg, "aircraft_icao": ac_ic, "airline_icao": al_ic, "flights": 0, "block_min": 0, "scores": []})
            rg_ent["flights"] += 1
            rg_ent["block_min"] += blk
            if l_sc is not None:
                rg_ent["scores"].append(l_sc)

        # Top city pairs
        if dep_ic and arr_ic:
            rt_key = f"{dep_ic}->{arr_ic}"
            rt_ent = routes_map.setdefault(rt_key, {"dep_icao": dep_ic, "arr_icao": arr_ic, "pair_label": f"{dep_ic} -> {arr_ic}", "flights": 0, "distance_nm": round(dist), "scores": []})
            rt_ent["flights"] += 1
            if l_sc is not None:
                rt_ent["scores"].append(l_sc)

        # Monthly activity
        ym = iso[:7] if len(iso) >= 7 else ""
        if ym in monthly_map:
            monthly_map[ym]["flights"] += 1
            monthly_map[ym]["block_min"] += blk
            if l_sc is not None:
                monthly_map[ym]["scores"].append(l_sc)

        # Visited airports & countries
        dep_info = _resolve_ap_coords(dep_ic, f.get("dep_name", ""), f.get("dep_country", ""), f.get("dep_category", "")) if dep_ic else None
        arr_info = _resolve_ap_coords(arr_ic, f.get("arr_name", ""), f.get("arr_country", ""), f.get("arr_category", "")) if arr_ic else None
        for info in (dep_info, arr_info):
            if not info:
                continue
            ic = info["icao"]
            vap = visited_ap_map.get(ic)
            if vap is None:
                vap = dict(info)
                vap["visits"] = 0
                visited_ap_map[ic] = vap
            vap["visits"] += 1
            co = info.get("country") or ""
            if co:
                vc = visited_countries_map.setdefault(co, {"country": co, "visits": 0, "airports": set()})
                vc["visits"] += 1
                vc["airports"].add(ic)

        # Deduplicated undirected great-circle route segments for 2D Map & 3D Globe
        if dep_info and arr_info and dep_info["lat"] is not None and dep_info["lon"] is not None and arr_info["lat"] is not None and arr_info["lon"] is not None:
            a_ic, b_ic = (dep_ic, arr_ic) if dep_ic <= arr_ic else (arr_ic, dep_ic)
            a_info, b_info = (dep_info, arr_info) if dep_ic <= arr_ic else (arr_info, dep_info)
            seg_key = f"{a_ic}__{b_ic}"
            seg = flown_segments_map.get(seg_key)
            if seg is None:
                seg = {
                    "dep_icao": a_ic, "arr_icao": b_ic,
                    "dep_lat": a_info["lat"], "dep_lon": a_info["lon"],
                    "arr_lat": b_info["lat"], "arr_lon": b_info["lon"],
                    "count": 0, "last_flown_at": iso, "scores": [], "last_airline_icao": al_ic,
                }
                flown_segments_map[seg_key] = seg
            seg["count"] += 1
            if iso > seg["last_flown_at"]:
                seg["last_flown_at"] = iso
                seg["last_airline_icao"] = al_ic
            if l_sc is not None:
                seg["scores"].append(l_sc)

    def _finalize_breakdown(d_map, extra_fn=None):
        out = []
        for v in d_map.values():
            sc_l = v.pop("scores", [])
            item = dict(v)
            item["block_hours"] = round(item.get("block_min", 0) / 60.0, 1)
            item["share_pct"] = round((item["flights"] / float(total_flights)) * 100.0, 1) if total_flights > 0 else 0.0
            item["avg_score"] = round(sum(sc_l) / len(sc_l), 1) if sc_l else None
            if extra_fn:
                extra_fn(item)
            out.append(item)
        out.sort(key=lambda x: (-x["flights"], -x.get("block_min", 0)))
        return out

    airlines_list = _finalize_breakdown(airlines_map, lambda x: x.__setitem__("distance_nm", round(x.get("distance_nm", 0.0))))
    families_list = _finalize_breakdown(families_map)
    variants_list = _finalize_breakdown(variants_map)
    regs_list = _finalize_breakdown(regs_map)[:12]
    routes_list = _finalize_breakdown(routes_map)[:10]

    monthly_list = []
    for mk in month_keys:
        mv = monthly_map[mk]
        sc_l = mv["scores"]
        monthly_list.append({
            "month_ym": mk,
            "label": mv["label"],
            "flights": mv["flights"],
            "block_hours": round(mv["block_min"] / 60.0, 1),
            "avg_leg_score": round(sum(sc_l) / len(sc_l), 1) if sc_l else None,
        })

    # Scenery Library ROI (Payware & Freeware utilization)
    visited_set = set(visited_ap_map.keys())
    all_payware = [r for r in installed_recs if r["category"] == "PAYWARE"]
    all_freeware = [r for r in installed_recs if r["category"] == "FREEWARE"]

    visited_payware = []
    unexplored_payware = []
    for r in all_payware:
        if r["icao"] in visited_set:
            visited_payware.append({
                "icao": r["icao"], "name": r["name"], "country": r["country"],
                "vendor": r["vendor"], "visits": visited_ap_map[r["icao"]]["visits"],
            })
        else:
            unexplored_payware.append({
                "icao": r["icao"], "name": r["name"], "country": r["country"],
                "vendor": r["vendor"], "lat": r["lat"], "lon": r["lon"], "type": r["type"],
            })
    visited_payware.sort(key=lambda x: (-x["visits"], x["icao"]))
    # Prefer large/medium airports first among unexplored Payware gems
    type_rank = {"large_airport": 0, "medium_airport": 1, "small_airport": 2}
    unexplored_payware.sort(key=lambda x: (type_rank.get(x.get("type", ""), 3), x["icao"]))

    fw_visited_cnt = sum(1 for r in all_freeware if r["icao"] in visited_set)
    pw_total = len(all_payware)
    fw_total = len(all_freeware)
    pw_vis = len(visited_payware)

    visited_airports_list = sorted(visited_ap_map.values(), key=lambda x: (-x["visits"], x["icao"]))
    visited_countries_list = sorted(
        [{"country": v["country"], "visits": v["visits"], "unique_airports": len(v["airports"])} for v in visited_countries_map.values()],
        key=lambda x: (-x["visits"], x["country"]),
    )

    flown_routes_geo = []
    for seg in flown_segments_map.values():
        sc_l = seg.pop("scores", [])
        avg_sc = round(sum(sc_l) / len(sc_l), 1) if sc_l else None
        seg["avg_score"] = avg_sc
        seg["avg_grade"] = _score_to_grade_local(avg_sc) if avg_sc is not None else ""
        flown_routes_geo.append(seg)
    flown_routes_geo.sort(key=lambda x: (-x["count"], x["dep_icao"]))

    return {
        "status": "ok",
        "period": p_norm,
        "summary": {
            "total_flights": total_flights,
            "total_rotations": len(period_rots),
            "completed_rotations": completed_rots,
            "incomplete_rotations": incomplete_rots,
            "duty_completion_rate_pct": duty_comp_rate,
            "total_block_min": total_block_min,
            "total_block_hours": total_block_hours,
            "total_distance_nm": total_distance_nm,
            "avg_leg_score": avg_leg_score,
            "avg_duty_score": avg_duty_score,
            "mean_duty_grade": mean_duty_grade,
            "otp_rate_pct": otp_rate_pct,
            "avg_cabin_comfort_pct": avg_cabin_pct,
        },
        "airlines": airlines_list,
        "aircraft_families": families_list,
        "aircraft_variants": variants_list,
        "top_registrations": regs_list,
        "top_routes": routes_list,
        "monthly_activity": monthly_list,
        "grade_distribution": grade_dist,
        "otp_breakdown": {
            "early_count": early_cnt,
            "on_time_count": ontime_cnt,
            "delayed_count": delayed_cnt,
            "diverted_count": diverted_cnt,
            "otp_rate_pct": otp_rate_pct,
        },
        "touchdown_histogram": td_buckets,
        "records": {
            "best_kiss_fpm": best_kiss_valid or best_kiss_fallback,
            "avg_touchdown_fpm": round(sum(td_fpms) / len(td_fpms), 1) if td_fpms else None,
            "avg_centerline_m": round(sum(cl_vals) / len(cl_vals), 2) if cl_vals else None,
            "best_centerline_m": best_centerline_rec,
            "stabilized_pct": round((stabilized_yes / float(stabilized_total)) * 100.0) if stabilized_total > 0 else None,
            "stabilized_count": stabilized_yes,
            "stabilized_total": stabilized_total,
            "max_crosswind_landed_kt": max_xwind_rec,
            "longest_flight": longest_fl,
            "shortest_flight": shortest_fl,
        },
        "footprint": {
            "unique_airports_count": len(visited_airports_list),
            "unique_countries_count": len(visited_countries_list),
            "visited_airports": visited_airports_list,
            "visited_countries": visited_countries_list,
            "payware_visited_count": pw_vis,
            "payware_total_count": pw_total,
            "payware_visited_pct": round((pw_vis / float(pw_total)) * 100.0, 1) if pw_total > 0 else 0.0,
            "freeware_visited_count": fw_visited_cnt,
            "freeware_total_count": fw_total,
            "freeware_visited_pct": round((fw_visited_cnt / float(fw_total)) * 100.0, 1) if fw_total > 0 else 0.0,
            "visited_payware": visited_payware,
            "unexplored_payware": unexplored_payware,
            "flown_routes_geo": flown_routes_geo,
        },
    }


def delete_flight(flight_id: int, db_path: Optional[str] = None) -> bool:
    try:
        fid = int(flight_id)
    except Exception:
        return False
    with _LOGBOOK_LOCK:
        conn = _connect(db_path)
        try:
            row = conn.execute("SELECT rotation_id FROM flights WHERE id = ?", (fid,)).fetchone()
            rot_id = str(row["rotation_id"] or "") if row else ""
            cur = conn.execute("DELETE FROM flights WHERE id = ?", (fid,))
            if cur.rowcount > 0 and rot_id:
                rem = conn.execute("SELECT COUNT(*) FROM flights WHERE rotation_id = ?", (rot_id,)).fetchone()[0]
                if int(rem or 0) == 0:
                    conn.execute("DELETE FROM rotations_log WHERE rotation_id = ?", (rot_id,))
            conn.commit()
            if cur.rowcount > 0:
                invalidate_analytics_caches()
            return cur.rowcount > 0
        finally:
            conn.close()


def cleanup_false_positive_tail_strikes(
    db_path: Optional[str] = None,
    create_backup_tag: Optional[str] = "bak_201_ts",
) -> Dict[str, Any]:
    """
    v2.0.1 Idempotent Retroactive Logbook Cleanup Migration:
    Re-evaluates pre-v2.0.1 flights that flagged TAIL_STRIKE or WINGTIP_POD_SCRAPE under
    the legacy hardcoded 9.5 deg / <15 ft RA / 8.0 deg bank thresholds against calibrated
    airframe-specific clearance limits (foqa_capture.get_aircraft_clearance_limits).
    Erases false-positive alerts & regenerates clean FOQA debrief narratives while preserving
    genuine structural strikes, scores, grades, and Career Points 100% untouched.
    """
    target_db = db_path or get_default_logbook_path()
    if not os.path.isfile(target_db):
        return {
            "status": "missing_db",
            "db_path": target_db,
            "scanned": 0,
            "updated": 0,
            "cleared_tail_strikes": 0,
            "cleared_wingtip_scrapes": 0,
            "kept_real_tail_strikes": 0,
            "cleaned_flight_ids": [],
            "backup_path": None,
        }

    import foqa_scoring

    with _LOGBOOK_LOCK:
        conn = _connect(target_db)
        backup_path = None
        scanned = 0
        updated = 0
        cleared_ts = 0
        cleared_ws = 0
        kept_real_ts = 0
        cleaned_ids: List[int] = []
        try:
            rows = conn.execute(
                """
                SELECT * FROM flights
                WHERE foqa_details_json IS NOT NULL
                  AND (
                    foqa_details_json LIKE '%TAIL_STRIKE%'
                    OR foqa_details_json LIKE '%tail_strike%'
                    OR foqa_details_json LIKE '%WINGTIP_POD_SCRAPE%'
                    OR foqa_details_json LIKE '%wingtip_scrape%'
                  )
                ORDER BY id ASC
                """
            ).fetchall()

            for r in rows:
                row_d = dict(r)
                raw_det = row_d.get("foqa_details_json")
                if not isinstance(raw_det, str) or not raw_det.strip():
                    continue
                try:
                    det = json.loads(raw_det)
                except Exception:
                    continue
                if not isinstance(det, dict):
                    continue
                if det.get("tail_strike_calibration_v2") is True:
                    continue

                scanned += 1
                old_incs = det.get("incidents")
                if not isinstance(old_incs, list):
                    old_deb = det.get("foqa_debrief") if isinstance(det.get("foqa_debrief"), dict) else {}
                    old_incs = old_deb.get("incidents") if isinstance(old_deb.get("incidents"), list) else []

                had_tail = bool(det.get("tail_strike_detected")) or any(
                    isinstance(i, dict) and i.get("code") == "TAIL_STRIKE" for i in old_incs
                )
                had_wing = bool(det.get("wingtip_scrape_detected")) or any(
                    isinstance(i, dict) and i.get("code") == "WINGTIP_POD_SCRAPE" for i in old_incs
                )

                # Merge DB row metadata (aircraft_icao, aircraft_title, arr_icao, scores, etc.) with foqa_details
                eval_payload = {**row_d, "foqa_details": det}
                new_debrief = foqa_scoring.generate_foqa_debrief(eval_payload)
                new_incs = list(new_debrief.get("incidents") or [])
                ts_inc = next((i for i in new_incs if isinstance(i, dict) and i.get("code") == "TAIL_STRIKE"), None)
                ws_inc = next((i for i in new_incs if isinstance(i, dict) and i.get("code") == "WINGTIP_POD_SCRAPE"), None)
                has_tail = ts_inc is not None
                has_wing = ws_inc is not None

                # Create one-time safety backup strictly before first mutation
                if backup_path is None and create_backup_tag:
                    cand_bak = f"{target_db}.{str(create_backup_tag).lstrip('.')}"
                    if not os.path.exists(cand_bak):
                        try:
                            shutil.copy2(target_db, cand_bak)
                        except Exception as _sx_err:
                            sx_log.swallowed("logbook_db.cleanup_false_positive_tail_strikes", _sx_err)
                    backup_path = cand_bak

                det["incidents"] = new_incs
                det["foqa_debrief"] = new_debrief
                det["tail_strike_detected"] = has_tail
                det["tail_strike_phase"] = str(ts_inc.get("phase") or "") if ts_inc else ""
                det["tail_strike_pitch_deg"] = ts_inc.get("pitch_deg") if ts_inc else None
                det["tail_strike_limit_deg"] = ts_inc.get("limit_deg") if ts_inc else None
                det["wingtip_scrape_detected"] = has_wing
                det["wingtip_limit_deg"] = ws_inc.get("limit_deg") if ws_inc else None
                det["tail_strike_calibration_v2"] = True

                # Also strip any stale flag/tag labels if incident was a false positive
                def _strip_tokens(arr: Any, bad_tokens: Tuple[str, ...]) -> Any:
                    if not isinstance(arr, list):
                        return arr
                    return [x for x in arr if str(x or "").strip().upper() not in bad_tokens]

                raw_flags = row_d.get("foqa_flags_json")
                new_flags_json = raw_flags
                if had_tail and not has_tail:
                    cleared_ts += 1
                    cleaned_ids.append(int(row_d["id"]))
                    det["flags"] = _strip_tokens(det.get("flags"), ("TAIL STRIKE", "TAIL_STRIKE"))
                    det["notable_tags"] = _strip_tokens(det.get("notable_tags"), ("TAIL STRIKE", "TAIL_STRIKE"))
                elif has_tail:
                    kept_real_ts += 1

                if had_wing and not has_wing:
                    cleared_ws += 1
                    if int(row_d["id"]) not in cleaned_ids:
                        cleaned_ids.append(int(row_d["id"]))
                    det["flags"] = _strip_tokens(det.get("flags"), ("WINGTIP / POD SCRAPE", "WINGTIP_POD_SCRAPE"))
                    det["notable_tags"] = _strip_tokens(det.get("notable_tags"), ("WINGTIP / POD SCRAPE", "WINGTIP_POD_SCRAPE"))

                if isinstance(raw_flags, str) and raw_flags.strip():
                    try:
                        fl_parsed = json.loads(raw_flags)
                        if isinstance(fl_parsed, list):
                            fl_clean = fl_parsed
                            if had_tail and not has_tail:
                                fl_clean = _strip_tokens(fl_clean, ("TAIL STRIKE", "TAIL_STRIKE"))
                            if had_wing and not has_wing:
                                fl_clean = _strip_tokens(fl_clean, ("WINGTIP / POD SCRAPE", "WINGTIP_POD_SCRAPE"))
                            if fl_clean != fl_parsed:
                                new_flags_json = json.dumps(fl_clean, ensure_ascii=False)
                    except Exception:
                        pass

                conn.execute(
                    "UPDATE flights SET foqa_details_json = ?, foqa_flags_json = ? WHERE id = ?",
                    (json.dumps(det, ensure_ascii=False), new_flags_json, int(row_d["id"])),
                )
                updated += 1

            if updated > 0:
                conn.commit()
                invalidate_analytics_caches()

            return {
                "status": "ok",
                "db_path": target_db,
                "scanned": scanned,
                "updated": updated,
                "cleared_tail_strikes": cleared_ts,
                "cleared_wingtip_scrapes": cleared_ws,
                "kept_real_tail_strikes": kept_real_ts,
                "cleaned_flight_ids": cleaned_ids,
                "backup_path": backup_path,
            }
        finally:
            conn.close()
