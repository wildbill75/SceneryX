import sx_log
import os
import re
import json
import math
import time
import random
import functools
import threading
import urllib.request
import urllib.error
from datetime import datetime, timezone

from scanner import (
    USER_DATA_DIR,
    OUTPUT_JSON_PATH,
    get_resource_file_path,
    get_settings,
    save_settings,
)
import hangar_scanner
import challenging_airports
try:
    import logbook_db
except Exception:
    logbook_db = None

SCENERY_VISITS_JSON_PATH = os.path.join(USER_DATA_DIR, "scenery_visits.json")
WEATHER_CACHE_JSON_PATH = os.path.join(USER_DATA_DIR, "weather_cache.json")
BENCHMARKS_DIR_PATH = os.path.join(USER_DATA_DIR, "benchmarks")

DEFAULT_TURNAROUND_BIZJET_MIN = 30
DEFAULT_TURNAROUND_NARROWBODY_MIN = 45
DEFAULT_TURNAROUND_WIDEBODY_MIN = 60
# Shared with flight_remote_server.py (single source: aircraft_rules.py)
from aircraft_rules import WIDEBODY_TURNAROUND_ICAOS, WIDEBODY_FAMILY_GROUPS as _WIDEBODY_FAMILY_GROUPS
from aircraft_rules import WIDEBODY_NAME_TOKENS as _WIDEBODY_NAME_TOKENS


def get_default_turnaround_min(
    icao_type: str = "",
    basetype: str = "",
    aircraft_name: str = "",
    category: str = "",
    family_group: str = "",
) -> int:
    """Returns realistic turnaround buffer: 60 min Widebody, 45 min Narrowbody/Regional, 30 min Business Jet / GA."""
    cat_low = str(category or "").strip().lower()
    fam_up = str(family_group or "").strip().upper()
    if cat_low in ("business jet", "general aviation") or fam_up in ("BIZJET", "GA_PISTON"):
        return DEFAULT_TURNAROUND_BIZJET_MIN
    if cat_low == "widebody":
        return DEFAULT_TURNAROUND_WIDEBODY_MIN
    if fam_up in _WIDEBODY_FAMILY_GROUPS:
        return DEFAULT_TURNAROUND_WIDEBODY_MIN
    for raw in (icao_type, basetype):
        code = str(raw or "").strip().upper()
        if code in WIDEBODY_TURNAROUND_ICAOS:
            return DEFAULT_TURNAROUND_WIDEBODY_MIN
    nm = str(aircraft_name or "").upper()
    if any(tok in nm for tok in _WIDEBODY_NAME_TOKENS):
        return DEFAULT_TURNAROUND_WIDEBODY_MIN
    return DEFAULT_TURNAROUND_NARROWBODY_MIN


def _is_private_charter_aircraft(ac: dict | None) -> bool:
    """Returns True for Business Jet and General Aviation aircraft eligible for Private / Charter Dispatch."""
    if not isinstance(ac, dict):
        return False
    cat_l = str(ac.get("category") or "").strip().lower()
    fam_u = str(ac.get("family_group") or "").strip().upper()
    return cat_l in ("business jet", "general aviation") or fam_u in ("BIZJET", "GA_PISTON")


def _generate_private_registration(dep_icao: str, icao_type: str, seed_key: str) -> str:
    """Deterministically generates a realistic civil tail registration for Private / Executive Charter flights."""
    ic = str(dep_icao or "").strip().upper()
    h = _fnv1a_32(f"{ic}:{icao_type}:{seed_key}")
    letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    c1 = letters[(h >> 0) % len(letters)]
    c2 = letters[(h >> 5) % len(letters)]
    c3 = letters[(h >> 10) % len(letters)]
    num3 = 100 + ((h >> 15) % 899)
    if ic.startswith(("K", "P", "N")):
        return f"N{num3}{c1}{c2}"
    if ic.startswith("C"):
        return f"C-F{c1}{c2}{c3}"
    if ic.startswith("LF"):
        return f"F-H{c1}{c2}{c3}"
    if ic.startswith("EG"):
        return f"G-O{c1}{c2}{c3}"
    if ic.startswith("ED"):
        return f"D-C{c1}{c2}{c3}"
    if ic.startswith("LS"):
        return f"HB-J{c1}{c2}"
    if ic.startswith("LO"):
        return f"OE-G{c1}{c2}"
    if ic.startswith("LI"):
        return f"I-E{c1}{c2}{c3}"
    if ic.startswith("LE"):
        return f"EC-{c1}{c2}{c3}"
    if ic.startswith("EH"):
        return f"PH-{c1}{c2}{c3}"
    if ic.startswith("EB"):
        return f"OO-{c1}{c2}{c3}"
    if ic.startswith("Y"):
        return f"VH-{c1}{c2}{c3}"
    if ic.startswith("SB"):
        return f"PR-{c1}{c2}{c3}"
    return f"N{num3}{c1}{c2}"

_DISPATCH_LOCK = threading.RLock()
_WEATHER_LOCK = threading.RLock()
_SURPRISE_SESSION_LOCK = threading.RLock()
_SURPRISE_SESSION_HISTORY = []  # Ring of last 15 Surprise Me picks in current RAM session (index 0 = newest)
_SURPRISE_SESSION_MAX = 15

# Static DB caches in memory
_AIRPORTS_GEO_CACHE = None
_RUNWAYS_MAX_CACHE = None
_RUNWAYS_FULL_CACHE = None
_ROUTES_DB_CACHE = None
_WEATHER_MEM_CACHE = {}  # icao -> {"ts": float, "data": dict}


def _country_to_region_code(country_iso2: str) -> str:
    """Maps ISO-2 country code to canonical 11-region taxonomy strictly shared with logbook_db.py."""
    if logbook_db is not None and hasattr(logbook_db, "country_to_region"):
        try:
            return str(logbook_db.country_to_region(country_iso2) or "").strip()
        except Exception:
            pass
    return ""


def record_surprise_session_pick(pick: dict) -> None:
    """Records a Surprise Me pick (1 to 4 legs) into the in-memory session ring (max 15 items, index 0 = newest)."""
    if not isinstance(pick, dict):
        return
    legs_p = pick.get("legs") if isinstance(pick.get("legs"), list) else []
    route_pairs = []
    stops_list = []
    if legs_p:
        for lg in legs_p:
            d_ic = str(lg.get("dep_icao") or "").strip().upper()
            a_ic = str(lg.get("arr_icao") or "").strip().upper()
            if d_ic and a_ic:
                route_pairs.append((d_ic, a_ic))
                if not stops_list:
                    stops_list.append(d_ic)
                stops_list.append(a_ic)
    dep_ic = str(pick.get("dep_icao") or (route_pairs[0][0] if route_pairs else "")).strip().upper()
    arr_ic = str(pick.get("arr_icao") or pick.get("final_arr_icao") or (route_pairs[-1][1] if route_pairs else "")).strip().upper()
    if not dep_ic or not arr_ic:
        return
    if not route_pairs:
        route_pairs = [(dep_ic, arr_ic)]
    if not stops_list:
        stops_list = [dep_ic, arr_ic]
    entry = {
        "dep_icao": dep_ic,
        "arr_icao": arr_ic,
        "route_pairs": route_pairs,
        "stops_icaos": stops_list,
        "airline_icao": str(pick.get("airline_icao") or "").strip().upper(),
        "aircraft_icao": str(pick.get("icao_type") or pick.get("aircraft_icao") or "").strip().upper(),
        "ts": time.time(),
    }
    with _SURPRISE_SESSION_LOCK:
        _SURPRISE_SESSION_HISTORY.insert(0, entry)
        if len(_SURPRISE_SESSION_HISTORY) > _SURPRISE_SESSION_MAX:
            del _SURPRISE_SESSION_HISTORY[_SURPRISE_SESSION_MAX:]


def clear_surprise_session_history() -> None:
    """Clears the in-memory Surprise Me session anti-repetition ring."""
    with _SURPRISE_SESSION_LOCK:
        _SURPRISE_SESSION_HISTORY.clear()


def get_surprise_session_history() -> list:
    """Returns a copy of the current RAM Surprise Me session history."""
    with _SURPRISE_SESSION_LOCK:
        return [dict(x) for x in _SURPRISE_SESSION_HISTORY]


def check_airline_route_pair(airline_name: str, dep_icao: str, arr_icao: str) -> bool:
    """
    Authoritative O(1) check in airport_routes.json: returns True ONLY if `airline_name`
    (case-insensitive match on name or ICAO) genuinely operates `dep_icao -> arr_icao`.
    """
    dep_ic = str(dep_icao or "").strip().upper()
    arr_ic = str(arr_icao or "").strip().upper()
    al_q = str(airline_name or "").strip().lower()
    if not dep_ic or not arr_ic or not al_q or dep_ic == arr_ic:
        return False
    _, _, _, routes_db = _load_static_databases()
    al_map = routes_db.get(dep_ic)
    if not isinstance(al_map, dict):
        return False
    # Exact key fast path
    for k, dests in al_map.items():
        if str(k).strip().lower() == al_q:
            return isinstance(dests, list) and any(str(d).strip().upper() == arr_ic for d in dests)
    # Match by resolved ICAO code if caller passed ICAO (e.g. 'AEE')
    al_up = al_q.upper()
    if len(al_up) == 3:
        for k, dests in al_map.items():
            if not isinstance(dests, list) or not any(str(d).strip().upper() == arr_ic for d in dests):
                continue
            resolved = hangar_scanner.resolve_airline_2tier({"atc_airline": k, "title": k})
            if resolved and str(resolved.get("icao") or "").strip().upper() == al_up:
                return True
    return False


def get_airline_return_target(airline_name: str, from_icao: str, home_icao: str = "", prev_dep_icao: str = "") -> dict:
    """
    Resolves a 100% real return leg target in routes_db for `airline_name` departing `from_icao`.
    Checks `from_icao -> home_icao` first, then falls back to `from_icao -> prev_dep_icao`.
    Never invents a synthetic route if neither exists for that airline.
    """
    frm = str(from_icao or "").strip().upper()
    home = str(home_icao or "").strip().upper()
    prev = str(prev_dep_icao or "").strip().upper()
    if not frm or not airline_name:
        return {"valid": False, "to_icao": "", "reason": "missing_params"}
    if home and home != frm and check_airline_route_pair(airline_name, frm, home):
        return {"valid": True, "to_icao": home, "kind": "home"}
    if prev and prev != frm and prev != home and check_airline_route_pair(airline_name, frm, prev):
        return {"valid": True, "to_icao": prev, "kind": "prev_dep"}
    return {"valid": False, "to_icao": "", "reason": "route_not_operated"}

# ==============================================================================
# 1. AIRLINE FLEET & AIRCRAFT ROUTE COMPATIBILITY KNOWLEDGE BASE
# ==============================================================================
# Maps airline ICAO codes (and normalized airline names) to realistic aircraft
# family groups and specific BASE_AIRCRAFT_CATALOG IDs operated in real life.
AIRLINE_FLEET_BY_ICAO = {
    # European Low-Cost & Leisure
    "EZY": ["A320_FAM"],
    "EJU": ["A320_FAM"],
    "EZS": ["A320_FAM"],
    "RYR": ["B737_FAM"],
    "RUK": ["B737_FAM"],
    "MAY": ["B737_FAM"],
    "WZZ": ["A320_FAM"],
    "WUK": ["A320_FAM"],
    "WMT": ["A320_FAM"],
    "VLG": ["A320_FAM"],
    "TRA": ["B737_FAM", "A320_FAM"],
    "TVF": ["B737_FAM", "A320_FAM"],
    "EWG": ["A320_FAM"],
    "EXS": ["B737_FAM", "A320_FAM", "A330_FAM"],
    "TOM": ["B737_FAM", "B787_FAM"],
    "CFG": ["A320_FAM", "A330_FAM"],
    "TUI": ["B737_FAM", "B787_FAM"],
    "TBJ": ["B737_FAM"],
    "BLX": ["B737_FAM"],
    "VOE": ["A320_FAM"],
    "NOZ": ["B737_FAM"],
    "NSZ": ["B737_FAM"],
    "CXI": ["B737_FAM", "A320_FAM"],
    "SXS": ["B737_FAM"],
    "PGT": ["A320_FAM", "B737_FAM"],
    "FHY": ["A320_FAM"],
    "SMR": ["A320_FAM"],
    "SAS": ["A320_FAM", "A330_FAM", "A350_FAM", "REGIONAL_JET", "TURBOPROP"],
    "BTI": ["A220_FAM"],
    "BER": ["A320_FAM", "B737_FAM", "A330_FAM", "TURBOPROP"],

    # European Legacy & Regional
    "AFR": ["A220_FAM", "A320_FAM", "A330_FAM", "A350_FAM", "B777_FAM", "B787_FAM", "REGIONAL_JET"],
    "HOP": ["REGIONAL_JET"],
    "CCM": ["A320_FAM", "TURBOPROP"],
    "FBU": ["A350_FAM"],
    "CRL": ["A330_FAM"],
    "FPO": ["B737_FAM", "A320_FAM"],
    "BAW": ["A320_FAM", "A350_FAM", "B777_FAM", "B787_FAM", "A380_FAM", "REGIONAL_JET"],
    "CFE": ["REGIONAL_JET"],
    "VIR": ["A330_FAM", "A350_FAM", "B787_FAM"],
    "LOG": ["TURBOPROP", "REGIONAL_JET"],
    "AUR": ["TURBOPROP"],
    "EIN": ["A320_FAM", "A330_FAM", "TURBOPROP"],
    "DLH": ["A320_FAM", "A330_FAM", "A350_FAM", "B747_FAM", "B787_FAM", "A380_FAM", "REGIONAL_JET"],
    "CLH": ["A320_FAM", "REGIONAL_JET"],
    "OCN": ["A320_FAM", "A330_FAM"],
    "SWR": ["A220_FAM", "A320_FAM", "A330_FAM", "A350_FAM", "B777_FAM", "REGIONAL_JET"],
    "OAW": ["REGIONAL_JET", "A320_FAM"],
    "EDW": ["A320_FAM", "A330_FAM", "A350_FAM"],
    "AUA": ["A320_FAM", "B777_FAM", "B787_FAM", "REGIONAL_JET"],
    "BEL": ["A320_FAM", "A330_FAM"],
    "KLM": ["B737_FAM", "A320_FAM", "A330_FAM", "B777_FAM", "B787_FAM", "REGIONAL_JET"],
    "KLC": ["REGIONAL_JET"],
    "IBE": ["A320_FAM", "A330_FAM", "A350_FAM", "REGIONAL_JET"],
    "IBS": ["A320_FAM"],
    "ANE": ["REGIONAL_JET", "TURBOPROP"],
    "AEA": ["B737_FAM", "B787_FAM"],
    "NTB": ["TURBOPROP", "REGIONAL_JET"],
    "TAP": ["A320_FAM", "A330_FAM", "REGIONAL_JET"],
    "SATA": ["A320_FAM", "TURBOPROP"],
    "RZO": ["A320_FAM"],
    "ITY": ["A220_FAM", "A320_FAM", "A330_FAM", "A350_FAM"],
    "AZA": ["A320_FAM", "A330_FAM", "B777_FAM", "REGIONAL_JET"],
    "NOS": ["B737_FAM", "B787_FAM"],
    "DLA": ["REGIONAL_JET"],
    "FIN": ["A320_FAM", "A330_FAM", "A350_FAM", "REGIONAL_JET", "TURBOPROP"],
    "ICE": ["B737_FAM", "A320_FAM", "TURBOPROP"],
    "LOT": ["B737_FAM", "B787_FAM", "REGIONAL_JET"],
    "CSA": ["A220_FAM", "A320_FAM", "TURBOPROP"],
    "TVS": ["B737_FAM", "A320_FAM"],
    "ROT": ["B737_FAM", "A320_FAM", "TURBOPROP"],
    "LZB": ["A220_FAM", "A320_FAM", "REGIONAL_JET"],
    "CTN": ["A220_FAM", "A320_FAM", "TURBOPROP"],
    "ASL": ["A320_FAM", "A330_FAM", "TURBOPROP"],
    "AEE": ["A320_FAM", "TURBOPROP"],
    "OAL": ["A320_FAM", "TURBOPROP"],
    "SEH": ["A320_FAM", "TURBOPROP"],
    "TAR": ["A320_FAM", "A330_FAM", "B737_FAM", "TURBOPROP"],
    "RAM": ["B737_FAM", "B787_FAM", "REGIONAL_JET", "TURBOPROP"],
    "DAH": ["B737_FAM", "A330_FAM", "TURBOPROP"],
    "MSR": ["A320_FAM", "B737_FAM", "A330_FAM", "B777_FAM", "B787_FAM"],
    "LGL": ["B737_FAM", "REGIONAL_JET", "TURBOPROP"],
    "AMC": ["A320_FAM"],
    "CYP": ["A220_FAM", "A320_FAM"],
    "THY": ["A320_FAM", "B737_FAM", "A330_FAM", "A350_FAM", "B777_FAM", "B787_FAM"],
    "AFL": ["A320_FAM", "B737_FAM", "A330_FAM", "A350_FAM", "B777_FAM", "REGIONAL_JET"],

    # North America
    "DAL": ["A220_FAM", "A320_FAM", "B737_FAM", "A330_FAM", "A350_FAM", "REGIONAL_JET"],
    "AAL": ["A320_FAM", "B737_FAM", "B777_FAM", "B787_FAM", "REGIONAL_JET"],
    "UAL": ["A320_FAM", "B737_FAM", "B777_FAM", "B787_FAM", "REGIONAL_JET"],
    "SWA": ["B737_FAM"],
    "JBU": ["A220_FAM", "A320_FAM", "REGIONAL_JET"],
    "ASA": ["B737_FAM", "REGIONAL_JET"],
    "NKS": ["A320_FAM"],
    "FFT": ["A320_FAM"],
    "AAY": ["A320_FAM", "B737_FAM"],
    "SCX": ["B737_FAM"],
    "MXY": ["A220_FAM", "REGIONAL_JET"],
    "HAL": ["A320_FAM", "A330_FAM", "B787_FAM"],
    "SKW": ["REGIONAL_JET"],
    "RPA": ["REGIONAL_JET"],
    "ENY": ["REGIONAL_JET"],
    "EDV": ["REGIONAL_JET"],
    "JIA": ["REGIONAL_JET"],
    "PDT": ["REGIONAL_JET"],
    "QXE": ["REGIONAL_JET"],
    "GJS": ["REGIONAL_JET"],
    "MES": ["REGIONAL_JET"],
    "ACA": ["A220_FAM", "A320_FAM", "B737_FAM", "A330_FAM", "B777_FAM", "B787_FAM", "REGIONAL_JET", "TURBOPROP"],
    "WJA": ["B737_FAM", "B787_FAM", "TURBOPROP"],
    "TSC": ["A320_FAM", "A330_FAM"],
    "POE": ["REGIONAL_JET", "TURBOPROP"],
    "FLE": ["B737_FAM"],
    "ROU": ["A320_FAM"],

    # Latin America & Caribbean
    "AMX": ["B737_FAM", "B787_FAM", "REGIONAL_JET"],
    "VOI": ["A320_FAM"],
    "VIV": ["A320_FAM"],
    "CMP": ["B737_FAM"],
    "AVA": ["A320_FAM", "B787_FAM"],
    "LAN": ["A320_FAM", "B787_FAM", "B777_FAM"],
    "TAM": ["A320_FAM", "B777_FAM", "B787_FAM"],
    "AZU": ["A320_FAM", "A330_FAM", "REGIONAL_JET", "TURBOPROP"],
    "GLO": ["B737_FAM"],
    "ARG": ["B737_FAM", "A330_FAM", "REGIONAL_JET"],
    "SKU": ["A320_FAM"],
    "JAT": ["A320_FAM"],
    "BWA": ["B737_FAM", "TURBOPROP"],
    "LIAT": ["TURBOPROP"],

    # Middle East & Africa
    "UAE": ["B777_FAM", "A380_FAM", "A350_FAM"],
    "QTR": ["A320_FAM", "A330_FAM", "A350_FAM", "A380_FAM", "B777_FAM", "B787_FAM"],
    "ETD": ["A320_FAM", "A350_FAM", "A380_FAM", "B777_FAM", "B787_FAM"],
    "SVA": ["A320_FAM", "A330_FAM", "B777_FAM", "B787_FAM"],
    "KNE": ["A320_FAM", "A330_FAM"],
    "FDB": ["B737_FAM"],
    "ABY": ["A320_FAM"],
    "GFA": ["A320_FAM", "B787_FAM"],
    "OMA": ["B737_FAM", "B787_FAM", "A330_FAM"],
    "KAC": ["A320_FAM", "A330_FAM", "B777_FAM"],
    "RJA": ["A320_FAM", "B787_FAM", "REGIONAL_JET"],
    "MEA": ["A320_FAM", "A330_FAM"],
    "ELY": ["B737_FAM", "B777_FAM", "B787_FAM"],
    "ETH": ["B737_FAM", "A350_FAM", "B777_FAM", "B787_FAM", "TURBOPROP"],
    "KQA": ["B737_FAM", "B787_FAM", "REGIONAL_JET"],
    "SAA": ["A320_FAM", "A330_FAM", "A350_FAM"],
    "MAU": ["A330_FAM", "A350_FAM", "TURBOPROP"],
    "RWD": ["B737_FAM", "A330_FAM", "REGIONAL_JET", "TURBOPROP"],

    # Asia-Pacific & Oceania
    "SIA": ["B737_FAM", "A350_FAM", "A380_FAM", "B777_FAM", "B787_FAM"],
    "TGW": ["A320_FAM", "B787_FAM"],
    "CPA": ["A320_FAM", "A330_FAM", "A350_FAM", "B777_FAM"],
    "HKE": ["A320_FAM"],
    "ANA": ["A320_FAM", "B737_FAM", "A380_FAM", "B777_FAM", "B787_FAM", "REGIONAL_JET", "TURBOPROP"],
    "JAL": ["B737_FAM", "A350_FAM", "B777_FAM", "B787_FAM", "REGIONAL_JET", "TURBOPROP"],
    "APJ": ["A320_FAM"],
    "JJP": ["A320_FAM"],
    "KAL": ["A220_FAM", "A320_FAM", "B737_FAM", "A330_FAM", "A380_FAM", "B747_FAM", "B777_FAM", "B787_FAM"],
    "AAR": ["A320_FAM", "A330_FAM", "A350_FAM", "A380_FAM", "B777_FAM"],
    "EVA": ["A320_FAM", "A330_FAM", "B777_FAM", "B787_FAM"],
    "CAL": ["A320_FAM", "A330_FAM", "A350_FAM", "B777_FAM"],
    "SJX": ["A320_FAM", "A330_FAM", "A350_FAM"],
    "CCA": ["A320_FAM", "B737_FAM", "A330_FAM", "A350_FAM", "B747_FAM", "B777_FAM", "B787_FAM"],
    "CES": ["A320_FAM", "B737_FAM", "A330_FAM", "A350_FAM", "B777_FAM", "B787_FAM"],
    "CSN": ["A320_FAM", "B737_FAM", "A330_FAM", "A350_FAM", "B777_FAM", "B787_FAM"],
    "CHH": ["B737_FAM", "A330_FAM", "B787_FAM"],
    "THA": ["A320_FAM", "A330_FAM", "A350_FAM", "B777_FAM", "B787_FAM"],
    "MAS": ["B737_FAM", "A330_FAM", "A350_FAM"],
    "AXM": ["A320_FAM"],
    "GIA": ["B737_FAM", "A330_FAM", "B777_FAM"],
    "HVN": ["A320_FAM", "A350_FAM", "B787_FAM", "TURBOPROP"],
    "VJC": ["A320_FAM", "A330_FAM"],
    "PAL": ["A320_FAM", "A330_FAM", "A350_FAM", "B777_FAM", "TURBOPROP"],
    "CEB": ["A320_FAM", "A330_FAM", "TURBOPROP"],
    "AIC": ["A320_FAM", "A350_FAM", "B777_FAM", "B787_FAM"],
    "IGO": ["A320_FAM", "TURBOPROP"],
    "QFA": ["A220_FAM", "A320_FAM", "B737_FAM", "A330_FAM", "A380_FAM", "B787_FAM", "REGIONAL_JET", "TURBOPROP"],
    "JST": ["A320_FAM", "B787_FAM"],
    "VOZ": ["B737_FAM", "REGIONAL_JET"],
    "ANZ": ["A320_FAM", "B777_FAM", "B787_FAM", "TURBOPROP"],
    "FJI": ["B737_FAM", "A330_FAM", "A350_FAM", "TURBOPROP"],

    # Cargo Operators
    "FDX": ["A300_FAM", "B777_FAM", "B737_FAM", "TURBOPROP"],
    "UPS": ["A300_FAM", "B747_FAM", "B777_FAM"],
    "DHK": ["A300_FAM", "A330_FAM", "B777_FAM", "B737_FAM"],
    "BCS": ["A300_FAM", "A320_FAM", "B737_FAM"],
    "CLX": ["B747_FAM", "B777_FAM"],
    "GTI": ["B747_FAM", "B777_FAM"],
    "MPH": ["B747_FAM", "A330_FAM"],

    # Expanded Regional & International Carriers
    "ACI": ["A320_FAM", "A330_FAM"],
    "FWI": ["A330_FAM", "A350_FAM", "TURBOPROP"],
    "REU": ["A220_FAM", "B777_FAM"],
    "MSC": ["A320_FAM", "REGIONAL_JET", "TURBOPROP"],
    "ANK": ["A320_FAM", "B737_FAM", "TURBOPROP"],
    "ASV": ["A320_FAM"],
    "KZR": ["A320_FAM", "B787_FAM", "REGIONAL_JET"],
    "BGH": ["A320_FAM"],
    "BAV": ["A320_FAM", "B787_FAM", "REGIONAL_JET"],
    "BKP": ["A320_FAM", "TURBOPROP"],
    "BRX": ["A320_FAM", "TURBOPROP"],
    "BIX": ["A320_FAM"],
    "BNF": ["A320_FAM", "B737_FAM", "B747_FAM"],
    "HXA": ["A320_FAM", "REGIONAL_JET"],
    "AAF": ["A320_FAM", "A330_FAM"],
    "CAI": ["B737_FAM", "A320_FAM"],
    "CND": ["B737_FAM", "A350_FAM"],
    "VRE": ["A320_FAM", "TURBOPROP"],
    "EEZ": ["A320_FAM", "A330_FAM"],
    "AXB": ["B737_FAM", "A320_FAM"],
    "FLI": ["A320_FAM"],
    "GXA": ["A320_FAM"],
    "EFW": ["A320_FAM"],
    "JZR": ["A320_FAM"],
    "DSM": ["A320_FAM", "B787_FAM"],
    "BMA": ["A320_FAM", "A330_FAM", "REGIONAL_JET"],
    "NWK": ["A320_FAM", "REGIONAL_JET"],
    "LBT": ["A320_FAM"],
    "AWQ": ["A320_FAM"],
    "AIQ": ["A320_FAM"],
    "XAX": ["A330_FAM"],
    "DRK": ["A320_FAM", "TURBOPROP"],
    "SZN": ["A320_FAM", "A330_FAM", "TURBOPROP"],
    "TCX": ["A320_FAM", "A330_FAM"],
}

# Sister airline ICAO codes that share the same brand / livery in OpenFlights route data
AIRLINE_BRAND_SISTER_ICAOS = {
    "EZY": {"EZY", "EJU", "EZS"},
    "EJU": {"EZY", "EJU", "EZS"},
    "EZS": {"EZY", "EJU", "EZS"},
    "RYR": {"RYR", "RUK", "MAY"},
    "RUK": {"RYR", "RUK", "MAY"},
    "MAY": {"RYR", "RUK", "MAY"},
    "WZZ": {"WZZ", "WUK", "WMT"},
    "WUK": {"WZZ", "WUK", "WMT"},
    "WMT": {"WZZ", "WUK", "WMT"},
    "TRA": {"TRA", "TVF"},
    "TVF": {"TRA", "TVF"},
    "TUI": {"TUI", "TOM", "TBJ", "BLX", "TFL", "JAF"},
    "TOM": {"TUI", "TOM", "TBJ", "BLX", "TFL", "JAF"},
    "TBJ": {"TUI", "TOM", "TBJ", "BLX", "TFL", "JAF"},
    "BLX": {"TUI", "TOM", "TBJ", "BLX", "TFL", "JAF"},
    "TFL": {"TUI", "TOM", "TBJ", "BLX", "TFL", "JAF"},
    "JAF": {"TUI", "TOM", "TBJ", "BLX", "TFL", "JAF"},
    "NAX": {"NAX", "NOZ", "NSZ", "IBK"},
    "NOZ": {"NAX", "NOZ", "NSZ", "IBK"},
    "NSZ": {"NAX", "NOZ", "NSZ", "IBK"},
    "IBK": {"NAX", "NOZ", "NSZ", "IBK"},
    "DIS": {"DIS", "OCN"},
    "OCN": {"DIS", "OCN"},
    "DLH": {"DLH", "CLH", "VLH"},
    "CLH": {"DLH", "CLH", "VLH"},
    "VLH": {"DLH", "CLH", "VLH"},
    "BAW": {"BAW", "SHT", "EFW", "CFE"},
    "SHT": {"BAW", "SHT", "EFW", "CFE"},
}

# Stage-length heuristics per aircraft family group (in nautical miles)
FAMILY_STAGE_LIMITS_NM = {
    "A220_FAM": (40, 2500),
    "A320_FAM": (40, 2650),
    "B737_FAM": (40, 2750),
    "A300_FAM": (120, 4050),
    "A330_FAM": (600, 7200),
    "A350_FAM": (850, 9700),
    "B777_FAM": (850, 8600),
    "B787_FAM": (800, 8200),
    "B747_FAM": (1050, 8000),
    "A380_FAM": (1100, 8500),
    "BIZJET": (20, 4500),
    "GA_PISTON": (10, 1400),
    "REGIONAL_JET": (25, 2200),
    "TURBOPROP": (15, 1800),
}

# ==============================================================================
# 1B. EXACT SUB-VARIANT REAL-WORLD AIRLINE FLEET KNOWLEDGE BASE (CEO vs NEO, NG vs MAX)
# ==============================================================================
# Multi-subvariant MSFS addon packages that legitimately model multiple ICAO sub-types of the SAME generation
ADDON_COVERED_ICAOS = {
    "inibuilds_a330": {"A332", "A333"},
    "pmdg_772": {"B772", "B77L"},
    "horizon_789": {"B788", "B789", "B78X"},
    "salty_748": {"B744", "B748"},
    "aerosoft_crj": {"CRJ2", "CRJ7", "CRJ9", "CRJX"},
    "fss_ejets": {"E170", "E175", "E75L", "E75S", "E190", "E195", "E290", "E295"},
    "asobo_atr72": {"AT45", "AT46", "AT72", "AT75", "AT76"},
    "jf_bae146": {"B461", "B462", "B463", "RJ70", "RJ85", "RJ1H"},
}

# Non-commercial / military / special-mission airframes never used as generic airline family fallbacks
NON_AIRLINE_SPECIAL_AIRCRAFT_IDS = {
    "ms_belugaxl",
    "ms_a400m",
    "asobo_cl415",
    "tfdi_md11",
    "maddog_md82",
    "jf_f28",
    "jf_bae146",
    "ms_dc3",
    "ms_ju52",
    "msfslib_fa18e",
    "msfslib_a10c",
    "msfslib_uh1h",
    "msfslib_at802",
}

ICAO_HUMAN_LABELS = {
    "A318": "Airbus A318",
    "A319": "Airbus A319ceo",
    "A320": "Airbus A320ceo",
    "A321": "Airbus A321ceo",
    "A19N": "Airbus A319neo",
    "A20N": "Airbus A320neo",
    "A21N": "Airbus A321neo",
    "BCS1": "Airbus A220-100",
    "BCS3": "Airbus A220-300",
    "B736": "Boeing 737-600",
    "B737": "Boeing 737-700",
    "B738": "Boeing 737-800",
    "B739": "Boeing 737-900ER",
    "B38M": "Boeing 737 MAX 8",
    "B39M": "Boeing 737 MAX 9",
    "B752": "Boeing 757-200",
    "B763": "Boeing 767-300ER",
    "A306": "Airbus A300-600R",
    "A310": "Airbus A310-300",
    "A332": "Airbus A330-200",
    "A333": "Airbus A330-300",
    "A339": "Airbus A330-900neo",
    "A343": "Airbus A340-300",
    "A346": "Airbus A340-600",
    "A359": "Airbus A350-900",
    "A35K": "Airbus A350-1000",
    "A388": "Airbus A380-800",
    "B772": "Boeing 777-200ER",
    "B77L": "Boeing 777F / -200LR",
    "B77W": "Boeing 777-300ER",
    "B788": "Boeing 787-8",
    "B789": "Boeing 787-9",
    "B78X": "Boeing 787-10",
    "B744": "Boeing 747-400",
    "B748": "Boeing 747-8",
    "MD11": "McDonnell Douglas MD-11F",
    "MD82": "McDonnell Douglas MD-82",
    "CRJ7": "Bombardier CRJ-700",
    "CRJ9": "Bombardier CRJ-900",
    "CRJX": "Bombardier CRJ-1000",
    "E170": "Embraer E170",
    "E175": "Embraer E175",
    "E75L": "Embraer E175",
    "E190": "Embraer E190",
    "E195": "Embraer E195",
    "E290": "Embraer E190-E2",
    "E295": "Embraer E195-E2",
    "AT46": "ATR 42-600",
    "AT72": "ATR 72",
    "AT76": "ATR 72-600",
    "DH8D": "De Havilland Dash 8 Q400",
    "DHC6": "DHC-6 Twin Otter",
    "C208": "Cessna 208B Caravan",
    "E550": "Embraer Praetor 600",
    "E55P": "Embraer Phenom 300E",
    "C25C": "Cessna Citation CJ4",
    "C700": "Cessna Citation Longitude",
    "C750": "Cessna Citation X",
    "C510": "Cessna Citation Mustang",
    "HDJT": "HondaJet HA-420",
    "SF50": "Cirrus Vision Jet SF50",
    "PC24": "Pilatus PC-24",
    "LJ35": "Learjet 35A",
}

ICAO_STAGE_LIMITS_NM = {
    "DHC6": (10, 450),
    "C208": (10, 650),
    "AT45": (15, 700),
    "AT46": (15, 700),
    "AT72": (15, 780),
    "AT75": (15, 780),
    "AT76": (15, 780),
    "DH8D": (20, 1050),
    "CRJ2": (30, 1350),
    "CRJ7": (30, 1550),
    "CRJ9": (30, 1650),
    "CRJX": (30, 1650),
    "E170": (30, 1850),
    "E175": (30, 1950),
    "E75L": (30, 1950),
    "E75S": (30, 1950),
    "E190": (35, 2200),
    "E195": (35, 2150),
    "E290": (35, 2600),
    "E295": (35, 2500),
    "BCS1": (40, 2900),
    "BCS3": (40, 3100),
    "A318": (40, 2200),
    "A319": (40, 2750),
    "A320": (40, 2850),
    "A321": (45, 2900),
    "A19N": (40, 3200),
    "A20N": (40, 3300),
    "A21N": (45, 3950),
    "B736": (40, 2500),
    "B737": (40, 2900),
    "B738": (40, 2950),
    "B739": (45, 3050),
    "B38M": (40, 3450),
    "B39M": (45, 3450),
    "B752": (120, 3850),
    "B763": (350, 5600),
    "A306": (100, 4050),
    "A310": (150, 4800),
    "A332": (550, 7100),
    "A333": (550, 6350),
    "A339": (600, 7200),
    "A343": (800, 7300),
    "A346": (850, 7600),
    "A359": (800, 9700),
    "A35K": (850, 8700),
    "B772": (750, 7065),
    "B77L": (500, 8550),
    "B77W": (800, 7370),
    "B788": (700, 7350),
    "B789": (750, 7600),
    "B78X": (650, 6400),
    "B744": (700, 7200),
    "B748": (700, 7730),
    "A388": (950, 8200),
    "MD11": (150, 6700),
    "MD82": (40, 2000),
    "E550": (25, 4018),
    "E55P": (20, 2010),
    "C25C": (20, 2165),
    "C700": (25, 3500),
    "C750": (25, 3460),
    "C510": (15, 1150),
    "HDJT": (15, 1437),
    "SF50": (15, 1275),
    "PC24": (20, 2000),
    "LJ35": (20, 2200),
}

# Ordered closest-variant substitutions (same airframe lineage: e.g. NEO -> CEO A320/A321 before A319)
VARIANT_SUBSTITUTION_MAP = {
    "A20N": ["A320", "A321"],
    "A21N": ["A321", "A320"],
    "A19N": ["A319", "A320"],
    "A318": ["A319", "A320"],
    "A319": ["A320", "A20N"],
    "A320": ["A20N", "A321", "A319"],
    "A321": ["A21N", "A320"],
    "BCS1": ["BCS3"],
    "BCS3": ["BCS1"],
    "B738": ["B38M", "B737", "B739"],
    "B38M": ["B738", "B739", "B737"],
    "B39M": ["B38M", "B739", "B738"],
    "B737": ["B738", "B736", "B38M"],
    "B739": ["B738", "B38M"],
    "B736": ["B737", "B738"],
    "B752": ["A321", "A21N", "B739"],
    "B763": ["A332", "A333", "B788", "B789"],
    "A332": ["A333", "A339"],
    "A333": ["A332", "A339"],
    "A339": ["A333", "A332", "A359"],
    "A343": ["A333", "A359"],
    "A346": ["A359", "A35K"],
    "A359": ["A35K", "A339"],
    "A35K": ["A359", "B77W"],
    "B772": ["B77W", "B789"],
    "B77L": ["B772", "B77W"],
    "B77W": ["B772", "A35K"],
    "B788": ["B789", "A332"],
    "B789": ["B78X", "A359"],
    "B78X": ["B789", "A359"],
    "B744": ["B748", "B77W"],
    "B748": ["B77W", "A388"],
    "E170": ["E190", "CRJ9", "BCS3"],
    "E175": ["E190", "CRJ9", "BCS3"],
    "E75L": ["E190", "CRJ9", "BCS3"],
    "E190": ["BCS3", "CRJ9"],
    "E195": ["E190", "BCS3"],
    "E290": ["E190", "BCS3"],
    "E295": ["E190", "BCS3"],
    "CRJ7": ["CRJ9", "E190"],
    "CRJ9": ["E190", "BCS3"],
    "CRJX": ["CRJ9", "E190"],
    "DH8D": ["AT76"],
}

# Authoritative real-world ICAO aircraft fleets by Airline ICAO code
AIRLINE_EXACT_ICAOS_BY_ICAO = {
    # European Low-Cost & Leisure
    "TRA": ["B738", "A20N", "A21N"],
    "TVF": ["B738", "A20N", "A21N"],
    "EZY": ["A319", "A320", "A20N", "A21N"],
    "EJU": ["A319", "A320", "A20N", "A21N"],
    "EZS": ["A320", "A20N"],
    "RYR": ["B738", "B38M"],
    "RUK": ["B738"],
    "MAY": ["B738", "B38M"],
    "WZZ": ["A320", "A321", "A20N", "A21N"],
    "WUK": ["A20N", "A21N"],
    "WMT": ["A320", "A321", "A20N", "A21N"],
    "VLG": ["A319", "A320", "A321", "A20N", "A21N"],
    "VOE": ["A319", "A320"],
    "EWG": ["A319", "A320", "A321", "A20N", "A21N"],
    "EXS": ["B738", "A321", "A21N"],
    "TUI": ["B738", "B38M", "B788", "B789"],
    "TOM": ["B738", "B38M", "B788", "B789"],
    "TFL": ["B38M", "B788"],
    "JAF": ["B738", "B38M", "B788", "E295"],
    "TBJ": ["B738", "B38M"],
    "BLX": ["B38M", "B789"],
    "CFG": ["A320", "A321", "A20N", "A21N", "A339"],
    "NAX": ["B738", "B38M"],
    "NOZ": ["B738", "B38M"],
    "NSZ": ["B738", "B38M"],
    "CAI": ["B738", "B38M"],
    "CXI": ["B738"],
    "CND": ["B39M", "A359"],
    "SXS": ["B738", "B38M"],
    "PGT": ["B738", "A320", "A20N", "A21N"],
    "FHY": ["A320"],
    "FPY": ["A20N", "A21N"],
    "BTI": ["BCS3"],

    # European Legacy & Regional
    "AFR": ["BCS3", "A318", "A319", "A320", "A321", "A332", "A359", "B772", "B77L", "B77W", "B789", "E170", "E190"],
    "HOP": ["E170", "E190"],
    "CCM": ["A320", "A20N", "AT76"],
    "FBU": ["A359", "A35K"],
    "CRL": ["A333", "A339"],
    "FWI": ["A332", "A333", "A359", "A35K", "AT76"],
    "REU": ["BCS3", "B77W"],
    "FPO": ["B738"],
    "BAW": ["A319", "A320", "A20N", "A21N", "A35K", "A388", "B772", "B77W", "B788", "B789", "B78X"],
    "EFW": ["A320", "A321"],
    "CFE": ["E190"],
    "VIR": ["A333", "A339", "A35K", "B789"],
    "LOG": ["AT45", "AT76", "DHC6"],
    "AUR": ["AT76"],
    "EIN": ["A320", "A20N", "A21N", "A332", "A333", "AT76"],
    "DLH": ["A319", "A320", "A321", "A20N", "A21N", "A333", "A343", "A346", "A359", "A388", "B744", "B748", "B789", "CRJ9"],
    "CLH": ["A319", "A320", "A20N", "CRJ9", "E190"],
    "VLH": ["A319", "A20N"],
    "DIS": ["A320", "A332", "A333"],
    "OCN": ["A320", "A332", "A333"],
    "MBU": ["A20N"],
    "NBT": ["B789"],
    "UBT": ["B789"],
    "KMM": ["A20N"],
    "TKJ": ["B738", "B38M", "A20N", "A21N"],
    "DJT": ["A21N"],
    "SHT": ["A319", "A320", "A20N", "A21N"],
    "ABR": ["B738", "AT76"],
    "RYS": ["B738", "B38M"],
    "VXP": ["B737", "B738"],
    "ARA": ["B737", "B738"],
    "RXI": ["B789"],
    "ROJ": ["B789"],
    "AKJ": ["B38M"],
    "APZ": ["B789"],
    "TZP": ["B788"],
    "SWR": ["BCS1", "BCS3", "A320", "A321", "A20N", "A21N", "A333", "A343", "B77W"],
    "OAW": ["E190", "E195", "E290", "E295"],
    "EDW": ["A320", "A343", "A359"],
    "AUA": ["A320", "A321", "A20N", "E195", "B763", "B772", "B789"],
    "BEL": ["A319", "A320", "A20N", "A333"],
    "KLM": ["B737", "B738", "B739", "A21N", "A332", "A333", "B772", "B77W", "B789", "B78X", "E175", "E190", "E295"],
    "KLC": ["E175", "E75L", "E190", "E295"],
    "IBE": ["A319", "A320", "A321", "A20N", "A21N", "A332", "A333", "A359"],
    "IBS": ["A320", "A321", "A21N"],
    "ANE": ["CRJ2", "CRJ9", "CRJX", "AT76"],
    "AEA": ["B738", "B38M", "B788", "B789"],
    "BBB": ["AT76", "E295"],
    "NTB": ["AT76", "E295"],
    "TAP": ["A319", "A320", "A321", "A20N", "A21N", "A332", "A339", "E190", "E195", "AT76"],
    "RZO": ["A20N", "A21N"],
    "SAT": ["DH8D"],
    "ITY": ["BCS1", "BCS3", "A319", "A320", "A20N", "A21N", "A332", "A339", "A359"],
    "AZA": ["A319", "A320", "A321", "A332", "B772", "E175", "E190"],
    "NOS": ["B738", "B38M", "B789"],
    "DLA": ["E190", "E195"],
    "SAS": ["A319", "A320", "A20N", "A21N", "A333", "A359", "CRJ9", "E195", "AT76"],
    "WIF": ["DH8D", "E290"],
    "BRX": ["AT76", "A319", "A320"],
    "FIN": ["A319", "A320", "A321", "A333", "A359", "E190", "AT76"],
    "ICE": ["B38M", "B39M", "A21N", "B752", "B763", "DH8D"],
    "FLI": ["A320", "A20N"],
    "LOT": ["B738", "B38M", "B788", "B789", "E170", "E175", "E75L", "E190", "E195", "E295"],
    "CSA": ["A320"],
    "TVS": ["B737", "B738", "B739", "B38M", "A320"],
    "ROT": ["B737", "B738", "A318", "AT76"],
    "LZB": ["BCS3", "A320", "E190"],
    "CTN": ["BCS3", "A319", "A320", "DH8D"],
    "ASL": ["A319", "A320", "A332", "E195", "AT76"],
    "AEE": ["A320", "A321", "A20N", "A21N", "AT76"],
    "OAL": ["A319", "A320", "AT46", "AT76"],
    "SEH": ["A320", "A20N", "A21N", "AT46", "AT76"],
    "LGL": ["B737", "B738", "B38M", "E295", "DH8D"],
    "AMC": ["A320", "A20N"],
    "CYP": ["BCS3", "A320"],
    "THY": ["A319", "A320", "A321", "A20N", "A21N", "B738", "B739", "B38M", "B39M", "A332", "A333", "A359", "B77W", "B77L", "B789"],
    "AFL": ["A320", "A321", "A20N", "A21N", "B738", "A333", "A359", "B77W"],
    "SBI": ["A320", "A321", "A20N", "A21N", "B738", "E170"],
    "SVR": ["A319", "A320", "A321", "A20N", "A21N"],
    "BER": ["A319", "A320", "A321", "B737", "B738", "A332", "DH8D"],

    # Africa & Mediterranean
    "TAR": ["A319", "A320", "A20N", "A332", "B736", "AT76"],
    "LBT": ["A320"],
    "RAM": ["B738", "B38M", "B788", "B789", "E190", "AT76"],
    "DAH": ["B736", "B737", "B738", "A332", "AT76"],
    "MSR": ["A320", "A20N", "A21N", "B738", "A332", "A333", "B77W", "B789"],
    "MSC": ["A320", "A20N", "E190", "AT76"],
    "ETH": ["B737", "B738", "B38M", "A359", "A35K", "B77L", "B77W", "B788", "B789", "DH8D"],
    "KQA": ["B738", "B788", "E190"],
    "SAA": ["A320", "A333", "A343"],
    "MAU": ["A332", "A339", "A359", "AT76"],
    "RWD": ["B737", "B738", "A332", "A333", "CRJ9", "DH8D"],
    "SZN": ["A319", "A321", "A339", "AT76"],
    "VRE": ["A319", "A320", "A20N", "DH8D"],

    # Middle East
    "UAE": ["A359", "A388", "B77L", "B77W"],
    "QTR": ["A320", "A332", "A333", "A359", "A35K", "A388", "B77L", "B77W", "B788", "B789"],
    "ETD": ["A320", "A321", "A20N", "A21N", "A35K", "A388", "B77L", "B77W", "B789", "B78X"],
    "SVA": ["A320", "A321", "A20N", "A21N", "A333", "B77L", "B77W", "B789", "B78X"],
    "KNE": ["A320", "A20N", "A333"],
    "FDB": ["B738", "B38M"],
    "ABY": ["A320", "A21N"],
    "JZR": ["A320", "A20N"],
    "GFA": ["A320", "A321", "A20N", "A21N", "B789"],
    "OMA": ["B738", "B38M", "B788", "B789", "A332", "A333"],
    "KAC": ["A320", "A20N", "A21N", "A338", "A339", "B77W"],
    "RJA": ["A319", "A320", "A321", "A20N", "B788", "E175", "E195", "E290", "E295"],
    "MEA": ["A320", "A21N", "A332"],
    "ELY": ["B738", "B739", "B772", "B788", "B789"],
    "IRA": ["A319", "A320", "A321", "A306", "A332", "AT76"],

    # North America
    "DAL": ["BCS1", "BCS3", "A319", "A320", "A321", "A21N", "B738", "B739", "B752", "B763", "A332", "A333", "A339", "A359", "CRJ7", "CRJ9", "E175", "E75L"],
    "AAL": ["A319", "A320", "A321", "A21N", "B738", "B38M", "B772", "B77W", "B788", "B789", "CRJ7", "CRJ9", "E170", "E175", "E75L"],
    "UAL": ["A319", "A320", "A21N", "B737", "B738", "B739", "B38M", "B39M", "B752", "B763", "B772", "B77W", "B788", "B789", "B78X", "CRJ7", "E170", "E175", "E75L"],
    "SWA": ["B737", "B738", "B38M"],
    "JBU": ["BCS3", "A320", "A321", "A21N", "E190"],
    "ASA": ["B737", "B738", "B739", "B38M", "B39M", "E175", "E75L"],
    "NKS": ["A320", "A321", "A20N", "A21N"],
    "FFT": ["A320", "A321", "A20N", "A21N"],
    "AAY": ["A319", "A320", "B38M"],
    "SCX": ["B738"],
    "MXY": ["BCS3", "E190", "E195"],
    "HAL": ["A321", "A21N", "A332", "B789"],
    "SKW": ["CRJ2", "CRJ7", "CRJ9", "E175", "E75L"],
    "RPA": ["E170", "E175", "E75L"],
    "ENY": ["E170", "E175", "E75L"],
    "EDV": ["CRJ7", "CRJ9"],
    "JIA": ["CRJ7", "CRJ9"],
    "PDT": ["E145"],
    "QXE": ["E175", "E75L"],
    "ACA": ["BCS3", "A319", "A320", "A321", "B38M", "A333", "B77L", "B77W", "B788", "B789", "CRJ9", "E175", "E75L", "DH8D"],
    "ROU": ["A319", "A320", "A321"],
    "WJA": ["B737", "B738", "B38M", "B789", "DH8D"],
    "TSC": ["A321", "A21N", "A332", "A333"],
    "POE": ["E295", "DH8D"],
    "FLE": ["B38M"],

    # Latin America
    "AMX": ["B738", "B38M", "B39M", "B788", "B789", "E190"],
    "VOI": ["A319", "A320", "A321", "A20N", "A21N"],
    "VIV": ["A320", "A321", "A20N", "A21N"],
    "CMP": ["B737", "B738", "B38M", "B39M"],
    "AVA": ["A319", "A320", "A20N", "B788"],
    "LAN": ["A319", "A320", "A321", "A20N", "A21N", "B763", "B788", "B789"],
    "TAM": ["A319", "A320", "A321", "A20N", "A21N", "B77W", "B789"],
    "DSM": ["A320"],
    "LPE": ["A319", "A320", "A20N"],
    "LNE": ["A319"],
    "AZU": ["A20N", "A21N", "A332", "A339", "E195", "E295", "AT76", "C208"],
    "GLO": ["B737", "B738", "B38M"],
    "ARG": ["B737", "B738", "B38M", "A332", "E190"],
    "SKU": ["A20N", "A21N"],
    "JAT": ["A320", "A20N", "A21N"],

    # Asia-Pacific & Oceania
    "SIA": ["B38M", "A359", "A388", "B77W", "B78X", "B744"],
    "TGW": ["A320", "A20N", "A21N", "B788", "B789", "E290"],
    "CPA": ["A321", "A21N", "A333", "A359", "A35K", "B77W", "B744", "B748"],
    "ANA": ["A320", "A20N", "A21N", "B738", "A388", "B763", "B772", "B77W", "B788", "B789", "B78X", "DH8D"],
    "ANK": ["B738", "DH8D"],
    "JAL": ["B738", "A359", "A35K", "B763", "B77W", "B788", "B789", "E170", "E190", "AT46", "AT76"],
    "APJ": ["A320", "A20N", "A21N"],
    "JJP": ["A320", "A21N"],
    "KAL": ["BCS3", "A21N", "B738", "B739", "B38M", "A332", "A333", "A388", "B748", "B772", "B77W", "B789", "B78X"],
    "AAR": ["A321", "A21N", "A333", "A359", "A388", "B772", "B744"],
    "ASV": ["A321"],
    "EVA": ["A321", "A332", "A333", "B77W", "B77L", "B789", "B78X"],
    "CAL": ["A21N", "A333", "A359", "B738", "B77W", "B744"],
    "SJX": ["A21N", "A339", "A359"],
    "CCA": ["A319", "A320", "A321", "A20N", "A21N", "B737", "B738", "B38M", "A332", "A333", "A359", "B748", "B77W", "B789"],
    "CES": ["A319", "A320", "A321", "A20N", "A21N", "B737", "B738", "B38M", "A332", "A333", "A359", "B77W", "B789"],
    "CSN": ["A319", "A320", "A321", "A19N", "A20N", "A21N", "B737", "B738", "B38M", "A332", "A333", "A359", "B77W", "B788", "B789"],
    "CHH": ["B738", "B38M", "A332", "A333", "B788", "B789"],
    "CSZ": ["A319", "A320", "A20N", "A21N", "B738", "B38M", "A333"],
    "CSC": ["A319", "A320", "A321", "A20N", "A21N", "A332", "A333", "A359"],
    "CXA": ["B737", "B738", "B38M", "A21N", "B788", "B789"],
    "CDG": ["B737", "B738", "B38M"],
    "CSH": ["B737", "B738", "B38M", "A332", "A333", "B789"],
    "DKH": ["A320", "A321", "A20N", "A21N", "B789"],
    "CQH": ["A320", "A20N", "A21N"],
    "THA": ["A320", "A333", "A359", "B772", "B77W", "B788", "B789"],
    "BKP": ["A319", "A320", "AT76"],
    "MAS": ["B738", "B38M", "A332", "A333", "A339", "A359"],
    "AXM": ["A320", "A20N", "A21N"],
    "AWQ": ["A320"],
    "AIQ": ["A320", "A20N", "A21N"],
    "XAX": ["A333"],
    "GIA": ["B738", "A332", "A333", "A339", "B77W"],
    "LNI": ["B738", "B739", "B38M", "B39M", "A333", "A339"],
    "HVN": ["A321", "A20N", "A21N", "A359", "B789", "B78X", "AT76"],
    "VJC": ["A320", "A321", "A21N", "A333"],
    "BAV": ["A320", "A321", "A20N", "A21N"],
    "PAL": ["A320", "A321", "A21N", "A333", "A359", "B77W", "DH8D"],
    "CEB": ["A320", "A321", "A20N", "A21N", "A339", "AT76"],
    "AIC": ["A319", "A320", "A321", "A20N", "A21N", "A359", "B772", "B77L", "B77W", "B788", "B789"],
    "AXB": ["B738", "B38M", "A320", "A20N"],
    "IGO": ["A320", "A20N", "A21N", "AT76"],
    "SEJ": ["B737", "B738", "B38M", "DH8D"],
    "PIA": ["A320", "B772", "B77W", "AT72"],
    "UZB": ["A320", "A20N", "A21N", "B763", "B788"],
    "KZR": ["A320", "A20N", "A21N", "B763", "E290"],
    "DRK": ["A319", "A20N", "AT46"],
    "ACI": ["A20N", "A339"],
    "VTA": ["AT46", "AT76"],
    "QFA": ["BCS3", "A320", "A21N", "B738", "A332", "A333", "A388", "B789", "E190", "DH8D"],
    "NWK": ["A319", "A320", "E190"],
    "QLK": ["BCS3", "E190", "DH8D"],
    "JST": ["A320", "A321", "A20N", "A21N", "B788"],
    "VOZ": ["B737", "B738", "B38M"],
    "ANZ": ["A320", "A20N", "A21N", "B77W", "B789", "AT76", "DH8D"],
    "FJI": ["B38M", "A332", "A333", "A359", "AT76", "DHC6"],

    # Cargo Operators
    "FDX": ["A306", "MD11", "B77L", "B763", "B752", "B738", "AT76", "C208"],
    "UPS": ["A306", "MD11", "B748", "B744", "B763", "B752"],
    "DHK": ["A306", "A332", "A333", "B77L", "B763", "B752", "B738", "A321"],
    "BCS": ["A306", "A332", "A333", "B752", "A321"],
    "CLX": ["B748", "B744"],
    "GTI": ["B748", "B744", "B77L", "B763"],
    "MPH": ["B744", "MD11"],

    # Additional 2026 Active Global & Regional Carriers (Exact ICAO Sub-Variants)
    "GCR": ["A320", "A20N", "A332", "A333", "E190", "E195"],
    "UEA": ["A319", "A320", "A20N"],
    "CBJ": ["A319", "A320", "A321", "A20N", "A21N", "A332", "A333"],
    "CDC": ["A319", "A320", "A20N", "A21N"],
    "TBA": ["A319", "A19N", "A320", "A20N", "A332"],
    "CHB": ["A319", "A320", "A321", "A20N", "A21N"],
    "LKE": ["B737", "B738", "B38M", "A320", "A20N", "A333"],
    "CUA": ["B737", "B738", "A333"],
    "QDA": ["A320", "A20N", "A21N"],
    "CBG": ["A320", "A20N", "E190"],
    "JYH": ["B738", "B38M"],
    "RLH": ["B737", "B738"],
    "EPA": ["B738"],
    "CGZ": ["A20N", "E190"],
    "CUH": ["B738"],
    "CGN": ["B738"],
    "CQN": ["A319", "A320", "A20N", "A21N"],
    "KNA": ["B737", "B738"],
    "PBD": ["B738"],
    "UTA": ["B738", "B762", "AT72"],
    "RWZ": ["A320", "A321", "B772"],
    "NWS": ["B738", "A321", "A332", "A333", "B772", "B77W"],
    "VSV": ["B738", "B38M", "B39M", "B752", "B763", "CRJ2"],
    "MFX": ["A320", "A20N", "A21N", "A333"],
    "FAD": ["A320", "A20N"],
    "OMS": ["A20N", "A21N"],
    "ADY": ["A320"],
    "MAC": ["A320"],
    "BYD": ["A319", "A321"],
    "FHM": ["A320"],
    "AWG": ["BCS3", "A320"],
    "HYS": ["A319", "A320", "A21N", "A332"],
    "FIA": ["A319", "A320", "A321"],
    "MNE": ["E195"],
    "WFL": ["A333", "A359"],
    "EAG": ["AT76"],
    "CLG": ["AT45", "AT72"],
    "AEH": ["A319", "A320", "E145", "AT72"],
    "TJT": ["B190"],
    "GRL": ["A338", "DH8D"],
    "LNK": ["E170", "E190", "E195"],
    "SFR": ["B738"],
    "WON": ["AT72", "AT76"],
    "MXD": ["B738", "B38M", "A333"],
    "BTK": ["A320", "A20N", "B738", "A333"],
    "CTV": ["A320", "A20N", "A339", "AT76"],
    "LLR": ["AT46", "AT76"],
    "JJA": ["B738", "B38M"],
    "TWB": ["B738", "B38M", "A332", "A333"],
    "JNA": ["B738", "B38M", "B772"],
    "ABL": ["A320", "A321", "A21N"],
    "ESR": ["B738", "B38M"],
    "FGW": ["A332", "A320"],
    "HKE": ["A320", "A321", "A20N", "A21N"],
    "CRK": ["A320", "A321", "A332", "A333"],
    "TTW": ["A320", "A20N"],
    "SKY": ["B738"],
    "ADO": ["B737", "B763"],
    "SNJ": ["B738"],
    "SFJ": ["A320", "A20N"],
    "RXA": ["B738"],
    "RPB": ["B738"],
    "ARE": ["B38M"],
    "FBZ": ["B738"],
    "NSE": ["AT46", "AT76", "E145"],
    "SRU": ["B733", "DH8D"],
}


def get_aircraft_covered_icaos(ac: dict) -> set[str]:
    """Returns exact ICAO aircraft types genuinely modeled by an MSFS aircraft entry."""
    if not isinstance(ac, dict):
        return set()
    ac_id = str(ac.get("id") or "").strip()
    if ac_id in ADDON_COVERED_ICAOS:
        return set(ADDON_COVERED_ICAOS[ac_id])
    ic = str(ac.get("icao_type") or "").strip().upper()
    return {ic} if ic else set()


def resolve_stage_scheduled_icaos(airline_icao: str, allowed_families: list[str], dist_nm: float) -> tuple[list[str], bool]:
    """
    Returns `(scheduled_icaos, is_curated)` for a given airline ICAO and route stage distance.
    Strictly preserves CEO vs NEO (`A320` vs `A20N`, `A321` vs `A21N`), NG vs MAX (`B738` vs `B38M`),
    and widebody sub-variants (`A359` vs `A35K`, `A333` vs `A339`, `B772` vs `B77W`).
    """
    al_ic = str(airline_icao or "").strip().upper()
    raw_exact = AIRLINE_EXACT_ICAOS_BY_ICAO.get(al_ic)
    if raw_exact:
        widebody_set = {
            "A306", "A310", "A332", "A333", "A339", "A343", "A346",
            "A359", "A35K", "A388", "B763", "B772", "B77L", "B77W",
            "B788", "B789", "B78X", "B744", "B748", "MD11",
        }
        all_wb = all(ic in widebody_set for ic in raw_exact)
        stage_ok = []
        for ic in raw_exact:
            min_d, max_d = ICAO_STAGE_LIMITS_NM.get(ic, (25, 6500))
            if all_wb or len(raw_exact) == 1:
                min_d = min(min_d, 35)
            if dist_nm > 0 and (dist_nm < min_d or dist_nm > max_d):
                continue
            stage_ok.append(ic)
        if not stage_ok:
            # Relax minimum stage floor (e.g. positioning / high-density trunk hop) while respecting max range
            for ic in raw_exact:
                _, max_d = ICAO_STAGE_LIMITS_NM.get(ic, (25, 6500))
                if dist_nm <= max_d:
                    stage_ok.append(ic)
        if not stage_ok:
            stage_ok = list(raw_exact)
        return stage_ok, True

    return [], False


def build_ordered_variant_subst_icaos(scheduled_icaos: list[str]) -> list[str]:
    """Returns ordered closest variant substitution ICAOs (never repeating exact scheduled ICAOs)."""
    sched_set = set(scheduled_icaos or [])
    ordered = []
    for s_ic in (scheduled_icaos or []):
        for sub_ic in VARIANT_SUBSTITUTION_MAP.get(s_ic, []):
            if sub_ic not in sched_set and sub_ic not in ordered:
                ordered.append(sub_ic)
    return ordered


def analyze_hangar_fleet_for_route(
    scheduled_icaos: list[str],
    airline_icao: str,
    airline_name: str,
    dist_nm: float,
    limiting_rwy_ft: int,
    hangar_state: dict,
) -> dict:
    """
    Analyzes the airline's real-world scheduled fleet against ALL 4 tiers of the user's installation:
      1. Active Hangar Exact Matches (`active_scheduled_ids`)
      2. Hidden Installed Matches (`hidden_scheduled_aircraft` — respected as hidden, surfaced for transparency)
      3. MSFS Library Inactive Matches (`library_scheduled_aircraft` — available to activate)
      4. Uninstalled Real-World Fleet Types (`missing_scheduled_icaos`)
      5. Closest Variant Substitutions in Active Hangar (`closest_subst_aircraft_ids`, e.g. CEO for NEO)
    """
    sched_list = [str(x).upper() for x in (scheduled_icaos or []) if x]
    sched_set = set(sched_list)
    subst_order = build_ordered_variant_subst_icaos(sched_list)
    subst_rank = {ic: idx for idx, ic in enumerate(subst_order)}

    target_al_ic = str(airline_icao or "").strip().upper()
    sister_icaos = AIRLINE_BRAND_SISTER_ICAOS.get(target_al_ic, {target_al_ic} if target_al_ic else set())
    target_al_low = str(airline_name or "").strip().lower()

    all_state_ac = list((hangar_state or {}).get("aircraft") or [])
    active_scheduled_ids = []
    hidden_scheduled_aircraft = []
    library_scheduled_aircraft = []
    covered_anywhere: set[str] = set()
    subst_candidates: list[tuple[int, int, str, str]] = []

    def _count_airline_livs(ac_entry, include_disabled=False):
        cnt = 0
        regs = []
        for lv in (ac_entry.get("liveries") or []):
            if not isinstance(lv, dict) or lv.get("is_manual"):
                continue
            if not include_disabled and lv.get("is_enabled") is False:
                continue
            l_ic = str(lv.get("airline_icao") or "").strip().upper()
            l_nm = str(lv.get("airline_name") or "").strip().lower()
            r_nms = [str(n).lower() for n in (lv.get("route_db_names") or [])]
            if (sister_icaos and l_ic in sister_icaos) or (target_al_low and (l_nm == target_al_low or target_al_low in r_nms)):
                cnt += 1
                rg = str(lv.get("registration") or "").strip()
                if rg and rg not in regs and len(regs) < 3:
                    regs.append(rg)
        return cnt, regs

    for ac in all_state_ac:
        if not isinstance(ac, dict):
            continue
        ac_id = str(ac.get("id") or "")
        if not ac_id:
            continue
        min_rwy = int(ac.get("min_runway_ft") or 4500)
        max_rng = int(ac.get("max_range_nm") or 3500)
        rwy_ok = (limiting_rwy_ft <= 0) or (limiting_rwy_ft >= min_rwy)
        rng_ok = (dist_nm <= 0) or (dist_nm <= max_rng)

        cov = get_aircraft_covered_icaos(ac)
        matched_sched = [ic for ic in sched_list if ic in cov]
        is_hidden = bool(ac.get("is_hidden"))
        is_active = bool(ac.get("is_active", ac.get("is_installed", False))) and not is_hidden

        if matched_sched:
            covered_anywhere.update(matched_sched)
            if is_active and rwy_ok and rng_ok:
                active_scheduled_ids.append(ac_id)
            elif is_hidden and rng_ok:
                liv_cnt, sample_regs = _count_airline_livs(ac, include_disabled=True)
                hidden_scheduled_aircraft.append({
                    "id": ac_id,
                    "name": ac.get("name"),
                    "developer": ac.get("developer", ""),
                    "icao_type": ac.get("icao_type", matched_sched[0]),
                    "matched_icaos": matched_sched,
                    "airline_livery_count": liv_cnt,
                    "sample_regs": sample_regs,
                })
            elif (not is_hidden and not is_active) and rng_ok:
                liv_cnt, sample_regs = _count_airline_livs(ac, include_disabled=True)
                library_scheduled_aircraft.append({
                    "id": ac_id,
                    "name": ac.get("name"),
                    "developer": ac.get("developer", ""),
                    "icao_type": ac.get("icao_type", matched_sched[0]),
                    "matched_icaos": matched_sched,
                    "airline_livery_count": liv_cnt,
                    "sample_regs": sample_regs,
                })
        elif is_active and rwy_ok and rng_ok and ac_id not in NON_AIRLINE_SPECIAL_AIRCRAFT_IDS:
            sub_hits = [subst_rank[ic] for ic in cov if ic in subst_rank]
            if sub_hits:
                best_rk = min(sub_hits)
                subst_candidates.append((best_rk, 0 if ac.get("is_favorite") else 1, str(ac.get("name") or ""), ac_id))

    subst_candidates.sort()
    closest_subst_ids = [x[3] for x in subst_candidates]

    missing_scheduled_icaos = [
        {"icao_type": ic, "label": ICAO_HUMAN_LABELS.get(ic, ic)}
        for ic in sched_list
        if ic not in covered_anywhere
    ]

    return {
        "scheduled_fleet_icaos": sched_list,
        "active_scheduled_ids": active_scheduled_ids,
        "closest_subst_aircraft_ids": closest_subst_ids,
        "hidden_scheduled_aircraft": hidden_scheduled_aircraft,
        "library_scheduled_aircraft": library_scheduled_aircraft,
        "missing_scheduled_icaos": missing_scheduled_icaos,
    }


_AIRLINES_2026_CACHE = None
_ACTIVE_2026_AIRLINE_MEMO = {}


def _load_airlines_2026_registry() -> dict:
    """Loads `airlines_2026.json` (`active: true` vs `active: false` + defunct patterns)."""
    global _AIRLINES_2026_CACHE
    with _DISPATCH_LOCK:
        if _AIRLINES_2026_CACHE is None:
            p = get_resource_file_path("airlines_2026.json")
            if os.path.exists(p):
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        _AIRLINES_2026_CACHE = json.load(f)
                except Exception:
                    _AIRLINES_2026_CACHE = {}
            else:
                _AIRLINES_2026_CACHE = {}
    return _AIRLINES_2026_CACHE


def is_active_2026_airline(airline_name_or_icao: str) -> bool:
    """
    Returns True ONLY if the carrier is an active 2026 operating airline.
    Memoized in O(1) after first lookup against static airlines_2026.json.
    """
    raw = str(airline_name_or_icao or "").strip()
    if not raw:
        return False
    low = raw.lower()
    cached = _ACTIVE_2026_AIRLINE_MEMO.get(low)
    if cached is not None:
        return cached
    reg = _load_airlines_2026_registry()
    by_icao = reg.get("airlines_by_icao") if isinstance(reg, dict) else {}
    defunct_patterns = reg.get("defunct_name_patterns") if isinstance(reg, dict) else []

    result = True
    decided = False
    if isinstance(by_icao, dict):
        # 1. Exact ICAO / registry key match
        up = raw.upper()
        if up in by_icao:
            result = bool(by_icao[up].get("active", True))
            decided = True
        else:
            # 2. Exact name or alias match (active 2026 carriers always win over substring collisions)
            active_hit = False
            inactive_hit = False
            for entry in by_icao.values():
                nm_low = str(entry.get("name") or "").strip().lower()
                aliases_low = [str(a).strip().lower() for a in (entry.get("aliases") or [])]
                if low == nm_low or low in aliases_low:
                    if entry.get("active", True):
                        active_hit = True
                    else:
                        inactive_hit = True
            if active_hit:
                result = True
                decided = True
            elif inactive_hit:
                result = False
                decided = True

    if not decided and isinstance(defunct_patterns, list):
        for pat in defunct_patterns:
            if pat and re.search(rf"(?<![a-z0-9]){re.escape(pat)}(?![a-z0-9])", low):
                result = False
                decided = True
                break

    if not decided:
        matched = hangar_scanner.resolve_airline_2tier({"atc_airline": raw, "title": raw})
        if matched and matched.get("active") is False:
            result = False

    _ACTIVE_2026_AIRLINE_MEMO[low] = result
    return result


def is_commercial_closed_airport(icao: str, ap_geo: dict | None = None) -> bool:
    """Returns True if an airport is closed to scheduled commercial passenger flights (e.g., EDDT, LTBA pax, ZBNY)."""
    ic = str(icao or "").strip().upper()
    if not ic:
        return True
    if ap_geo is None:
        ap_geo, _, _, _ = _load_static_databases()
    meta = (ap_geo or {}).get(ic)
    if not isinstance(meta, dict):
        return True
    if meta.get("commercial_closed") or meta.get("type") == "closed":
        return True
    return False


def _load_static_databases():
    """Loads and caches airports.json, airport_runways.json, and airport_routes.json."""
    global _AIRPORTS_GEO_CACHE, _RUNWAYS_MAX_CACHE, _RUNWAYS_FULL_CACHE, _ROUTES_DB_CACHE
    with _DISPATCH_LOCK:
        if _AIRPORTS_GEO_CACHE is None:
            ap_path = get_resource_file_path("airports.json")
            if os.path.exists(ap_path):
                try:
                    with open(ap_path, "r", encoding="utf-8") as f:
                        _AIRPORTS_GEO_CACHE = json.load(f)
                except Exception:
                    _AIRPORTS_GEO_CACHE = {}
            else:
                _AIRPORTS_GEO_CACHE = {}

        if _RUNWAYS_FULL_CACHE is None:
            rwy_path = get_resource_file_path("airport_runways.json")
            _RUNWAYS_MAX_CACHE = {}
            if os.path.exists(rwy_path):
                try:
                    with open(rwy_path, "r", encoding="utf-8") as f:
                        _RUNWAYS_FULL_CACHE = json.load(f)
                    for icao, rwys in _RUNWAYS_FULL_CACHE.items():
                        if not isinstance(rwys, list):
                            continue
                        open_lengths = [
                            int(r.get("length_ft") or 0)
                            for r in rwys
                            if isinstance(r, dict) and not r.get("closed")
                        ]
                        if open_lengths:
                            _RUNWAYS_MAX_CACHE[icao] = max(open_lengths)
                except Exception:
                    _RUNWAYS_FULL_CACHE = {}
            else:
                _RUNWAYS_FULL_CACHE = {}

        if _ROUTES_DB_CACHE is None:
            routes_path = get_resource_file_path("airport_routes.json")
            if os.path.exists(routes_path):
                try:
                    with open(routes_path, "r", encoding="utf-8") as f:
                        _ROUTES_DB_CACHE = json.load(f)
                except Exception:
                    _ROUTES_DB_CACHE = {}
            else:
                _ROUTES_DB_CACHE = {}

    return _AIRPORTS_GEO_CACHE, _RUNWAYS_MAX_CACHE, _RUNWAYS_FULL_CACHE, _ROUTES_DB_CACHE


def haversine_nm(lat1, lon1, lat2, lon2):
    """Computes great-circle distance in Nautical Miles (NM)."""
    try:
        r_nm = 3440.065
        phi1 = math.radians(float(lat1))
        phi2 = math.radians(float(lat2))
        dphi = math.radians(float(lat2) - float(lat1))
        dlambda = math.radians(float(lon2) - float(lon1))
        a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * (math.sin(dlambda / 2.0) ** 2)
        c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
        return round(r_nm * c, 1)
    except Exception:
        return 0.0


# Major multi-runway international hubs requiring extended pushback + taxi-out (20m) & taxi-in (9m) ground buffers
MAJOR_INTL_HUB_ICAOS = frozenset({
    # Europe
    "LFPG", "LFPO", "EGLL", "EGKK", "EGSS", "EDDF", "EDDM", "EDDB", "EHAM",
    "LEMD", "LEBL", "LIRF", "LIMC", "LSZH", "LOWW", "LTFM", "LTAC", "LTAI",
    "EBBR", "EKCH", "ESSA", "ENGM", "EFHK", "EPWA", "LPPT", "LGAV", "EIDW",
    "UUEE", "UUDD",
    # North America
    "KJFK", "KEWR", "KLGA", "KATL", "KORD", "KLAX", "KSFO", "KDFW", "KDEN",
    "KMIA", "KBOS", "KIAD", "KSEA", "KPHX", "KLAS", "KDTW", "KMSP", "KCLT",
    "KIAH", "KMCO", "KFLL", "KPHL", "KBWI", "KSLC", "KSAN", "CYYZ", "CYVR",
    "CYUL", "MMMX",
    # South America
    "SBGR", "SBGL", "SCEL", "SKBO", "SPJC", "SAEZ",
    # Middle East & Africa
    "OMDB", "OMAA", "OTHH", "OEJN", "OERK", "FAOR", "HECA", "GMMN",
    # Asia & Oceania
    "VHHH", "WSSS", "RJTT", "RJAA", "RJBB", "RKSI", "ZSPD", "ZBAA", "ZBAD",
    "ZGGG", "ZGSZ", "RCTP", "VTBS", "WMKK", "RPLL", "WIII", "VIDP", "VABB",
    "YSSY", "YMML", "NZAA",
})


def get_airport_taxi_buffers(dep_icao: str = "", arr_icao: str = "") -> tuple:
    """
    Returns realistic GSX Pro + ATC ground buffers (taxi_out_min, taxi_in_min) by airport class:
      - Major international hubs: 20 min taxi-out / 9 min taxi-in
      - Standard commercial & regional airports: 15 min taxi-out / 6 min taxi-in
    """
    dep_u = str(dep_icao or "").strip().upper()
    arr_u = str(arr_icao or "").strip().upper()
    taxi_out = 20 if dep_u in MAJOR_INTL_HUB_ICAOS else 15
    taxi_in = 9 if arr_u in MAJOR_INTL_HUB_ICAOS else 6
    return taxi_out, taxi_in


def compute_flight_duration(distance_nm, cruise_kts=455, dep_icao="", arr_icao=""):
    """
    Computes realistic gate-to-gate block flight duration (minutes & formatted 'XhYY'):
      planned_block_min = airborne_ete_min + taxi_out_min + taxi_in_min
    Guarantees planned_block_min >= airborne_ete_min + 18 across all airport classes.
    """
    if not distance_nm or distance_nm <= 0:
        return 35, "0h35"
    spd = max(180.0, float(cruise_kts or 455))
    dist = float(distance_nm)
    # Airway routing overhead (~6%) + climb/deceleration profile allowance (5..12 min)
    routed_nm = dist * 1.06
    climb_decel_min = min(12.0, max(5.0, 4.0 + dist * 0.016))
    airborne_ete_min = max(12, int(round((routed_nm / spd) * 60.0 + climb_decel_min)))
    taxi_out_min, taxi_in_min = get_airport_taxi_buffers(dep_icao, arr_icao)
    ground_buffer = max(18, taxi_out_min + taxi_in_min)
    block_min = max(35, airborne_ete_min + ground_buffer)
    hrs = block_min // 60
    mins = block_min % 60
    return block_min, f"{hrs}h{mins:02d}"


def resolve_airline_fleet_families(airline_name_or_icao, distance_nm=500.0, user_livery_families=None):
    """
    Returns realistic aircraft family groups for a given airline and route distance.
    Combines:
      1. Curated AIRLINE_FLEET_BY_ICAO knowledge base
      2. User's installed Hangar liveries for that airline (guaranteed compatibility)
      3. Smart carrier-name & stage-length fallback for regional/charter/mainline airlines
    """
    s_clean = str(airline_name_or_icao or "").strip()
    matched = hangar_scanner.resolve_airline_2tier(
        {
            "icao_airline": s_clean.upper() if (len(s_clean) == 3 and s_clean.isalpha()) else "",
            "atc_airline": s_clean,
            "title": s_clean,
        }
    )
    airline_icao = (matched.get("airline_icao") or matched.get("icao") or "") if matched else ""
    airline_iata = (matched.get("airline_iata") or matched.get("iata") or "") if matched else ""
    display_name = (matched.get("airline_name") or matched.get("name") or str(airline_name_or_icao or "").strip()) if matched else str(airline_name_or_icao or "").strip()

    families = []
    if airline_icao and airline_icao in AIRLINE_FLEET_BY_ICAO:
        families.extend(AIRLINE_FLEET_BY_ICAO[airline_icao])

    # Name-based heuristics if not in explicit table
    low_name = str(airline_name_or_icao or "").lower()
    if not families:
        if any(w in low_name for w in ["express", "regional", "cityhopper", "cityline", "hopper", "hopper", "link", "wings", "island", "aurigny", "loganair", "wideroe", "binter", "canaryfly", "air nostrum", "chalair", "twin jet"]):
            families.extend(["REGIONAL_JET", "TURBOPROP", "A220_FAM"])
        elif any(w in low_name for w in ["cargo", "freight", "airbridge", "polar", "kalitta", "cargolux", "fedex", "ups", "dhl"]):
            families.extend(["A300_FAM", "B777_FAM", "B747_FAM", "B737_FAM"])
        elif any(w in low_name for w in ["easyjet", "wizz", "vueling", "volotea", "spirit", "frontier", "volaris", "viva", "jetstar", "scoot", "airasia", "indigo", "peach", "cebu", "tigerair", "play", "eurowings", "condor"]):
            families.extend(["A320_FAM"])
        elif any(w in low_name for w in ["ryanair", "southwest", "gol", "copa", "flydubai", "sunexpress", "transavia", "jet2", "tui", "norwegian", "corendon", "smartwings", "westjet", "alaska"]):
            families.extend(["B737_FAM"])
        else:
            # General mainline carrier fallback based on distance
            if distance_nm < 350:
                families.extend(["A320_FAM", "B737_FAM", "A220_FAM", "REGIONAL_JET", "TURBOPROP"])
            elif distance_nm < 2600:
                families.extend(["A320_FAM", "B737_FAM", "A220_FAM", "A330_FAM", "B787_FAM"])
            else:
                families.extend(["A350_FAM", "B777_FAM", "B787_FAM", "A330_FAM", "B747_FAM", "A380_FAM"])

    # Merge aircraft families from installed liveries ONLY when the airline is not in our curated exact-fleet database
    if user_livery_families and (airline_icao not in AIRLINE_EXACT_ICAOS_BY_ICAO):
        for fam in user_livery_families:
            if fam and fam not in families:
                families.insert(0, fam)

    # Deduplicate while preserving priority order
    deduped = []
    for f in families:
        if f not in deduped:
            deduped.append(f)

    return {
        "airline_icao": airline_icao,
        "airline_iata": airline_iata,
        "airline_name": display_name,
        "families": deduped,
    }


def _fnv1a_32(text: str) -> int:
    """Deterministic 32-bit FNV-1a hash (matches JS implementation bit-for-bit)."""
    h = 0x811C9DC5
    for b in str(text or "").encode("utf-8"):
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h


def generate_deterministic_flight_number(
    airline_icao: str, dep_icao: str, arr_icao: str, distance_nm: float = 0
) -> str:
    """
    Generates a realistic, deterministic 3-to-4 digit flight number (`fltnum`) per route:
      - Intercontinental / Long-haul (>= 1800 NM, or inter-region >= 1200 NM): 100..898 (3-digit flagship)
      - International / Trunk Medium-haul (different ICAO country prefix & >= 320 NM, or >= 750 NM): 1000..3998
      - Domestic / Short-haul Regional (same ICAO country prefix & < 750 NM, or < 320 NM): 4000..7998
      - Canonical pair ordering ensures outbound leg is EVEN and return leg (B -> A) is ODD (+1).
    """
    al = str(airline_icao or "FLT").strip().upper() or "FLT"
    dep = str(dep_icao or "ZZZZ").strip().upper() or "ZZZZ"
    arr = str(arr_icao or "ZZZZ").strip().upper() or "ZZZZ"
    dist = int(round(float(distance_nm or 0)))

    is_outbound = dep <= arr
    low_ic, high_ic = (dep, arr) if is_outbound else (arr, dep)
    h = _fnv1a_32(f"{al}:{low_ic}:{high_ic}")

    same_country = (len(dep) >= 2 and len(arr) >= 2 and dep[:2] == arr[:2])
    same_region = (len(dep) >= 1 and len(arr) >= 1 and dep[0] == arr[0])

    if dist >= 1800 or (not same_region and dist >= 1200):
        base_even = 100 + ((h % 400) * 2)
    elif (not same_country and dist >= 320) or dist >= 750:
        base_even = 1000 + ((h % 1500) * 2)
    else:
        base_even = 4000 + ((h % 2000) * 2)

    flt_num = base_even if is_outbound else (base_even + 1)
    return str(flt_num)


def _select_deterministic_livery(matching_liveries: list, aircraft_id: str, route_key: str) -> dict | None:
    """Deterministically selects a livery (preferring `aircraft_id`, rotating registrations by route hash)."""
    if not matching_liveries:
        return None
    exact = [lv for lv in matching_liveries if lv.get("aircraft_id") == aircraft_id]
    pool = exact if exact else matching_liveries
    if len(pool) == 1:
        return pool[0]
    idx = _fnv1a_32(route_key) % len(pool)
    return pool[idx]


def evaluate_route_compatibility(
    origin_icao,
    dest_icao,
    airline_name="",
    hangar_state=None,
):
    """
    Evaluates a specific (origin_icao, dest_icao, airline_name) route against:
      - Great-circle distance (NM)
      - Origin & Destination max runway lengths (ft)
      - Airline fleet compatibility
      - User's Hangar (Favorite aircraft, Installed aircraft, Owned liveries)
    """
    ap_geo, rwy_max, _, _ = _load_static_databases()
    orig = str(origin_icao or "").strip().upper()
    dest = str(dest_icao or "").strip().upper()

    orig_info = ap_geo.get(orig, {})
    dest_info = ap_geo.get(dest, {})
    dist_nm = 0.0
    if orig_info and dest_info and orig_info.get("lat") is not None and dest_info.get("lat") is not None:
        dist_nm = haversine_nm(orig_info["lat"], orig_info["lon"], dest_info["lat"], dest_info["lon"])

    orig_rwy_ft = rwy_max.get(orig, 0)
    dest_rwy_ft = rwy_max.get(dest, 0)
    limiting_rwy_ft = min(orig_rwy_ft, dest_rwy_ft) if (orig_rwy_ft > 0 and dest_rwy_ft > 0) else (orig_rwy_ft or dest_rwy_ft or 99999)

    if hangar_state is None:
        hangar_state = hangar_scanner.get_or_scan_hangar_state()

    hidden_ids = set(
        hangar_state.get("hidden_aircraft_ids")
        or [ac["id"] for ac in (hangar_state.get("aircraft") or []) if ac.get("is_hidden")]
    )
    active_hangar_aircraft = [
        ac for ac in (hangar_state.get("aircraft") or [])
        if ac.get("id") not in hidden_ids
        and not ac.get("is_hidden")
        and ac.get("is_installed", True)
        and (ac.get("is_active", True) is not False)
    ]

    catalog_by_id = {
        ac["id"]: dict(ac)
        for ac in hangar_scanner.BASE_AIRCRAFT_CATALOG
        if ac["id"] not in hidden_ids
    }
    for ac in active_hangar_aircraft:
        catalog_by_id[ac["id"]] = ac

    # Check user's liveries for this airline
    s_al_clean = str(airline_name or "").strip()
    is_private_charter_req = s_al_clean.lower() in ("private charter", "private", "pvt", "executive charter")
    matched_airline = None if is_private_charter_req else hangar_scanner.resolve_airline_2tier(
        {
            "icao_airline": s_al_clean.upper() if (len(s_al_clean) == 3 and s_al_clean.isalpha()) else "",
            "atc_airline": s_al_clean,
            "title": s_al_clean,
        }
    )
    target_airline_icao = "PVT" if is_private_charter_req else ((matched_airline.get("airline_icao") or matched_airline.get("icao") or "") if matched_airline else "")
    target_sister_icaos = AIRLINE_BRAND_SISTER_ICAOS.get(target_airline_icao, {target_airline_icao} if target_airline_icao else set())
    target_airline_name_low = str(airline_name or "").strip().lower()

    user_livery_aircraft_ids = set()
    user_livery_families = []
    matching_liveries = []

    for ac_entry in active_hangar_aircraft:
        ac_id = ac_entry.get("id")
        ac_fam = ac_entry.get("family_group")
        for liv in (ac_entry.get("liveries") or []):
            if liv.get("is_enabled") is False:
                continue
            liv_icao = str(liv.get("airline_icao") or "").upper()
            liv_name_low = str(liv.get("airline_name") or "").lower()
            liv_route_names = [str(n).lower() for n in (liv.get("route_db_names") or [])]
            is_match = False
            if target_sister_icaos and liv_icao in target_sister_icaos:
                is_match = True
            elif target_airline_name_low and (
                (liv_name_low and target_airline_name_low == liv_name_low)
                or target_airline_name_low in liv_route_names
            ):
                is_match = True
            if is_match:
                user_livery_aircraft_ids.add(ac_id)
                if ac_fam and ac_fam not in user_livery_families:
                    user_livery_families.append(ac_fam)
                matching_liveries.append({
                    "aircraft_id": ac_id,
                    "aircraft_name": ac_entry.get("name"),
                    "icao_type": ac_entry.get("icao_type"),
                    "title": liv.get("title"),
                    "registration": liv.get("registration", ""),
                    "selcal": liv.get("selcal", ""),
                    "engine_variant": liv.get("engine_variant", ""),
                    "wingtip_variant": liv.get("wingtip_variant", ""),
                    "airline_icao": liv_icao,
                    "airline_iata": liv.get("airline_iata", ""),
                    "airline_name": liv.get("airline_name", ""),
                })

    if is_private_charter_req:
        fleet_info = {
            "airline_icao": "PVT",
            "airline_iata": "",
            "families": ["BIZJET", "GA_PISTON", "TURBOPROP"],
        }
    else:
        fleet_info = resolve_airline_fleet_families(
            airline_name_or_icao=target_airline_icao or airline_name,
            distance_nm=dist_nm,
            user_livery_families=user_livery_families,
        )
    allowed_families = fleet_info["families"]

    # Filter compatible aircraft models for this route's distance & runway constraints
    widebody_fams = {"A300_FAM", "A330_FAM", "A350_FAM", "B777_FAM", "B787_FAM", "B747_FAM", "A380_FAM"}
    all_widebody_carrier = bool(allowed_families) and all(f in widebody_fams for f in allowed_families)
    compatible_families = []
    for fam in allowed_families:
        min_d, max_d = FAMILY_STAGE_LIMITS_NM.get(fam, (20, 8500))
        # Allow shorter hops if the airline exclusively operates widebodies (e.g. Emirates regional hops)
        if all_widebody_carrier or len(allowed_families) == 1:
            min_d = min(min_d, 40)
        if dist_nm > 0 and (dist_nm < min_d or dist_nm > max_d):
            continue
        compatible_families.append(fam)

    if not compatible_families:
        # Relax minimum distance if route is shorter than typical stage length for the airline's fleet
        for fam in allowed_families:
            _, max_d = FAMILY_STAGE_LIMITS_NM.get(fam, (20, 8500))
            if dist_nm <= max_d:
                compatible_families.append(fam)
        if not compatible_families:
            compatible_families = list(allowed_families[:2]) if allowed_families else ["A320_FAM", "B737_FAM"]

    al_icao_out = fleet_info["airline_icao"]
    exact_stage_icaos, is_curated_fleet = resolve_stage_scheduled_icaos(al_icao_out, compatible_families, dist_nm)
    exact_stage_set = set(exact_stage_icaos)

    compatible_aircraft = []
    favorite_matches = []
    installed_matches = []
    route_valid_liveries = []

    for ac_id, ac in catalog_by_id.items():
        if ac_id in NON_AIRLINE_SPECIAL_AIRCRAFT_IDS and not (exact_stage_set and (get_aircraft_covered_icaos(ac) & exact_stage_set)):
            continue
        fam = ac.get("family_group", "")
        if is_curated_fleet:
            cov = get_aircraft_covered_icaos(ac)
            if not (cov & exact_stage_set):
                continue
        else:
            if fam not in compatible_families:
                continue
        min_rwy = int(ac.get("min_runway_ft") or 4500)
        max_rng = int(ac.get("max_range_nm") or 3500)
        if limiting_rwy_ft < min_rwy:
            continue
        if dist_nm > max_rng:
            continue

        has_livery = ac_id in user_livery_aircraft_ids
        is_fav = bool(ac.get("is_favorite"))
        is_inst = bool(ac.get("is_installed") or ac.get("installed"))

        item = {
            "id": ac_id,
            "name": ac.get("name"),
            "icao_type": ac.get("icao_type"),
            "family_group": fam,
            "category": ac.get("category"),
            "cruise_kts": ac.get("cruise_kts", 455),
            "is_favorite": is_fav,
            "is_installed": is_inst,
            "installed": is_inst,
            "has_matching_livery": has_livery,
            "is_scheduled_match": True,
        }
        compatible_aircraft.append(item)
        if is_fav:
            favorite_matches.append(item)
        if is_inst:
            installed_matches.append(item)

    fleet_analysis = analyze_hangar_fleet_for_route(
        scheduled_icaos=exact_stage_icaos if is_curated_fleet else [a["icao_type"] for a in compatible_aircraft if a.get("icao_type")],
        airline_icao=al_icao_out,
        airline_name=airline_name,
        dist_nm=dist_nm,
        limiting_rwy_ft=limiting_rwy_ft,
        hangar_state=hangar_state,
    )

    compatible_ac_ids = {a["id"] for a in compatible_aircraft}
    route_valid_liveries = [lv for lv in matching_liveries if lv.get("aircraft_id") in compatible_ac_ids]

    # Sort exact compatible aircraft: 1. Favorite + Livery, 2. Favorite, 3. Installed + Livery, 4. Installed, 5. Default
    compatible_aircraft.sort(
        key=lambda x: (
            not (x["is_favorite"] and x["has_matching_livery"]),
            not x["has_matching_livery"],
            not x["is_favorite"],
            not x["installed"],
        )
    )

    # Choose primary aircraft:
    #   1. Active Installed exact match WITH matching livery
    #   2. Closest active Hangar substitution WITH matching livery (e.g. Fenix A321 with AJet livery over 0-livery A21N)
    #   3. Active Installed exact match
    #   4. Closest active Hangar substitution
    #   5. Catalog fallback (strictly excluding hidden aircraft)
    installed_exact = [a for a in compatible_aircraft if a.get("installed")]
    installed_exact_with_liv = [a for a in installed_exact if a.get("has_matching_livery")]
    subst_with_liv_ids = [
        sid for sid in (fleet_analysis.get("closest_subst_aircraft_ids") or [])
        if sid in user_livery_aircraft_ids and sid not in hidden_ids
    ]
    if installed_exact_with_liv:
        primary_ac = installed_exact_with_liv[0]
    elif subst_with_liv_ids:
        sub_id = subst_with_liv_ids[0]
        sub_src = catalog_by_id.get(sub_id) or {}
        primary_ac = {
            "id": sub_id,
            "name": sub_src.get("name", "Airbus A320"),
            "icao_type": sub_src.get("icao_type", "A320"),
            "family_group": sub_src.get("family_group", "A320_FAM"),
            "cruise_kts": sub_src.get("cruise_kts", 455),
            "is_favorite": bool(sub_src.get("is_favorite")),
            "is_installed": True,
            "installed": True,
            "has_matching_livery": True,
            "is_scheduled_match": False,
        }
        if sub_id not in compatible_ac_ids:
            compatible_ac_ids.add(sub_id)
            route_valid_liveries = [lv for lv in matching_liveries if lv.get("aircraft_id") in compatible_ac_ids]
    elif installed_exact:
        primary_ac = installed_exact[0]
    elif fleet_analysis["closest_subst_aircraft_ids"]:
        sub_id = fleet_analysis["closest_subst_aircraft_ids"][0]
        sub_src = catalog_by_id.get(sub_id) or {}
        primary_ac = {
            "id": sub_id,
            "name": sub_src.get("name", "Airbus A320"),
            "icao_type": sub_src.get("icao_type", "A320"),
            "family_group": sub_src.get("family_group", "A320_FAM"),
            "cruise_kts": sub_src.get("cruise_kts", 455),
            "is_scheduled_match": False,
        }
    elif compatible_aircraft:
        primary_ac = compatible_aircraft[0]
    else:
        primary_ac = {
            "id": "fenix_a320",
            "name": "Airbus A320",
            "icao_type": "A320",
            "family_group": "A320_FAM",
            "cruise_kts": 455,
            "is_scheduled_match": False,
        }
    duration_min, duration_str = compute_flight_duration(
        dist_nm, primary_ac.get("cruise_kts", 455), dep_icao=orig, arr_icao=dest
    )

    # Build concise real-world ICAO equipment badge list (e.g., ["B738", "A20N", "A21N"])
    if exact_stage_icaos:
        equipment_icaos = list(exact_stage_icaos)
    else:
        equipment_icaos = []
        for ac in compatible_aircraft:
            ic = ac.get("icao_type")
            if ic and ic not in equipment_icaos:
                equipment_icaos.append(ic)

    flt_num = generate_deterministic_flight_number(al_icao_out or airline_name[:3], orig, dest, dist_nm)
    callsign = f"{al_icao_out} {flt_num}".strip() if al_icao_out else flt_num
    best_liv = _select_deterministic_livery(route_valid_liveries, primary_ac.get("id", ""), f"{al_icao_out}:{orig}:{dest}")
    user_sb_map = hangar_state.get("simbrief_airframes") or {}
    saved_sb_list = hangar_state.get("saved_simbrief_airframes") or []
    liv_reg = best_liv.get("registration", "") if best_liv else ""
    sb_match = hangar_scanner.match_saved_simbrief_airframe(
        primary_ac.get("icao_type", "A320"), liv_reg, saved_sb_list, airline_icao=al_icao_out
    )
    basetype, simbrief_type = hangar_scanner.resolve_simbrief_airframe_spec(
        primary_ac.get("id", ""),
        primary_ac.get("icao_type", "A320"),
        best_liv.get("engine_variant", "") if best_liv else "",
        best_liv.get("wingtip_variant", "") if best_liv else "",
        user_sb_map,
        liv_reg,
        saved_sb_list,
        airline_icao=al_icao_out,
    )
    resolved_selcal = (best_liv.get("selcal", "") if best_liv else "") or (sb_match.get("selcal", "") if sb_match else "")

    return {
        "origin_icao": orig,
        "dest_icao": dest,
        "airline_name": airline_name,
        "airline_icao": al_icao_out,
        "airline_iata": fleet_info["airline_iata"],
        "flight_number": flt_num,
        "callsign": callsign,
        "distance_nm": dist_nm,
        "duration_min": duration_min,
        "duration_str": duration_str,
        "origin_max_rwy_ft": orig_rwy_ft,
        "dest_max_rwy_ft": dest_rwy_ft,
        "compatible_families": compatible_families,
        "scheduled_fleet_icaos": fleet_analysis["scheduled_fleet_icaos"],
        "closest_subst_aircraft_ids": fleet_analysis["closest_subst_aircraft_ids"],
        "hidden_scheduled_aircraft": fleet_analysis["hidden_scheduled_aircraft"],
        "library_scheduled_aircraft": fleet_analysis["library_scheduled_aircraft"],
        "missing_scheduled_icaos": fleet_analysis["missing_scheduled_icaos"],
        "equipment_icaos": equipment_icaos[:6],
        "primary_aircraft": primary_ac,
        "basetype": basetype,
        "simbrief_type": simbrief_type,
        "simbrief_saved_match": sb_match,
        "livery_registration": liv_reg,
        "livery_selcal": resolved_selcal,
        "livery_engine_variant": best_liv.get("engine_variant", "") if best_liv else "",
        "livery_wingtip_variant": best_liv.get("wingtip_variant", "") if best_liv else "",
        "compatible_aircraft": compatible_aircraft,
        "favorite_aircraft_match": len(favorite_matches) > 0,
        "installed_aircraft_match": len(installed_matches) > 0,
        "livery_owned": len(route_valid_liveries) > 0,
        "matching_liveries": route_valid_liveries,
    }


def get_airport_dispatch_routes(origin_icao, include_weather=True):
    """
    Returns enriched routes for a given origin airport with:
      - Distance (NM), Block Duration (min & string), Equipment ICAO codes
      - Compatible Hangar Aircraft & Livery Ownership badges
      - Destination Unvisited status
      - Optional Live Destination Weather & Solar Arrival badges
    """
    ap_geo, rwy_max, _, routes_db = _load_static_databases()
    orig = str(origin_icao or "").strip().upper()
    if not orig or orig not in routes_db or is_commercial_closed_airport(orig, ap_geo):
        return {
            "status": "ok",
            "origin_icao": orig,
            "airlines": {},
            "total_routes": 0,
        }

    hangar_state = hangar_scanner.get_hangar_state()
    visits_map = load_scenery_visits()
    raw_airlines = routes_db.get(orig) or {}

    all_dest_icaos = set()
    for _, dest_list in raw_airlines.items():
        if isinstance(dest_list, list):
            for d in dest_list:
                if d:
                    all_dest_icaos.add(str(d).strip().upper())

    weather_by_icao = {}
    if include_weather and all_dest_icaos:
        # Only fetch cached or quick batch for up to 60 destinations so popup remains snappy
        sampled_dests = sorted(all_dest_icaos)[:60]
        weather_by_icao = get_cached_or_fetch_weather_batch(sampled_dests, network_fetch=False)

    enriched_airlines = {}
    total_routes = 0

    for airline_name, dest_list in raw_airlines.items():
        if not isinstance(dest_list, list) or not is_active_2026_airline(airline_name):
            continue
        route_items = []
        airline_meta = None
        for d_raw in dest_list:
            dest = str(d_raw or "").strip().upper()
            if not dest or is_commercial_closed_airport(dest, ap_geo):
                continue
            comp = evaluate_route_compatibility(
                origin_icao=orig,
                dest_icao=dest,
                airline_name=airline_name,
                hangar_state=hangar_state,
            )
            if airline_meta is None:
                airline_meta = {
                    "airline_name": airline_name,
                    "airline_icao": comp["airline_icao"],
                    "airline_iata": comp["airline_iata"],
                    "livery_owned": comp["livery_owned"],
                    "matching_liveries": comp["matching_liveries"],
                    "compatible_families": comp["compatible_families"],
                }

            v_info = visits_map.get(dest, {})
            dest_geo = ap_geo.get(dest, {})
            solar_info = compute_solar_arrival_status(
                lat=dest_geo.get("lat", 0.0),
                lon=dest_geo.get("lon", 0.0),
                duration_min=comp["duration_min"],
            )
            wx_info = weather_by_icao.get(dest)

            route_items.append({
                "dest_icao": dest,
                "dest_name": dest_geo.get("name", dest),
                "dest_city": dest_geo.get("city", ""),
                "dest_country": dest_geo.get("country", ""),
                "flight_number": comp["flight_number"],
                "callsign": comp["callsign"],
                "distance_nm": comp["distance_nm"],
                "duration_min": comp["duration_min"],
                "duration_str": comp["duration_str"],
                "equipment_icaos": comp["equipment_icaos"],
                "primary_aircraft": comp["primary_aircraft"],
                "basetype": comp["basetype"],
                "simbrief_type": comp["simbrief_type"],
                "livery_registration": comp["livery_registration"],
                "livery_selcal": comp["livery_selcal"],
                "favorite_aircraft_match": comp["favorite_aircraft_match"],
                "installed_aircraft_match": comp["installed_aircraft_match"],
                "livery_owned": comp["livery_owned"],
                "visit_count": int(v_info.get("visit_count", 0)),
                "last_visited_at": v_info.get("last_visited_at"),
                "is_unvisited": int(v_info.get("visit_count", 0)) == 0,
                "solar": solar_info,
                "weather": wx_info,
            })
            total_routes += 1

        if airline_meta is None:
            airline_meta = {
                "airline_name": airline_name,
                "airline_icao": "",
                "airline_iata": "",
                "livery_owned": False,
                "matching_liveries": [],
                "compatible_families": [],
            }
        airline_meta["routes"] = route_items
        enriched_airlines[airline_name] = airline_meta

    return {
        "status": "ok",
        "origin_icao": orig,
        "airlines": enriched_airlines,
        "total_routes": total_routes,
    }


# ==============================================================================
# 2. "UNVISITED SCENERIES" TRACKER (WITH SEAMLESS v1.2.0 MIGRATION)
# ==============================================================================
def _migrate_v120_flight_history():
    """
    Seamless v1.2.0 -> v2.0.0 migration:
    Inspects existing benchmark flight reports in %APPDATA%\\SceneryX\\benchmarks\\Report_*.json
    and active/latest SimBrief flight settings so existing v1.2.0 users preserve their flight history.
    """
    migrated = {}

    # 1. Parse %APPDATA%\SceneryX\benchmarks\Report_<DEP>_<ARR>_<AIRCRAFT>_<YYYY-MM-DD>_<HH-MM-SS>.json
    if os.path.exists(BENCHMARKS_DIR_PATH) and os.path.isdir(BENCHMARKS_DIR_PATH):
        fname_pattern = re.compile(
            r"^Report_([A-Z0-9]{3,4})_([A-Z0-9]{3,4})_.*?_(\d{4}-\d{2}-\d{2})_(\d{2}-\d{2}-\d{2})\.json$",
            re.IGNORECASE,
        )
        try:
            for fn in sorted(os.listdir(BENCHMARKS_DIR_PATH)):
                if not fn.lower().endswith(".json"):
                    continue
                m = fname_pattern.match(fn)
                dep_icao = ""
                arr_icao = ""
                iso_ts = None
                if m:
                    dep_icao = m.group(1).upper()
                    arr_icao = m.group(2).upper()
                    date_part = m.group(3)
                    time_part = m.group(4).replace("-", ":")
                    iso_ts = f"{date_part}T{time_part}"
                else:
                    # Fallback: inspect JSON file content
                    fpath = os.path.join(BENCHMARKS_DIR_PATH, fn)
                    try:
                        with open(fpath, "r", encoding="utf-8") as bf:
                            bdata = json.load(bf)
                        if isinstance(bdata, dict):
                            dep_icao = str(bdata.get("dep_icao") or bdata.get("origin") or "").strip().upper()
                            arr_icao = str(bdata.get("arr_icao") or bdata.get("destination") or "").strip().upper()
                            iso_ts = str(bdata.get("timestamp") or bdata.get("created_at") or "")
                    except Exception:
                        pass

                if not iso_ts:
                    iso_ts = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

                for ic in (dep_icao, arr_icao):
                    if ic and len(ic) in (3, 4) and ic != "NONE" and ic != "NULL":
                        entry = migrated.setdefault(ic, {
                            "visit_count": 0,
                            "last_visited_at": None,
                            "source": "benchmark_migration",
                        })
                        entry["visit_count"] = int(entry.get("visit_count", 0)) + 1
                        if not entry["last_visited_at"] or iso_ts > entry["last_visited_at"]:
                            entry["last_visited_at"] = iso_ts
        except Exception as e:
            print(f"[DispatchEngine] Benchmark migration notice: {e}")

    # 2. Check settings.json flight_mode if active
    try:
        st = get_settings()
        fm = st.get("flight_mode") or {}
        if isinstance(fm, dict) and fm.get("active"):
            for ic in [fm.get("dep_icao"), fm.get("arr_icao")]:
                ic_clean = str(ic or "").strip().upper()
                if ic_clean and len(ic_clean) in (3, 4) and ic_clean not in migrated:
                    migrated[ic_clean] = {
                        "visit_count": 1,
                        "last_visited_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
                        "source": "flight_mode_migration",
                    }
    except Exception:
        pass

    return migrated


def load_scenery_visits():
    """Loads scenery_visits.json from %APPDATA%\\SceneryX, running v1.2.0 migration on first call."""
    with _DISPATCH_LOCK:
        if os.path.exists(SCENERY_VISITS_JSON_PATH):
            try:
                with open(SCENERY_VISITS_JSON_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return data.get("visits", data) if "visits" in data else data
            except Exception:
                pass

        # First-time initialization: migrate from v1.2.0 benchmarks & settings
        migrated_visits = _migrate_v120_flight_history()
        save_scenery_visits(migrated_visits)
        return migrated_visits


def save_scenery_visits(visits_dict):
    """Persists scenery_visits.json atomically."""
    with _DISPATCH_LOCK:
        try:
            os.makedirs(USER_DATA_DIR, exist_ok=True)
            payload = {
                "version": "2.0.0",
                "updated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
                "visits": visits_dict if isinstance(visits_dict, dict) else {},
            }
            tmp_path = SCENERY_VISITS_JSON_PATH + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, ensure_ascii=False)
            try:
                os.replace(tmp_path, SCENERY_VISITS_JSON_PATH)
            except Exception:
                if os.path.exists(SCENERY_VISITS_JSON_PATH):
                    os.remove(SCENERY_VISITS_JSON_PATH)
                os.rename(tmp_path, SCENERY_VISITS_JSON_PATH)
        except Exception as e:
            print(f"[DispatchEngine] Error saving scenery_visits.json: {e}")


def _sync_visits_into_installed_airports_cache(visits_dict):
    """Updates visit_count and last_visited_at inside OUTPUT_JSON_PATH (installed_airports.json)."""
    if not os.path.exists(OUTPUT_JSON_PATH):
        return
    try:
        with open(OUTPUT_JSON_PATH, "r", encoding="utf-8") as f:
            airports = json.load(f)
        if not isinstance(airports, list):
            return
        changed = False
        for ap in airports:
            if not isinstance(ap, dict):
                continue
            ic = str(ap.get("icao") or "").strip().upper()
            v = visits_dict.get(ic)
            new_cnt = int(v.get("visit_count", 0)) if isinstance(v, dict) else 0
            new_last = v.get("last_visited_at") if isinstance(v, dict) else None
            if ap.get("visit_count") != new_cnt or ap.get("last_visited_at") != new_last:
                ap["visit_count"] = new_cnt
                ap["last_visited_at"] = new_last
                changed = True
        if changed:
            tmp_p = OUTPUT_JSON_PATH + ".tmp"
            with open(tmp_p, "w", encoding="utf-8") as f:
                json.dump(airports, f, separators=(",", ":"), ensure_ascii=False)
            try:
                os.replace(tmp_p, OUTPUT_JSON_PATH)
            except Exception:
                if os.path.exists(OUTPUT_JSON_PATH):
                    os.remove(OUTPUT_JSON_PATH)
                os.rename(tmp_p, OUTPUT_JSON_PATH)
    except Exception as e:
        print(f"[DispatchEngine] Error syncing visits to installed_airports.json: {e}")


def record_airport_visit(icaos, source="route_optimizer"):
    """
    Increments visit_count and sets last_visited_at for one or more airport ICAOs
    (e.g., when a route is optimized or dispatched).
    """
    if isinstance(icaos, str):
        icaos = [icaos]
    if not isinstance(icaos, (list, tuple, set)):
        return {}

    with _DISPATCH_LOCK:
        visits = load_scenery_visits()
        now_iso = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        updated = {}
        for raw_ic in icaos:
            ic = str(raw_ic or "").strip().upper()
            if not ic or len(ic) not in (3, 4):
                continue
            entry = visits.get(ic)
            if not isinstance(entry, dict):
                entry = {"visit_count": 0, "last_visited_at": None}
            entry["visit_count"] = int(entry.get("visit_count", 0)) + 1
            entry["last_visited_at"] = now_iso
            entry["source"] = source
            visits[ic] = entry
            updated[ic] = entry

        if updated:
            save_scenery_visits(visits)
            _sync_visits_into_installed_airports_cache(visits)
        return updated


def set_airport_visited_state(icao, visited=None):
    """
    Manual toggle for an airport's Visited / Unvisited status on the airport popup.
    If visited is None, toggles between visited (visit_count >= 1) and unvisited (visit_count = 0).
    """
    ic = str(icao or "").strip().upper()
    if not ic:
        return {"status": "error", "message": "Invalid ICAO"}

    with _DISPATCH_LOCK:
        visits = load_scenery_visits()
        current = visits.get(ic) if isinstance(visits.get(ic), dict) else {"visit_count": 0, "last_visited_at": None}
        curr_cnt = int(current.get("visit_count", 0))

        if visited is None:
            target_visited = (curr_cnt == 0)
        else:
            target_visited = bool(visited)

        now_iso = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        if target_visited:
            new_cnt = max(1, curr_cnt)
            new_last = current.get("last_visited_at") or now_iso
            visits[ic] = {
                "visit_count": new_cnt,
                "last_visited_at": new_last,
                "source": "manual",
            }
        else:
            new_cnt = 0
            new_last = None
            if ic in visits:
                del visits[ic]

        save_scenery_visits(visits)
        _sync_visits_into_installed_airports_cache(visits)

        return {
            "status": "ok",
            "icao": ic,
            "visited": target_visited,
            "visit_count": new_cnt,
            "last_visited_at": new_last,
        }


# ==============================================================================
# 3. LIVE WEATHER (NOAA AVIATIONWEATHER.GOV API) & SOLAR GOLDEN HOUR ENGINE
# ==============================================================================
def _compute_max_runway_crosswind(icao, wind_dir, wind_kts, gust_kts=0):
    """Computes the crosswind component on the best-aligned open runway at the airport."""
    if wind_dir is None or not isinstance(wind_dir, (int, float)) or (wind_kts or 0) <= 0:
        return 0
    _, _, rwy_full, _ = _load_static_databases()
    rwys = rwy_full.get(str(icao or "").strip().upper(), [])
    eff_wind = max(float(wind_kts or 0), float(gust_kts or 0) * 0.85)
    if not rwys:
        return int(round(eff_wind * 0.5))

    min_xwind = None
    for r in rwys:
        if not isinstance(r, dict) or r.get("closed"):
            continue
        r_id = str(r.get("id") or "")
        for part in r_id.split("/"):
            m = re.match(r"^([0-3]?\d)[LRC]?$", part.strip(), re.IGNORECASE)
            if m:
                num = int(m.group(1))
                if 1 <= num <= 36:
                    hdg = (num % 36) * 10
                    diff_deg = abs(((float(wind_dir) - hdg + 540.0) % 360.0) - 180.0)
                    if diff_deg <= 95.0:
                        xwind = abs(eff_wind * math.sin(math.radians(diff_deg)))
                        if min_xwind is None or xwind < min_xwind:
                            min_xwind = xwind
    if min_xwind is None:
        return int(round(eff_wind * 0.5))
    return int(round(min_xwind))


def _parse_noaa_metar_entry(m):
    """Parses a single NOAA aviationweather.gov JSON METAR object into rich Scenery X weather metadata."""
    icao = str(m.get("icaoId") or m.get("stationId") or "").strip().upper()
    raw_ob = str(m.get("rawOb") or "").strip()

    # Wind direction & speed
    wdir_raw = m.get("wdir")
    wdir = None
    if isinstance(wdir_raw, (int, float)):
        wdir = int(wdir_raw)
    elif isinstance(wdir_raw, str) and wdir_raw.isdigit():
        wdir = int(wdir_raw)

    wspd_raw = m.get("wspd")
    wspd = int(wspd_raw) if isinstance(wspd_raw, (int, float)) or (isinstance(wspd_raw, str) and wspd_raw.isdigit()) else 0

    wgst_raw = m.get("wgst")
    wgst = int(wgst_raw) if isinstance(wgst_raw, (int, float)) or (isinstance(wgst_raw, str) and wgst_raw.isdigit()) else 0

    # Visibility (statute miles)
    visib_raw = m.get("visib")
    vis_sm = 10.0
    if isinstance(visib_raw, (int, float)):
        vis_sm = float(visib_raw)
    elif isinstance(visib_raw, str):
        v_clean = visib_raw.replace("+", "").strip()
        try:
            vis_sm = float(v_clean)
        except Exception:
            vis_sm = 10.0

    # Ceiling (lowest BKN, OVC, or VV layer in feet AGL)
    ceiling_ft = None
    clouds = m.get("clouds") or []
    if isinstance(clouds, list):
        for cld in clouds:
            if not isinstance(cld, dict):
                continue
            cover = str(cld.get("cover") or "").upper()
            base = cld.get("base")
            if cover in ("BKN", "OVC", "OVX", "VV") and isinstance(base, (int, float)):
                base_ft = int(base)
                if ceiling_ft is None or base_ft < ceiling_ft:
                    ceiling_ft = base_ft

    # Weather phenomena (RA, SN, TS, FG, BR, etc.)
    wx_string = str(m.get("wxString") or "").strip().upper()
    if not wx_string and raw_ob:
        wx_tokens = re.findall(r"\b(?:[-+]?(?:TS|SH|FZ)?(?:RA|SN|DZ|GR|GS|PL|SG|IC|FG|BR|HZ|SQ|FC|SS|DS))\b", raw_ob)
        wx_string = " ".join(wx_tokens)

    has_precip_or_low_vis = bool(
        any(tok in wx_string for tok in ("RA", "SN", "TS", "FG", "FZ", "GR", "PL", "DZ", "SQ"))
        or vis_sm < 3.0
        or (ceiling_ft is not None and ceiling_ft < 1000)
    )

    # Flight Category (VFR, MVFR, IFR, LIFR)
    flt_cat = str(m.get("fltCat") or "").strip().upper()
    if flt_cat not in ("VFR", "MVFR", "IFR", "LIFR"):
        if vis_sm < 1.0 or (ceiling_ft is not None and ceiling_ft < 500):
            flt_cat = "LIFR"
        elif vis_sm < 3.0 or (ceiling_ft is not None and ceiling_ft < 1000):
            flt_cat = "IFR"
        elif vis_sm <= 5.0 or (ceiling_ft is not None and ceiling_ft <= 3000):
            flt_cat = "MVFR"
        else:
            flt_cat = "VFR"

    max_xwind_kts = _compute_max_runway_crosswind(icao, wdir, wspd, wgst)
    is_windy = (wspd > 15) or (wgst >= 20) or (max_xwind_kts > 15)
    is_bad_ifr = flt_cat in ("IFR", "LIFR") or has_precip_or_low_vis

    weather_tags = []
    if is_bad_ifr:
        weather_tags.append("BAD_IFR")
    if is_windy:
        weather_tags.append("WINDY")
    if not is_bad_ifr and not is_windy and flt_cat == "VFR":
        weather_tags.append("CLEAR_VFR")
    elif not weather_tags:
        weather_tags.append("MVFR")

    # Primary badge priority: BAD_IFR > WINDY > CLEAR_VFR > MVFR
    if "BAD_IFR" in weather_tags:
        primary_badge = "BAD_IFR"
        badge_label = "IFR / BAD WX"
    elif "WINDY" in weather_tags:
        primary_badge = "WINDY"
        badge_label = f"WINDY {max(wspd, wgst)}KT"
    elif "CLEAR_VFR" in weather_tags:
        primary_badge = "CLEAR_VFR"
        badge_label = "CLEAR VFR"
    else:
        primary_badge = "MVFR"
        badge_label = "MARGINAL VFR"

    temp_c = m.get("temp")
    if isinstance(temp_c, (int, float)):
        temp_c = int(round(temp_c))
    else:
        temp_c = None

    return {
        "icao": icao,
        "raw_metar": raw_ob,
        "flight_category": flt_cat,
        "weather_badge": primary_badge,
        "weather_label": badge_label,
        "weather_tags": weather_tags,
        "wind_dir": wdir,
        "wind_kts": wspd,
        "wind_gust_kts": wgst,
        "max_crosswind_kts": max_xwind_kts,
        "vis_sm": round(vis_sm, 1),
        "ceiling_ft": ceiling_ft,
        "wx_string": wx_string,
        "temp_c": temp_c,
        "fetched_at": time.time(),
    }


def _load_disk_weather_cache():
    with _WEATHER_LOCK:
        if os.path.exists(WEATHER_CACHE_JSON_PATH):
            try:
                with open(WEATHER_CACHE_JSON_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    now = time.time()
                    for ic, entry in data.items():
                        if isinstance(entry, dict) and (now - float(entry.get("fetched_at", 0))) < 1800:
                            _WEATHER_MEM_CACHE[ic] = {"ts": float(entry.get("fetched_at", now)), "data": entry}
            except Exception:
                pass


def _save_disk_weather_cache():
    with _WEATHER_LOCK:
        try:
            os.makedirs(USER_DATA_DIR, exist_ok=True)
            serializable = {ic: item["data"] for ic, item in _WEATHER_MEM_CACHE.items() if isinstance(item, dict) and "data" in item}
            with open(WEATHER_CACHE_JSON_PATH, "w", encoding="utf-8") as f:
                json.dump(serializable, f, separators=(",", ":"), ensure_ascii=False)
        except Exception as _sx_err:
            sx_log.swallowed("dispatch_engine._save_disk_weather_cache", _sx_err)


def get_cached_or_fetch_weather_batch(icaos, force_refresh=False, network_fetch=True):
    """
    Batch fetches live METARs from https://aviationweather.gov/api/data/metar
    with a 15-minute (900s) local + memory cache.
    """
    if isinstance(icaos, str):
        icaos = [x.strip().upper() for x in icaos.split(",") if x.strip()]
    elif isinstance(icaos, (list, tuple, set)):
        icaos = [str(x).strip().upper() for x in icaos if str(x).strip()]
    else:
        return {}

    unique_icaos = []
    for ic in icaos:
        if len(ic) in (3, 4) and ic not in unique_icaos:
            unique_icaos.append(ic)

    if not unique_icaos:
        return {}

    with _WEATHER_LOCK:
        if not _WEATHER_MEM_CACHE:
            _load_disk_weather_cache()

    now = time.time()
    results = {}
    missing_icaos = []

    for ic in unique_icaos:
        cached = _WEATHER_MEM_CACHE.get(ic)
        if not force_refresh and cached and (now - cached.get("ts", 0)) < 900:
            results[ic] = cached["data"]
        else:
            missing_icaos.append(ic)

    if not network_fetch or not missing_icaos:
        return results

    # Fetch in chunks of 75 ICAOs per request from NOAA Aviation Weather Center
    chunk_size = 75
    fetched_any = False
    for i in range(0, len(missing_icaos), chunk_size):
        chunk = missing_icaos[i : i + chunk_size]
        ids_param = ",".join(chunk)
        url = f"https://aviationweather.gov/api/data/metar?ids={ids_param}&format=json"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "SceneryX/2.0"})
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                if resp.status == 200:
                    raw = resp.read().decode("utf-8", errors="ignore").strip()
                    if raw:
                        arr = json.loads(raw)
                        if isinstance(arr, list):
                            for m in arr:
                                if not isinstance(m, dict):
                                    continue
                                parsed = _parse_noaa_metar_entry(m)
                                ic_code = parsed.get("icao")
                                if ic_code:
                                    with _WEATHER_LOCK:
                                        _WEATHER_MEM_CACHE[ic_code] = {"ts": now, "data": parsed}
                                    results[ic_code] = parsed
                                    fetched_any = True
        except Exception as e:
            print(f"[DispatchEngine] Batch METAR fetch notice: {e}")

    if fetched_any:
        _save_disk_weather_cache()

    return results


def compute_solar_elevation_deg(lat: float, lon: float, utc_ts: float) -> tuple:
    """
    Fast Spencer Fourier solar elevation calculation (zero external deps).
    Returns (sun_alt_deg, hour_angle_deg, dt_utc).
    """
    lat_f = float(lat or 0.0)
    lon_f = float(lon or 0.0)
    dt_utc = datetime.fromtimestamp(float(utc_ts), tz=timezone.utc)
    day_of_year = dt_utc.timetuple().tm_yday
    utc_hours = dt_utc.hour + (dt_utc.minute / 60.0) + (dt_utc.second / 3600.0)

    gamma = 2.0 * math.pi * (day_of_year - 1 + (utc_hours - 12.0) / 24.0) / 365.0
    decl_rad = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2 * gamma)
        + 0.000907 * math.sin(2 * gamma)
        - 0.002697 * math.cos(3 * gamma)
        + 0.00148 * math.sin(3 * gamma)
    )
    eqtime_min = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2 * gamma)
        - 0.040849 * math.sin(2 * gamma)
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
    return sun_alt_deg, hour_angle_deg, dt_utc


def compute_solar_arrival_status(lat, lon, duration_min=0, dep_utc_ts=None):
    """
    Computes the sun elevation angle at an airport at (dep_utc_ts + duration_min)
    using Spencer solar declination & hour angle equations.
    Classifies into:
      - SUNSET_ARRIVAL / SUNRISE_ARRIVAL / GOLDEN HOUR (-4.5° <= sun_alt <= +8.5°)
      - DAY_ARRIVAL (sun_alt > +8.5°)
      - NIGHT_ARRIVAL (sun_alt < -4.5°)
    """
    try:
        lon_f = float(lon or 0.0)
        now_ts = float(dep_utc_ts) if dep_utc_ts is not None else time.time()
        arr_ts = now_ts + (float(duration_min or 0) * 60.0)
        sun_alt_deg, hour_angle_deg, dt_utc = compute_solar_elevation_deg(lat, lon, arr_ts)
        utc_hours = dt_utc.hour + (dt_utc.minute / 60.0) + (dt_utc.second / 3600.0)

        local_approx_min = int(round(((utc_hours * 60.0) + (lon_f / 15.0) * 60.0) % 1440.0))
        local_hh = (local_approx_min // 60) % 24
        local_mm = local_approx_min % 60
        local_time_str = f"{local_hh:02d}:{local_mm:02d}"

        is_golden_hour = (-4.5 <= sun_alt_deg <= 8.5)
        if is_golden_hour:
            if hour_angle_deg >= 0:
                solar_badge = "SUNSET_ARRIVAL"
                solar_label = "SUNSET / GOLDEN HOUR"
            else:
                solar_badge = "SUNRISE_ARRIVAL"
                solar_label = "SUNRISE / GOLDEN HOUR"
        elif sun_alt_deg > 8.5:
            solar_badge = "DAY_ARRIVAL"
            solar_label = "DAYLIGHT"
        else:
            solar_badge = "NIGHT_ARRIVAL"
            solar_label = "NIGHT OPS"

        return {
            "sun_alt_deg": sun_alt_deg,
            "arrival_local_time": local_time_str,
            "arrival_utc_time": dt_utc.strftime("%H:%MZ"),
            "solar_badge": solar_badge,
            "solar_label": solar_label,
            "is_golden_hour": is_golden_hour,
        }
    except Exception:
        return {
            "sun_alt_deg": 20.0,
            "arrival_local_time": "--:--",
            "arrival_utc_time": "--:--Z",
            "solar_badge": "DAY_ARRIVAL",
            "solar_label": "DAYLIGHT",
            "is_golden_hour": False,
        }


_MONTH_ABBR_TO_NUM = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}


def resolve_dispatch_reference_dep_ts(filters: dict, now_utc_ts: float = None) -> tuple:
    """
    Resolves the exact departure UTC epoch timestamp (STD) used for solar elevation evaluation,
    faithfully honoring REAL, SIM (SimConnect Zulu + Date), and CUSTOM Dispatch clock modes
    as well as projected Leg 2+ STD when adding a Next Leg.
    Returns (dep_utc_ts, meta_dict).
    """
    f = filters if isinstance(filters, dict) else {}
    now_ts = float(now_utc_ts) if now_utc_ts is not None else time.time()
    now_dt = datetime.fromtimestamp(now_ts, tz=timezone.utc)
    time_mode = str(f.get("time_mode") or "REAL").strip().upper()
    if time_mode not in ("REAL", "SIM", "CUSTOM"):
        time_mode = "REAL"

    # 1. Explicit epoch timestamp override (highest priority, used by JS or deterministic unit tests)
    raw_explicit_ts = f.get("dep_utc_ts")
    if raw_explicit_ts is not None:
        try:
            exp_ts = float(raw_explicit_ts)
            if exp_ts > 0:
                dt = datetime.fromtimestamp(exp_ts, tz=timezone.utc)
                return exp_ts, {"time_mode": time_mode, "ref_hhmm": dt.strftime("%H:%MZ"), "source": "explicit_ts"}
        except Exception:
            pass

    # 2. Explicit UTC minutes + optional day offset + optional SimBrief/Sim date string (DDMMMYY)
    raw_dep_min = f.get("dep_utc_minutes")
    if raw_dep_min is not None:
        try:
            dep_min = int(round(float(raw_dep_min))) % 1440
            day_off = int(f.get("dep_day_offset") or 0)
            sim_date_str = str(f.get("sim_date_str") or "").strip().upper()
            base_year, base_month, base_day = now_dt.year, now_dt.month, now_dt.day
            parsed_sim_date = False
            if len(sim_date_str) == 7:
                try:
                    dd = int(sim_date_str[:2])
                    mm = _MONTH_ABBR_TO_NUM.get(sim_date_str[2:5])
                    yy = 2000 + int(sim_date_str[5:7])
                    if mm and 1 <= dd <= 31:
                        datetime(yy, mm, dd, tzinfo=timezone.utc)  # validate calendar date
                        base_year, base_month, base_day = yy, mm, dd
                        parsed_sim_date = True
                except Exception:
                    parsed_sim_date = False
            base_midnight = datetime(base_year, base_month, base_day, 0, 0, 0, tzinfo=timezone.utc)
            extra_sec = (0 if parsed_sim_date else (day_off * 86400)) + (dep_min * 60)
            ref_ts = base_midnight.timestamp() + extra_sec
            dt = datetime.fromtimestamp(ref_ts, tz=timezone.utc)
            return ref_ts, {"time_mode": time_mode, "ref_hhmm": dt.strftime("%H:%MZ"), "source": "dep_utc_minutes"}
        except Exception:
            pass

    # 3. SIM mode backend SimConnect Zulu lookup (when caller did not supply dep_utc_minutes)
    if time_mode == "SIM":
        try:
            import flight_remote_server
            telem = flight_remote_server._get_live_simconnect_data() or {}
            if telem.get("connected") and telem.get("zulu_time_sec") is not None:
                z_sec = float(telem["zulu_time_sec"]) % 86400.0
                zy = int(telem.get("zulu_year") or now_dt.year)
                zm = int(telem.get("zulu_month") or now_dt.month)
                zd = int(telem.get("zulu_day") or now_dt.day)
                if zy < 2000 or zy > 2100 or zm < 1 or zm > 12 or zd < 1 or zd > 31:
                    zy, zm, zd = now_dt.year, now_dt.month, now_dt.day
                base_midnight = datetime(zy, zm, zd, 0, 0, 0, tzinfo=timezone.utc)
                ref_ts = base_midnight.timestamp() + z_sec + (30 * 60)
                dt = datetime.fromtimestamp(ref_ts, tz=timezone.utc)
                return ref_ts, {"time_mode": "SIM", "ref_hhmm": dt.strftime("%H:%MZ"), "source": "simconnect_live"}
        except Exception:
            pass

    # 4. REAL fallback (current UTC + 30m EOBT buffer)
    ref_ts = now_ts + (30 * 60)
    dt = datetime.fromtimestamp(ref_ts, tz=timezone.utc)
    return ref_ts, {"time_mode": time_mode, "ref_hhmm": dt.strftime("%H:%MZ"), "source": "real_utc_fallback"}


def evaluate_leg_solar_match(dep_alt: float, arr_alt: float, solar_filter: str) -> tuple:
    """
    Evaluates a flight leg against Global Solar Lighting criteria at both Departure (STD) and Arrival (STA).
    Returns (strict_ok: bool, relaxed_ok: bool, weight_multiplier: float).
    """
    sf = str(solar_filter or "ANY").strip().upper()
    if sf in ("", "ANY"):
        return True, True, 1.0
    if sf == "DAYLIGHT":
        strict_ok = (dep_alt >= 2.0 and arr_alt >= 4.0)
        relaxed_ok = (arr_alt > 8.5)
        w_mult = 1.20 if (dep_alt >= 10.0 and arr_alt >= 10.0) else 1.0
        return strict_ok, relaxed_ok, w_mult
    if sf in ("GOLDEN_HOUR", "SUNSET"):
        arr_gh = (-4.5 <= arr_alt <= 8.5)
        dep_gh = (-4.5 <= dep_alt <= 8.5)
        strict_ok = (arr_gh or dep_gh)
        relaxed_ok = ((-8.0 <= arr_alt <= 12.0) or (-8.0 <= dep_alt <= 12.0))
        w_mult = 1.35 if arr_gh else 1.0
        return strict_ok, relaxed_ok, w_mult
    if sf == "NIGHT":
        strict_ok = (dep_alt < -4.5 and arr_alt < -4.5)
        relaxed_ok = (arr_alt < -4.5)
        return strict_ok, relaxed_ok, 1.0
    return True, True, 1.0


def evaluate_rotation_solar_match(leg_alts: list, solar_filter: str) -> tuple:
    """
    Evaluates a full 1-to-4 leg rotation against Global Solar Lighting criteria across STD_1 .. STA_N
    (accounting for cumulative flight durations + 30-minute turnarounds).
    `leg_alts` is a list of (dep_alt_deg, arr_alt_deg) tuples.
    Returns (strict_ok: bool, relaxed_ok: bool, weight_multiplier: float).
    """
    sf = str(solar_filter or "ANY").strip().upper()
    if sf in ("", "ANY") or not leg_alts:
        return True, True, 1.0
    if len(leg_alts) == 1:
        return evaluate_leg_solar_match(leg_alts[0][0], leg_alts[0][1], sf)

    if sf == "DAYLIGHT":
        all_strict = all(da >= 2.0 and aa >= 4.0 for da, aa in leg_alts)
        all_bright = all_strict and all(da >= 10.0 and aa >= 10.0 for da, aa in leg_alts)
        # Soft twilight fallback ONLY if 0 fully daylight N-leg rotations exist:
        # Legs 1..N-1 strictly daylight AND final leg ends cleanly at twilight/golden hour (>= -4.5 deg)
        prev_day = all(da >= 2.0 and aa >= 4.0 for da, aa in leg_alts[:-1])
        last_d, last_a = leg_alts[-1]
        relaxed_ok = all_strict or (prev_day and last_d >= 0.0 and last_a >= -4.5)
        return all_strict, relaxed_ok, (1.20 if all_bright else 1.0)

    if sf in ("GOLDEN_HOUR", "SUNSET"):
        any_strict = any((-4.5 <= da <= 8.5) or (-4.5 <= aa <= 8.5) for da, aa in leg_alts)
        any_relaxed = any((-8.0 <= da <= 12.0) or (-8.0 <= aa <= 12.0) for da, aa in leg_alts)
        first_arr_gh = (-4.5 <= leg_alts[0][1] <= 8.5)
        last_arr_gh = (-4.5 <= leg_alts[-1][1] <= 8.5)
        w_mult = 1.35 if (last_arr_gh or first_arr_gh) else 1.0
        return any_strict, any_relaxed, w_mult

    if sf == "NIGHT":
        all_strict = all(da < -4.5 and aa < -4.5 for da, aa in leg_alts)
        night_arrs = sum(1 for _, aa in leg_alts if aa < -4.5)
        needed = (len(leg_alts) + 1) // 2
        relaxed_ok = all_strict or (night_arrs >= needed and leg_alts[-1][1] < -4.5)
        return all_strict, relaxed_ok, 1.0

    return True, True, 1.0


# ==============================================================================
# 3B. MULTI-DIMENSIONAL LOGBOOK + SESSION ANTI-REPETITION COOLDOWN ENGINE
# ==============================================================================
# Dual-decay recency formula: r(k, dt_days) = exp(-k / tau_flights) * exp(-dt_days / tau_days)
# Probabilistic union across hits: eff_r = 1 - prod(1 - r_i), w = 1 - (1 - p_min) * eff_r
_COOLDOWN_DIM_PARAMS = {
    "route": (0.04, 12.0, 21.0),
    "airport": (0.22, 7.0, 14.0),
    "country_pair": (0.30, 6.0, 12.0),
    "region": (0.45, 5.0, 10.0),
    "airline": (0.50, 4.0, 10.0),
    "aircraft": (0.52, 4.0, 10.0),
}
_SESSION_DIM_PARAMS = {
    "rot_sig": (0.02, 6.0),
    "route": (0.02, 6.0),
    "airport": (0.35, 6.0),
    "airline": (0.35, 6.0),
    "aircraft": (0.65, 6.0),
}


def _accum_recency_map(target_map: dict, key, recency: float) -> None:
    if not key or recency <= 1e-6:
        return
    r = max(0.0, min(1.0, float(recency)))
    prev_surv = target_map.get(key, 1.0)
    target_map[key] = prev_surv * (1.0 - r)


def _eval_dim_weight(surv_map: dict, key, p_min: float) -> float:
    if not key or key not in surv_map:
        return 1.0
    eff_r = 1.0 - float(surv_map[key])
    return max(p_min, 1.0 - (1.0 - p_min) * eff_r)


def _weighted_geomean(pairs: list) -> float:
    """Computes weighted geometric mean of (value, weight) pairs cleanly without underflow."""
    if not pairs:
        return 1.0
    num = 0.0
    den = 0.0
    for val, wt in pairs:
        w = float(wt)
        if w <= 0.0:
            continue
        num += w * math.log(max(1e-6, float(val)))
        den += w
    if den <= 0.0:
        return 1.0
    return math.exp(num / den)


def _build_logbook_cooldown_profile(
    recent_flights: list,
    session_history: list,
    now_ts: float = None,
) -> dict:
    """
    Pre-aggregates Logbook completed flights (dual-decay by flight index k and elapsed days)
    and RAM session Surprise Me history (1-4 leg rotations) into O(1) lookup weight tables.
    Empty histories yield neutral factor 1.0 on every dimension.
    """
    ts_now = float(now_ts) if now_ts is not None else time.time()
    lb_maps = {
        "route": {},
        "airport": {},
        "country_pair": {},
        "region": {},
        "airline": {},
        "aircraft": {},
    }
    sess_maps = {
        "rot_sig": {},
        "route": {},
        "airport": {},
        "airline": {},
        "aircraft": {},
    }

    for k, row in enumerate(recent_flights or []):
        if not isinstance(row, dict):
            continue
        c_ts = row.get("completed_unix_ts")
        if c_ts is not None:
            try:
                dt_days = max(0.0, (ts_now - float(c_ts)) / 86400.0)
            except Exception:
                dt_days = 0.0
        else:
            dt_days = 0.0

        dep_ic = str(row.get("dep_icao") or "").strip().upper()
        arr_ic = str(row.get("arr_icao") or "").strip().upper()
        dep_c = str(row.get("dep_country") or "").strip().upper()
        arr_c = str(row.get("arr_country") or "").strip().upper()
        dep_r = str(row.get("dep_region") or "").strip() or _country_to_region_code(dep_c)
        arr_r = str(row.get("arr_region") or "").strip() or _country_to_region_code(arr_c)
        al_ic = str(row.get("airline_icao") or "").strip().upper()
        ac_ic = str(row.get("aircraft_icao") or "").strip().upper()

        if dep_ic and arr_ic:
            _, tv, td = _COOLDOWN_DIM_PARAMS["route"]
            _accum_recency_map(lb_maps["route"], frozenset((dep_ic, arr_ic)), math.exp(-k / tv) * math.exp(-dt_days / td))

        _, tv, td = _COOLDOWN_DIM_PARAMS["airport"]
        r_ap = math.exp(-k / tv) * math.exp(-dt_days / td)
        for ic in ({dep_ic, arr_ic} - {""}):
            _accum_recency_map(lb_maps["airport"], ic, r_ap)

        if dep_c and arr_c:
            _, tv, td = _COOLDOWN_DIM_PARAMS["country_pair"]
            _accum_recency_map(lb_maps["country_pair"], frozenset((dep_c, arr_c)), math.exp(-k / tv) * math.exp(-dt_days / td))

        _, tv, td = _COOLDOWN_DIM_PARAMS["region"]
        r_reg = math.exp(-k / tv) * math.exp(-dt_days / td)
        for rg in ({dep_r, arr_r} - {""}):
            _accum_recency_map(lb_maps["region"], rg, r_reg)

        if al_ic:
            _, tv, td = _COOLDOWN_DIM_PARAMS["airline"]
            _accum_recency_map(lb_maps["airline"], al_ic, math.exp(-k / tv) * math.exp(-dt_days / td))

        if ac_ic:
            _, tv, td = _COOLDOWN_DIM_PARAMS["aircraft"]
            _accum_recency_map(lb_maps["aircraft"], ac_ic, math.exp(-k / tv) * math.exp(-dt_days / td))

    for s, srow in enumerate((session_history or [])[:_SURPRISE_SESSION_MAX]):
        if not isinstance(srow, dict):
            continue
        al_ic = str(srow.get("airline_icao") or "").strip().upper()
        ac_ic = str(srow.get("aircraft_icao") or "").strip().upper()
        raw_pairs = srow.get("route_pairs")
        pair_set = set()
        stop_set = set()
        if isinstance(raw_pairs, (list, tuple)) and raw_pairs:
            for pair in raw_pairs:
                if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                    d_ic = str(pair[0] or "").strip().upper()
                    a_ic = str(pair[1] or "").strip().upper()
                    if d_ic and a_ic:
                        pair_set.add(frozenset((d_ic, a_ic)))
                        stop_set.add(d_ic)
                        stop_set.add(a_ic)
        if not pair_set:
            dep_ic = str(srow.get("dep_icao") or "").strip().upper()
            arr_ic = str(srow.get("arr_icao") or "").strip().upper()
            if dep_ic and arr_ic:
                pair_set.add(frozenset((dep_ic, arr_ic)))
                stop_set.add(dep_ic)
                stop_set.add(arr_ic)

        _, ts_rot = _SESSION_DIM_PARAMS["rot_sig"]
        r_rot = math.exp(-s / ts_rot)
        if pair_set:
            _accum_recency_map(sess_maps["rot_sig"], (al_ic, frozenset(pair_set)), r_rot)
            _, ts_rt = _SESSION_DIM_PARAMS["route"]
            r_rt = math.exp(-s / ts_rt)
            for pkey in pair_set:
                _accum_recency_map(sess_maps["route"], pkey, r_rt)
        _, ts_ap = _SESSION_DIM_PARAMS["airport"]
        r_sap = math.exp(-s / ts_ap)
        for ic in stop_set:
            _accum_recency_map(sess_maps["airport"], ic, r_sap)
        if al_ic:
            _, ts_al = _SESSION_DIM_PARAMS["airline"]
            _accum_recency_map(sess_maps["airline"], al_ic, math.exp(-s / ts_al))
        if ac_ic:
            _, ts_ac = _SESSION_DIM_PARAMS["aircraft"]
            _accum_recency_map(sess_maps["aircraft"], ac_ic, math.exp(-s / ts_ac))

    return {"lb": lb_maps, "sess": sess_maps}


def _compute_aircraft_cooldown_weight(aircraft_icao: str, profile: dict) -> float:
    """Returns combined Logbook + Session cooldown multiplier for an aircraft ICAO type."""
    if not profile or not aircraft_icao:
        return 1.0
    ac = str(aircraft_icao).strip().upper()
    w_lb = _eval_dim_weight(profile["lb"]["aircraft"], ac, _COOLDOWN_DIM_PARAMS["aircraft"][0])
    w_sess = _eval_dim_weight(profile["sess"]["aircraft"], ac, _SESSION_DIM_PARAMS["aircraft"][0])
    return max(0.05, w_lb * w_sess)


def compute_rotation_cooldown_weight(
    legs: list,
    stops_icaos: list,
    ap_meta_by_icao: dict,
    airline_icao: str,
    aircraft_icao: str,
    profile: dict,
    pinned_origin_icao: str = "",
) -> float:
    """
    Deduplicated multi-leg Logbook + Session anti-repetition weight across 1 to 4 legs.
    Uses geometric means over distinct route pairs, distinct airports (weighting spokes 2x vs hub/pinned origin 1x
    so Hub A in A->B->A->C->A or pinned LDDU is NEVER self-penalized), distinct country pairs & regions,
    and single airline + aircraft + rotation-signature multipliers. Strictly >= 1e-4 (zero deadlock).
    """
    if not profile or not legs:
        return 1.0
    if len(legs) == 1:
        lg0 = legs[0]
        dm = ap_meta_by_icao.get(lg0["dep_icao"]) or {}
        am = ap_meta_by_icao.get(lg0["arr_icao"]) or {}
        dep_c = str(dm.get("country") or "").strip().upper()
        arr_c = str(am.get("country") or "").strip().upper()
        return _compute_candidate_cooldown_weight(
            lg0["dep_icao"], lg0["arr_icao"],
            dep_c, arr_c,
            _country_to_region_code(dep_c), _country_to_region_code(arr_c),
            airline_icao, aircraft_icao, profile,
        )

    lb = profile["lb"]
    sess = profile["sess"]
    al_ic = str(airline_icao or "").strip().upper()
    ac_ic = str(aircraft_icao or "").strip().upper()
    pinned_ic = str(pinned_origin_icao or "").strip().upper()

    # 1. Deduplicated undirected route pairs
    unique_pairs = []
    seen_p = set()
    unique_cpairs = []
    seen_cp = set()
    for lg in legs:
        d_ic = str(lg.get("dep_icao") or "").strip().upper()
        a_ic = str(lg.get("arr_icao") or "").strip().upper()
        if d_ic and a_ic:
            pk = frozenset((d_ic, a_ic))
            if pk not in seen_p:
                seen_p.add(pk)
                unique_pairs.append(pk)
            dc = str((ap_meta_by_icao.get(d_ic) or {}).get("country") or "").strip().upper()
            ac = str((ap_meta_by_icao.get(a_ic) or {}).get("country") or "").strip().upper()
            if dc and ac:
                cpk = frozenset((dc, ac))
                if cpk not in seen_cp:
                    seen_cp.add(cpk)
                    unique_cpairs.append(cpk)

    # Identify hub / anchor airport (pinned origin OR airport appearing >= 2 times in stops)
    stop_counts = {}
    for ic in stops_icaos:
        stop_counts[ic] = stop_counts.get(ic, 0) + 1
    hub_anchors = {ic for ic, cnt in stop_counts.items() if cnt >= 2}
    if pinned_ic:
        hub_anchors.add(pinned_ic)

    unique_stops = list(stop_counts.keys())
    unique_regions = []
    seen_reg = set()
    for ic in unique_stops:
        c = str((ap_meta_by_icao.get(ic) or {}).get("country") or "").strip().upper()
        rg = _country_to_region_code(c)
        if rg and rg not in seen_reg:
            seen_reg.add(rg)
            unique_regions.append(rg)

    w_lb_route = _weighted_geomean([
        (_eval_dim_weight(lb["route"], pk, _COOLDOWN_DIM_PARAMS["route"][0]), 1.0)
        for pk in unique_pairs
    ])
    w_lb_ap = _weighted_geomean([
        (_eval_dim_weight(lb["airport"], ic, _COOLDOWN_DIM_PARAMS["airport"][0]), 1.0 if ic in hub_anchors else 2.0)
        for ic in unique_stops
    ])
    w_lb_cpair = _weighted_geomean([
        (_eval_dim_weight(lb["country_pair"], cpk, _COOLDOWN_DIM_PARAMS["country_pair"][0]), 1.0)
        for cpk in unique_cpairs
    ])
    w_lb_region = _weighted_geomean([
        (_eval_dim_weight(lb["region"], rg, _COOLDOWN_DIM_PARAMS["region"][0]), 1.0)
        for rg in unique_regions
    ])
    w_lb_airline = _eval_dim_weight(lb["airline"], al_ic, _COOLDOWN_DIM_PARAMS["airline"][0])
    w_lb_aircraft = _eval_dim_weight(lb["aircraft"], ac_ic, _COOLDOWN_DIM_PARAMS["aircraft"][0])

    # Session RAM anti-repetition (rotation signature + distinct route pairs + spoke airports + airline + aircraft)
    rot_sig_key = (al_ic, frozenset(unique_pairs)) if unique_pairs else None
    w_s_rot = _eval_dim_weight(sess["rot_sig"], rot_sig_key, _SESSION_DIM_PARAMS["rot_sig"][0])
    w_s_route = _weighted_geomean([
        (_eval_dim_weight(sess["route"], pk, _SESSION_DIM_PARAMS["route"][0]), 1.0)
        for pk in unique_pairs
    ])
    w_s_ap = _weighted_geomean([
        (_eval_dim_weight(sess["airport"], ic, _SESSION_DIM_PARAMS["airport"][0]), 1.0 if ic in hub_anchors else 2.0)
        for ic in unique_stops
    ])
    w_s_airline = _eval_dim_weight(sess["airline"], al_ic, _SESSION_DIM_PARAMS["airline"][0])
    w_s_aircraft = _eval_dim_weight(sess["aircraft"], ac_ic, _SESSION_DIM_PARAMS["aircraft"][0])

    # Apply route + 2-slot-equivalent airport penalty cleanly (matching 1-leg scale without over-crushing 4-leg hubs)
    total = (
        w_lb_route * (w_lb_ap ** 1.5) * w_lb_cpair * w_lb_region * w_lb_airline * w_lb_aircraft
        * w_s_rot * math.sqrt(w_s_route) * w_s_ap * w_s_airline * w_s_aircraft
    )
    return max(1e-4, total)


def _compute_candidate_cooldown_weight(
    dep_icao: str,
    arr_icao: str,
    dep_country: str,
    arr_country: str,
    dep_region: str,
    arr_region: str,
    airline_icao: str,
    aircraft_icao: str,
    profile: dict,
) -> float:
    """
    Computes the full multiplicative Logbook + Session anti-repetition weight across all 6 Logbook dimensions
    plus the RAM session ring. Strictly bounded >= 1e-4 (zero deadlock guaranteed).
    """
    if not profile:
        return 1.0
    lb = profile["lb"]
    sess = profile["sess"]

    dep_ic = str(dep_icao or "").strip().upper()
    arr_ic = str(arr_icao or "").strip().upper()
    dep_c = str(dep_country or "").strip().upper()
    arr_c = str(arr_country or "").strip().upper()
    dep_r = str(dep_region or "").strip() or _country_to_region_code(dep_c)
    arr_r = str(arr_region or "").strip() or _country_to_region_code(arr_c)
    al_ic = str(airline_icao or "").strip().upper()
    ac_ic = str(aircraft_icao or "").strip().upper()

    w_route = _eval_dim_weight(lb["route"], frozenset((dep_ic, arr_ic)) if (dep_ic and arr_ic) else None, _COOLDOWN_DIM_PARAMS["route"][0])
    w_dep = _eval_dim_weight(lb["airport"], dep_ic, _COOLDOWN_DIM_PARAMS["airport"][0])
    w_arr = _eval_dim_weight(lb["airport"], arr_ic, _COOLDOWN_DIM_PARAMS["airport"][0])
    w_cpair = _eval_dim_weight(lb["country_pair"], frozenset((dep_c, arr_c)) if (dep_c and arr_c) else None, _COOLDOWN_DIM_PARAMS["country_pair"][0])

    if dep_r and arr_r:
        w_dr = _eval_dim_weight(lb["region"], dep_r, _COOLDOWN_DIM_PARAMS["region"][0])
        w_ar = _eval_dim_weight(lb["region"], arr_r, _COOLDOWN_DIM_PARAMS["region"][0])
        w_region = w_dr if (dep_r == arr_r) else math.sqrt(w_dr * w_ar)
    elif dep_r or arr_r:
        w_region = _eval_dim_weight(lb["region"], dep_r or arr_r, _COOLDOWN_DIM_PARAMS["region"][0])
    else:
        w_region = 1.0

    w_airline = _eval_dim_weight(lb["airline"], al_ic, _COOLDOWN_DIM_PARAMS["airline"][0])
    w_aircraft = _eval_dim_weight(lb["aircraft"], ac_ic, _COOLDOWN_DIM_PARAMS["aircraft"][0])

    w_s_route = _eval_dim_weight(sess["route"], frozenset((dep_ic, arr_ic)) if (dep_ic and arr_ic) else None, _SESSION_DIM_PARAMS["route"][0])
    w_s_dep = _eval_dim_weight(sess["airport"], dep_ic, _SESSION_DIM_PARAMS["airport"][0])
    w_s_arr = _eval_dim_weight(sess["airport"], arr_ic, _SESSION_DIM_PARAMS["airport"][0])
    w_s_airline = _eval_dim_weight(sess["airline"], al_ic, _SESSION_DIM_PARAMS["airline"][0])
    w_s_aircraft = _eval_dim_weight(sess["aircraft"], ac_ic, _SESSION_DIM_PARAMS["aircraft"][0])

    total = (
        w_route * w_dep * w_arr * w_cpair * w_region * w_airline * w_aircraft
        * w_s_route * w_s_dep * w_s_arr * w_s_airline * w_s_aircraft
    )
    return max(1e-4, total)


# ==============================================================================
# 4. GLOBAL "INSTANT FLIGHT FINDER" & MULTI-LEG ROTATION ENGINE (PHASE 3)
# ==============================================================================
def _classify_installed_airport_category(ap):
    """Classifies an airport dict from installed_airports.json into PAYWARE / FREEWARE / ASOBO / DEFAULT (including parked/disabled custom sources)."""
    if not isinstance(ap, dict):
        return "DEFAULT"
    p_type = str(ap.get("pricing_type") or "").strip()
    p_low = p_type.lower()
    folder_low = str(ap.get("folder_name") or ap.get("package_name") or "").lower()
    vendor_low = str(ap.get("vendor") or ap.get("creator") or "").lower()

    if p_low == "payware" or ap.get("is_payware"):
        return "PAYWARE"
    if (
        p_low == "asobo"
        or ap.get("is_asobo_official")
        or "microsoft / asobo" in vendor_low
        or "asobo-airport-" in folder_low
        or "microsoft-airport-" in folder_low
    ):
        return "ASOBO"
    if (
        "freeware" in p_low
        or "flightsim.to" in p_low
        or (ap.get("is_custom") and p_low != "default")
    ):
        return "FREEWARE"
    if p_low and p_low != "default":
        return "FREEWARE"

    # Also check all_sources so sceneries currently parked (.disabled) by Route Optimizer still count as owned Payware/Freeware/Asobo
    all_srcs = ap.get("all_sources")
    if isinstance(all_srcs, list) and all_srcs:
        has_asobo = False
        has_freeware = False
        for s in all_srcs:
            if not isinstance(s, dict):
                continue
            sp_low = str(s.get("pricing_type") or "").strip().lower()
            sfolder_low = str(s.get("folder_name") or s.get("package_name") or "").lower()
            svendor_low = str(s.get("vendor") or s.get("creator") or "").lower()
            if sp_low == "default" or sfolder_low.startswith("msfs-default-") or s.get("is_default"):
                continue
            if sp_low == "payware" or s.get("is_payware"):
                return "PAYWARE"
            if (
                sp_low == "asobo"
                or s.get("is_asobo_official")
                or "microsoft / asobo" in svendor_low
                or "asobo-airport-" in sfolder_low
                or "microsoft-airport-" in sfolder_low
            ):
                has_asobo = True
            else:
                has_freeware = True
        if has_freeware:
            return "FREEWARE"
        if has_asobo:
            return "ASOBO"

    return "DEFAULT"


_SCENERY_LOOKUP_CACHE = {"mtime": 0.0, "data": {}}


def _load_installed_scenery_lookup(ap_geo, visits_map):
    """Builds a fast lookup dict of all airports with their scenery category, ownership, and visit status (cached by file mtime)."""
    global _SCENERY_LOOKUP_CACHE
    mtime = 0.0
    if os.path.exists(OUTPUT_JSON_PATH):
        try:
            mtime = os.path.getmtime(OUTPUT_JSON_PATH)
        except Exception:
            mtime = 0.0

    cached_lookup = _SCENERY_LOOKUP_CACHE.get("data")
    if cached_lookup and _SCENERY_LOOKUP_CACHE.get("mtime") == mtime:
        # Refresh visit counts in-place in < 1ms
        for ic, meta in cached_lookup.items():
            v_entry = visits_map.get(ic)
            v_cnt = int(v_entry.get("visit_count", 0) or 0) if isinstance(v_entry, dict) else 0
            meta["visit_count"] = v_cnt
            meta["last_visited_at"] = v_entry.get("last_visited_at") if isinstance(v_entry, dict) else None
            meta["is_unvisited"] = (v_cnt == 0)
        return cached_lookup

    lookup = {}
    if os.path.exists(OUTPUT_JSON_PATH):
        try:
            with open(OUTPUT_JSON_PATH, "r", encoding="utf-8") as f:
                arr = json.load(f)
            if isinstance(arr, list):
                for ap in arr:
                    if not isinstance(ap, dict):
                        continue
                    ic = str(ap.get("icao") or "").strip().upper()
                    if not ic:
                        continue
                    cat = _classify_installed_airport_category(ap)
                    is_owned = cat in ("PAYWARE", "FREEWARE", "ASOBO") or bool(ap.get("is_custom"))
                    v_entry = visits_map.get(ic) or {}
                    v_cnt = int(v_entry.get("visit_count", ap.get("visit_count", 0)) or 0)
                    geo = ap_geo.get(ic) or {}
                    vendor = str(ap.get("vendor") or ap.get("creator") or ap.get("world_update_name") or "").strip()
                    if not vendor or vendor.lower() == "unknown":
                        vendor = "Payware Addon" if cat == "PAYWARE" else ("Asobo Handcrafted" if cat == "ASOBO" else ("Community Addon" if cat == "FREEWARE" else "MSFS Default"))
                    lookup[ic] = {
                        "icao": ic,
                        "name": str(ap.get("name") or geo.get("name") or ic),
                        "city": str(ap.get("city") or geo.get("city") or ""),
                        "country": str(ap.get("country") or geo.get("country") or ""),
                        "lat": float(ap.get("lat") if ap.get("lat") is not None else geo.get("lat", 0.0)),
                        "lon": float(ap.get("lon") if ap.get("lon") is not None else geo.get("lon", 0.0)),
                        "category": cat,
                        "is_owned": is_owned,
                        "vendor": vendor,
                        "visit_count": v_cnt,
                        "last_visited_at": v_entry.get("last_visited_at") or ap.get("last_visited_at"),
                        "is_unvisited": (v_cnt == 0),
                    }
            _SCENERY_LOOKUP_CACHE = {"mtime": mtime, "data": lookup}
        except Exception as e:
            print(f"[DispatchEngine] Notice reading installed_airports.json: {e}")

    return lookup


def _get_airport_meta(icao, scenery_lookup, ap_geo, visits_map):
    """Returns enriched airport metadata from scenery_lookup or falls back to static ap_geo."""
    ic = str(icao or "").strip().upper()
    if ic in scenery_lookup:
        return scenery_lookup[ic]
    geo = ap_geo.get(ic) or {}
    v_entry = visits_map.get(ic) or {}
    v_cnt = int(v_entry.get("visit_count", 0) or 0)
    meta = {
        "icao": ic,
        "name": str(geo.get("name") or ic),
        "city": str(geo.get("city") or ""),
        "country": str(geo.get("country") or ""),
        "lat": float(geo.get("lat", 0.0)),
        "lon": float(geo.get("lon", 0.0)),
        "category": "DEFAULT",
        "is_owned": False,
        "vendor": "MSFS Default",
        "visit_count": v_cnt,
        "last_visited_at": v_entry.get("last_visited_at"),
        "is_unvisited": (v_cnt == 0),
    }
    scenery_lookup[ic] = meta
    return meta


_AIRLINE_HANGAR_INDEX_CACHE = {"sig": None, "data": {}}


def _build_airline_hangar_index(unique_airlines, hangar_state):
    """Pre-indexes all active airlines against non-hidden enabled Hangar liveries and fleet families (cached across identical Hangar states)."""
    hangar_aircraft = [
        ac for ac in (hangar_state.get("aircraft") or [])
        if not ac.get("is_hidden") and ac.get("is_installed", True) and (ac.get("is_active", True) is not False)
    ]
    cache_sig = (
        len(unique_airlines),
        tuple(sorted(unique_airlines)),
        tuple(
            (
                ac.get("id"),
                tuple(
                    (liv.get("livery_key"), liv.get("airline_icao"), liv.get("is_enabled", True))
                    for liv in (ac.get("liveries") or [])
                ),
            )
            for ac in hangar_aircraft
        ),
    )
    if _AIRLINE_HANGAR_INDEX_CACHE["sig"] == cache_sig:
        return {k: dict(v) for k, v in _AIRLINE_HANGAR_INDEX_CACHE["data"].items()}

    index = {}

    for airline_name in unique_airlines:
        s_al_clean = str(airline_name or "").strip()
        if not s_al_clean:
            continue
        matched_airline = hangar_scanner.resolve_airline_2tier(
            {
                "icao_airline": s_al_clean.upper() if (len(s_al_clean) == 3 and s_al_clean.isalpha()) else "",
                "atc_airline": s_al_clean,
                "title": s_al_clean,
            }
        )
        target_airline_icao = (matched_airline.get("airline_icao") or matched_airline.get("icao") or "") if matched_airline else ""
        target_airline_iata = (matched_airline.get("airline_iata") or matched_airline.get("iata") or "") if matched_airline else ""
        target_sister_icaos = AIRLINE_BRAND_SISTER_ICAOS.get(
            target_airline_icao,
            {target_airline_icao} if target_airline_icao else set(),
        )
        target_airline_name_low = s_al_clean.lower()

        user_livery_aircraft_ids = set()
        user_livery_families = []
        matching_liveries = []

        for ac_entry in hangar_aircraft:
            ac_id = ac_entry.get("id")
            ac_fam = ac_entry.get("family_group")
            for liv in (ac_entry.get("liveries") or []):
                if liv.get("is_enabled") is False:
                    continue
                liv_icao = str(liv.get("airline_icao") or "").upper()
                liv_name_low = str(liv.get("airline_name") or "").lower()
                liv_route_names = [str(n).lower() for n in (liv.get("route_db_names") or [])]
                is_match = False
                if target_sister_icaos and liv_icao in target_sister_icaos:
                    is_match = True
                elif target_airline_name_low and (
                    (liv_name_low and target_airline_name_low == liv_name_low)
                    or target_airline_name_low in liv_route_names
                ):
                    is_match = True
                if is_match:
                    user_livery_aircraft_ids.add(ac_id)
                    if ac_fam and ac_fam not in user_livery_families:
                        user_livery_families.append(ac_fam)
                    matching_liveries.append({
                        "aircraft_id": ac_id,
                        "aircraft_name": ac_entry.get("name"),
                        "icao_type": ac_entry.get("icao_type"),
                        "livery_key": liv.get("livery_key", ""),
                        "title": liv.get("title"),
                        "registration": liv.get("registration", ""),
                        "selcal": liv.get("selcal", ""),
                        "engine_variant": liv.get("engine_variant", ""),
                        "wingtip_variant": liv.get("wingtip_variant", ""),
                        "simbrief_saved_match": liv.get("simbrief_saved_match"),
                        "airline_icao": liv_icao,
                        "airline_iata": liv.get("airline_iata", ""),
                        "airline_name": liv.get("airline_name", ""),
                    })

        base_fleet = list(AIRLINE_FLEET_BY_ICAO.get(target_airline_icao, []))
        exact_icaos = list(AIRLINE_EXACT_ICAOS_BY_ICAO.get(target_airline_icao, []))
        if not exact_icaos:
            for fam in user_livery_families:
                if fam and fam not in base_fleet:
                    base_fleet.insert(0, fam)

        index[airline_name] = {
            "airline_name": airline_name,
            "airline_icao": target_airline_icao,
            "airline_iata": target_airline_iata,
            "base_fleet": base_fleet,
            "exact_icaos": exact_icaos,
            "user_livery_aircraft_ids": user_livery_aircraft_ids,
            "user_livery_families": user_livery_families,
            "matching_liveries": matching_liveries,
            "has_any_livery": len(matching_liveries) > 0,
        }
    _AIRLINE_HANGAR_INDEX_CACHE["sig"] = cache_sig
    _AIRLINE_HANGAR_INDEX_CACHE["data"] = index
    return {k: dict(v) for k, v in index.items()}


_HANGAR_STATE_FAST_CACHE = {"fn_id": 0, "ts": 0.0, "mtime_sig": (0.0, 0.0), "data": None}


def invalidate_hangar_caches():
    """Immediately purges fast Hangar & Airline-Hangar caches whenever user hides/unhides aircraft or edits liveries."""
    _HANGAR_STATE_FAST_CACHE["data"] = None
    _HANGAR_STATE_FAST_CACHE["ts"] = 0.0
    _HANGAR_STATE_FAST_CACHE["mtime_sig"] = (0.0, 0.0)
    _AIRLINE_HANGAR_INDEX_CACHE["sig"] = None
    _AIRLINE_HANGAR_INDEX_CACHE["data"] = {}


def _get_fast_hangar_state():
    """Returns hangar_state with a safe 2.5s TTL cache invalidated immediately on hangar_cache.json OR settings.json change."""
    fn = hangar_scanner.get_hangar_state
    fn_id = id(fn)
    now = time.time()
    cache_path = getattr(hangar_scanner, "HANGAR_CACHE_JSON_PATH", "") or getattr(hangar_scanner, "HANGAR_CACHE_PATH", "")
    settings_path = ""
    try:
        from scanner import SETTINGS_FILE as _SCX_SETTINGS_FILE
        settings_path = _SCX_SETTINGS_FILE
    except Exception:
        udir = getattr(hangar_scanner, "USER_DATA_DIR", "")
        if udir:
            settings_path = os.path.join(udir, "settings.json")
    c_mtime = 0.0
    s_mtime = 0.0
    if cache_path and os.path.exists(cache_path):
        try:
            c_mtime = os.path.getmtime(cache_path)
        except Exception:
            c_mtime = 0.0
    if settings_path and os.path.exists(settings_path):
        try:
            s_mtime = os.path.getmtime(settings_path)
        except Exception:
            s_mtime = 0.0
    mtime_sig = (c_mtime, s_mtime)
    if (
        _HANGAR_STATE_FAST_CACHE["data"] is not None
        and _HANGAR_STATE_FAST_CACHE["fn_id"] == fn_id
        and _HANGAR_STATE_FAST_CACHE["mtime_sig"] == mtime_sig
        and (now - _HANGAR_STATE_FAST_CACHE["ts"]) < 2.5
    ):
        return _HANGAR_STATE_FAST_CACHE["data"]
    data = fn()
    _HANGAR_STATE_FAST_CACHE["fn_id"] = fn_id
    _HANGAR_STATE_FAST_CACHE["ts"] = now
    _HANGAR_STATE_FAST_CACHE["mtime_sig"] = mtime_sig
    _HANGAR_STATE_FAST_CACHE["data"] = data
    return data


# ---------------------------------------------------------------------------
# Steps of search_global_dispatch_flights (Smart Dispatch search).
# Extracted verbatim; tests/test_dispatch_search_golden.py checks 17 searches end to end.
# ---------------------------------------------------------------------------

def _dispatch_active_hangar_catalog(
    filters,
    hangar_state,
):
    """Active, non-hidden Hangar aircraft (or the base catalog when the Hangar is empty), with favorite and installed ids."""
    raw_excluded_ids = filters.get("excluded_aircraft_ids")
    explicit_excluded_ids = (
        {str(x).strip() for x in raw_excluded_ids if x}
        if isinstance(raw_excluded_ids, (list, tuple, set))
        else set()
    )
    hidden_ids = (
        set(hangar_state.get("hidden_aircraft_ids") or [])
        | {ac["id"] for ac in (hangar_state.get("aircraft") or []) if ac.get("is_hidden") or (ac.get("is_active") is False)}
        | explicit_excluded_ids
    )
    active_hangar_list = [
        ac for ac in (hangar_state.get("aircraft") or [])
        if ac.get("id") not in hidden_ids
        and not ac.get("is_hidden")
        and ac.get("is_installed", True)
        and (ac.get("is_active", True) is not False)
    ]
    effective_hangar_state = dict(hangar_state)
    effective_hangar_state["aircraft"] = active_hangar_list
    effective_hangar_state["hidden_aircraft_ids"] = sorted(hidden_ids)

    if active_hangar_list:
        catalog_list = active_hangar_list
    else:
        catalog_list = [ac for ac in hangar_scanner.BASE_AIRCRAFT_CATALOG if ac["id"] not in hidden_ids]

    catalog_by_id = {ac["id"]: ac for ac in catalog_list}

    fav_ids = {ac["id"] for ac in catalog_list if ac.get("is_favorite")}
    inst_ids = {ac["id"] for ac in catalog_list if ac.get("is_installed") or ac.get("installed")}
    return catalog_by_id, catalog_list, effective_hangar_state, fav_ids, hidden_ids, inst_ids


def _dispatch_target_aircraft(
    aircraft_filter,
    catalog_by_id,
    catalog_list,
    fav_ids,
    hidden_ids,
    inst_ids,
):
    """Aircraft the search may use, from the aircraft filter (favorites, active Hangar or one specific aircraft)."""
    effective_ac_mode = aircraft_filter.upper()
    target_ac_ids = None
    fallback_notice = None
    if effective_ac_mode == "FAVORITES":
        if fav_ids:
            target_ac_ids = fav_ids
        elif inst_ids:
            target_ac_ids = inst_ids
            fallback_notice = "Using Active Hangar Aircraft (mark favorites in My Hangar to refine)."
        else:
            target_ac_ids = set(catalog_by_id.keys())
    elif effective_ac_mode in ("ACTIVE", "INSTALLED", "ALL") or not effective_ac_mode:
        if inst_ids:
            target_ac_ids = inst_ids
        else:
            target_ac_ids = set(catalog_by_id.keys())
    else:
        # Specific aircraft_id (e.g. "fenix_a320") or icao_type (e.g. "A320") — NEVER match hidden aircraft
        matched_specific = {
            ac["id"]
            for ac in catalog_list
            if (
                ac["id"].lower() == aircraft_filter.lower()
                or str(ac.get("icao_type") or "").upper() == effective_ac_mode
            )
            and ac["id"] not in hidden_ids
        }
        target_ac_ids = matched_specific if matched_specific else (fav_ids or inst_ids or set(catalog_by_id.keys()))

    all_hangar_ids = inst_ids if inst_ids else set(catalog_by_id.keys())
    return all_hangar_ids, fallback_notice, target_ac_ids


def _dispatch_detect_private_charter(
    airline_query,
    all_hangar_ids,
    catalog_by_id,
    target_ac_ids,
):
    """Private charter mode runs only when every selected aircraft is a business jet / GA, or Private Charter is asked for."""
    _private_charter_target_ids = [
        aid for aid in (target_ac_ids or set())
        if _is_private_charter_aircraft(catalog_by_id.get(aid))
    ]
    _explicit_private_airline = airline_query in ("private charter", "private", "pvt", "executive charter")
    use_private_charter_mode = bool(
        (_private_charter_target_ids and len(_private_charter_target_ids) == len(target_ac_ids or set()))
        or (_explicit_private_airline and any(_is_private_charter_aircraft(catalog_by_id.get(aid)) for aid in all_hangar_ids))
    )
    if _explicit_private_airline and not _private_charter_target_ids:
        _private_charter_target_ids = [
            aid for aid in all_hangar_ids if _is_private_charter_aircraft(catalog_by_id.get(aid))
        ]
    return _private_charter_target_ids, use_private_charter_mode


def _dispatch_index_hangar_airlines(
    all_hangar_ids,
    catalog_by_id,
    effective_hangar_state,
    fav_ids,
    routes_db,
    target_ac_ids,
):
    """Indexes every airline of the route database with its liveries and compatible Hangar aircraft."""
    unique_airlines = set()
    for _, al_map in routes_db.items():
        if isinstance(al_map, dict):
            unique_airlines.update(al_map.keys())
    airline_index = _build_airline_hangar_index(unique_airlines, effective_hangar_state)
    for _al_name, _al_info in airline_index.items():
        _liv_h_ids = sorted(
            [ac_id for ac_id in all_hangar_ids if ac_id in _al_info["user_livery_aircraft_ids"]],
            key=lambda i: (i not in fav_ids, str(catalog_by_id.get(i, {}).get("name") or "")),
        )
        _bf = _al_info["base_fleet"]
        _ex_set = set(_al_info.get("exact_icaos") or [])
        if _ex_set:
            _comp_h_ids = sorted(
                [
                    ac_id
                    for ac_id in all_hangar_ids
                    if bool(get_aircraft_covered_icaos(catalog_by_id.get(ac_id, {})) & _ex_set)
                ],
                key=lambda i: (
                    i not in _al_info["user_livery_aircraft_ids"],
                    i not in fav_ids,
                    str(catalog_by_id.get(i, {}).get("name") or ""),
                ),
            )
        else:
            _comp_h_ids = sorted(
                [
                    ac_id
                    for ac_id in all_hangar_ids
                    if ac_id not in NON_AIRLINE_SPECIAL_AIRCRAFT_IDS
                    and (
                        (not _bf)
                        or (catalog_by_id.get(ac_id, {}).get("family_group") in _bf)
                        or (ac_id in _al_info["user_livery_aircraft_ids"])
                    )
                ],
                key=lambda i: (
                    i not in _al_info["user_livery_aircraft_ids"],
                    i not in fav_ids,
                    str(catalog_by_id.get(i, {}).get("name") or ""),
                ),
            )
        _comp_icaos = []
        for _cid in _comp_h_ids:
            _ic_t = catalog_by_id.get(_cid, {}).get("icao_type")
            if _ic_t and _ic_t not in _comp_icaos:
                _comp_icaos.append(_ic_t)
        if not _comp_icaos and _al_info.get("exact_icaos"):
            _comp_icaos = list(_al_info["exact_icaos"][:4])
        _al_info["liv_hangar_ids"] = _liv_h_ids
        _al_info["compat_hangar_ids"] = _comp_h_ids
        _al_info["compat_hangar_set"] = set(_comp_h_ids)
        _al_info["compat_hangar_icaos"] = _comp_icaos[:4]
        _al_info["selected_ac_livery_owned"] = bool(
            target_ac_ids and (_al_info["user_livery_aircraft_ids"] & target_ac_ids)
        )
    return airline_index


# ---------------------------------------------------------------------------
# Helpers that used to be nested inside _search_private_charter_rotations, moved out verbatim.
# The search values they read are bound once with functools.partial where they were defined.
# ---------------------------------------------------------------------------

def _charter_cached_sun_alt(lat_v: float, lon_v: float, ts_v: float, *, _solar_alt_ch) -> float:
    k_s = (round(float(lat_v), 2), round(float(lon_v), 2), int(float(ts_v) // 300))
    v_s = _solar_alt_ch.get(k_s)
    if v_s is not None:
        return v_s
    try:
        alt_d, _, _ = compute_solar_elevation_deg(lat_v, lon_v, ts_v)
    except Exception:
        alt_d = 20.0
    _solar_alt_ch[k_s] = alt_d
    return alt_d


def _charter_eval_leg(
    o_ic: str, o_m: dict, o_rwy: int, d_ic: str, d_m: dict, d_rwy: int, ac_obj: dict,
    *,
    max_dur,
    min_dur,
):
    if o_ic == d_ic:
        return None
    dist_n = haversine_nm(o_m["lat"], o_m["lon"], d_m["lat"], d_m["lon"])
    if dist_n < 15.0:
        return None
    ac_min_rwy = int(ac_obj.get("min_runway_ft") or 3200)
    ac_max_rng = int(ac_obj.get("max_range_nm") or 2000)
    if min(o_rwy, d_rwy) < ac_min_rwy or dist_n > ac_max_rng:
        return None
    dur_m, dur_s = compute_flight_duration(dist_n, ac_obj.get("cruise_kts", 440), dep_icao=o_ic, arr_icao=d_ic)
    if (min_dur > 0 and dur_m < min_dur) or (max_dur < 99999 and dur_m > max_dur):
        return None
    return {
        "dep_icao": o_ic,
        "arr_icao": d_ic,
        "distance_nm": int(round(dist_n)),
        "duration_min": dur_m,
        "duration_str": dur_s,
    }


def _charter_out_legs(
    node_ic: str,
    *,
    _eval_charter_leg,
    adj_ch,
    all_node_map,
    dest_airports,
    primary_charter_ac,
) -> list[dict]:
    if node_ic in adj_ch:
        return adj_ch[node_ic]
    if node_ic not in all_node_map:
        return []
    o_m, o_rwy = all_node_map[node_ic]
    outs = []
    for d_ic, d_m, d_rwy in dest_airports:
        lg_e = _eval_charter_leg(node_ic, o_m, o_rwy, d_ic, d_m, d_rwy, primary_charter_ac)
        if lg_e:
            outs.append(lg_e)
    outs.sort(
        key=lambda lg: (
            not all_node_map[lg["arr_icao"]][0]["is_unvisited"],
            all_node_map[lg["arr_icao"]][0]["category"] != "PAYWARE",
            lg["distance_nm"],
        )
    )
    adj_ch[node_ic] = outs
    return outs


def _charter_build_rotations(
    target_n: int,
    *,
    _get_ch_out,
    adj_ch,
    limit,
    rng_ch,
    shuffle_seed,
    surprise_me,
) -> list[list[dict]]:
    rots_out = []
    seen_sig = set()
    max_rots = max(limit * 4, 240)
    dep_keys = list(adj_ch.keys())
    if surprise_me or shuffle_seed is not None:
        rng_ch.shuffle(dep_keys)
    for a_ic in dep_keys:
        if len(rots_out) >= max_rots:
            break
        out_a = adj_ch.get(a_ic) or []
        if not out_a:
            continue
        if target_n == 1:
            for lg1 in out_a[:24]:
                sig = (lg1["dep_icao"], lg1["arr_icao"])
                if sig not in seen_sig:
                    seen_sig.add(sig)
                    rots_out.append([lg1])
                if len(rots_out) >= max_rots:
                    break
        elif target_n == 2:
            cap_a = 0
            for lg1 in out_a[:12]:
                b_ic = lg1["arr_icao"]
                out_b = _get_ch_out(b_ic)
                if not out_b:
                    continue
                # 2A: Same-day return A -> B -> A
                lg_ba = next((x for x in out_b if x["arr_icao"] == a_ic), None)
                if lg_ba:
                    sig = (a_ic, b_ic, a_ic)
                    if sig not in seen_sig:
                        seen_sig.add(sig)
                        rots_out.append([lg1, lg_ba])
                        cap_a += 1
                # 2B: Multi-stop tour A -> B -> C
                for lg2 in out_b[:4]:
                    c_ic = lg2["arr_icao"]
                    if c_ic in (a_ic, b_ic):
                        continue
                    sig = (a_ic, b_ic, c_ic)
                    if sig not in seen_sig:
                        seen_sig.add(sig)
                        rots_out.append([lg1, lg2])
                        cap_a += 1
                        break
                if cap_a >= 10 or len(rots_out) >= max_rots:
                    break
        elif target_n == 3:
            cap_a = 0
            for lg1 in out_a[:8]:
                b_ic = lg1["arr_icao"]
                out_b = _get_ch_out(b_ic)
                for lg2 in out_b[:6]:
                    c_ic = lg2["arr_icao"]
                    if c_ic in (a_ic, b_ic):
                        continue
                    out_c = _get_ch_out(c_ic)
                    if not out_c:
                        continue
                    lg_ca = next((x for x in out_c if x["arr_icao"] == a_ic), None)
                    if lg_ca:
                        sig = (a_ic, b_ic, c_ic, a_ic)
                        if sig not in seen_sig:
                            seen_sig.add(sig)
                            rots_out.append([lg1, lg2, lg_ca])
                            cap_a += 1
                    else:
                        for lg3 in out_c[:2]:
                            d_ic = lg3["arr_icao"]
                            if d_ic in (a_ic, b_ic, c_ic):
                                continue
                            sig = (a_ic, b_ic, c_ic, d_ic)
                            if sig not in seen_sig:
                                seen_sig.add(sig)
                                rots_out.append([lg1, lg2, lg3])
                                cap_a += 1
                                break
                    if cap_a >= 8 or len(rots_out) >= max_rots:
                        break
                if cap_a >= 8 or len(rots_out) >= max_rots:
                    break
        else:  # target_n == 4
            cap_a = 0
            for lg1 in out_a[:6]:
                b_ic = lg1["arr_icao"]
                out_b = _get_ch_out(b_ic)
                for lg2 in out_b[:5]:
                    c_ic = lg2["arr_icao"]
                    if c_ic in (a_ic, b_ic):
                        continue
                    out_c = _get_ch_out(c_ic)
                    for lg3 in out_c[:4]:
                        d_ic = lg3["arr_icao"]
                        if d_ic in (a_ic, b_ic, c_ic):
                            continue
                        out_d = _get_ch_out(d_ic)
                        if not out_d:
                            continue
                        lg_da = next((x for x in out_d if x["arr_icao"] == a_ic), None)
                        if lg_da:
                            sig = (a_ic, b_ic, c_ic, d_ic, a_ic)
                            if sig not in seen_sig:
                                seen_sig.add(sig)
                                rots_out.append([lg1, lg2, lg3, lg_da])
                                cap_a += 1
                        else:
                            for lg4 in out_d[:2]:
                                e_ic = lg4["arr_icao"]
                                if e_ic in (a_ic, b_ic, c_ic, d_ic):
                                    continue
                                sig = (a_ic, b_ic, c_ic, d_ic, e_ic)
                                if sig not in seen_sig:
                                    seen_sig.add(sig)
                                    rots_out.append([lg1, lg2, lg3, lg4])
                                    cap_a += 1
                                    break
                        if cap_a >= 6 or len(rots_out) >= max_rots:
                            break
                    if cap_a >= 6 or len(rots_out) >= max_rots:
                        break
                if cap_a >= 6 or len(rots_out) >= max_rots:
                    break
    return rots_out


# ---------------------------------------------------------------------------
# Steps of _search_private_charter_rotations (Smart Dispatch, private charter mode).
# Extracted verbatim; tests/test_dispatch_search_golden.py covers it with the private_charter cases.
# ---------------------------------------------------------------------------

def _charter_candidate_airports(
    _airport_matches_dep_scope,
    _airport_matches_dest_scope,
    allow_default_sceneries,
    ap_geo,
    arr_icao_filter,
    charter_ac_list,
    dep_icao_filter,
    dep_mode,
    has_arr_icao,
    rwy_max,
    scenery_lookup,
    shuffle_seed,
    visits_map,
):
    """Departure and destination airports a business jet / GA aircraft can use (installed sceneries, plus the default ones when allowed)."""
    primary_charter_ac = charter_ac_list[0]
    min_rwy_any = min(int(a.get("min_runway_ft") or 3200) for a in charter_ac_list)
    max_rng_any = max(int(a.get("max_range_nm") or 2000) for a in charter_ac_list)

    # Build eligible airport candidate set from installed sceneries (+ ap_geo when Default allowed)
    cand_icaos_set = set(scenery_lookup.keys())
    if dep_mode == "SPECIFIC" and dep_icao_filter and dep_icao_filter in ap_geo:
        cand_icaos_set.add(dep_icao_filter)
    if has_arr_icao and arr_icao_filter in ap_geo:
        cand_icaos_set.add(arr_icao_filter)
    if allow_default_sceneries:
        anchor_geo = ap_geo.get(dep_icao_filter) if dep_mode == "SPECIFIC" else None
        for ic_g, g_info in ap_geo.items():
            if ic_g in cand_icaos_set or is_commercial_closed_airport(ic_g, ap_geo):
                continue
            rwy_g = int(rwy_max.get(ic_g, 0) or 0)
            if rwy_g < min_rwy_any:
                continue
            if anchor_geo and anchor_geo.get("lat") is not None and g_info.get("lat") is not None:
                if haversine_nm(anchor_geo["lat"], anchor_geo["lon"], g_info["lat"], g_info["lon"]) > max_rng_any:
                    continue
            cand_icaos_set.add(ic_g)
            if len(cand_icaos_set) >= 1800:
                break

    dep_airports = []
    dest_airports = []
    meta_by_ic = {}
    # sorted(): a set's order changes between app launches, so the same shuffle seed gave different charters
    for ic in sorted(cand_icaos_set):
        if not ic or is_commercial_closed_airport(ic, ap_geo):
            continue
        g = ap_geo.get(ic)
        if not g or g.get("lat") is None or g.get("lon") is None:
            continue
        ap_m = _get_airport_meta(ic, scenery_lookup, ap_geo, visits_map)
        meta_by_ic[ic] = ap_m
        rwy_ft = int(rwy_max.get(ic, 0) or 0)
        eff_rwy = rwy_ft if rwy_ft > 0 else (7500 if ap_m["is_owned"] else 0)
        if eff_rwy < min_rwy_any:
            continue
        if _airport_matches_dep_scope(ap_m):
            dep_airports.append((ic, ap_m, eff_rwy))
        if _airport_matches_dest_scope(ap_m):
            dest_airports.append((ic, ap_m, eff_rwy))

    if has_arr_icao and arr_icao_filter in meta_by_ic and not any(x[0] == arr_icao_filter for x in dest_airports):
        am_f = meta_by_ic[arr_icao_filter]
        rf_f = int(rwy_max.get(arr_icao_filter, 0) or 0) or 7500
        if rf_f >= min_rwy_any:
            dest_airports.append((arr_icao_filter, am_f, rf_f))

    rng_ch = random.Random(shuffle_seed) if shuffle_seed is not None else random.Random()
    if len(dep_airports) > 140 and dep_mode != "SPECIFIC":
        dep_airports.sort(key=lambda x: (not x[1]["is_unvisited"], x[1]["category"] != "PAYWARE", x[0]))
        dep_airports = dep_airports[:140]
    if len(dest_airports) > 260 and not has_arr_icao:
        dest_airports.sort(key=lambda x: (not x[1]["is_unvisited"], x[1]["category"] != "PAYWARE", x[0]))
        dest_airports = dest_airports[:260]
    return dep_airports, dest_airports, primary_charter_ac, rng_ch


def _charter_direct_pairs(
    _eval_charter_leg,
    all_hangar_ids,
    catalog_by_id,
    challenging_only,
    dep_airports,
    dest_airports,
    legs_count,
    primary_charter_ac,
    unvisited_only,
):
    """Every direct charter leg for the primary aircraft, and how many legs each active business jet could fly."""
    all_charter_hangar_acs = [
        catalog_by_id[aid] for aid in all_hangar_ids
        if aid in catalog_by_id and _is_private_charter_aircraft(catalog_by_id[aid])
    ]
    # Evaluate direct viable pairs for primary charter aircraft (and track viable counts per active bizjet)
    dest_rwy_map = {ic: (m, r) for ic, m, r in dest_airports}
    all_node_map = dict(dest_rwy_map)
    for ic, m, r in dep_airports:
        all_node_map.setdefault(ic, (m, r))

    adj_ch: dict[str, list[dict]] = {}
    compatible_icaos_ch: set[str] = set()
    viable_pairs_ch: set[tuple[str, str]] = set()
    viable_dests_ch: set[str] = set()
    ac_viable_ch: dict[str, dict] = {}

    for o_ic, o_m, o_rwy in dep_airports:
        out_list = []
        for d_ic, d_m, d_rwy in dest_airports:
            if o_ic == d_ic:
                continue
            if challenging_only and legs_count == 1:
                if not (challenging_airports.is_challenging_airport(o_ic) or challenging_airports.is_challenging_airport(d_ic)):
                    continue
            if unvisited_only and legs_count == 1 and not (o_m["is_unvisited"] or d_m["is_unvisited"]):
                continue
            lg_eval = _eval_charter_leg(o_ic, o_m, o_rwy, d_ic, d_m, d_rwy, primary_charter_ac)
            if lg_eval:
                out_list.append(lg_eval)
                viable_pairs_ch.add((o_ic, d_ic))
                viable_dests_ch.add(d_ic)
                compatible_icaos_ch.add(o_ic)
                compatible_icaos_ch.add(d_ic)
            # Record per-aircraft viable counts for all active bizjet/GA aircraft
            for cand_ac in all_charter_hangar_acs:
                if cand_ac["id"] == primary_charter_ac["id"]:
                    hit_c = lg_eval is not None
                else:
                    hit_c = _eval_charter_leg(o_ic, o_m, o_rwy, d_ic, d_m, d_rwy, cand_ac) is not None
                if hit_c:
                    st_c = ac_viable_ch.setdefault(cand_ac["id"], {"pairs": set(), "dests": set()})
                    st_c["pairs"].add((o_ic, d_ic))
                    st_c["dests"].add(d_ic)
        if out_list:
            out_list.sort(
                key=lambda lg: (
                    not all_node_map[lg["arr_icao"]][0]["is_unvisited"],
                    all_node_map[lg["arr_icao"]][0]["category"] != "PAYWARE",
                    abs(lg["distance_nm"] - min(650, int(primary_charter_ac.get("max_range_nm") or 2000) * 0.45)),
                )
            )
            adj_ch[o_ic] = out_list
    return ac_viable_ch, adj_ch, all_node_map, compatible_icaos_ch, viable_dests_ch, viable_pairs_ch


def _charter_rotations_with_legs_fallback(
    _build_ch_rotations,
    _ch_sun_alt,
    all_node_map,
    legs_count,
    ref_dep_utc_ts,
    solar_filter,
):
    """Builds the charter rotations, stepping down from N legs to 1 when no N-leg chain exists."""
    requested_legs_ch = legs_count
    actual_legs_ch = legs_count
    legs_fb_ch = None
    solar_fb_ch = False
    ch_rotations_raw = []

    for cand_n in range(legs_count, 0, -1):
        built_ch = _build_ch_rotations(cand_n)
        if not built_ch:
            continue
        if solar_filter == "ANY":
            ch_rotations_raw = [(legs_r, 1.0) for legs_r in built_ch]
        else:
            strict_c = []
            relaxed_c = []
            for legs_r in built_ch:
                cum_m = 0
                l_alts = []
                for lg in legs_r:
                    dm = all_node_map[lg["dep_icao"]][0]
                    am = all_node_map[lg["arr_icao"]][0]
                    dm_dur = int(lg["duration_min"])
                    d_ts = ref_dep_utc_ts + (cum_m * 60.0)
                    a_ts = d_ts + (dm_dur * 60.0)
                    l_alts.append((_ch_sun_alt(dm["lat"], dm["lon"], d_ts), _ch_sun_alt(am["lat"], am["lon"], a_ts)))
                    cum_m += dm_dur + DEFAULT_TURNAROUND_BIZJET_MIN
                s_ok, r_ok, s_mult = evaluate_rotation_solar_match(l_alts, solar_filter)
                if s_ok:
                    strict_c.append((legs_r, s_mult))
                elif r_ok:
                    relaxed_c.append((legs_r, s_mult))
            if strict_c:
                ch_rotations_raw = strict_c
            elif relaxed_c:
                ch_rotations_raw = relaxed_c
                solar_fb_ch = True
        if ch_rotations_raw:
            actual_legs_ch = cand_n
            if cand_n < requested_legs_ch:
                legs_fb_ch = f"Generated a {cand_n}-leg Private Charter rotation matching current filters."
            break
    return actual_legs_ch, ch_rotations_raw, legs_fb_ch, requested_legs_ch, solar_fb_ch


def _charter_score_pool(
    all_node_map,
    arr_icao_filter,
    ch_rotations_raw,
    challenging_only,
    has_arr_icao,
    limit,
    prioritize_unvisited,
    rng_ch,
    shuffle_seed,
    surprise_me,
    unvisited_only,
    weather_filter,
):
    """Scores the charter rotations, keeps the best ones and fetches their weather."""
    scored_ch = []
    for legs_r, s_mult in ch_rotations_raw:
        if has_arr_icao and legs_r[-1]["arr_icao"] != arr_icao_filter and not any(lg["arr_icao"] == arr_icao_filter for lg in legs_r):
            continue
        stops = [legs_r[0]["dep_icao"]] + [lg["arr_icao"] for lg in legs_r]
        u_stops = set(stops)
        unv_cnt = sum(1 for ic in u_stops if all_node_map[ic][0]["is_unvisited"])
        own_cnt = sum(1 for ic in u_stops if all_node_map[ic][0]["is_owned"])
        pay_cnt = sum(1 for ic in u_stops if all_node_map[ic][0]["category"] == "PAYWARE")
        if unvisited_only and unv_cnt == 0:
            continue
        if challenging_only and not any(
            challenging_airports.is_challenging_airport(lg["dep_icao"]) or challenging_airports.is_challenging_airport(lg["arr_icao"])
            for lg in legs_r
        ):
            continue
        sc = 50.0 + (own_cnt * 18.0) + (pay_cnt * 12.0)
        if prioritize_unvisited:
            sc += unv_cnt * 28.0
        if s_mult > 1.0:
            sc += 12.0
        if surprise_me or shuffle_seed is not None:
            sc += rng_ch.uniform(0.0, 35.0)
        scored_ch.append((sc, legs_r, stops, unv_cnt, own_cnt))

    scored_ch.sort(key=lambda x: x[0], reverse=True)
    pool_ch = scored_ch[:max(limit * 2, 90)]

    need_net_wx = weather_filter in ("CLEAR_VFR", "WINDY", "BAD_IFR")
    wx_icaos_ch = []
    for _, legs_r, _, _, _ in pool_ch:
        for lg in legs_r:
            for ic_w in (lg["arr_icao"], lg["dep_icao"]):
                if ic_w not in wx_icaos_ch and len(wx_icaos_ch) < 90:
                    wx_icaos_ch.append(ic_w)
    wx_map_ch = get_cached_or_fetch_weather_batch(wx_icaos_ch[:90], force_refresh=False, network_fetch=need_net_wx)
    return pool_ch, scored_ch, wx_map_ch


def _charter_build_result_cards(
    all_node_map,
    hangar_state,
    limit,
    pool_ch,
    primary_charter_ac,
    ref_dep_utc_ts,
    weather_filter,
    wx_map_ch,
):
    """The charter result cards (legs, aircraft, SimBrief airframe, weather), up to the limit."""
    user_sb_map = hangar_state.get("simbrief_airframes") or {}
    saved_sb_list = hangar_state.get("saved_simbrief_airframes") or []
    ch_results = []
    turnaround_ch = get_default_turnaround_min(
        icao_type=primary_charter_ac.get("icao_type", ""),
        aircraft_name=primary_charter_ac.get("name", ""),
        category=primary_charter_ac.get("category", ""),
        family_group=primary_charter_ac.get("family_group", ""),
    )

    for sc, legs_r, stops, unv_cnt, own_cnt in pool_ch:
        route_key = f"PVT:{':'.join(stops)}"
        default_reg = str(primary_charter_ac.get("default_registration") or primary_charter_ac.get("registration") or "").strip()
        sb_match_ch = hangar_scanner.match_saved_simbrief_airframe(
            primary_charter_ac.get("icao_type", "E550"),
            default_reg,
            saved_sb_list,
            airline_icao="",
        )
        eff_reg = default_reg or (sb_match_ch.get("reg", "") if isinstance(sb_match_ch, dict) else "") or _generate_private_registration(
            stops[0], primary_charter_ac.get("icao_type", "E550"), route_key
        )
        basetype_ch, simbrief_type_ch = hangar_scanner.resolve_simbrief_airframe_spec(
            primary_charter_ac.get("id", ""),
            primary_charter_ac.get("icao_type", "E550"),
            "",
            "",
            user_sb_map,
            eff_reg,
            saved_sb_list,
            airline_icao="",
        )
        eff_selcal_ch = (sb_match_ch.get("selcal", "") if isinstance(sb_match_ch, dict) else "")
        flt_num_ch = re.sub(r"[^A-Z0-9]", "", eff_reg.upper())[:7] or "PVT01"
        callsign_ch = eff_reg.upper()

        enr_legs = []
        cum_m = 0
        tot_dist = 0
        tot_dur = 0
        for idx_l, lg in enumerate(legs_r):
            dm = all_node_map[lg["dep_icao"]][0]
            am = all_node_map[lg["arr_icao"]][0]
            dur_m = int(lg["duration_min"])
            dist_n = int(lg["distance_nm"])
            tot_dist += dist_n
            tot_dur += dur_m
            l_dep_ts = ref_dep_utc_ts + (cum_m * 60.0)
            dep_sol = compute_solar_arrival_status(lat=dm["lat"], lon=dm["lon"], duration_min=0, dep_utc_ts=l_dep_ts)
            arr_sol = compute_solar_arrival_status(lat=am["lat"], lon=am["lon"], duration_min=dur_m, dep_utc_ts=l_dep_ts)
            cum_m += dur_m + turnaround_ch
            enr_legs.append({
                "leg_number": idx_l + 1,
                "flight_number": flt_num_ch,
                "callsign": callsign_ch,
                "dep_icao": dm["icao"],
                "dep_name": dm["name"],
                "dep_city": dm["city"],
                "dep_country": dm["country"],
                "dep_region": _country_to_region_code(dm["country"]),
                "dep_lat": dm["lat"],
                "dep_lon": dm["lon"],
                "dep_category": dm["category"],
                "dep_is_owned": dm["is_owned"],
                "dep_vendor": dm["vendor"],
                "dep_is_unvisited": dm["is_unvisited"],
                "dep_visit_count": dm["visit_count"],
                "dep_challenging": challenging_airports.get_challenging_airport_info(dm["icao"]),
                "arr_icao": am["icao"],
                "arr_name": am["name"],
                "arr_city": am["city"],
                "arr_country": am["country"],
                "arr_region": _country_to_region_code(am["country"]),
                "arr_lat": am["lat"],
                "arr_lon": am["lon"],
                "arr_category": am["category"],
                "arr_is_owned": am["is_owned"],
                "arr_vendor": am["vendor"],
                "arr_is_unvisited": am["is_unvisited"],
                "arr_visit_count": am["visit_count"],
                "arr_challenging": challenging_airports.get_challenging_airport_info(am["icao"]),
                "distance_nm": dist_n,
                "duration_min": dur_m,
                "duration_str": lg["duration_str"],
                "turnaround_min": turnaround_ch if idx_l > 0 else 0,
                "dep_solar": dep_sol,
                "solar": arr_sol,
                "dep_weather": wx_map_ch.get(dm["icao"]),
                "weather": wx_map_ch.get(am["icao"]),
            })

        if weather_filter in ("CLEAR_VFR", "WINDY", "BAD_IFR"):
            if not any(el.get("weather") and weather_filter in (el["weather"].get("weather_tags") or []) for el in enr_legs):
                continue

        tot_h = tot_dur // 60
        tot_m = tot_dur % 60
        first_l = enr_legs[0]
        last_l = enr_legs[-1]
        ch_results.append({
            "score": round(sc, 1),
            "airline_name": "Private Charter",
            "airline_icao": "PVT",
            "airline_iata": "",
            "is_private_charter": True,
            "flight_number": first_l["flight_number"],
            "callsign": first_l["callsign"],
            "livery_owned": False,
            "aircraft_livery_owned": False,
            "has_installed_livery": False,
            "livery_key": "",
            "livery_title": f"{primary_charter_ac.get('name', 'Business Jet')} (Private)",
            "livery_registration": eff_reg,
            "livery_selcal": eff_selcal_ch,
            "livery_engine_variant": "",
            "livery_wingtip_variant": "",
            "aircraft_id": primary_charter_ac.get("id"),
            "aircraft_name": primary_charter_ac.get("name"),
            "icao_type": primary_charter_ac.get("icao_type"),
            "basetype": basetype_ch,
            "simbrief_type": simbrief_type_ch,
            "simbrief_saved_match": sb_match_ch,
            "equipment_icaos": [primary_charter_ac.get("icao_type", "E550")],
            "scheduled_fleet_icaos": [primary_charter_ac.get("icao_type", "E550")],
            "is_scheduled_aircraft": True,
            "is_favorite_aircraft": bool(primary_charter_ac.get("is_favorite")),
            "is_installed_aircraft": True,
            "legs_count": len(enr_legs),
            "stops_icaos": stops,
            "route_chain_str": " → ".join(stops),
            "dep_icao": first_l["dep_icao"],
            "dep_name": first_l["dep_name"],
            "dep_city": first_l["dep_city"],
            "dep_country": first_l["dep_country"],
            "dep_region": first_l["dep_region"],
            "dep_category": first_l["dep_category"],
            "dep_is_unvisited": first_l["dep_is_unvisited"],
            "arr_icao": first_l["arr_icao"],
            "arr_name": first_l["arr_name"],
            "arr_city": first_l["arr_city"],
            "arr_country": first_l["arr_country"],
            "arr_region": first_l["arr_region"],
            "arr_category": first_l["arr_category"],
            "arr_is_unvisited": first_l["arr_is_unvisited"],
            "final_arr_icao": last_l["arr_icao"],
            "total_distance_nm": tot_dist,
            "total_duration_min": tot_dur,
            "total_duration_str": f"{tot_h}h{tot_m:02d}",
            "turnaround_min": turnaround_ch,
            "unvisited_count": unv_cnt,
            "owned_scenery_count": own_cnt,
            "primary_dep_weather": first_l["dep_weather"],
            "primary_weather": first_l["weather"],
            "primary_dep_solar": first_l["dep_solar"],
            "primary_solar": first_l["solar"],
            "has_challenging_airport": any(bool(el.get("arr_challenging") or el.get("dep_challenging")) for el in enr_legs),
            "legs": enr_legs,
        })
        if len(ch_results) >= limit:
            break
    return ch_results


def _charter_filter_facets(
    ac_viable_ch,
    all_hangar_ids,
    catalog_by_id,
    ch_results,
    charter_ac_list,
    dep_icao_filter,
    dep_mode,
    filters,
    routes_db,
    rwy_max,
    surprise_me,
    viable_dests_ch,
    viable_pairs_ch,
):
    """Surprise pick and the aircraft / Private Charter entries offered in the filters."""
    surprise_pick_ch = None
    if surprise_me and ch_results:
        surprise_pick_ch = ch_results[0]
        if filters.get("record_session", True) is not False:
            record_surprise_session_pick(surprise_pick_ch)

    avail_ac_ch = {
        aid: {
            "viable_route_count": len(st["pairs"]),
            "viable_destinations_count": len(st["dests"]),
        }
        for aid, st in ac_viable_ch.items()
        if st["pairs"]
    }
    # Keep active commercial airliners selectable in the dropdown so users can switch back anytime
    _dep_has_comm = bool(dep_mode != "SPECIFIC" or (dep_icao_filter and routes_db.get(dep_icao_filter)))
    if _dep_has_comm:
        _dep_rwy_comm = int(rwy_max.get(dep_icao_filter, 0) or 0) or 8000 if dep_mode == "SPECIFIC" else 12000
        for _aid_c in all_hangar_ids:
            if _aid_c in avail_ac_ch:
                continue
            _ac_c = catalog_by_id.get(_aid_c)
            if _ac_c and not _is_private_charter_aircraft(_ac_c) and _dep_rwy_comm >= int(_ac_c.get("min_runway_ft") or 4500):
                avail_ac_ch[_aid_c] = {"viable_route_count": 1, "viable_destinations_count": 1}
    avail_al_ch = []
    if viable_pairs_ch:
        al_ch_entry = {
            "airline_name": "Private Charter",
            "airline_icao": "PVT",
            "airline_iata": "",
            "is_private_charter": True,
            "livery_owned": False,
            "aircraft_livery_owned": False,
            "route_count": len(viable_pairs_ch),
            "hangar_route_count": len(viable_pairs_ch),
            "viable_route_count": len(viable_pairs_ch),
            "viable_destinations_count": len(viable_dests_ch),
            "livery_aircraft_ids": [],
            "compatible_aircraft_ids": [a["id"] for a in charter_ac_list],
            "compatible_hangar_icaos": list(dict.fromkeys(a.get("icao_type") for a in charter_ac_list if a.get("icao_type")))[:4],
            "scheduled_fleet_icaos": list(dict.fromkeys(a.get("icao_type") for a in charter_ac_list if a.get("icao_type")))[:4],
        }
        if dep_mode == "SPECIFIC":
            al_ch_entry["viable_dest_icaos"] = sorted(viable_dests_ch)
        avail_al_ch.append(al_ch_entry)
    return avail_ac_ch, avail_al_ch, surprise_pick_ch


def _search_private_charter_rotations(
    _airport_matches_dep_scope,
    _airport_matches_dest_scope,
    _private_charter_target_ids,
    all_hangar_ids,
    allow_default_sceneries,
    ap_geo,
    arr_icao_filter,
    catalog_by_id,
    challenging_only,
    dep_icao_filter,
    dep_mode,
    fallback_notice,
    filters,
    hangar_state,
    has_arr_icao,
    legs_count,
    limit,
    max_dur,
    min_dur,
    prioritize_unvisited,
    ref_clock_meta,
    ref_dep_utc_ts,
    routes_db,
    rwy_max,
    scenery_lookup,
    shuffle_seed,
    solar_filter,
    surprise_me,
    t0,
    unvisited_only,
    visits_map,
    weather_filter,
):
    """Private / executive charter search (business jets and GA, no airline). Returns the search answer, or None when no charter aircraft is usable."""
    charter_ac_list = sorted(
        [catalog_by_id[aid] for aid in _private_charter_target_ids if aid in catalog_by_id],
        key=lambda a: (
            not bool(a.get("is_favorite")),
            str(a.get("category") or "") != "Business Jet",
            str(a.get("name") or ""),
        ),
    )
    if charter_ac_list:
        (
            dep_airports,
            dest_airports,
            primary_charter_ac,
            rng_ch,
        ) = _charter_candidate_airports(
            _airport_matches_dep_scope=_airport_matches_dep_scope,
            _airport_matches_dest_scope=_airport_matches_dest_scope,
            allow_default_sceneries=allow_default_sceneries,
            ap_geo=ap_geo,
            arr_icao_filter=arr_icao_filter,
            charter_ac_list=charter_ac_list,
            dep_icao_filter=dep_icao_filter,
            dep_mode=dep_mode,
            has_arr_icao=has_arr_icao,
            rwy_max=rwy_max,
            scenery_lookup=scenery_lookup,
            shuffle_seed=shuffle_seed,
            visits_map=visits_map,
        )

        _solar_alt_ch = {}

        _ch_sun_alt = functools.partial(
            _charter_cached_sun_alt,
            _solar_alt_ch=_solar_alt_ch,
        )

        _eval_charter_leg = functools.partial(
            _charter_eval_leg,
            max_dur=max_dur,
            min_dur=min_dur,
        )

        (
            ac_viable_ch,
            adj_ch,
            all_node_map,
            compatible_icaos_ch,
            viable_dests_ch,
            viable_pairs_ch,
        ) = _charter_direct_pairs(
            _eval_charter_leg=_eval_charter_leg,
            all_hangar_ids=all_hangar_ids,
            catalog_by_id=catalog_by_id,
            challenging_only=challenging_only,
            dep_airports=dep_airports,
            dest_airports=dest_airports,
            legs_count=legs_count,
            primary_charter_ac=primary_charter_ac,
            unvisited_only=unvisited_only,
        )

        # Helper to get outgoing charter legs from any intermediate stop during multi-leg chain building
        _get_ch_out = functools.partial(
            _charter_out_legs,
            _eval_charter_leg=_eval_charter_leg,
            adj_ch=adj_ch,
            all_node_map=all_node_map,
            dest_airports=dest_airports,
            primary_charter_ac=primary_charter_ac,
        )

        _build_ch_rotations = functools.partial(
            _charter_build_rotations,
            _get_ch_out=_get_ch_out,
            adj_ch=adj_ch,
            limit=limit,
            rng_ch=rng_ch,
            shuffle_seed=shuffle_seed,
            surprise_me=surprise_me,
        )

        (
            actual_legs_ch,
            ch_rotations_raw,
            legs_fb_ch,
            requested_legs_ch,
            solar_fb_ch,
        ) = _charter_rotations_with_legs_fallback(
            _build_ch_rotations=_build_ch_rotations,
            _ch_sun_alt=_ch_sun_alt,
            all_node_map=all_node_map,
            legs_count=legs_count,
            ref_dep_utc_ts=ref_dep_utc_ts,
            solar_filter=solar_filter,
        )

        (
            pool_ch,
            scored_ch,
            wx_map_ch,
        ) = _charter_score_pool(
            all_node_map=all_node_map,
            arr_icao_filter=arr_icao_filter,
            ch_rotations_raw=ch_rotations_raw,
            challenging_only=challenging_only,
            has_arr_icao=has_arr_icao,
            limit=limit,
            prioritize_unvisited=prioritize_unvisited,
            rng_ch=rng_ch,
            shuffle_seed=shuffle_seed,
            surprise_me=surprise_me,
            unvisited_only=unvisited_only,
            weather_filter=weather_filter,
        )

        ch_results = _charter_build_result_cards(
            all_node_map=all_node_map,
            hangar_state=hangar_state,
            limit=limit,
            pool_ch=pool_ch,
            primary_charter_ac=primary_charter_ac,
            ref_dep_utc_ts=ref_dep_utc_ts,
            weather_filter=weather_filter,
            wx_map_ch=wx_map_ch,
        )

        (
            avail_ac_ch,
            avail_al_ch,
            surprise_pick_ch,
        ) = _charter_filter_facets(
            ac_viable_ch=ac_viable_ch,
            all_hangar_ids=all_hangar_ids,
            catalog_by_id=catalog_by_id,
            ch_results=ch_results,
            charter_ac_list=charter_ac_list,
            dep_icao_filter=dep_icao_filter,
            dep_mode=dep_mode,
            filters=filters,
            routes_db=routes_db,
            rwy_max=rwy_max,
            surprise_me=surprise_me,
            viable_dests_ch=viable_dests_ch,
            viable_pairs_ch=viable_pairs_ch,
        )

        elapsed_ms_ch = int(round((time.time() - t0) * 1000))
        return {
            "status": "ok",
            "results": ch_results,
            "surprise_pick": surprise_pick_ch,
            "surprise_meta": {"mode": "private_charter", "candidate_pool_size": len(scored_ch)} if surprise_me else None,
            "requested_legs_count": requested_legs_ch,
            "actual_legs_count": actual_legs_ch,
            "legs_fallback_notice": legs_fb_ch,
            "solar_filter": solar_filter,
            "solar_fallback_used": solar_fb_ch,
            "reference_clock": ref_clock_meta,
            "compatible_icaos": sorted(compatible_icaos_ch),
            "available_airlines": avail_al_ch,
            "hub_airlines": avail_al_ch if dep_mode == "SPECIFIC" else [],
            "available_aircraft": avail_ac_ch,
            "total_matched": len(ch_results),
            "total_candidates_scanned": len(ch_rotations_raw),
            "elapsed_ms": elapsed_ms_ch,
            "fallback_notice": fallback_notice,
            "is_private_charter_mode": True,
        }


def _dispatch_collect_first_legs(
    _airport_matches_dep_scope,
    _airport_matches_dest_scope,
    _check_single_leg_solar,
    _eval_single_leg,
    airline_index,
    airline_query,
    all_hangar_ids,
    ap_geo,
    challenging_only,
    legs_count,
    require_installed_livery,
    routes_db,
    scenery_lookup,
    solar_filter,
    target_ac_ids,
    unvisited_only,
    visits_map,
):
    """Step 1: every viable first leg, with per-airline and per-aircraft viability stats (strict and relaxed solar match)."""
    leg1_candidates = []
    airline_stats_strict = {}
    airline_stats_relaxed = {}
    ac_viable_strict = {}
    ac_viable_relaxed = {}
    compatible_origin_set = set()
    check_alt_hangar = bool(target_ac_ids != all_hangar_ids)

    def _record_airline_stat(target_map, al_name, al_inf, orig_ic, dest_ic, has_sel_liv, obs_ac_ids=None):
        st = target_map.get(al_name)
        if st is None:
            st = {
                "al_info": al_inf,
                "viable_pairs": set(),
                "viable_dests": set(),
                "any_ac_liv": False,
                "observed_ac_ids": set(),
            }
            target_map[al_name] = st
        st["viable_pairs"].add((orig_ic, dest_ic))
        st["viable_dests"].add(dest_ic)
        if has_sel_liv:
            st["any_ac_liv"] = True
        if obs_ac_ids:
            st["observed_ac_ids"].update(obs_ac_ids)

    def _record_aircraft_stat(target_map, ac_ids, al_name, orig_ic, dest_ic):
        if not ac_ids:
            return
        for aid in ac_ids:
            ast = target_map.get(aid)
            if ast is None:
                ast = {"viable_pairs": set(), "viable_dests": set()}
                target_map[aid] = ast
            ast["viable_pairs"].add((al_name, orig_ic, dest_ic))
            ast["viable_dests"].add(dest_ic)

    for orig_ic, al_map in routes_db.items():
        if not isinstance(al_map, dict) or is_commercial_closed_airport(orig_ic, ap_geo):
            continue
        orig_meta = _get_airport_meta(orig_ic, scenery_lookup, ap_geo, visits_map)
        if not _airport_matches_dep_scope(orig_meta):
            continue

        for airline_name, dest_list in al_map.items():
            if not isinstance(dest_list, list) or not dest_list or not is_active_2026_airline(airline_name):
                continue
            al_info = airline_index.get(airline_name)
            if not al_info:
                continue
            if require_installed_livery and not (al_info["user_livery_aircraft_ids"] & target_ac_ids):
                continue

            matches_airline_query = True
            if airline_query:
                if (
                    airline_query not in airline_name.lower()
                    and airline_query != al_info["airline_icao"].lower()
                    and airline_query != al_info["airline_iata"].lower()
                ):
                    matches_airline_query = False

            for d_raw in dest_list:
                dest_ic = str(d_raw or "").strip().upper()
                if not dest_ic or dest_ic == orig_ic or is_commercial_closed_airport(dest_ic, ap_geo):
                    continue
                dest_meta = _get_airport_meta(dest_ic, scenery_lookup, ap_geo, visits_map)
                if not _airport_matches_dest_scope(dest_meta):
                    continue
                if challenging_only and legs_count == 1:
                    if not (
                        challenging_airports.is_challenging_airport(orig_ic)
                        or challenging_airports.is_challenging_airport(dest_ic)
                    ):
                        continue
                visit_ok = (not unvisited_only) or orig_meta["is_unvisited"] or dest_meta["is_unvisited"]

                leg1 = _eval_single_leg(orig_ic, dest_ic, al_info)
                if leg1:
                    if visit_ok:
                        s_ok, r_ok = _check_single_leg_solar(orig_meta, dest_meta, leg1["duration_min"])
                        has_liv_leg = bool(leg1["primary_aircraft"].get("has_matching_livery"))
                        obs_ids = leg1["exact_compatible_ac_ids"] or leg1["compatible_ac_ids"]
                        if s_ok:
                            _record_airline_stat(airline_stats_strict, airline_name, al_info, orig_ic, dest_ic, has_liv_leg, obs_ids)
                        elif r_ok:
                            _record_airline_stat(airline_stats_relaxed, airline_name, al_info, orig_ic, dest_ic, has_liv_leg, obs_ids)
                    if matches_airline_query:
                        leg1_candidates.append((al_info, leg1))
                        if visit_ok and orig_ic not in compatible_origin_set:
                            compatible_origin_set.add(orig_ic)

                # Track per-aircraft viable counts across all enabled Hangar aircraft for current DEP + Airline + Filters
                if visit_ok and matches_airline_query:
                    if not check_alt_hangar:
                        ac_eval_leg = leg1
                    else:
                        ac_eval_leg = _eval_single_leg(orig_ic, dest_ic, al_info, all_hangar_ids)
                    if ac_eval_leg:
                        s_ok_ac, r_ok_ac = _check_single_leg_solar(orig_meta, dest_meta, ac_eval_leg["duration_min"])
                        ac_ids_hit = ac_eval_leg["compatible_ac_ids"]
                        if s_ok_ac:
                            _record_aircraft_stat(ac_viable_strict, ac_ids_hit, airline_name, orig_ic, dest_ic)
                        elif r_ok_ac:
                            _record_aircraft_stat(ac_viable_relaxed, ac_ids_hit, airline_name, orig_ic, dest_ic)

    airline_stats_map = airline_stats_strict if (airline_stats_strict or solar_filter == "ANY") else airline_stats_relaxed
    ac_viable_map = ac_viable_strict if (ac_viable_strict or solar_filter == "ANY") else ac_viable_relaxed
    return ac_viable_map, airline_stats_map, compatible_origin_set, leg1_candidates


def _dispatch_load_surprise_cooldown(
    filters,
    now_ts_eval,
    surprise_me,
):
    """Surprise Me only: recent logbook and session picks, turned into a cooldown profile that favors fresh airports."""
    cooldown_profile = None
    recent_lb = []
    sess_hist = []
    if surprise_me:
        if isinstance(filters.get("logbook_history"), list):
            recent_lb = filters["logbook_history"]
        elif logbook_db is not None and hasattr(logbook_db, "get_recent_flights_for_weights"):
            try:
                recent_lb = logbook_db.get_recent_flights_for_weights(
                    limit=200, db_path=filters.get("logbook_db_path")
                )
            except Exception:
                recent_lb = []
        if isinstance(filters.get("session_history"), list):
            sess_hist = filters["session_history"]
        else:
            sess_hist = get_surprise_session_history()
        cooldown_profile = _build_logbook_cooldown_profile(recent_lb, sess_hist, now_ts=now_ts_eval)
    return cooldown_profile, recent_lb, sess_hist


def _dispatch_build_rotations_with_legs_fallback(
    _apply_solar_filter_to_rotations,
    _build_rotations_for_legs_count,
    allow_default_sceneries,
    legs_count,
    surprise_me,
):
    """Step 2: builds the rotations; Surprise Me steps down from N legs to 1 when no real N-leg chain exists."""
    requested_legs_count = legs_count
    actual_legs_count = legs_count
    legs_fallback_notice = None
    solar_fallback_used = False
    raw_rotations = []

    if surprise_me and legs_count > 1:
        # Strictly stay within the user's viable scenery pool (Payware ∪ Freeware ∪ Asobo unless Default forced);
        # step down N-1 .. 1 if no N-leg chain exists (NEVER invents fake routes or leaks DEFAULT stops!).
        for cand_n in range(legs_count, 0, -1):
            req_owned_hops = (not allow_default_sceneries)
            built = _build_rotations_for_legs_count(cand_n, require_owned_hops=req_owned_hops)
            filtered, s_fb = _apply_solar_filter_to_rotations(built)
            if filtered:
                raw_rotations = filtered
                solar_fallback_used = s_fb
                actual_legs_count = cand_n
                if cand_n < requested_legs_count:
                    legs_fallback_notice = (
                        f"No real {requested_legs_count}-leg single-airline rotation matched current filters "
                        f"— generated a {cand_n}-leg rotation instead."
                    )
                break
    else:
        built = _build_rotations_for_legs_count(legs_count, require_owned_hops=False)
        raw_rotations, solar_fallback_used = _apply_solar_filter_to_rotations(built)
    return actual_legs_count, legs_fallback_notice, raw_rotations, requested_legs_count, solar_fallback_used


def _dispatch_rank_surprise_candidates(
    actual_legs_count,
    allow_default_sceneries,
    ap_geo,
    arr_icao_filter,
    challenging_only,
    cooldown_profile,
    dep_icao_filter,
    dep_mode,
    diverse_pool,
    has_arr_icao,
    legs_fallback_notice,
    limit,
    max_dur,
    min_dur,
    need_network_wx,
    pre_scored,
    prioritize_unvisited,
    raw_rotations,
    recent_lb,
    ref_clock_meta,
    requested_legs_count,
    require_installed_livery,
    rng,
    scenery_lookup,
    sess_hist,
    solar_fallback_used,
    solar_filter,
    surprise_meta,
    unvisited_only,
    visits_map,
    weather_by_icao,
    weather_filter,
):
    """Step 3, Surprise Me: tiered eligibility, weighted roulette with cooldown and weather, then the diverse pool."""
    tier1_items = []
    tier2_items = []
    tier3_items = []

    for rot in raw_rotations:
        al_info = rot["al_info"]
        legs = rot["legs"]
        if has_arr_icao:
            if legs[-1]["arr_icao"] != arr_icao_filter and not any(lg["arr_icao"] == arr_icao_filter for lg in legs):
                continue

        stops_icaos = [legs[0]["dep_icao"]] + [lg["arr_icao"] for lg in legs]
        unique_stops = set(stops_icaos)
        unvisited_cnt = 0
        owned_cnt = 0
        payware_cnt = 0
        all_owned = True
        for ic in unique_stops:
            m = _get_airport_meta(ic, scenery_lookup, ap_geo, visits_map)
            if m["is_unvisited"]:
                unvisited_cnt += 1
            if m["is_owned"]:
                owned_cnt += 1
            else:
                all_owned = False
            if m["category"] == "PAYWARE":
                payware_cnt += 1

        if unvisited_only and unvisited_cnt == 0:
            continue
        if challenging_only:
            if not any(
                challenging_airports.is_challenging_airport(lg["arr_icao"])
                or challenging_airports.is_challenging_airport(lg["dep_icao"])
                for lg in legs
            ):
                continue

        # Gather full shared eligible aircraft list across ALL legs (breaks alphabetical candidate_aircraft[0] lock-in!)
        leg0_cands = list(legs[0].get("candidate_aircraft") or [rot["aircraft"]])
        if len(legs) > 1:
            shared_ids = set(rot.get("_shared_ac_ids") or legs[0].get("compatible_ac_ids") or {c["id"] for c in leg0_cands})
            for lg_extra in legs[1:]:
                shared_ids &= set(lg_extra.get("compatible_ac_ids") or set())
            cand_ac_list = [ca for ca in leg0_cands if ca["id"] in shared_ids]
            if not cand_ac_list:
                continue
        else:
            cand_ac_list = leg0_cands

        liv_ac_list = [ca for ca in cand_ac_list if ca.get("has_matching_livery")]
        addon_ok = all_owned or allow_default_sceneries

        item_tuple = (rot, stops_icaos, unvisited_cnt, owned_cnt, payware_cnt, cand_ac_list, liv_ac_list)
        if addon_ok and liv_ac_list:
            tier1_items.append(item_tuple)
        elif not require_installed_livery:
            if addon_ok:
                tier2_items.append(item_tuple)
            else:
                tier3_items.append(item_tuple)

    if tier1_items:
        active_tier_items = tier1_items
        fallback_tier = "strict_addon_livery"
        use_livery_only_ac = True
    elif not require_installed_livery and tier2_items:
        active_tier_items = tier2_items
        fallback_tier = "strict_addon_relaxed_livery"
        use_livery_only_ac = False
    elif not require_installed_livery:
        active_tier_items = tier3_items
        fallback_tier = "anti_deadlock_relaxed"
        use_livery_only_ac = False
    else:
        active_tier_items = []
        fallback_tier = "strict_livery_zero_matches"
        use_livery_only_ac = True

    # Deduplicate by (airline_name, stops) and perform weighted aircraft roulette + deduplicated multi-leg weighting
    seen_sigs = set()
    weighted_candidates = []
    pinned_orig = dep_icao_filter if dep_mode == "SPECIFIC" else ""

    for rot, stops_icaos, unvisited_cnt, owned_cnt, payware_cnt, cand_ac_list, liv_ac_list in active_tier_items:
        al_info = rot["al_info"]
        al_name = al_info["airline_name"]
        sig = (al_name, tuple(stops_icaos))
        if sig in seen_sigs:
            continue
        seen_sigs.add(sig)

        ac_pool_for_leg = (liv_ac_list if (use_livery_only_ac and liv_ac_list) else cand_ac_list) or [rot["aircraft"]]
        if len(ac_pool_for_leg) == 1:
            chosen_ac = ac_pool_for_leg[0]
        else:
            ac_weights = []
            for ca in ac_pool_for_leg:
                w_ca = 1.0
                if ca.get("has_matching_livery"):
                    w_ca *= 1.45
                if ca.get("is_favorite"):
                    w_ca *= 1.25
                if ca.get("is_scheduled_match", True):
                    w_ca *= 1.15
                w_ca *= _compute_aircraft_cooldown_weight(ca.get("icao_type") or "", cooldown_profile)
                ac_weights.append(max(1e-4, w_ca))
            chosen_ac = rng.choices(ac_pool_for_leg, weights=ac_weights, k=1)[0]

        # Recalculate duration_min / duration_str on EVERY leg (0..N-1) with the single chosen aircraft's cruise_kts
        chosen_cruise = float(chosen_ac.get("cruise_kts") or 455)
        rot_eff = dict(rot)
        rot_eff["aircraft"] = chosen_ac
        eff_legs = []
        dur_ok_all = True
        for lg in rot["legs"]:
            lg_copy = dict(lg)
            dm_calc, ds_calc = compute_flight_duration(
                lg["distance_nm"],
                chosen_cruise,
                dep_icao=lg.get("dep_icao", ""),
                arr_icao=lg.get("arr_icao", ""),
            )
            if (min_dur > 0 and dm_calc < min_dur) or (max_dur < 99999 and dm_calc > max_dur):
                dur_ok_all = False
                break
            lg_copy["duration_min"] = dm_calc
            lg_copy["duration_str"] = ds_calc
            lg_copy["primary_aircraft"] = chosen_ac
            eff_legs.append(lg_copy)
        if not dur_ok_all:
            continue
        rot_eff["legs"] = eff_legs

        ap_meta_map = {ic: _get_airport_meta(ic, scenery_lookup, ap_geo, visits_map) for ic in set(stops_icaos)}
        al_ic = str(al_info.get("airline_icao") or "").strip().upper()
        ac_ic = str(chosen_ac.get("icao_type") or "").strip().upper()

        w_quality = 1.0
        if chosen_ac.get("has_matching_livery"):
            w_quality *= 1.45
        if chosen_ac.get("is_favorite"):
            w_quality *= 1.30
        if prioritize_unvisited:
            if unvisited_cnt >= 2:
                w_quality *= 2.20
            elif unvisited_cnt == 1:
                w_quality *= 1.55
        if payware_cnt >= 2:
            w_quality *= 1.20
        elif payware_cnt == 1:
            w_quality *= 1.10
        # Mild topology bonus for cohesive crew loops (e.g. A->B->A->C->A returning home or triangle)
        if len(eff_legs) >= 3 and stops_icaos[-1] == stops_icaos[0]:
            w_quality *= 1.15
        w_quality *= float(rot.get("_solar_weight_mult") or 1.0)

        w_cool = compute_rotation_cooldown_weight(
            legs=eff_legs,
            stops_icaos=stops_icaos,
            ap_meta_by_icao=ap_meta_map,
            airline_icao=al_ic,
            aircraft_icao=ac_ic,
            profile=cooldown_profile,
            pinned_origin_icao=pinned_orig,
        )
        w_final = max(1e-4, w_quality * w_cool)
        rot_eff["_surprise_weight"] = w_final
        weighted_candidates.append((w_final, rot_eff, stops_icaos, unvisited_cnt, owned_cnt))

    # Populate pre_scored for compatible_icaos map visibility consistency
    pre_scored = weighted_candidates

    # If a live METAR weather filter is ALSO active alongside Surprise Me, fetch weather for top weighted destinations first!
    if need_network_wx and weighted_candidates:
        dest_best_w = {}
        for w_f, r_e, _, _, _ in weighted_candidates:
            for lg in r_e["legs"]:
                aic = lg["arr_icao"]
                if w_f > dest_best_w.get(aic, -1.0):
                    dest_best_w[aic] = w_f
        top_wx_dests = [ic for ic, _ in sorted(dest_best_w.items(), key=lambda kv: kv[1], reverse=True)[:120]]
        weather_by_icao = get_cached_or_fetch_weather_batch(
            top_wx_dests,
            force_refresh=False,
            network_fetch=True,
        )
        wx_filtered = []
        for item in weighted_candidates:
            r_e = item[1]
            if any(
                (weather_by_icao.get(lg["arr_icao"]) or {}).get("weather_tags")
                and weather_filter in (weather_by_icao[lg["arr_icao"]]["weather_tags"] or [])
                for lg in r_e["legs"]
            ):
                wx_filtered.append(item)
        weighted_candidates = wx_filtered

    # Exact Plackett-Luce / Exponential-Race weighted sampling WITHOUT replacement across FULL universe:
    # E_i = -ln(U_i) / w_i -> P(argmin E == i) == w_i / sum(w_j) EXACTLY, zero numerical underflow!
    if weighted_candidates:
        raced = []
        for item in weighted_candidates:
            w_f = max(1e-6, float(item[0]))
            u = max(1e-12, rng.random())
            exp_key = (-math.log(u)) / w_f
            raced.append((exp_key, item))
        raced.sort(key=lambda x: x[0])
        diverse_pool = [
            (round(item[0] * 100.0, 2), item[1], item[2], item[3], item[4])
            for _, item in raced[:min(limit, 24)]
        ]
        # Fetch cached (non-blocking) weather for final sampled pool (DEP & ARR) if not already fetched
        if not need_network_wx:
            sampled_icaos = []
            for _, r_e, _, _, _ in diverse_pool[:12]:
                for lg in r_e["legs"]:
                    for ic_w in (lg["dep_icao"], lg["arr_icao"]):
                        if ic_w and ic_w not in sampled_icaos:
                            sampled_icaos.append(ic_w)
            weather_by_icao = get_cached_or_fetch_weather_batch(
                sampled_icaos[:45],
                force_refresh=False,
                network_fetch=False,
            )
    else:
        diverse_pool = []

    surprise_meta = {
        "pool_size": len(weighted_candidates),
        "fallback_tier": fallback_tier,
        "requested_legs_count": requested_legs_count,
        "actual_legs_count": actual_legs_count,
        "legs_fallback_notice": legs_fallback_notice,
        "solar_filter": solar_filter,
        "solar_fallback_used": solar_fallback_used,
        "reference_utc_hhmm": ref_clock_meta.get("ref_hhmm"),
        "reference_time_mode": ref_clock_meta.get("time_mode"),
        "logbook_rows_used": len(recent_lb),
        "session_ring_size": len(sess_hist),
    }
    return diverse_pool, pre_scored, surprise_meta, weather_by_icao


def _dispatch_rank_browse_candidates(
    ap_geo,
    arr_icao_filter,
    challenging_only,
    dep_mode,
    diverse_pool,
    has_arr_icao,
    limit,
    need_network_wx,
    pre_scored,
    prioritize_unvisited,
    raw_rotations,
    scenery_lookup,
    shuffle_seed,
    unvisited_only,
    visits_map,
    weather_by_icao,
):
    """Step 3, browse: deterministic scoring, diversity per airline and origin, then weather for the kept candidates."""
    rng_browse = random.Random(shuffle_seed) if shuffle_seed is not None else None
    for rot in raw_rotations:
        al_info = rot["al_info"]
        ac = rot["aircraft"]
        legs = rot["legs"]

        if has_arr_icao:
            if legs[-1]["arr_icao"] != arr_icao_filter and not any(lg["arr_icao"] == arr_icao_filter for lg in legs):
                continue

        stops_icaos = [legs[0]["dep_icao"]] + [lg["arr_icao"] for lg in legs]
        unique_stops = set(stops_icaos)

        unvisited_cnt = 0
        owned_cnt = 0
        payware_cnt = 0
        for ic in unique_stops:
            m = _get_airport_meta(ic, scenery_lookup, ap_geo, visits_map)
            if m["is_unvisited"]:
                unvisited_cnt += 1
            if m["is_owned"]:
                owned_cnt += 1
            if m["category"] == "PAYWARE":
                payware_cnt += 1

        if unvisited_only and unvisited_cnt == 0:
            continue
        if challenging_only:
            if not any(
                challenging_airports.is_challenging_airport(lg["arr_icao"])
                or challenging_airports.is_challenging_airport(lg["dep_icao"])
                for lg in legs
            ):
                continue

        # Compute realistic dispatch score
        score = 0.0
        if ac.get("is_scheduled_match", True):
            score += 14.0
        if ac.get("is_favorite"):
            score += 35.0
        if ac.get("has_matching_livery"):
            score += 40.0
        elif al_info.get("has_any_livery"):
            score += 20.0
        if ac.get("is_installed"):
            score += 15.0

        score += owned_cnt * 18.0
        score += payware_cnt * 10.0
        if prioritize_unvisited:
            score += unvisited_cnt * 28.0
        if float(rot.get("_solar_weight_mult") or 1.0) > 1.0:
            score += 12.0

        # Multi-leg bonus for distinct stops (A->B->C or A->B->C->A)
        if len(legs) >= 2 and len(unique_stops) >= 3:
            score += 16.0
        if rng_browse is not None:
            score += rng_browse.uniform(0.0, 22.0)

        pre_scored.append((score, rot, stops_icaos, unvisited_cnt, owned_cnt))

    pre_scored.sort(key=lambda x: x[0], reverse=True)

    # Diversify top pool so one single hub/airline doesn't monopolize all slots
    pair_seen = set()
    airline_dep_counts = {}
    pool_target = max(limit * 3, 90)

    for item in pre_scored:
        _, rot, stops_icaos, _, _ = item
        al_name = rot["al_info"]["airline_name"]
        sig = (al_name, tuple(stops_icaos))
        if sig in pair_seen:
            continue
        pair_seen.add(sig)
        ad_key = (al_name, stops_icaos[0])
        if dep_mode != "SPECIFIC" and airline_dep_counts.get(ad_key, 0) >= 4:
            continue
        airline_dep_counts[ad_key] = airline_dep_counts.get(ad_key, 0) + 1
        diverse_pool.append(item)
        if len(diverse_pool) >= pool_target:
            break

    # Step 4: Batch fetch live weather for candidate departures & destinations
    candidate_wx_icaos = []
    for _, rot, _, _, _ in diverse_pool:
        for lg in rot["legs"]:
            for ic_w in (lg["arr_icao"], lg["dep_icao"]):
                if ic_w and ic_w not in candidate_wx_icaos:
                    candidate_wx_icaos.append(ic_w)
                if len(candidate_wx_icaos) >= 90:
                    break
            if len(candidate_wx_icaos) >= 90:
                break
        if len(candidate_wx_icaos) >= 90:
            break

    weather_by_icao = get_cached_or_fetch_weather_batch(
        candidate_wx_icaos[:90],
        force_refresh=False,
        network_fetch=need_network_wx,
    )
    return weather_by_icao


def _dispatch_build_result_cards(
    ap_geo,
    diverse_pool,
    hangar_state,
    limit,
    ref_dep_utc_ts,
    scenery_lookup,
    surprise_me,
    visits_map,
    weather_by_icao,
    weather_filter,
):
    """Step 5: the enriched result cards (legs, aircraft, SimBrief airframe, weather), up to the limit."""
    results = []
    user_sb_map = hangar_state.get("simbrief_airframes") or {}
    saved_sb_list = hangar_state.get("saved_simbrief_airframes") or []

    for base_score, rot, stops_icaos, unvisited_cnt, owned_cnt in diverse_pool:
        al_info = rot["al_info"]
        ac = rot["aircraft"]
        legs = rot["legs"]
        al_icao_code = str(al_info.get("airline_icao") or "").strip().upper()
        route_key = f"{al_icao_code or al_info.get('airline_name','')}:{':'.join(stops_icaos)}"

        # Deterministically select matching livery (rotates registrations across routes while staying repeatable)
        best_livery = _select_deterministic_livery(
            al_info.get("matching_liveries") or [],
            ac.get("id", ""),
            route_key,
        )
        # Only bind livery registration if best_livery actually belongs to `ac`
        liv_matches_ac = bool(best_livery and best_livery.get("aircraft_id") == ac.get("id"))
        eff_liv = best_livery if liv_matches_ac else None
        eff_reg = eff_liv.get("registration", "") if eff_liv else ""
        sb_match = (
            eff_liv.get("simbrief_saved_match")
            if (eff_liv and eff_liv.get("simbrief_saved_match"))
            else hangar_scanner.match_saved_simbrief_airframe(
                ac.get("icao_type", "A320"),
                eff_reg,
                saved_sb_list,
                airline_icao=al_icao_code,
            )
        )
        basetype, simbrief_type = hangar_scanner.resolve_simbrief_airframe_spec(
            ac.get("id", ""),
            ac.get("icao_type", "A320"),
            eff_liv.get("engine_variant", "") if eff_liv else "",
            eff_liv.get("wingtip_variant", "") if eff_liv else "",
            user_sb_map,
            eff_reg,
            saved_sb_list,
            airline_icao=al_icao_code,
        )
        eff_selcal = (eff_liv.get("selcal", "") if eff_liv else "") or (sb_match.get("selcal", "") if sb_match else "")

        enriched_legs = []
        turnaround_min = get_default_turnaround_min(
            icao_type=ac.get("icao_type", ""),
            basetype=basetype,
            aircraft_name=ac.get("name", ""),
            category=ac.get("category", ""),
            family_group=ac.get("family_group", ""),
        )
        cum_minutes = 0
        total_dist_nm = 0
        total_dur_min = 0

        for idx, lg in enumerate(legs):
            dep_m = _get_airport_meta(lg["dep_icao"], scenery_lookup, ap_geo, visits_map)
            arr_m = _get_airport_meta(lg["arr_icao"], scenery_lookup, ap_geo, visits_map)

            dur_m = int(lg["duration_min"])
            dist_n = int(lg["distance_nm"])
            total_dist_nm += dist_n
            total_dur_min += dur_m

            leg_flt_num = generate_deterministic_flight_number(
                al_icao_code or al_info.get("airline_name", "")[:3],
                dep_m["icao"],
                arr_m["icao"],
                dist_n,
            )
            leg_callsign = f"{al_icao_code} {leg_flt_num}".strip() if al_icao_code else leg_flt_num

            leg_dep_ts = ref_dep_utc_ts + (cum_minutes * 60.0)
            dep_solar_info = compute_solar_arrival_status(
                lat=dep_m["lat"],
                lon=dep_m["lon"],
                duration_min=0,
                dep_utc_ts=leg_dep_ts,
            )
            solar_info = compute_solar_arrival_status(
                lat=arr_m["lat"],
                lon=arr_m["lon"],
                duration_min=dur_m,
                dep_utc_ts=leg_dep_ts,
            )
            cum_minutes += dur_m + turnaround_min  # Aircraft-aware turnaround (45m narrowbody, 60m widebody)

            dep_wx_info = weather_by_icao.get(dep_m["icao"])
            wx_info = weather_by_icao.get(arr_m["icao"])
            dep_chal_info = challenging_airports.get_challenging_airport_info(dep_m["icao"])
            arr_chal_info = challenging_airports.get_challenging_airport_info(arr_m["icao"])

            enriched_legs.append({
                "leg_number": idx + 1,
                "flight_number": leg_flt_num,
                "callsign": leg_callsign,
                "dep_icao": dep_m["icao"],
                "dep_name": dep_m["name"],
                "dep_city": dep_m["city"],
                "dep_country": dep_m["country"],
                "dep_region": _country_to_region_code(dep_m["country"]),
                "dep_lat": dep_m["lat"],
                "dep_lon": dep_m["lon"],
                "dep_category": dep_m["category"],
                "dep_is_owned": dep_m["is_owned"],
                "dep_vendor": dep_m["vendor"],
                "dep_is_unvisited": dep_m["is_unvisited"],
                "dep_visit_count": dep_m["visit_count"],
                "dep_challenging": dep_chal_info,
                "arr_icao": arr_m["icao"],
                "arr_name": arr_m["name"],
                "arr_city": arr_m["city"],
                "arr_country": arr_m["country"],
                "arr_region": _country_to_region_code(arr_m["country"]),
                "arr_lat": arr_m["lat"],
                "arr_lon": arr_m["lon"],
                "arr_category": arr_m["category"],
                "arr_is_owned": arr_m["is_owned"],
                "arr_vendor": arr_m["vendor"],
                "arr_is_unvisited": arr_m["is_unvisited"],
                "arr_visit_count": arr_m["visit_count"],
                "arr_challenging": arr_chal_info,
                "distance_nm": dist_n,
                "duration_min": dur_m,
                "duration_str": lg["duration_str"],
                "turnaround_min": turnaround_min if idx > 0 else 0,
                "dep_solar": dep_solar_info,
                "solar": solar_info,
                "dep_weather": dep_wx_info,
                "weather": wx_info,
            })

        # Check live METAR weather filter against primary/any destination
        if weather_filter in ("CLEAR_VFR", "WINDY", "BAD_IFR"):
            if not any(
                el.get("weather") and weather_filter in (el["weather"].get("weather_tags") or [])
                for el in enriched_legs
            ):
                continue

        tot_h = total_dur_min // 60
        tot_m = total_dur_min % 60
        total_dur_str = f"{tot_h}h{tot_m:02d}"

        first_leg = enriched_legs[0]
        last_leg = enriched_legs[-1]

        card = {
            "score": round(base_score, 1),
            "airline_name": al_info["airline_name"],
            "airline_icao": al_info["airline_icao"],
            "airline_iata": al_info["airline_iata"],
            "flight_number": first_leg["flight_number"],
            "callsign": first_leg["callsign"],
            "livery_owned": bool(ac.get("has_matching_livery")),
            "aircraft_livery_owned": bool(ac.get("has_matching_livery")),
            "has_installed_livery": bool(ac.get("has_matching_livery")),
            "livery_key": eff_liv.get("livery_key", "") if eff_liv else "",
            "livery_title": eff_liv.get("title", "") if eff_liv else "",
            "livery_registration": eff_reg,
            "livery_selcal": eff_selcal,
            "livery_engine_variant": eff_liv.get("engine_variant", "") if eff_liv else "",
            "livery_wingtip_variant": eff_liv.get("wingtip_variant", "") if eff_liv else "",
            "aircraft_id": ac.get("id"),
            "aircraft_name": ac.get("name"),
            "icao_type": ac.get("icao_type"),
            "basetype": basetype,
            "simbrief_type": simbrief_type,
            "simbrief_saved_match": sb_match,
            "equipment_icaos": rot["equipment_icaos"],
            "scheduled_fleet_icaos": legs[0].get("scheduled_fleet_icaos") or rot["equipment_icaos"],
            "is_scheduled_aircraft": bool(ac.get("is_scheduled_match", True)),
            "is_favorite_aircraft": bool(ac.get("is_favorite")),
            "is_installed_aircraft": bool(ac.get("is_installed")),
            "legs_count": len(enriched_legs),
            "stops_icaos": stops_icaos,
            "route_chain_str": " → ".join(stops_icaos),
            "dep_icao": first_leg["dep_icao"],
            "dep_name": first_leg["dep_name"],
            "dep_city": first_leg["dep_city"],
            "dep_country": first_leg["dep_country"],
            "dep_region": first_leg["dep_region"],
            "dep_category": first_leg["dep_category"],
            "dep_is_unvisited": first_leg["dep_is_unvisited"],
            "arr_icao": first_leg["arr_icao"],
            "arr_name": first_leg["arr_name"],
            "arr_city": first_leg["arr_city"],
            "arr_country": first_leg["arr_country"],
            "arr_region": first_leg["arr_region"],
            "arr_category": first_leg["arr_category"],
            "arr_is_unvisited": first_leg["arr_is_unvisited"],
            "final_arr_icao": last_leg["arr_icao"],
            "total_distance_nm": total_dist_nm,
            "total_duration_min": total_dur_min,
            "total_duration_str": total_dur_str,
            "turnaround_min": turnaround_min,
            "unvisited_count": unvisited_cnt,
            "owned_scenery_count": owned_cnt,
            "primary_dep_weather": first_leg["dep_weather"],
            "primary_weather": first_leg["weather"],
            "primary_dep_solar": first_leg["dep_solar"],
            "primary_solar": first_leg["solar"],
            "has_challenging_airport": any(
                bool(el.get("arr_challenging") or el.get("dep_challenging"))
                for el in enriched_legs
            ),
            "legs": enriched_legs,
        }
        if surprise_me and rot.get("_surprise_weight") is not None:
            card["surprise_weight"] = round(float(rot["_surprise_weight"]), 6)
        results.append(card)

        if len(results) >= limit:
            break
    return results


def _dispatch_filter_facets(
    ac_viable_map,
    airline_stats_map,
    catalog_by_id,
    compatible_origin_set,
    dep_mode,
    fav_ids,
    pre_scored,
    results,
    solar_filter,
    weather_by_icao,
    weather_filter,
):
    """Highlighted airports and the airline / aircraft lists offered in the filters, limited by the weather filter."""
    compatible_icaos_set = set()
    if weather_filter in ("CLEAR_VFR", "WINDY", "BAD_IFR"):
        for r in results:
            for lg in (r.get("legs") or []):
                if lg.get("dep_icao"):
                    compatible_icaos_set.add(lg["dep_icao"])
                if lg.get("arr_icao"):
                    compatible_icaos_set.add(lg["arr_icao"])
    elif solar_filter != "ANY":
        # Highlight ALL solar-compatible airports across the globe (pre_scored is already solar-filtered)
        for _, _, stops_icaos, _, _ in pre_scored:
            compatible_icaos_set.update(stops_icaos)
    else:
        compatible_icaos_set.update(compatible_origin_set)
        for _, _, stops_icaos, _, _ in pre_scored:
            compatible_icaos_set.update(stops_icaos)

    # If live weather filter is active, strictly filter airline & aircraft viable pairs against weather-passing destinations
    wx_passing_dests = None
    if weather_filter in ("CLEAR_VFR", "WINDY", "BAD_IFR"):
        wx_passing_dests = set()
        for _ic_wx, _wx_info in (weather_by_icao or {}).items():
            if _wx_info and weather_filter in (_wx_info.get("weather_tags") or []):
                wx_passing_dests.add(_ic_wx)
        for _r_wx in results:
            for _lg_wx in (_r_wx.get("legs") or []):
                if _lg_wx.get("arr_icao"):
                    wx_passing_dests.add(_lg_wx["arr_icao"])

    available_airlines = []
    for _al_name, _st in airline_stats_map.items():
        _v_pairs = _st["viable_pairs"]
        _v_dests = _st["viable_dests"]
        if wx_passing_dests is not None:
            _v_pairs = {p for p in _v_pairs if p[1] in wx_passing_dests}
            _v_dests = {p[1] for p in _v_pairs}
        _v_route_cnt = len(_v_pairs)
        _v_dest_cnt = len(_v_dests)
        if _v_route_cnt <= 0:
            continue
        _al_inf = _st["al_info"]
        if _st["observed_ac_ids"]:
            _obs_sorted = sorted(
                _st["observed_ac_ids"],
                key=lambda i: (
                    i not in _al_inf["user_livery_aircraft_ids"],
                    i not in fav_ids,
                    str(catalog_by_id.get(i, {}).get("name") or ""),
                ),
            )
            _obs_icaos = []
            for _oid in _obs_sorted:
                _oic = catalog_by_id.get(_oid, {}).get("icao_type")
                if _oic and _oic not in _obs_icaos:
                    _obs_icaos.append(_oic)
            _compat_ids = _obs_sorted
            _compat_icaos = _obs_icaos[:4]
        else:
            _compat_ids = _al_inf["compat_hangar_ids"]
            _compat_icaos = _al_inf["compat_hangar_icaos"]

        _entry = {
            "airline_name": _al_name,
            "airline_icao": _al_inf["airline_icao"],
            "airline_iata": _al_inf["airline_iata"],
            "livery_owned": bool(_st["any_ac_liv"] or _al_inf["has_any_livery"]),
            "aircraft_livery_owned": bool(_st["any_ac_liv"] or _al_inf["selected_ac_livery_owned"]),
            "route_count": _v_route_cnt,
            "hangar_route_count": _v_route_cnt,
            "viable_route_count": _v_route_cnt,
            "viable_destinations_count": _v_dest_cnt,
            "livery_aircraft_ids": _al_inf["liv_hangar_ids"],
            "compatible_aircraft_ids": _compat_ids,
            "compatible_hangar_icaos": _compat_icaos,
            "scheduled_fleet_icaos": list(_al_inf.get("exact_icaos") or []),
        }
        if dep_mode == "SPECIFIC":
            _entry["viable_dest_icaos"] = sorted(_v_dests)
        available_airlines.append(_entry)

    # Strict Mini-Batch 14E ranking: viable_route_count DESC, then viable_destinations_count DESC, then alphabetical
    available_airlines.sort(
        key=lambda x: (
            -int(x["viable_route_count"]),
            -int(x["viable_destinations_count"]),
            x["airline_name"].lower(),
        )
    )
    hub_airlines = available_airlines if dep_mode == "SPECIFIC" else []

    available_aircraft = {}
    for _aid, _ast in ac_viable_map.items():
        _apairs = _ast["viable_pairs"]
        if wx_passing_dests is not None:
            _apairs = {p for p in _apairs if p[2] in wx_passing_dests}
        if not _apairs:
            continue
        _adests = {p[2] for p in _apairs}
        available_aircraft[_aid] = {
            "viable_route_count": len(_apairs),
            "viable_destinations_count": len(_adests),
        }
    return available_aircraft, available_airlines, compatible_icaos_set, hub_airlines


def _dispatch_keep_charter_aircraft_selectable(
    _airport_matches_dest_scope,
    airline_query,
    all_hangar_ids,
    ap_geo,
    available_aircraft,
    catalog_by_id,
    dep_icao_filter,
    dep_mode,
    rwy_max,
    scenery_lookup,
    visits_map,
):
    """Keeps active business jets / GA aircraft selectable in the aircraft list after a departure airport is picked."""
    if not airline_query:
        _charter_hangar_acs = [
            catalog_by_id[aid] for aid in all_hangar_ids
            if aid in catalog_by_id and aid not in available_aircraft and _is_private_charter_aircraft(catalog_by_id[aid])
        ]
        if _charter_hangar_acs:
            _ch_dep_ic = dep_icao_filter if (dep_mode == "SPECIFIC" and dep_icao_filter in ap_geo) else ""
            if _ch_dep_ic:
                _ch_dep_g = ap_geo[_ch_dep_ic]
                _ch_dep_rwy = int(rwy_max.get(_ch_dep_ic, 0) or 0) or 7500
                _ch_dest_metas = [
                    (ic, _get_airport_meta(ic, scenery_lookup, ap_geo, visits_map), int(rwy_max.get(ic, 0) or 0) or 7500)
                    for ic in scenery_lookup.keys()
                    if ic != _ch_dep_ic and ic in ap_geo and not is_commercial_closed_airport(ic, ap_geo)
                ]
                for _cac in _charter_hangar_acs:
                    _c_min_rwy = int(_cac.get("min_runway_ft") or 3200)
                    _c_max_rng = int(_cac.get("max_range_nm") or 2000)
                    if _ch_dep_rwy < _c_min_rwy:
                        continue
                    _c_dests = 0
                    for _dic, _dm, _drwy in _ch_dest_metas:
                        if _drwy < _c_min_rwy or not _airport_matches_dest_scope(_dm):
                            continue
                        _dn = haversine_nm(_ch_dep_g["lat"], _ch_dep_g["lon"], _dm["lat"], _dm["lon"])
                        if 15.0 <= _dn <= _c_max_rng:
                            _c_dests += 1
                    if _c_dests > 0:
                        available_aircraft[_cac["id"]] = {
                            "viable_route_count": _c_dests,
                            "viable_destinations_count": _c_dests,
                        }
            else:
                _owned_cnt_quick = sum(1 for ic in scenery_lookup.keys() if ic in ap_geo)
                if _owned_cnt_quick >= 2:
                    for _cac in _charter_hangar_acs:
                        available_aircraft[_cac["id"]] = {
                            "viable_route_count": _owned_cnt_quick,
                            "viable_destinations_count": _owned_cnt_quick,
                        }


# ---------------------------------------------------------------------------
# Helpers that used to be nested inside search_global_dispatch_flights, moved out verbatim.
# The search values they read are bound once with functools.partial where they were defined.
# ---------------------------------------------------------------------------

def _dispatch_matches_scenery_source(ap_meta, src):
    if src == "PAYWARE":
        return ap_meta["category"] == "PAYWARE"
    if src == "FREEWARE":
        return ap_meta["category"] == "FREEWARE"
    if src == "ASOBO":
        return ap_meta["category"] == "ASOBO"
    if src in ("ANY_OWNED", "OWNED", "OWNED_CUSTOM"):
        return ap_meta["is_owned"]
    return True


def _dispatch_matches_layer1_sets(ap_meta, *, country_isos_set, pricing_cats_set, visible_icaos_set):
    if visible_icaos_set is not None:
        return ap_meta["icao"] in visible_icaos_set
    if pricing_cats_set is not None and ap_meta["category"] not in pricing_cats_set:
        return False
    if country_isos_set is not None:
        ap_c = str(ap_meta.get("country") or "").strip().upper()
        if ap_c not in country_isos_set:
            return False
    return True


def _dispatch_airport_matches_dest_scope(
    ap_meta, is_final_leg=True,
    *,
    _matches_layer1_sets,
    _matches_scenery_source,
    allow_default_sceneries,
    arr_icao_filter,
    country_isos_set,
    dep_mode,
    dest_scope,
    has_arr_icao,
    legs_count,
    owned_dest_only,
    pricing_cats_set,
    scenery_source,
    strict_dest_display_filter,
    visible_icaos_set,
):
    if has_arr_icao and is_final_leg and legs_count == 1:
        return ap_meta["icao"] == arr_icao_filter
    if has_arr_icao and ap_meta["icao"] == arr_icao_filter:
        return True
    if owned_dest_only and not ap_meta["is_owned"]:
        return False
    if dep_mode == "SPECIFIC":
        if strict_dest_display_filter and (visible_icaos_set is not None or pricing_cats_set is not None or country_isos_set is not None):
            if not _matches_layer1_sets(ap_meta):
                return False
            return True if allow_default_sceneries else bool(ap_meta["is_owned"])
        if pricing_cats_set is not None and ap_meta["category"] not in pricing_cats_set:
            return False
        if country_isos_set is not None:
            ap_c = str(ap_meta.get("country") or "").strip().upper()
            if ap_c not in country_isos_set:
                return False
        if scenery_source in ("PAYWARE", "FREEWARE", "ASOBO"):
            return _matches_scenery_source(ap_meta, scenery_source)
        if dest_scope == "PAYWARE_ONLY":
            return ap_meta["category"] == "PAYWARE"
        return True if allow_default_sceneries else bool(ap_meta["is_owned"])
    if visible_icaos_set is not None or pricing_cats_set is not None or country_isos_set is not None:
        if not _matches_layer1_sets(ap_meta):
            return False
        return True if allow_default_sceneries else bool(ap_meta["is_owned"])
    if scenery_source:
        if not _matches_scenery_source(ap_meta, scenery_source):
            return False
        return True if allow_default_sceneries else bool(ap_meta["is_owned"])
    if dest_scope == "PAYWARE_ONLY":
        return ap_meta["category"] == "PAYWARE"
    if dest_scope == "OWNED_CUSTOM":
        return ap_meta["is_owned"]
    return True if allow_default_sceneries else bool(ap_meta["is_owned"])


def _dispatch_airport_matches_dep_scope(
    ap_meta,
    *,
    _matches_layer1_sets,
    _matches_scenery_source,
    allow_default_sceneries,
    country_isos_set,
    dep_icao_filter,
    dep_mode,
    pricing_cats_set,
    scenery_source,
    visible_icaos_set,
):
    if dep_mode == "SPECIFIC":
        return ap_meta["icao"] == dep_icao_filter
    if visible_icaos_set is not None or pricing_cats_set is not None or country_isos_set is not None:
        if not _matches_layer1_sets(ap_meta):
            return False
        return True if allow_default_sceneries else bool(ap_meta["is_owned"])
    if scenery_source:
        if not _matches_scenery_source(ap_meta, scenery_source):
            return False
        return True if allow_default_sceneries else bool(ap_meta["is_owned"])
    if dep_mode == "ANY_PAYWARE":
        return ap_meta["category"] == "PAYWARE"
    if dep_mode == "ANY_OWNED":
        return ap_meta["is_owned"]
    return True if allow_default_sceneries else bool(ap_meta["is_owned"])


def _dispatch_eval_single_leg(
    orig_ic, dest_ic, al_info, candidate_pool_ids=None,
    *,
    _eval_leg_memo,
    _stage_sched_cache,
    ap_geo,
    catalog_by_id,
    covered_icaos_by_ac,
    fav_ids,
    inst_ids,
    max_dur,
    min_dur,
    require_installed_livery,
    rwy_max,
    target_ac_ids,
):
    use_memo = (candidate_pool_ids is None)
    if use_memo:
        m_key = (al_info["airline_name"], orig_ic, dest_ic)
        if m_key in _eval_leg_memo:
            return _eval_leg_memo[m_key]

    o_geo = ap_geo.get(orig_ic)
    d_geo = ap_geo.get(dest_ic)
    if not o_geo or not d_geo:
        if use_memo:
            _eval_leg_memo[m_key] = None
        return None
    dist_nm = haversine_nm(o_geo["lat"], o_geo["lon"], d_geo["lat"], d_geo["lon"])
    if dist_nm < 15.0:
        if use_memo:
            _eval_leg_memo[m_key] = None
        return None

    # Quick duration pre-check using typical cruise bounds before full aircraft matching
    if min_dur > 0 or max_dur < 99999:
        approx_dur = int(round((dist_nm / 390.0) * 60.0 + 22.0))
        if (min_dur > 0 and approx_dur < (min_dur - 25)) or (max_dur < 99999 and approx_dur > (max_dur + 45)):
            if use_memo:
                _eval_leg_memo[m_key] = None
            return None

    base_fleet = al_info["base_fleet"]
    if not base_fleet:
        if dist_nm < 300:
            allowed_fams = ["A320_FAM", "B737_FAM", "A220_FAM", "ERJ_FAM", "ATR_FAM", "CRJ_FAM"]
        elif dist_nm < 1600:
            allowed_fams = ["A320_FAM", "B737_FAM", "A220_FAM", "ERJ_FAM"]
        elif dist_nm < 3200:
            allowed_fams = ["A320_FAM", "B737_FAM", "A330_FAM", "B787_FAM", "A350_FAM", "B777_FAM"]
        else:
            allowed_fams = ["A350_FAM", "B777_FAM", "B787_FAM", "A330_FAM", "A380_FAM", "B747_FAM"]
    else:
        allowed_fams = base_fleet

    comp_fams = []
    for fam in allowed_fams:
        min_d, max_d = FAMILY_STAGE_LIMITS_NM.get(fam, (20, 8500))
        if len(allowed_fams) <= 2:
            min_d = min(min_d, 40)
        if min_d <= dist_nm <= max_d:
            comp_fams.append(fam)
    if not comp_fams:
        for fam in allowed_fams:
            _, max_d = FAMILY_STAGE_LIMITS_NM.get(fam, (20, 8500))
            if dist_nm <= max_d:
                comp_fams.append(fam)
        if not comp_fams:
            comp_fams = list(allowed_fams[:2])

    o_rwy = rwy_max.get(orig_ic, 8000)
    d_rwy = rwy_max.get(dest_ic, 8000)
    lim_rwy = min(o_rwy, d_rwy)
    liv_ac_ids = al_info["user_livery_aircraft_ids"]
    ac_pool = candidate_pool_ids if candidate_pool_ids is not None else target_ac_ids

    al_ic_code = al_info.get("airline_icao") or ""
    dist_bucket = 0 if dist_nm < 400 else (1 if dist_nm < 1400 else (2 if dist_nm < 2800 else 3))
    sched_key = (al_ic_code, tuple(comp_fams), dist_bucket)
    sched_cached = _stage_sched_cache.get(sched_key)
    if sched_cached is None:
        exact_stage_icaos, is_curated_al = resolve_stage_scheduled_icaos(al_ic_code, comp_fams, dist_nm)
        exact_stage_set = set(exact_stage_icaos)
        subst_icaos_ordered = build_ordered_variant_subst_icaos(exact_stage_icaos) if is_curated_al else []
        subst_rank_map = {ic: idx for idx, ic in enumerate(subst_icaos_ordered)}
        sched_cached = (exact_stage_icaos, is_curated_al, exact_stage_set, subst_rank_map)
        _stage_sched_cache[sched_key] = sched_cached
    else:
        exact_stage_icaos, is_curated_al, exact_stage_set, subst_rank_map = sched_cached

    exact_candidates = []
    subst_candidates = []

    for ac_id in ac_pool:
        ac = catalog_by_id.get(ac_id)
        if not ac:
            continue
        fam = ac.get("family_group", "")
        cov = covered_icaos_by_ac.get(ac_id) or set()
        is_exact_match = False
        subst_rk = 999

        if is_curated_al:
            if cov & exact_stage_set:
                is_exact_match = True
            elif ac_id not in NON_AIRLINE_SPECIAL_AIRCRAFT_IDS:
                sub_hits = [subst_rank_map[ic] for ic in cov if ic in subst_rank_map]
                if sub_hits:
                    subst_rk = min(sub_hits)
                else:
                    continue
            else:
                continue
        else:
            if ac_id in NON_AIRLINE_SPECIAL_AIRCRAFT_IDS:
                continue
            if fam not in comp_fams:
                continue
            is_exact_match = True

        if lim_rwy < int(ac.get("min_runway_ft") or 4500):
            continue
        if dist_nm > int(ac.get("max_range_nm") or 3500):
            continue
        has_liv = ac_id in liv_ac_ids
        if require_installed_livery and not has_liv:
            continue
        dur_m, dur_s = compute_flight_duration(
            dist_nm, ac.get("cruise_kts", 455), dep_icao=orig_ic, arr_icao=dest_ic
        )
        if (min_dur > 0 and dur_m < min_dur) or (max_dur < 99999 and dur_m > max_dur):
            continue
        is_fav = ac_id in fav_ids
        is_inst = ac_id in inst_ids
        entry = {
            "id": ac_id,
            "name": ac.get("name"),
            "icao_type": ac.get("icao_type"),
            "family_group": fam,
            "cruise_kts": ac.get("cruise_kts", 455),
            "is_favorite": is_fav,
            "is_installed": is_inst,
            "has_matching_livery": has_liv,
            "is_scheduled_match": is_exact_match,
            "_subst_rank": subst_rk,
            "duration_min": dur_m,
            "duration_str": dur_s,
        }
        if is_exact_match:
            exact_candidates.append(entry)
        else:
            subst_candidates.append(entry)

    if exact_candidates:
        # If exact scheduled candidates lack a livery while a close active substitution HAS a real livery,
        # include the livery-bearing substitution so real-livery flights (e.g. Fenix A321 AJet TC-GPD) are never discarded!
        exact_has_liv = any(c["has_matching_livery"] for c in exact_candidates)
        subst_with_liv = [c for c in subst_candidates if c["has_matching_livery"]]
        candidate_aircraft = (exact_candidates + subst_with_liv) if (not exact_has_liv and subst_with_liv) else exact_candidates
        candidate_aircraft.sort(
            key=lambda x: (
                not (x["is_favorite"] and x["has_matching_livery"]),
                not x["has_matching_livery"],
                not x["is_scheduled_match"],
                not x["is_favorite"],
                not x["is_installed"],
                str(x.get("name") or ""),
            )
        )
    elif subst_candidates:
        candidate_aircraft = subst_candidates
        candidate_aircraft.sort(
            key=lambda x: (
                not x["has_matching_livery"],
                x["_subst_rank"],
                not x["is_favorite"],
                not x["is_installed"],
                str(x.get("name") or ""),
            )
        )
    else:
        if use_memo:
            _eval_leg_memo[m_key] = None
        return None

    best_ac = candidate_aircraft[0]
    if exact_stage_icaos:
        equip_icaos = list(exact_stage_icaos[:5])
    else:
        equip_icaos = []
        for ca in candidate_aircraft:
            ic_t = ca.get("icao_type")
            if ic_t and ic_t not in equip_icaos:
                equip_icaos.append(ic_t)

    res_leg = {
        "dep_icao": orig_ic,
        "arr_icao": dest_ic,
        "distance_nm": int(round(dist_nm)),
        "duration_min": best_ac["duration_min"],
        "duration_str": best_ac["duration_str"],
        "primary_aircraft": best_ac,
        "candidate_aircraft": candidate_aircraft,
        "compatible_ac_ids": {ca["id"] for ca in candidate_aircraft},
        "exact_compatible_ac_ids": {ca["id"] for ca in exact_candidates},
        "scheduled_fleet_icaos": exact_stage_icaos,
        "equipment_icaos": equip_icaos[:5],
    }
    if use_memo:
        _eval_leg_memo[m_key] = res_leg
    return res_leg


def _dispatch_cached_sun_alt(lat_v: float, lon_v: float, ts_v: float, *, _solar_alt_cache) -> float:
    key = (round(float(lat_v), 2), round(float(lon_v), 2), int(float(ts_v) // 300))
    cached = _solar_alt_cache.get(key)
    if cached is not None:
        return cached
    try:
        alt_deg, _, _ = compute_solar_elevation_deg(lat_v, lon_v, ts_v)
    except Exception:
        alt_deg = 20.0
    _solar_alt_cache[key] = alt_deg
    return alt_deg


def _dispatch_check_single_leg_solar(
    orig_meta_s, dest_meta_s, dur_m: int,
    *,
    _get_cached_sun_alt,
    ref_dep_utc_ts,
    solar_filter,
) -> tuple:
    if solar_filter == "ANY":
        return True, True
    d_alt = _get_cached_sun_alt(orig_meta_s["lat"], orig_meta_s["lon"], ref_dep_utc_ts)
    a_alt = _get_cached_sun_alt(dest_meta_s["lat"], dest_meta_s["lon"], ref_dep_utc_ts + (int(dur_m) * 60.0))
    s_ok, r_ok, _ = evaluate_leg_solar_match(d_alt, a_alt, solar_filter)
    return s_ok, r_ok


def _dispatch_out_legs_for_node(
    al_info, node_ic: str, require_owned: bool=False,
    *,
    _airport_matches_dest_scope,
    _eval_single_leg,
    _expanded_out_nodes,
    adj_by_airline,
    ap_geo,
    dep_icao_filter,
    dep_mode,
    routes_db,
    scenery_lookup,
    visits_map,
) -> list:
    """
    Returns real, duration/fleet-compatible outgoing legs for `al_info` from `node_ic`.
    In STATE_1, directly reuses pre-evaluated adj_by_airline (0 extra work).
    In STATE_2 (specific origin), lazily evaluates & memoizes outgoing edges from reachable intermediate hubs.
    """
    al_nm = al_info["airline_name"]
    if dep_mode != "SPECIFIC":
        legs_list = (adj_by_airline.get(al_nm) or {}).get(node_ic) or []
        if require_owned:
            return [lg for lg in legs_list if _get_airport_meta(lg["arr_icao"], scenery_lookup, ap_geo, visits_map)["is_owned"]]
        return legs_list

    exp_key = (al_nm, node_ic)
    if exp_key not in _expanded_out_nodes:
        _expanded_out_nodes.add(exp_key)
        if node_ic != dep_icao_filter:
            raw_dests = (routes_db.get(node_ic) or {}).get(al_nm) or []
            built = []
            for d_raw in raw_dests:
                d_ic = str(d_raw or "").strip().upper()
                if not d_ic or d_ic == node_ic or is_commercial_closed_airport(d_ic, ap_geo):
                    continue
                d_meta = _get_airport_meta(d_ic, scenery_lookup, ap_geo, visits_map)
                if not _airport_matches_dest_scope(d_meta, is_final_leg=False):
                    continue
                lg_eval = _eval_single_leg(node_ic, d_ic, al_info)
                if lg_eval:
                    built.append(lg_eval)
            if built:
                adj_by_airline.setdefault(al_nm, {})[node_ic] = built
    legs_list = (adj_by_airline.get(al_nm) or {}).get(node_ic) or []
    if require_owned:
        return [lg for lg in legs_list if _get_airport_meta(lg["arr_icao"], scenery_lookup, ap_geo, visits_map)["is_owned"]]
    return legs_list


def _dispatch_rank_out_edges(
    legs_list: list, require_liv_first: bool=True,
    *,
    ap_geo,
    challenging_only,
    cooldown_profile,
    prioritize_unvisited,
    rng,
    scenery_lookup,
    shuffle_seed,
    surprise_me,
    visits_map,
) -> list:
    """Orders outgoing edges favoring owned addons, unvisited stops, livery-eligible aircraft & Logbook freshness."""
    if len(legs_list) <= 1:
        return list(legs_list)
    scored = []
    lb_ap = (cooldown_profile["lb"]["airport"] if cooldown_profile else {})
    for lg in legs_list:
        arr_ic = lg["arr_icao"]
        am = _get_airport_meta(arr_ic, scenery_lookup, ap_geo, visits_map)
        sc_v = 0.0
        if am["is_owned"]:
            sc_v += 4.0
        if prioritize_unvisited and am["is_unvisited"]:
            sc_v += 2.0
        if challenging_only and challenging_airports.is_challenging_airport(arr_ic):
            sc_v += 4.5
        if require_liv_first and lg["primary_aircraft"].get("has_matching_livery"):
            sc_v += 1.5
        if lb_ap and arr_ic in lb_ap:
            sc_v += _eval_dim_weight(lb_ap, arr_ic, _COOLDOWN_DIM_PARAMS["airport"][0]) * 2.0
        else:
            sc_v += 2.0
        if surprise_me or shuffle_seed is not None:
            sc_v += rng.uniform(0.0, 2.5)
        scored.append((sc_v, lg))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [lg for _, lg in scored]


def _dispatch_origin_passes_solar_prefilter(
    orig_ic: str,
    *,
    _get_cached_sun_alt,
    ap_geo,
    ref_dep_utc_ts,
    scenery_lookup,
    solar_filter,
    visits_map,
) -> bool:
    """Skips building hopeless multi-leg chains from nocturnal hubs when DAYLIGHT is active (and vice versa)."""
    if solar_filter == "ANY":
        return True
    om = _get_airport_meta(orig_ic, scenery_lookup, ap_geo, visits_map)
    d_alt = _get_cached_sun_alt(om["lat"], om["lon"], ref_dep_utc_ts)
    if solar_filter == "DAYLIGHT":
        return d_alt >= 0.0
    if solar_filter == "NIGHT":
        return d_alt < -2.0
    return True


def _dispatch_build_rotations_for_legs_count(
    target_n: int, require_owned_hops: bool=False,
    *,
    _get_out_legs_for_node,
    _origin_passes_solar_prefilter,
    _rank_out_edges,
    adj_by_airline,
    al_info_by_name,
    dep_icao_filter,
    dep_mode,
    leg1_candidates,
    rng,
    shuffle_seed,
    surprise_me,
) -> list:
    """
    Builds realistic, strictly single-airline `target_n`-leg rotations (1..4) from adj_by_airline.
    Invariants enforced unconditionally:
      - 100% of legs are real routes in routes_db for the exact same airline_name
      - Shared eligible Hangar aircraft intersection across ALL N legs is non-empty
      - Every directed edge (u_i, v_i) in the rotation is strictly unique (ZERO A->B->A->B ping-pong!)
      - No non-hub outstation is visited twice
    """
    if target_n <= 1:
        return [
            {
                "al_info": al_info,
                "aircraft": leg1["primary_aircraft"],
                "equipment_icaos": leg1["equipment_icaos"],
                "legs": [leg1],
            }
            for al_info, leg1 in leg1_candidates
        ]

    rotations_out = []
    seen_chain_sigs = set()
    max_per_base = 40 if dep_mode == "SPECIFIC" else 8
    max_per_airline = 70 if dep_mode == "SPECIFIC" else 110
    global_cap = 2200 if dep_mode == "SPECIFIC" else 3600

    def _try_add(al_info, legs_seq: list, shared_ac: set) -> bool:
        if not shared_ac or len(legs_seq) != target_n:
            return False
        # Absolute invariant: every directed edge (u, v) strictly unique -> zero ping-pong!
        dir_edges = {(lg["dep_icao"], lg["arr_icao"]) for lg in legs_seq}
        if len(dir_edges) != target_n:
            return False
        stops = tuple([legs_seq[0]["dep_icao"]] + [lg["arr_icao"] for lg in legs_seq])
        sig = (al_info["airline_name"], stops)
        if sig in seen_chain_sigs:
            return False
        seen_chain_sigs.add(sig)
        p0 = legs_seq[0]["primary_aircraft"]
        chosen = p0 if p0["id"] in shared_ac else next(
            (ca for ca in (legs_seq[0].get("candidate_aircraft") or []) if ca["id"] in shared_ac),
            p0,
        )
        rotations_out.append({
            "al_info": al_info,
            "aircraft": chosen,
            "equipment_icaos": legs_seq[0]["equipment_icaos"],
            "legs": list(legs_seq),
            "_shared_ac_ids": set(shared_ac),
        })
        return True

    al_names_order = list(adj_by_airline.keys())
    if surprise_me or shuffle_seed is not None:
        rng.shuffle(al_names_order)
    # Prioritize airlines with installed liveries first so global cap never starves Tier-1 livery carriers
    al_names_order.sort(key=lambda nm: not bool((al_info_by_name.get(nm) or {}).get("has_any_livery")))

    for al_nm in al_names_order:
        if len(rotations_out) >= global_cap:
            break
        al_info = al_info_by_name.get(al_nm)
        if not al_info:
            continue
        al_cnt = 0
        start_nodes = [dep_icao_filter] if dep_mode == "SPECIFIC" else list((adj_by_airline.get(al_nm) or {}).keys())
        if surprise_me or shuffle_seed is not None:
            rng.shuffle(start_nodes)

        for a_ic in start_nodes:
            if al_cnt >= max_per_airline or len(rotations_out) >= global_cap:
                break
            if not _origin_passes_solar_prefilter(a_ic):
                continue
            out_a_raw = _get_out_legs_for_node(al_info, a_ic, require_owned=require_owned_hops)
            if not out_a_raw:
                continue
            out_a = _rank_out_edges(out_a_raw)
            out_a_by_dest = {lg["arr_icao"]: lg for lg in out_a}
            base_cnt = 0

            if target_n == 2:
                # Pattern 2A (Return A->B->A) & Pattern 2B (Transit A->B->C, C != A)
                for leg1 in out_a[:14]:
                    if base_cnt >= max_per_base or al_cnt >= max_per_airline:
                        break
                    b_ic = leg1["arr_icao"]
                    out_b = _rank_out_edges(_get_out_legs_for_node(al_info, b_ic, require_owned=require_owned_hops))
                    if not out_b:
                        continue
                    # 2A: Check real return B -> A
                    ret_ba = next((lg for lg in out_b if lg["arr_icao"] == a_ic), None)
                    if ret_ba:
                        sh = leg1["compatible_ac_ids"] & ret_ba["compatible_ac_ids"]
                        if sh and _try_add(al_info, [leg1, ret_ba], sh):
                            base_cnt += 1
                            al_cnt += 1
                    # 2B: Real onward B -> C (C != A)
                    c_added = 0
                    for leg2 in out_b:
                        if c_added >= 2 or base_cnt >= max_per_base or al_cnt >= max_per_airline:
                            break
                        c_ic = leg2["arr_icao"]
                        if c_ic == a_ic or c_ic == b_ic:
                            continue
                        sh = leg1["compatible_ac_ids"] & leg2["compatible_ac_ids"]
                        if sh and _try_add(al_info, [leg1, leg2], sh):
                            c_added += 1
                            base_cnt += 1
                            al_cnt += 1

            elif target_n == 3:
                # Pre-collect bidirectional spokes from A for fast Pattern 3A (A->B->A->C)
                bidir_a = []
                for lg_ab in out_a[:12]:
                    b_ic = lg_ab["arr_icao"]
                    out_b = _get_out_legs_for_node(al_info, b_ic, require_owned=require_owned_hops)
                    lg_ba = next((x for x in out_b if x["arr_icao"] == a_ic), None)
                    if lg_ba:
                        sh_aba = lg_ab["compatible_ac_ids"] & lg_ba["compatible_ac_ids"]
                        if sh_aba:
                            bidir_a.append((lg_ab, lg_ba, sh_aba))

                # Pattern 3A: Classic Hub Double-Spoke A -> B -> A -> C (C not in {A, B})
                for lg_ab, lg_ba, sh_aba in bidir_a[:6]:
                    if base_cnt >= max_per_base or al_cnt >= max_per_airline:
                        break
                    b_ic = lg_ab["arr_icao"]
                    added_c = 0
                    for lg_ac in out_a:
                        if added_c >= 2 or base_cnt >= max_per_base or al_cnt >= max_per_airline:
                            break
                        c_ic = lg_ac["arr_icao"]
                        if c_ic == b_ic or c_ic == a_ic:
                            continue
                        sh3 = sh_aba & lg_ac["compatible_ac_ids"]
                        if sh3 and _try_add(al_info, [lg_ab, lg_ba, lg_ac], sh3):
                            added_c += 1
                            base_cnt += 1
                            al_cnt += 1

                # Pattern 3B (Triangle A->B->C->A), Pattern 3C (Outstation->Hub->Spoke->Hub B->H->C->H), Pattern 3D (A->B->C->D)
                for leg1 in out_a[:10]:
                    if base_cnt >= max_per_base or al_cnt >= max_per_airline:
                        break
                    b_ic = leg1["arr_icao"]
                    out_b = _rank_out_edges(_get_out_legs_for_node(al_info, b_ic, require_owned=require_owned_hops))
                    for leg2 in out_b[:8]:
                        if base_cnt >= max_per_base or al_cnt >= max_per_airline:
                            break
                        c_ic = leg2["arr_icao"]
                        if c_ic == a_ic or c_ic == b_ic:
                            continue
                        sh12 = leg1["compatible_ac_ids"] & leg2["compatible_ac_ids"]
                        if not sh12:
                            continue
                        out_c = _rank_out_edges(_get_out_legs_for_node(al_info, c_ic, require_owned=require_owned_hops))
                        if not out_c:
                            continue
                        # 3B: Closed triangle A -> B -> C -> A
                        lg_ca = next((x for x in out_c if x["arr_icao"] == a_ic), None)
                        if lg_ca:
                            sh3 = sh12 & lg_ca["compatible_ac_ids"]
                            if sh3 and _try_add(al_info, [leg1, leg2, lg_ca], sh3):
                                base_cnt += 1
                                al_cnt += 1
                        # 3C: Outstation -> Hub -> Spoke -> Hub (s0=a_ic, s1=b_ic, s2=c_ic, s3=b_ic)
                        if base_cnt < max_per_base and al_cnt < max_per_airline:
                            lg_cb = next((x for x in out_c if x["arr_icao"] == b_ic), None)
                            if lg_cb:
                                sh3 = sh12 & lg_cb["compatible_ac_ids"]
                                if sh3 and _try_add(al_info, [leg1, leg2, lg_cb], sh3):
                                    base_cnt += 1
                                    al_cnt += 1
                        # 3D: Open onward chain A -> B -> C -> D (all 4 stops distinct)
                        if base_cnt < max_per_base and al_cnt < max_per_airline:
                            for leg3 in out_c[:2]:
                                d_ic = leg3["arr_icao"]
                                if d_ic in (a_ic, b_ic, c_ic):
                                    continue
                                sh3 = sh12 & leg3["compatible_ac_ids"]
                                if sh3 and _try_add(al_info, [leg1, leg2, leg3], sh3):
                                    base_cnt += 1
                                    al_cnt += 1
                                    break

            elif target_n == 4:
                # Pre-collect bidirectional spokes from A for Pattern 4A (A->B->A->C->A)
                bidir_a = []
                for lg_ab in out_a[:12]:
                    b_ic = lg_ab["arr_icao"]
                    out_b = _get_out_legs_for_node(al_info, b_ic, require_owned=require_owned_hops)
                    lg_ba = next((x for x in out_b if x["arr_icao"] == a_ic), None)
                    if lg_ba:
                        sh_aba = lg_ab["compatible_ac_ids"] & lg_ba["compatible_ac_ids"]
                        if sh_aba:
                            bidir_a.append((lg_ab, lg_ba, sh_aba))

                # Pattern 4A: Classic Full-Day Crew Rotation A -> B -> A -> C -> A (B != C, returns home to A!)
                for idx_b in range(min(len(bidir_a), 6)):
                    if base_cnt >= max_per_base or al_cnt >= max_per_airline:
                        break
                    lg_ab, lg_ba, sh_ab = bidir_a[idx_b]
                    b_ic = lg_ab["arr_icao"]
                    c_pairs = 0
                    for idx_c in range(len(bidir_a)):
                        if c_pairs >= 2 or base_cnt >= max_per_base or al_cnt >= max_per_airline:
                            break
                        if idx_c == idx_b:
                            continue
                        lg_ac, lg_ca, sh_ac = bidir_a[idx_c]
                        if lg_ac["arr_icao"] == b_ic:
                            continue
                        sh4 = sh_ab & sh_ac
                        if sh4 and _try_add(al_info, [lg_ab, lg_ba, lg_ac, lg_ca], sh4):
                            c_pairs += 1
                            base_cnt += 1
                            al_cnt += 1

                # Pattern 4B: Outstation Full-Day via Hub: A(outstation) -> H(hub) -> C -> H -> A (returns home to A!)
                # or A -> H -> C -> H -> D (all distinct outstations) — ideal for Fly From LDDU!
                for leg1 in out_a[:8]:
                    if base_cnt >= max_per_base or al_cnt >= max_per_airline:
                        break
                    h_ic = leg1["arr_icao"]
                    out_h = _rank_out_edges(_get_out_legs_for_node(al_info, h_ic, require_owned=require_owned_hops))
                    if len(out_h) < 2:
                        continue
                    lg_ha = next((x for x in out_h if x["arr_icao"] == a_ic), None)
                    for lg_hc in out_h[:8]:
                        if base_cnt >= max_per_base or al_cnt >= max_per_airline:
                            break
                        c_ic = lg_hc["arr_icao"]
                        if c_ic == a_ic or c_ic == h_ic:
                            continue
                        sh12 = leg1["compatible_ac_ids"] & lg_hc["compatible_ac_ids"]
                        if not sh12:
                            continue
                        out_c = _get_out_legs_for_node(al_info, c_ic, require_owned=require_owned_hops)
                        lg_ch = next((x for x in out_c if x["arr_icao"] == h_ic), None)
                        if not lg_ch:
                            continue
                        sh123 = sh12 & lg_ch["compatible_ac_ids"]
                        if not sh123:
                            continue
                        # 4B-Home: A -> H -> C -> H -> A (e.g. LDDU -> LGAV -> LROP -> LGAV -> LDDU!)
                        if lg_ha:
                            sh4 = sh123 & lg_ha["compatible_ac_ids"]
                            if sh4 and _try_add(al_info, [leg1, lg_hc, lg_ch, lg_ha], sh4):
                                base_cnt += 1
                                al_cnt += 1
                        # 4B-Open: A -> H -> C -> H -> D (D not in {A, H, C})
                        if base_cnt < max_per_base and al_cnt < max_per_airline:
                            for lg_hd in out_h[:4]:
                                d_ic = lg_hd["arr_icao"]
                                if d_ic in (a_ic, h_ic, c_ic):
                                    continue
                                sh4 = sh123 & lg_hd["compatible_ac_ids"]
                                if sh4 and _try_add(al_info, [leg1, lg_hc, lg_ch, lg_hd], sh4):
                                    base_cnt += 1
                                    al_cnt += 1
                                    break

                # Pattern 4C: Point-to-Point 4-leg loop A->B->C->D->A or chain A->B->C->D->E (all intermediate stops distinct)
                if base_cnt < max_per_base and al_cnt < max_per_airline:
                    for leg1 in out_a[:5]:
                        if base_cnt >= max_per_base or al_cnt >= max_per_airline:
                            break
                        b_ic = leg1["arr_icao"]
                        out_b = _rank_out_edges(_get_out_legs_for_node(al_info, b_ic, require_owned=require_owned_hops))
                        for leg2 in out_b[:4]:
                            if base_cnt >= max_per_base or al_cnt >= max_per_airline:
                                break
                            c_ic = leg2["arr_icao"]
                            if c_ic in (a_ic, b_ic):
                                continue
                            sh12 = leg1["compatible_ac_ids"] & leg2["compatible_ac_ids"]
                            if not sh12:
                                continue
                            out_c = _rank_out_edges(_get_out_legs_for_node(al_info, c_ic, require_owned=require_owned_hops))
                            for leg3 in out_c[:3]:
                                if base_cnt >= max_per_base or al_cnt >= max_per_airline:
                                    break
                                d_ic = leg3["arr_icao"]
                                if d_ic in (a_ic, b_ic, c_ic):
                                    continue
                                sh123 = sh12 & leg3["compatible_ac_ids"]
                                if not sh123:
                                    continue
                                out_d = _rank_out_edges(_get_out_legs_for_node(al_info, d_ic, require_owned=require_owned_hops))
                                if not out_d:
                                    continue
                                # Prefer closing loop D -> A, else distinct E
                                lg_da = next((x for x in out_d if x["arr_icao"] == a_ic), None)
                                if lg_da:
                                    sh4 = sh123 & lg_da["compatible_ac_ids"]
                                    if sh4 and _try_add(al_info, [leg1, leg2, leg3, lg_da], sh4):
                                        base_cnt += 1
                                        al_cnt += 1
                                        continue
                                for leg4 in out_d[:2]:
                                    e_ic = leg4["arr_icao"]
                                    if e_ic in (a_ic, b_ic, c_ic, d_ic):
                                        continue
                                    sh4 = sh123 & leg4["compatible_ac_ids"]
                                    if sh4 and _try_add(al_info, [leg1, leg2, leg3, leg4], sh4):
                                        base_cnt += 1
                                        al_cnt += 1
                                        break

    return rotations_out


def _dispatch_apply_solar_filter_to_rotations(
    rots: list,
    *,
    _get_cached_sun_alt,
    ap_geo,
    ref_dep_utc_ts,
    scenery_lookup,
    solar_filter,
    visits_map,
) -> tuple:
    if solar_filter == "ANY":
        for rot in rots:
            rot["_solar_weight_mult"] = 1.0
        return rots, False
    strict_rots = []
    relaxed_rots = []
    for rot in rots:
        legs_r = rot["legs"]
        cum_m = 0
        leg_alts = []
        for lg in legs_r:
            dm = _get_airport_meta(lg["dep_icao"], scenery_lookup, ap_geo, visits_map)
            am = _get_airport_meta(lg["arr_icao"], scenery_lookup, ap_geo, visits_map)
            dur_m = int(lg["duration_min"])
            l_dep_ts = ref_dep_utc_ts + (cum_m * 60.0)
            l_arr_ts = l_dep_ts + (dur_m * 60.0)
            d_alt = _get_cached_sun_alt(dm["lat"], dm["lon"], l_dep_ts)
            a_alt = _get_cached_sun_alt(am["lat"], am["lon"], l_arr_ts)
            leg_alts.append((d_alt, a_alt))
            cum_m += dur_m + 30
        s_ok, r_ok, s_mult = evaluate_rotation_solar_match(leg_alts, solar_filter)
        rot["_solar_weight_mult"] = s_mult
        rot["_dep_sun_alt"] = leg_alts[0][0] if leg_alts else None
        rot["_arr_sun_alt"] = leg_alts[-1][1] if leg_alts else None
        if s_ok:
            strict_rots.append(rot)
        elif r_ok:
            relaxed_rots.append(rot)
    if strict_rots:
        return strict_rots, False
    if relaxed_rots:
        return relaxed_rots, True
    return [], False


def search_global_dispatch_flights(filters=None):
    """
    Global "Instant Flight Finder" (`DISPATCH` Panel) Engine.
    Supports:
      - Departure: ANY_OWNED (Payware/Freeware/Asobo), ANY_PAYWARE, or SPECIFIC airport ICAO
      - Destination Scope: OWNED_CUSTOM (Payware/Freeware/Asobo), PAYWARE_ONLY, or ALL
      - Aircraft Filter: FAVORITES, INSTALLED, ALL, or specific aircraft_id / icao_type
      - Livery Filter: livery_only (only airlines where the user owns a matching livery)
      - Duration Slider: min_duration_min .. max_duration_min (applied per leg individually)
      - Multi-Leg Rotation Mode: 1, 2, 3, or 4 real single-airline legs (zero fake routes, zero ping-pong)
      - Smart Toggles: prioritize_unvisited, unvisited_only, weather_filter, solar_filter (ANY/DAYLIGHT/GOLDEN_HOUR/NIGHT)
    """

    t0 = time.time()
    filters = filters if isinstance(filters, dict) else {}

    ap_geo, rwy_max, _, routes_db = _load_static_databases()
    hangar_state = _get_fast_hangar_state()
    visits_map = load_scenery_visits()
    scenery_lookup = _load_installed_scenery_lookup(ap_geo, visits_map)

    # Parse filter inputs (supports unified global Layer-1 filter sync + legacy scenery_source fallback)
    scenery_source = str(filters.get("scenery_source") or "").strip().upper()
    raw_vis_icaos = filters.get("allowed_visible_icaos")
    visible_icaos_set = (
        {str(x).strip().upper() for x in raw_vis_icaos if x}
        if isinstance(raw_vis_icaos, list)
        else None
    )
    raw_pricing_cats = filters.get("allowed_pricing_categories")
    pricing_cats_set = (
        {str(x).strip().upper() for x in raw_pricing_cats if x}
        if isinstance(raw_pricing_cats, list) and len(raw_pricing_cats) > 0
        else None
    )
    raw_country_isos = filters.get("allowed_country_isos")
    country_isos_set = (
        {str(x).strip().upper() for x in raw_country_isos if x}
        if isinstance(raw_country_isos, list) and len(raw_country_isos) > 0
        else None
    )
    strict_dest_display_filter = bool(filters.get("strict_dest_display_filter", False))

    dep_mode = str(filters.get("dep_mode") or "ANY_OWNED").strip().upper()
    dep_icao_filter = str(filters.get("dep_icao") or "").strip().upper()
    if dep_icao_filter and len(dep_icao_filter) in (3, 4):
        dep_mode = "SPECIFIC"

    arr_icao_filter = str(filters.get("arr_icao") or "").strip().upper()
    has_arr_icao = bool(arr_icao_filter and len(arr_icao_filter) in (3, 4))

    dest_scope = str(filters.get("dest_scope") or "OWNED_CUSTOM").strip().upper()
    owned_dest_only = bool(filters.get("owned_dest_only", False))
    challenging_only = bool(filters.get("challenging_only", False))
    aircraft_filter = str(filters.get("aircraft_filter") or "ACTIVE").strip()
    livery_only = bool(filters.get("livery_only", False))
    DISPATCH_DURATION_BUCKETS = {
        "ANY": (0, 1080),
        "UNDER_1H": (0, 65),
        "1H_2H": (60, 125),
        "2H_4H": (120, 245),
        "OVER_4H": (240, 1080),
    }
    duration_bucket = str(filters.get("duration_bucket") or "").strip().upper()
    raw_min_dur = filters.get("min_duration_min")
    raw_max_dur = filters.get("max_duration_min")
    if duration_bucket in ("UNDER_1H", "1H_2H", "2H_4H", "OVER_4H"):
        parsed_min_dur, parsed_max_dur = DISPATCH_DURATION_BUCKETS[duration_bucket]
    elif duration_bucket == "ANY" and raw_min_dur is None and raw_max_dur is None:
        parsed_min_dur, parsed_max_dur = DISPATCH_DURATION_BUCKETS["ANY"]
    else:
        parsed_min_dur = 0 if raw_min_dur is None else int(raw_min_dur)
        parsed_max_dur = 1080 if raw_max_dur is None else int(raw_max_dur)
    min_dur = 0 if parsed_min_dur <= 20 else parsed_min_dur
    max_dur = 99999 if parsed_max_dur >= 1080 else max(max(15, min_dur) + 10, parsed_max_dur)
    legs_count = max(1, min(4, int(filters.get("legs_count") or 1)))
    prioritize_unvisited = bool(filters.get("prioritize_unvisited", True))
    unvisited_only = bool(filters.get("unvisited_only", False))
    weather_filter = str(filters.get("weather_filter") or "ANY").strip().upper()
    solar_filter = str(filters.get("solar_filter") or "ANY").strip().upper()
    # Backward compatibility: legacy weather_filter == "SUNSET" maps cleanly to solar_filter == "GOLDEN_HOUR"
    if weather_filter == "SUNSET":
        if solar_filter in ("", "ANY"):
            solar_filter = "GOLDEN_HOUR"
        weather_filter = "ANY"
    if solar_filter == "SUNSET":
        solar_filter = "GOLDEN_HOUR"
    if solar_filter not in ("ANY", "DAYLIGHT", "GOLDEN_HOUR", "NIGHT"):
        solar_filter = "ANY"

    surprise_me = bool(filters.get("surprise_me", False))
    # Mini-Batch 15C: Mandatory Installed Livery (LIV) requirement on active unhidden Hangar aircraft for Random Rotations & Reroll!
    require_installed_livery = bool(
        livery_only or (surprise_me and bool(filters.get("require_installed_livery", True)))
    )
    now_ts_eval = float(filters["now_ts_override"]) if filters.get("now_ts_override") is not None else time.time()
    ref_dep_utc_ts, ref_clock_meta = resolve_dispatch_reference_dep_ts(filters, now_utc_ts=now_ts_eval)

    airline_query = str(filters.get("airline_query") or "").strip().lower()
    limit = max(1, min(400, int(filters.get("limit") or 60)))
    shuffle_seed = filters.get("shuffle_seed")

    (
        catalog_by_id,
        catalog_list,
        effective_hangar_state,
        fav_ids,
        hidden_ids,
        inst_ids,
    ) = _dispatch_active_hangar_catalog(
        filters=filters,
        hangar_state=hangar_state,
    )

    # Determine target aircraft set (strictly limited to Active non-hidden Hangar aircraft; hidden aircraft are 100% BANNED!)
    (
        all_hangar_ids,
        fallback_notice,
        target_ac_ids,
    ) = _dispatch_target_aircraft(
        aircraft_filter=aircraft_filter,
        catalog_by_id=catalog_by_id,
        catalog_list=catalog_list,
        fav_ids=fav_ids,
        hidden_ids=hidden_ids,
        inst_ids=inst_ids,
    )

    # Detect whether Smart Dispatch should run in Private / Executive Charter mode:
    # Triggered ONLY when user selects Business Jet / GA aircraft (or Private Charter explicitly),
    # keeping regular commercial airliner dispatch 100% untouched.
    (
        _private_charter_target_ids,
        use_private_charter_mode,
    ) = _dispatch_detect_private_charter(
        airline_query=airline_query,
        all_hangar_ids=all_hangar_ids,
        catalog_by_id=catalog_by_id,
        target_ac_ids=target_ac_ids,
    )

    # Collect unique airlines from routes_db and pre-index Hangar liveries + compatible Hangar fleet (strictly excluding hidden aircraft!)
    airline_index = _dispatch_index_hangar_airlines(
        all_hangar_ids=all_hangar_ids,
        catalog_by_id=catalog_by_id,
        effective_hangar_state=effective_hangar_state,
        fav_ids=fav_ids,
        routes_db=routes_db,
        target_ac_ids=target_ac_ids,
    )

    # Unified Scenery Eligibility Rule (Mini-Batch 14E):
    # By default in DISPATCH, BOTH DEP and DEST must belong to the active non-default scenery pool
    # (PAYWARE ∪ FREEWARE ∪ ASOBO) — NEVER generic MSFS DEFAULT unless explicitly enabled in Filters!
    allow_default_sceneries = bool(
        not owned_dest_only
        and (
            (pricing_cats_set is not None and "DEFAULT" in pricing_cats_set)
            or (dest_scope == "ALL" and pricing_cats_set is None and scenery_source in ("", "ALL"))
            or bool(filters.get("allow_default_in_surprise", False))
        )
    )

    _matches_scenery_source = _dispatch_matches_scenery_source

    _matches_layer1_sets = functools.partial(
        _dispatch_matches_layer1_sets,
        country_isos_set=country_isos_set,
        pricing_cats_set=pricing_cats_set,
        visible_icaos_set=visible_icaos_set,
    )

    _airport_matches_dest_scope = functools.partial(
        _dispatch_airport_matches_dest_scope,
        _matches_layer1_sets=_matches_layer1_sets,
        _matches_scenery_source=_matches_scenery_source,
        allow_default_sceneries=allow_default_sceneries,
        arr_icao_filter=arr_icao_filter,
        country_isos_set=country_isos_set,
        dep_mode=dep_mode,
        dest_scope=dest_scope,
        has_arr_icao=has_arr_icao,
        legs_count=legs_count,
        owned_dest_only=owned_dest_only,
        pricing_cats_set=pricing_cats_set,
        scenery_source=scenery_source,
        strict_dest_display_filter=strict_dest_display_filter,
        visible_icaos_set=visible_icaos_set,
    )

    _airport_matches_dep_scope = functools.partial(
        _dispatch_airport_matches_dep_scope,
        _matches_layer1_sets=_matches_layer1_sets,
        _matches_scenery_source=_matches_scenery_source,
        allow_default_sceneries=allow_default_sceneries,
        country_isos_set=country_isos_set,
        dep_icao_filter=dep_icao_filter,
        dep_mode=dep_mode,
        pricing_cats_set=pricing_cats_set,
        scenery_source=scenery_source,
        visible_icaos_set=visible_icaos_set,
    )

    # --- PRIVATE / EXECUTIVE CHARTER MODE (Business Jets & GA — zero commercial airline requirement) ---
    if use_private_charter_mode:
        charter_result = _search_private_charter_rotations(
            _airport_matches_dep_scope=_airport_matches_dep_scope,
            _airport_matches_dest_scope=_airport_matches_dest_scope,
            _private_charter_target_ids=_private_charter_target_ids,
            all_hangar_ids=all_hangar_ids,
            allow_default_sceneries=allow_default_sceneries,
            ap_geo=ap_geo,
            arr_icao_filter=arr_icao_filter,
            catalog_by_id=catalog_by_id,
            challenging_only=challenging_only,
            dep_icao_filter=dep_icao_filter,
            dep_mode=dep_mode,
            fallback_notice=fallback_notice,
            filters=filters,
            hangar_state=hangar_state,
            has_arr_icao=has_arr_icao,
            legs_count=legs_count,
            limit=limit,
            max_dur=max_dur,
            min_dur=min_dur,
            prioritize_unvisited=prioritize_unvisited,
            ref_clock_meta=ref_clock_meta,
            ref_dep_utc_ts=ref_dep_utc_ts,
            routes_db=routes_db,
            rwy_max=rwy_max,
            scenery_lookup=scenery_lookup,
            shuffle_seed=shuffle_seed,
            solar_filter=solar_filter,
            surprise_me=surprise_me,
            t0=t0,
            unvisited_only=unvisited_only,
            visits_map=visits_map,
            weather_filter=weather_filter,
        )
        if charter_result is not None:
            return charter_result

    # Precompute covered ICAO sets per Hangar aircraft & memoize stage schedule lookups (saves ~150 ms)
    covered_icaos_by_ac = {ac_id: get_aircraft_covered_icaos(ac) for ac_id, ac in catalog_by_id.items()}
    _stage_sched_cache = {}
    _eval_leg_memo = {}

    # Build fast leg evaluation helper
    _eval_single_leg = functools.partial(
        _dispatch_eval_single_leg,
        _eval_leg_memo=_eval_leg_memo,
        _stage_sched_cache=_stage_sched_cache,
        ap_geo=ap_geo,
        catalog_by_id=catalog_by_id,
        covered_icaos_by_ac=covered_icaos_by_ac,
        fav_ids=fav_ids,
        inst_ids=inst_ids,
        max_dur=max_dur,
        min_dur=min_dur,
        require_installed_livery=require_installed_livery,
        rwy_max=rwy_max,
        target_ac_ids=target_ac_ids,
    )

    # Step 1: Collect strictly viable Leg-1 edges + Unified Airline & Aircraft Viability Stats
    # (Strict intersection: Scenery Tier Eligibility × Enabled My Hangar × Active Filters — zero DEFAULT leaks!)
    _solar_alt_cache = {}

    _get_cached_sun_alt = functools.partial(
        _dispatch_cached_sun_alt,
        _solar_alt_cache=_solar_alt_cache,
    )

    _check_single_leg_solar = functools.partial(
        _dispatch_check_single_leg_solar,
        _get_cached_sun_alt=_get_cached_sun_alt,
        ref_dep_utc_ts=ref_dep_utc_ts,
        solar_filter=solar_filter,
    )

    (
        ac_viable_map,
        airline_stats_map,
        compatible_origin_set,
        leg1_candidates,
    ) = _dispatch_collect_first_legs(
        _airport_matches_dep_scope=_airport_matches_dep_scope,
        _airport_matches_dest_scope=_airport_matches_dest_scope,
        _check_single_leg_solar=_check_single_leg_solar,
        _eval_single_leg=_eval_single_leg,
        airline_index=airline_index,
        airline_query=airline_query,
        all_hangar_ids=all_hangar_ids,
        ap_geo=ap_geo,
        challenging_only=challenging_only,
        legs_count=legs_count,
        require_installed_livery=require_installed_livery,
        routes_db=routes_db,
        scenery_lookup=scenery_lookup,
        solar_filter=solar_filter,
        target_ac_ids=target_ac_ids,
        unvisited_only=unvisited_only,
        visits_map=visits_map,
    )

    # Step 2 + Step 2B: Fast Memoized Adjacency-Graph Multi-Leg Rotation Builder (1..4 Real Single-Airline Legs)
    # + Pre-Pool Cumulative Solar Lighting Evaluation (STD_1 .. STA_N) BEFORE any truncation
    rng = random.Random(shuffle_seed) if shuffle_seed is not None else random.Random()

    # Preload cooldown profile early when Surprise Me is active so multi-leg spoke selection favors fresh Logbook hubs/spokes
    (
        cooldown_profile,
        recent_lb,
        sess_hist,
    ) = _dispatch_load_surprise_cooldown(
        filters=filters,
        now_ts_eval=now_ts_eval,
        surprise_me=surprise_me,
    )

    user_forced_default = bool(
        (pricing_cats_set is not None and "DEFAULT" in pricing_cats_set)
        or bool(filters.get("allow_default_in_surprise", False))
    )

    # Index evaluated Leg-1 edges by (airline_name, orig_icao) in <3 ms (ZERO redundant _eval_single_leg calls in STATE_1!)
    adj_by_airline = {}
    al_info_by_name = {}
    for al_info, leg1 in leg1_candidates:
        al_nm = al_info["airline_name"]
        al_info_by_name[al_nm] = al_info
        adj_by_airline.setdefault(al_nm, {}).setdefault(leg1["dep_icao"], []).append(leg1)

    _expanded_out_nodes = set()

    _get_out_legs_for_node = functools.partial(
        _dispatch_out_legs_for_node,
        _airport_matches_dest_scope=_airport_matches_dest_scope,
        _eval_single_leg=_eval_single_leg,
        _expanded_out_nodes=_expanded_out_nodes,
        adj_by_airline=adj_by_airline,
        ap_geo=ap_geo,
        dep_icao_filter=dep_icao_filter,
        dep_mode=dep_mode,
        routes_db=routes_db,
        scenery_lookup=scenery_lookup,
        visits_map=visits_map,
    )

    _rank_out_edges = functools.partial(
        _dispatch_rank_out_edges,
        ap_geo=ap_geo,
        challenging_only=challenging_only,
        cooldown_profile=cooldown_profile,
        prioritize_unvisited=prioritize_unvisited,
        rng=rng,
        scenery_lookup=scenery_lookup,
        shuffle_seed=shuffle_seed,
        surprise_me=surprise_me,
        visits_map=visits_map,
    )

    _origin_passes_solar_prefilter = functools.partial(
        _dispatch_origin_passes_solar_prefilter,
        _get_cached_sun_alt=_get_cached_sun_alt,
        ap_geo=ap_geo,
        ref_dep_utc_ts=ref_dep_utc_ts,
        scenery_lookup=scenery_lookup,
        solar_filter=solar_filter,
        visits_map=visits_map,
    )

    _build_rotations_for_legs_count = functools.partial(
        _dispatch_build_rotations_for_legs_count,
        _get_out_legs_for_node=_get_out_legs_for_node,
        _origin_passes_solar_prefilter=_origin_passes_solar_prefilter,
        _rank_out_edges=_rank_out_edges,
        adj_by_airline=adj_by_airline,
        al_info_by_name=al_info_by_name,
        dep_icao_filter=dep_icao_filter,
        dep_mode=dep_mode,
        leg1_candidates=leg1_candidates,
        rng=rng,
        shuffle_seed=shuffle_seed,
        surprise_me=surprise_me,
    )

    _apply_solar_filter_to_rotations = functools.partial(
        _dispatch_apply_solar_filter_to_rotations,
        _get_cached_sun_alt=_get_cached_sun_alt,
        ap_geo=ap_geo,
        ref_dep_utc_ts=ref_dep_utc_ts,
        scenery_lookup=scenery_lookup,
        solar_filter=solar_filter,
        visits_map=visits_map,
    )

    (
        actual_legs_count,
        legs_fallback_notice,
        raw_rotations,
        requested_legs_count,
        solar_fallback_used,
    ) = _dispatch_build_rotations_with_legs_fallback(
        _apply_solar_filter_to_rotations=_apply_solar_filter_to_rotations,
        _build_rotations_for_legs_count=_build_rotations_for_legs_count,
        allow_default_sceneries=allow_default_sceneries,
        legs_count=legs_count,
        surprise_me=surprise_me,
    )

    # Step 3: Rank / Weight Candidates (Multi-Dimensional Weighted Roulette for Surprise Me vs Deterministic Browse)
    pre_scored = []
    diverse_pool = []
    weather_by_icao = {}
    surprise_meta = None
    need_network_wx = weather_filter in ("CLEAR_VFR", "WINDY", "BAD_IFR")

    if surprise_me:
        # Tiered eligibility:
        #   Tier 1: Strict Addons (Payware/Freeware/Asobo, unless Default forced) + Owned Livery on shared aircraft
        #   Tier 2: Strict Addons, relaxed livery (only if Tier 1 == 0 and user didn't force livery_only)
        #   Tier 3: Anti-deadlock fallback on all remaining valid candidates (e.g., Hub with 0 addon destinations)
        (
            diverse_pool,
            pre_scored,
            surprise_meta,
            weather_by_icao,
        ) = _dispatch_rank_surprise_candidates(
            actual_legs_count=actual_legs_count,
            allow_default_sceneries=allow_default_sceneries,
            ap_geo=ap_geo,
            arr_icao_filter=arr_icao_filter,
            challenging_only=challenging_only,
            cooldown_profile=cooldown_profile,
            dep_icao_filter=dep_icao_filter,
            dep_mode=dep_mode,
            diverse_pool=diverse_pool,
            has_arr_icao=has_arr_icao,
            legs_fallback_notice=legs_fallback_notice,
            limit=limit,
            max_dur=max_dur,
            min_dur=min_dur,
            need_network_wx=need_network_wx,
            pre_scored=pre_scored,
            prioritize_unvisited=prioritize_unvisited,
            raw_rotations=raw_rotations,
            recent_lb=recent_lb,
            ref_clock_meta=ref_clock_meta,
            requested_legs_count=requested_legs_count,
            require_installed_livery=require_installed_livery,
            rng=rng,
            scenery_lookup=scenery_lookup,
            sess_hist=sess_hist,
            solar_fallback_used=solar_fallback_used,
            solar_filter=solar_filter,
            surprise_meta=surprise_meta,
            unvisited_only=unvisited_only,
            visits_map=visits_map,
            weather_by_icao=weather_by_icao,
            weather_filter=weather_filter,
        )
    else:
        # Standard deterministic browse ranking (with pre-pool solar filter already applied!)
        weather_by_icao = _dispatch_rank_browse_candidates(
            ap_geo=ap_geo,
            arr_icao_filter=arr_icao_filter,
            challenging_only=challenging_only,
            dep_mode=dep_mode,
            diverse_pool=diverse_pool,
            has_arr_icao=has_arr_icao,
            limit=limit,
            need_network_wx=need_network_wx,
            pre_scored=pre_scored,
            prioritize_unvisited=prioritize_unvisited,
            raw_rotations=raw_rotations,
            scenery_lookup=scenery_lookup,
            shuffle_seed=shuffle_seed,
            unvisited_only=unvisited_only,
            visits_map=visits_map,
            weather_by_icao=weather_by_icao,
        )

    # Step 5: Build final enriched cards and apply weather filter
    results = _dispatch_build_result_cards(
        ap_geo=ap_geo,
        diverse_pool=diverse_pool,
        hangar_state=hangar_state,
        limit=limit,
        ref_dep_utc_ts=ref_dep_utc_ts,
        scenery_lookup=scenery_lookup,
        surprise_me=surprise_me,
        visits_map=visits_map,
        weather_by_icao=weather_by_icao,
        weather_filter=weather_filter,
    )

    surprise_pick = None
    if surprise_me and results:
        surprise_pick = results[0]
        if surprise_meta is not None:
            surprise_meta["winner_weight"] = surprise_pick.get("surprise_weight")
        if filters.get("record_session", True) is not False:
            record_surprise_session_pick(surprise_pick)

    (
        available_aircraft,
        available_airlines,
        compatible_icaos_set,
        hub_airlines,
    ) = _dispatch_filter_facets(
        ac_viable_map=ac_viable_map,
        airline_stats_map=airline_stats_map,
        catalog_by_id=catalog_by_id,
        compatible_origin_set=compatible_origin_set,
        dep_mode=dep_mode,
        fav_ids=fav_ids,
        pre_scored=pre_scored,
        results=results,
        solar_filter=solar_filter,
        weather_by_icao=weather_by_icao,
        weather_filter=weather_filter,
    )

    # Ensure active Business Jet / GA aircraft remain selectable in the Aircraft dropdown even after picking a DEP airport
    _dispatch_keep_charter_aircraft_selectable(
        _airport_matches_dest_scope=_airport_matches_dest_scope,
        airline_query=airline_query,
        all_hangar_ids=all_hangar_ids,
        ap_geo=ap_geo,
        available_aircraft=available_aircraft,
        catalog_by_id=catalog_by_id,
        dep_icao_filter=dep_icao_filter,
        dep_mode=dep_mode,
        rwy_max=rwy_max,
        scenery_lookup=scenery_lookup,
        visits_map=visits_map,
    )

    elapsed_ms = int(round((time.time() - t0) * 1000))
    return {
        "status": "ok",
        "results": results,
        "surprise_pick": surprise_pick,
        "surprise_meta": surprise_meta,
        "requested_legs_count": requested_legs_count,
        "actual_legs_count": actual_legs_count,
        "legs_fallback_notice": legs_fallback_notice,
        "solar_filter": solar_filter,
        "solar_fallback_used": solar_fallback_used,
        "reference_clock": ref_clock_meta,
        "compatible_icaos": sorted(compatible_icaos_set),
        "available_airlines": available_airlines,
        "hub_airlines": hub_airlines,
        "available_aircraft": available_aircraft,
        "total_matched": len(results),
        "total_candidates_scanned": len(raw_rotations),
        "elapsed_ms": elapsed_ms,
        "fallback_notice": fallback_notice,
    }


def get_route_pair_airlines(origin_icao: str, dest_icao: str):
    """
    Fast (<3 ms) lookup of all real-world airlines operating origin_icao -> dest_icao
    (or reverse endpoint when asymmetrical), enriched with Hangar livery & fleet compatibility.
    Used in State 3 so the user can always switch operating airlines on a locked route.
    """
    orig = str(origin_icao or "").strip().upper()
    dest = str(dest_icao or "").strip().upper()
    if not orig or not dest or orig == dest:
        return {"status": "ok", "origin_icao": orig, "dest_icao": dest, "airlines": []}

    ap_geo, _, _, routes_db = _load_static_databases()
    if is_commercial_closed_airport(orig, ap_geo) or is_commercial_closed_airport(dest, ap_geo):
        return {"status": "ok", "origin_icao": orig, "dest_icao": dest, "airlines": []}
    hangar_state = hangar_scanner.get_hangar_state()
    installed_by_id = {
        ac.get("id"): ac
        for ac in (hangar_state.get("aircraft") or [])
        if not ac.get("is_hidden")
        and bool(ac.get("is_installed", True))
        and (ac.get("is_active", True) is not False)
    }

    matched_names = []
    seen_low = set()

    orig_map = routes_db.get(orig) or {}
    for al_name, d_list in orig_map.items():
        if not is_active_2026_airline(al_name):
            continue
        if isinstance(d_list, list) and any(str(d or "").strip().upper() == dest for d in d_list):
            low = str(al_name).strip().lower()
            if low and low not in seen_low:
                seen_low.add(low)
                matched_names.append(al_name)

    if not matched_names:
        dest_map = routes_db.get(dest) or {}
        for al_name, d_list in dest_map.items():
            if not is_active_2026_airline(al_name):
                continue
            if isinstance(d_list, list) and any(str(d or "").strip().upper() == orig for d in d_list):
                low = str(al_name).strip().lower()
                if low and low not in seen_low:
                    seen_low.add(low)
                    matched_names.append(al_name)

    airlines_out = []
    for al_name in matched_names:
        comp = evaluate_route_compatibility(
            origin_icao=orig,
            dest_icao=dest,
            airline_name=al_name,
            hangar_state=hangar_state,
        )
        liv_ids = []
        for ml in (comp.get("matching_liveries") or []):
            aid = ml.get("aircraft_id")
            if aid and aid in installed_by_id and aid not in liv_ids:
                liv_ids.append(aid)
        compat_ids = []
        compat_icaos = []
        for ac_item in (comp.get("compatible_aircraft") or []):
            aid = ac_item.get("id")
            if aid and aid in installed_by_id and aid not in compat_ids:
                compat_ids.append(aid)
                ic_t = str(ac_item.get("icao_type") or "").upper()
                if ic_t and ic_t not in compat_icaos:
                    compat_icaos.append(ic_t)

        airlines_out.append({
            "airline_name": al_name,
            "airline_icao": comp.get("airline_icao", ""),
            "airline_iata": comp.get("airline_iata", ""),
            "flight_number": comp.get("flight_number", ""),
            "callsign": comp.get("callsign", ""),
            "distance_nm": comp.get("distance_nm", 0),
            "duration_min": comp.get("duration_min", 0),
            "duration_str": comp.get("duration_str", ""),
            "livery_owned": bool(comp.get("livery_owned")),
            "livery_aircraft_ids": liv_ids,
            "compatible_aircraft_ids": compat_ids,
            "compatible_hangar_icaos": compat_icaos[:4],
            "scheduled_fleet_icaos": comp.get("scheduled_fleet_icaos") or [],
            "closest_subst_aircraft_ids": comp.get("closest_subst_aircraft_ids") or [],
            "hidden_scheduled_aircraft": comp.get("hidden_scheduled_aircraft") or [],
            "library_scheduled_aircraft": comp.get("library_scheduled_aircraft") or [],
            "missing_scheduled_icaos": comp.get("missing_scheduled_icaos") or [],
        })

    if not airlines_out:
        biz_ids = [aid for aid, ac_o in installed_by_id.items() if _is_private_charter_aircraft(ac_o)]
        if biz_ids:
            comp_ch = evaluate_route_compatibility(
                origin_icao=orig,
                dest_icao=dest,
                airline_name="Private Charter",
                hangar_state=hangar_state,
            )
            compat_ch_ids = [
                a["id"] for a in (comp_ch.get("compatible_aircraft") or [])
                if a.get("id") in installed_by_id
            ]
            if compat_ch_ids:
                airlines_out.append({
                    "airline_name": "Private Charter",
                    "airline_icao": "PVT",
                    "airline_iata": "",
                    "is_private_charter": True,
                    "flight_number": comp_ch.get("flight_number", "PVT01"),
                    "callsign": comp_ch.get("callsign", "PVT01"),
                    "distance_nm": comp_ch.get("distance_nm", 0),
                    "duration_min": comp_ch.get("duration_min", 0),
                    "duration_str": comp_ch.get("duration_str", ""),
                    "livery_owned": False,
                    "livery_aircraft_ids": [],
                    "compatible_aircraft_ids": compat_ch_ids,
                    "compatible_hangar_icaos": list(dict.fromkeys(
                        str(installed_by_id[aid].get("icao_type") or "").upper() for aid in compat_ch_ids if installed_by_id[aid].get("icao_type")
                    ))[:4],
                    "scheduled_fleet_icaos": [],
                    "closest_subst_aircraft_ids": [],
                    "hidden_scheduled_aircraft": [],
                    "library_scheduled_aircraft": [],
                    "missing_scheduled_icaos": [],
                })

    airlines_out.sort(key=lambda x: (not x["livery_owned"], not bool(x["compatible_aircraft_ids"]), x["airline_name"].lower()))
    return {
        "status": "ok",
        "origin_icao": orig,
        "dest_icao": dest,
        "airlines": airlines_out,
    }


