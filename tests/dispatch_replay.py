"""Fixed inputs for dispatch_engine.search_global_dispatch_flights (P3-1 safety net).

A small fake world: 40 installed airports (payware / freeware / Asobo), a hangar with a few
aircraft and liveries, no visits, cached weather only, fixed clock and fixed shuffle seed.
tests/test_dispatch_search_golden.py compares the results with tests/golden/dispatch_search.json.
"""
import copy
import hashlib
import json
import os
import tempfile
from contextlib import ExitStack
from unittest import mock

import dispatch_engine as de
import hangar_scanner

NOW_TS = 1_781_510_400.0  # 2026-06-15 08:00:00 UTC
OWNED = {
    "PAYWARE": ["LFPG", "EGLL", "EDDF", "LSZH", "LEMD", "LIRF", "EHAM", "KJFK", "OMDB", "LOWW", "EKCH", "LPPT", "EIDW"],
    "FREEWARE": ["LFMN", "LFLL", "EGKK", "EDDM", "LSGG", "LEBL", "LIMC", "EBBR", "ENGM", "ESSA", "LGAV", "LTFM", "EGPH"],
    "ASOBO": ["LFBO", "LFML", "EDDH", "EGCC", "LEPA", "LIPZ", "LKPR", "EPWA", "LHBP", "KLAX", "KSFO", "CYYZ", "LFSB", "LFRS"],
}
AIRCRAFT = [
    ("fenix_a320", True, [("AFR", "Air France"), ("BAW", "British Airways")]),
    ("pmdg_738", True, [("KLM", "KLM"), ("RYR", "Ryanair")]),
    ("pmdg_77w", False, [("AFR", "Air France")]),
    ("inibuilds_a359", False, []),
    ("wt_cj4", False, []),
]


def fake_installed_airports():
    out = []
    for cat, icaos in OWNED.items():
        for ic in icaos:
            out.append({
                "icao": ic,
                "pricing_type": {"PAYWARE": "Payware", "FREEWARE": "Freeware", "ASOBO": "Asobo"}[cat],
                "is_custom": cat != "ASOBO",
                "vendor": f"{cat.title()} Studio",
            })
    return out


def fake_hangar():
    cat = {a["id"]: a for a in hangar_scanner.BASE_AIRCRAFT_CATALOG}
    aircraft = []
    for ac_id, fav, liveries in AIRCRAFT:
        a = copy.deepcopy(cat[ac_id])
        a.update({"is_installed": True, "installed": True, "is_favorite": fav, "is_active": True, "is_hidden": False})
        a["liveries"] = [
            {"livery_key": f"{ac_id}_{icao.lower()}", "airline_icao": icao, "airline_name": name, "is_enabled": True}
            for icao, name in liveries
        ]
        aircraft.append(a)
    return {"aircraft": aircraft, "hidden_aircraft_ids": []}


def fake_weather(icaos, *a, **k):
    out = {}
    for i, ic in enumerate(sorted(set(icaos))):
        h = int(hashlib.sha256(ic.encode()).hexdigest()[:6], 16)
        tags = ["CLEAR_VFR"] if h % 3 == 0 else (["WINDY"] if h % 3 == 1 else ["BAD_IFR"])
        out[ic] = {"icao": ic, "weather_tags": tags, "flight_category": "VFR" if h % 3 == 0 else "IFR",
                   "wind_kts": 8 + h % 25, "raw_metar": f"{ic} 150800Z 24012KT 9999 FEW030 18/10 Q1015"}
    return out


FILTER_CASES = {
    "default_any_owned": {},
    "from_lfpg_1h_2h": {"dep_icao": "LFPG", "duration_bucket": "1H_2H"},
    "lfpg_to_egll": {"dep_icao": "LFPG", "arr_icao": "EGLL"},
    "payware_only_dest": {"dep_mode": "ANY_PAYWARE", "dest_scope": "PAYWARE_ONLY"},
    "all_destinations": {"dep_icao": "EDDF", "dest_scope": "ALL"},
    "favorites_livery_only": {"aircraft_filter": "FAVORITES", "livery_only": True},
    "specific_aircraft_777": {"aircraft_filter": "pmdg_77w", "dep_icao": "LFPG", "dest_scope": "ALL"},
    "two_leg_rotation": {"dep_icao": "LFPG", "legs_count": 2},
    "four_leg_rotation": {"dep_mode": "ANY_OWNED", "legs_count": 4},
    "surprise_me": {"surprise_me": True},
    "weather_windy": {"weather_filter": "WINDY"},
    "solar_night": {"solar_filter": "NIGHT"},
    "unvisited_only": {"unvisited_only": True, "prioritize_unvisited": True},
    "private_charter_cj4": {"aircraft_filter": "wt_cj4"},
    "challenging_only": {"challenging_only": True},
    "airline_query_air_france": {"airline_query": "Air France"},
    "surprise_with_history": {
        "surprise_me": True, "legs_count": 2,
        "logbook_history": [
            {"dep_icao": "LFPG", "arr_icao": "EGLL", "airline_icao": "AFR", "completed_unix_ts": NOW_TS - 3600 * 5},
            {"dep_icao": "EGLL", "arr_icao": "LFPG", "airline_icao": "BAW", "completed_unix_ts": NOW_TS - 3600 * 30},
            {"dep_icao": "EHAM", "arr_icao": "LSZH", "airline_icao": "KLM", "completed_unix_ts": NOW_TS - 3600 * 24 * 9},
        ],
        "session_history": [{"dep_icao": "EDDF", "arr_icao": "LEMD"}],
    },
}
VOLATILE = {"elapsed_ms", "search_ms", "took_ms", "generated_at", "timestamp"}


def _clean(v):
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items() if k not in VOLATILE}
    if isinstance(v, list):
        return [_clean(x) for x in v]
    if isinstance(v, float):
        return round(v, 6)
    return v


def run_case(name):
    filters = dict(FILTER_CASES[name])
    filters.setdefault("shuffle_seed", 1234)
    filters.setdefault("logbook_history", [])  # never read the user's real logbook
    filters.setdefault("session_history", [])
    filters["now_ts_override"] = NOW_TS
    tmp = tempfile.mkdtemp()
    inst = os.path.join(tmp, "installed_airports.json")
    with open(inst, "w", encoding="utf-8") as fh:
        json.dump(fake_installed_airports(), fh)
    with ExitStack() as st:
        st.enter_context(mock.patch.object(de, "OUTPUT_JSON_PATH", inst))
        st.enter_context(mock.patch.object(de, "_SCENERY_LOOKUP_CACHE", {}))
        st.enter_context(mock.patch.object(de, "_get_fast_hangar_state", lambda *a, **k: fake_hangar()))
        st.enter_context(mock.patch.object(de, "load_scenery_visits", lambda *a, **k: {}))
        st.enter_context(mock.patch.object(de, "get_cached_or_fetch_weather_batch", fake_weather))
        st.enter_context(mock.patch.object(de.time, "time", lambda: NOW_TS))
        res = de.search_global_dispatch_flights(filters)
    try:
        os.remove(inst)
        os.rmdir(tmp)
    except OSError:
        pass
    if isinstance(res, str):
        res = json.loads(res)
    return _clean(json.loads(json.dumps(res, sort_keys=True, default=str)))


def summary(res):
    if not isinstance(res, dict):
        return {"type": type(res).__name__}
    flights = res.get("flights") or res.get("results") or res.get("rotations") or []
    def leg_str(f):
        legs = f.get("legs") if isinstance(f, dict) else None
        if isinstance(legs, list) and legs:
            return "-".join([str(legs[0].get("dep_icao"))] + [str(l.get("arr_icao")) for l in legs])
        return f"{f.get('dep_icao')}-{f.get('arr_icao')}" if isinstance(f, dict) else str(f)
    return {
        "keys": sorted(res.keys()),
        "count": len(flights) if isinstance(flights, list) else None,
        "first": [leg_str(f) for f in flights[:8]] if isinstance(flights, list) else None,
    }
