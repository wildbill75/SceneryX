#!/usr/bin/env python3
"""
SceneryX 2.0 — Global 2026 Aviation Database Refresh Pipeline
==============================================================
Maintains SceneryX's local offline aviation datasets against authoritative 2026 open data:
  1. Airports & Runways (`airports.json`, `airport_runways.json`)
     - Syncs nightly OurAirports (`airports.csv`, `runways.csv`) while preserving 100% of
       MSFS 2020/2024 default & add-on ICAO codes.
     - Attaches runways via `airport_ref` onto ALL valid ICAO/GPS/ident keys (fixing SPJC,
       OKKK, VANM, OERS, MMTL, VOGA, VDSA, etc.).
     - Adds `scheduled_service` (bool) and `commercial_closed` (bool) + `replaced_by` so
       closed legacy commercial airports (EDDT, LTBA pax, ZBNY, etc.) never appear as active
       scheduled airline hubs while remaining searchable in MSFS.
  2. Active 2026 Operating Airlines vs Historic/Defunct Hangar Liveries (`airlines_2026.json`,
     `web/airlines_iata.json`)
     - Strictly separates active 2026 commercial carriers (`active: true`) from defunct /
       merged simulator livery carriers (`active: false`).
  3. Global 2026 Route Network (`airport_routes.json`, `airport_airlines.json`) [--phase3]
     - Rebuilds worldwide direct routes from weekly-updated 2026 route schedules + curated
       hub rules (`scripts/2026_aviation_overrides.json`), purging all defunct airlines and
       closed commercial hubs.

Usage:
  python scripts/update_aviation_db.py --phase2
  python scripts/update_aviation_db.py --phase3
  python scripts/update_aviation_db.py --all
"""

import argparse
import csv
import io
import json
import os
import re
import sys
import tempfile
import time
import urllib.request

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(SCRIPT_DIR)
OVERRIDES_PATH = os.path.join(SCRIPT_DIR, "2026_aviation_overrides.json")
HUB_OVERRIDES_PATH = os.path.join(SCRIPT_DIR, "2026_hub_overrides.json")
CACHE_DIR = os.path.join(tempfile.gettempdir(), "sceneryx_2026_aviation_cache")

AIRPORTS_JSON_PATH = os.path.join(ROOT_DIR, "airports.json")
RUNWAYS_JSON_PATH = os.path.join(ROOT_DIR, "airport_runways.json")
AIRLINES_2026_JSON_PATH = os.path.join(ROOT_DIR, "airlines_2026.json")
WEB_AIRLINES_IATA_PATH = os.path.join(ROOT_DIR, "web", "airlines_iata.json")
AIRPORT_ROUTES_PATH = os.path.join(ROOT_DIR, "airport_routes.json")
AIRPORT_AIRLINES_PATH = os.path.join(ROOT_DIR, "airport_airlines.json")
INSTALLED_AIRPORTS_PATH = os.path.join(ROOT_DIR, "installed_airports.json")

UPSTREAM_URLS = {
    "ourairports_airports": "https://raw.githubusercontent.com/davidmegginson/ourairports-data/main/airports.csv",
    "ourairports_runways": "https://raw.githubusercontent.com/davidmegginson/ourairports-data/main/runways.csv",
    "jonty_routes": "https://raw.githubusercontent.com/Jonty/airline-route-data/main/airline_routes.json",
    "npow_airlines": "https://raw.githubusercontent.com/npow/airline-codes/master/airlines.json",
}


def fetch_cached(key: str, max_age_sec: int = 86400, force_download: bool = False) -> bytes:
    os.makedirs(CACHE_DIR, exist_ok=True)
    ext = ".json" if key.endswith(("routes", "airlines")) else ".csv"
    cache_file = os.path.join(CACHE_DIR, f"{key}{ext}")
    if not force_download and os.path.isfile(cache_file):
        age = time.time() - os.path.getmtime(cache_file)
        if age < max_age_sec and os.path.getsize(cache_file) > 1024:
            with open(cache_file, "rb") as f:
                return f.read()

    url = UPSTREAM_URLS[key]
    print(f"  [Download] Fetching {url} ...")
    req = urllib.request.Request(url, headers={"User-Agent": "SceneryX-DB-Updater/2.0.0"})
    with urllib.request.urlopen(req, timeout=45) as resp:
        raw = resp.read()
    with open(cache_file, "wb") as f:
        f.write(raw)
    print(f"  [Download] Cached {len(raw):,} bytes -> {cache_file}")
    return raw


def normalize_surface(raw_surf: str) -> str:
    s = (raw_surf or "").strip().upper()
    if not s:
        return "Unknown"
    has_asph = any(t in s for t in ("ASP", "BIT", "TAR", "MAC", "PAV"))
    has_conc = any(t in s for t in ("CON", "PEM", "CEM"))
    if has_asph and has_conc:
        return "Concrete / Asphalt"
    if has_conc:
        return "Concrete"
    if has_asph:
        return "Asphalt"
    if any(t in s for t in ("GRS", "GRASS", "TURF", "SOD")):
        return "Grass"
    if any(t in s for t in ("GRV", "GRAVEL", "GVL", "LAT", "CORAL", "CRUSH")):
        return "Gravel"
    if any(t in s for t in ("DIRT", "EARTH", "CLAY", "SAND", "SOIL", "UNPAV")):
        return "Dirt"
    if any(t in s for t in ("WAT", "WATER")):
        return "Water"
    if any(t in s for t in ("ICE", "SNOW")):
        return "Ice / Snow"
    return raw_surf.strip().title()[:32]


def _safe_int(val, default=0) -> int:
    try:
        if val is None or val == "":
            return default
        return int(round(float(val)))
    except Exception:
        return default


def _safe_float(val, default=0.0) -> float:
    try:
        if val is None or val == "":
            return default
        return round(float(val), 6)
    except Exception:
        return default


def run_phase2_airports_and_airlines(overrides: dict, force_download: bool = False) -> dict:
    print("\n===========================================================================")
    print("  PHASE 2: GLOBAL 2026 AIRPORTS & ACTIVE vs HISTORIC AIRLINES REFRESH")
    print("===========================================================================")

    # 1. Load existing SceneryX airports.json & installed_airports.json for 100% MSFS integrity
    existing_airports = {}
    if os.path.isfile(AIRPORTS_JSON_PATH):
        with open(AIRPORTS_JSON_PATH, "r", encoding="utf-8") as f:
            existing_airports = json.load(f)

    existing_runways = {}
    if os.path.isfile(RUNWAYS_JSON_PATH):
        with open(RUNWAYS_JSON_PATH, "r", encoding="utf-8") as f:
            existing_runways = json.load(f)

    msfs_icaos = set()
    msfs_records_by_icao = {}
    if os.path.isfile(INSTALLED_AIRPORTS_PATH):
        try:
            with open(INSTALLED_AIRPORTS_PATH, "r", encoding="utf-8") as f:
                inst = json.load(f)
            if isinstance(inst, list):
                for item in inst:
                    if isinstance(item, dict) and item.get("icao"):
                        ic_clean = str(item["icao"]).strip().upper()
                        msfs_icaos.add(ic_clean)
                        msfs_records_by_icao[ic_clean] = item
        except Exception as e:
            print(f"  [Warn] Could not read installed_airports.json: {e}")

    before_ap_keys = len(existing_airports)
    before_rwy_keys = len(existing_runways)

    # 2. Parse OurAirports 2026 runways.csv indexed by airport_ref (`id`) AND `airport_ident`
    raw_rwys_csv = fetch_cached("ourairports_runways", force_download=force_download).decode("utf-8", errors="replace")
    rwys_by_ref = {}
    rwys_by_ident = {}
    for row in csv.DictReader(io.StringIO(raw_rwys_csv)):
        ap_ref = (row.get("airport_ref") or "").strip()
        ap_ident = (row.get("airport_ident") or "").strip().upper()
        le_id = (row.get("le_ident") or "").strip()
        he_id = (row.get("he_ident") or "").strip()
        rwy_id = f"{le_id}/{he_id}" if (le_id and he_id) else (le_id or he_id or "RWY")
        length_ft = _safe_int(row.get("length_ft"), 0)
        width_ft = _safe_int(row.get("width_ft"), 0)
        if length_ft <= 0:
            continue
        rwy_obj = {
            "id": rwy_id,
            "length_ft": length_ft,
            "length_m": int(round(length_ft * 0.3048)),
            "width_ft": width_ft,
            "width_m": int(round(width_ft * 0.3048)),
            "surface": normalize_surface(row.get("surface") or ""),
            "lighted": str(row.get("lighted") or "0").strip() == "1",
            "closed": str(row.get("closed") or "0").strip() == "1",
        }
        if ap_ref:
            rwys_by_ref.setdefault(ap_ref, []).append(rwy_obj)
        if ap_ident:
            rwys_by_ident.setdefault(ap_ident, []).append(rwy_obj)

    # Sort runways longest-first per airport
    for d in (rwys_by_ref, rwys_by_ident):
        for k in d:
            d[k].sort(key=lambda r: (r.get("closed", False), -r.get("length_ft", 0)))

    # 3. Parse OurAirports 2026 airports.csv
    raw_aps_csv = fetch_cached("ourairports_airports", force_download=force_download).decode("utf-8", errors="replace")
    closed_overrides = overrides.get("commercial_closed_airports", {})
    redirects = overrides.get("airport_icao_redirects", {})

    type_rank = {
        "large_airport": 5,
        "medium_airport": 4,
        "small_airport": 3,
        "seaplane_base": 2,
        "heliport": 2,
        "balloonport": 1,
        "closed": 0,
    }

    updated_airports = {}
    updated_runways = dict(existing_runways)

    def _entry_score(e: dict) -> tuple:
        return (
            1 if e.get("scheduled_service") else 0,
            0 if e.get("commercial_closed") else 1,
            type_rank.get(e.get("type", ""), 1),
            1 if e.get("iata") else 0,
        )

    oa_rows = list(csv.DictReader(io.StringIO(raw_aps_csv)))
    for row in oa_rows:
        ap_ref = (row.get("id") or "").strip()
        ident = (row.get("ident") or "").strip().upper()
        icao_code = (row.get("icao_code") or "").strip().upper()
        gps_code = (row.get("gps_code") or "").strip().upper()
        local_code = (row.get("local_code") or "").strip().upper()
        iata = (row.get("iata_code") or "").strip().upper()
        ap_type = (row.get("type") or "small_airport").strip()
        country = (row.get("iso_country") or "").strip().upper()
        sched = str(row.get("scheduled_service") or "").strip().lower() == "yes"

        # Canonical primary identifier prefers 4-letter ICAO -> GPS -> ident
        primary_ident = (
            icao_code if (len(icao_code) == 4 and icao_code.isalpha())
            else (gps_code if (len(gps_code) == 4 and gps_code.isalnum()) else ident)
        )
        if not primary_ident:
            continue

        # Preserve rich city formatting from existing SceneryX DB when OurAirports municipality is empty
        prev_existing = existing_airports.get(primary_ident) or existing_airports.get(ident) or {}
        city = (row.get("municipality") or "").strip() or prev_existing.get("city", "")
        name = (row.get("name") or "").strip() or prev_existing.get("name", primary_ident)

        candidate_keys = []
        for k in (icao_code, gps_code, ident):
            if k and k not in candidate_keys:
                candidate_keys.append(k)
        # For closed historic airports whose former 4-letter ICAO moved to `keywords` (e.g. EGCN Doncaster, VHXX Kai Tak, EDDI Tempelhof)
        if ap_type == "closed":
            kw_str = (row.get("keywords") or "").upper()
            for tok in re.split(r"[,;\s]+", kw_str):
                tok = tok.strip()
                if len(tok) == 4 and tok.isalpha() and tok in closed_overrides and tok not in candidate_keys:
                    candidate_keys.append(tok)
        if country == "US" and local_code and len(local_code) == 3 and f"K{local_code}" not in candidate_keys:
            candidate_keys.append(f"K{local_code}")
        if country == "US" and ident and len(ident) == 3 and f"K{ident}" not in candidate_keys:
            candidate_keys.append(f"K{ident}")

        rwy_list = rwys_by_ref.get(ap_ref) or rwys_by_ident.get(ident) or []

        for key in candidate_keys:
            is_override_closed = key in closed_overrides
            is_closed_type = (ap_type == "closed")
            comm_closed = bool(is_closed_type or is_override_closed)
            eff_sched = bool(sched and not comm_closed)
            replaced_by = ""
            if key in closed_overrides:
                replaced_by = closed_overrides[key].get("replaced_by", "")
            elif key in redirects:
                replaced_by = redirects[key]

            # If a legacy code in MSFS (e.g. EDDT, LTBA) was marked `closed` in OA, preserve its MSFS airport size
            # if it previously had large/medium airport classification in MSFS, while flagging commercial_closed=True!
            eff_type = ap_type
            if is_closed_type and key in msfs_icaos and prev_existing.get("type") in ("large_airport", "medium_airport", "small_airport"):
                eff_type = prev_existing["type"]

            entry = {
                "ident": key if (len(key) == 4 and key.isalpha()) else primary_ident,
                "name": name,
                "city": city,
                "country": country,
                "lat": _safe_float(row.get("latitude_deg"), prev_existing.get("lat", 0.0)),
                "lon": _safe_float(row.get("longitude_deg"), prev_existing.get("lon", 0.0)),
                "elevation": _safe_int(row.get("elevation_ft"), prev_existing.get("elevation", 0)),
                "type": eff_type,
                "iata": iata if len(iata) == 3 else "",
                "scheduled_service": eff_sched,
                "commercial_closed": comm_closed,
            }
            if replaced_by:
                entry["replaced_by"] = replaced_by

            prev = updated_airports.get(key)
            if prev is None or _entry_score(entry) >= _entry_score(prev):
                updated_airports[key] = entry

            if rwy_list:
                updated_runways[key] = rwy_list

    # 4. Preserve 100% of pre-existing SceneryX / MSFS keys not present in OurAirports (e.g.EDDIs, custom MSFS strips)
    preserved_msfs_only = 0
    for key, old_obj in existing_airports.items():
        if key not in updated_airports:
            cloned = dict(old_obj)
            is_ovr_closed = key in closed_overrides
            is_closed = cloned.get("type") == "closed" or is_ovr_closed
            cloned["commercial_closed"] = bool(is_closed)
            cloned["scheduled_service"] = bool(cloned.get("scheduled_service", False) and not is_closed)
            if is_ovr_closed and closed_overrides[key].get("replaced_by"):
                cloned["replaced_by"] = closed_overrides[key]["replaced_by"]
            elif key in redirects:
                cloned["replaced_by"] = redirects[key]
            updated_airports[key] = cloned
            preserved_msfs_only += 1
        else:
            # Re-apply explicit closed overrides onto keys like EDDT / LTBA / SPIM / OTBD / ZBNY
            if key in closed_overrides:
                updated_airports[key]["commercial_closed"] = True
                updated_airports[key]["scheduled_service"] = False
                if closed_overrides[key].get("replaced_by"):
                    updated_airports[key]["replaced_by"] = closed_overrides[key]["replaced_by"]
                # Keep MSFS searchable airport classification if installed in MSFS
                if key in msfs_icaos and updated_airports[key].get("type") == "closed" and old_obj.get("type") in ("large_airport", "medium_airport", "small_airport"):
                    updated_airports[key]["type"] = old_obj["type"]

    # Backfill any custom MSFS World Update bush/historic strips (e.g. WX53, FXME, KCGX Meigs Field)
    for ic_msfs, rec in msfs_records_by_icao.items():
        if ic_msfs not in updated_airports and rec.get("lat") is not None and rec.get("lon") is not None:
            is_ovr_closed = (ic_msfs in closed_overrides) or (ic_msfs == "KCGX")
            updated_airports[ic_msfs] = {
                "ident": ic_msfs,
                "name": str(rec.get("name") or ic_msfs).strip(),
                "city": str(rec.get("city") or "").strip(),
                "country": str(rec.get("country") or "").strip()[:2].upper(),
                "lat": _safe_float(rec.get("lat"), 0.0),
                "lon": _safe_float(rec.get("lon"), 0.0),
                "elevation": _safe_int(rec.get("elevation"), 0),
                "type": "small_airport",
                "iata": "",
                "scheduled_service": False,
                "commercial_closed": bool(is_ovr_closed),
            }
            preserved_msfs_only += 1

    if "VHHX" in updated_airports and "VHXX" not in updated_airports:
        vhxx = dict(updated_airports["VHHX"])
        vhxx["ident"] = "VHXX"
        updated_airports["VHXX"] = vhxx

    # Ensure redirected new hubs inherit runways if needed (e.g. SPIM -> SPJC)
    for old_ic, new_ic in redirects.items():
        if new_ic and new_ic not in updated_runways and old_ic in updated_runways:
            updated_runways[new_ic] = updated_runways[old_ic]

    # Verify zero MSFS ICAOs lost
    missing_msfs = [ic for ic in msfs_icaos if ic in existing_airports and ic not in updated_airports]
    if missing_msfs:
        raise RuntimeError(f"CRITICAL: {len(missing_msfs)} MSFS ICAOs would be lost: {missing_msfs[:10]}")

    with open(AIRPORTS_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(updated_airports, f, ensure_ascii=False, separators=(",", ":"))
    with open(RUNWAYS_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(updated_runways, f, ensure_ascii=False, separators=(",", ":"))

    sched_count = sum(1 for v in updated_airports.values() if v.get("scheduled_service"))
    comm_closed_count = sum(1 for v in updated_airports.values() if v.get("commercial_closed"))
    print(f"  [Airports] {before_ap_keys:,} -> {len(updated_airports):,} keys ({sched_count:,} active scheduled, {comm_closed_count:,} commercial_closed, {preserved_msfs_only:,} legacy/MSFS keys preserved)")
    print(f"  [Runways]  {before_rwy_keys:,} -> {len(updated_runways):,} airports with runway geometry (SPJC={len(updated_runways.get('SPJC', []))} rwys, LTFM={len(updated_runways.get('LTFM', []))} rwys)")

    # =========================================================================
    # STEP 2B: BUILD GLOBAL 2026 AIRLINES REGISTRY (ACTIVE vs HISTORIC/DEFUNCT)
    # =========================================================================
    jonty_data = json.loads(fetch_cached("jonty_routes", force_download=force_download).decode("utf-8"))
    npow_data = json.loads(fetch_cached("npow_airlines", force_download=force_download).decode("utf-8"))

    curated_active = overrides.get("curated_active_airlines_2026", {})
    historic_defunct = overrides.get("historic_defunct_airlines", {})
    reassigned_iata = overrides.get("reassigned_iata_2026", {})
    excluded_iatas = set(overrides.get("excluded_non_airline_iatas", []))
    defunct_patterns = [p.lower() for p in overrides.get("defunct_name_patterns", [])]

    # Index npow active records by (iata, normalized_name) for 3-letter ICAO & callsign enrichment
    npow_by_iata = {}
    for row in npow_data:
        ia = (row.get("iata") or "").strip().upper()
        ic = (row.get("icao") or "").strip().upper()
        nm = (row.get("name") or "").strip()
        if len(ia) == 2 and len(ic) == 3 and ic.isalpha() and nm:
            npow_by_iata.setdefault(ia, []).append({
                "icao": ic,
                "iata": ia,
                "name": nm,
                "callsign": (row.get("callsign") or "").replace("\\N", "").strip().upper(),
                "country": (row.get("country") or "").replace("\\N", "").strip(),
                "active": row.get("active") == "Y",
            })

    registry_by_icao = {}
    active_by_iata = {}

    # 1. Seed Curated Active 2026 Airlines (Highest Authority)
    for key_ic, info in curated_active.items():
        ic = info["icao"].strip().upper()
        ia = (info.get("iata") or "").strip().upper()
        entry = {
            "icao": ic,
            "iata": ia,
            "name": info["name"].strip(),
            "callsign": (info.get("callsign") or "").strip().upper(),
            "country": (info.get("country") or "").strip(),
            "active": True,
            "merged_into": "",
            "aliases": sorted({a.strip().lower() for a in info.get("aliases", []) if a.strip()} | {info["name"].strip().lower()}),
        }
        registry_by_icao[ic] = entry
        if ia and ia not in active_by_iata:
            active_by_iata[ia] = ic

    # 2. Seed Reassigned 2026 IATA Airlines (Riyadh Air RX, Beond B4, Freebird Europe MI, Parata Air WE, etc.)
    for ia, info in reassigned_iata.items():
        ic = info["icao"].strip().upper()
        entry = {
            "icao": ic,
            "iata": ia,
            "name": info["name"].strip(),
            "callsign": (info.get("callsign") or "").strip().upper(),
            "country": (info.get("country") or "").strip(),
            "active": True,
            "merged_into": "",
            "aliases": [info["name"].strip().lower()],
        }
        registry_by_icao[ic] = entry
        active_by_iata[ia] = ic

    # 3. Harvest all remaining active 2026 carriers from Jonty weekly route schedule
    jonty_carriers = {}
    for _, ap_obj in jonty_data.items():
        for rt in ap_obj.get("routes", []):
            for c in rt.get("carriers", []):
                ia = (c.get("iata") or "").strip().upper()
                nm = (c.get("name") or "").strip()
                if ia and nm and ia not in excluded_iatas:
                    jonty_carriers[(ia, nm)] = jonty_carriers.get((ia, nm), 0) + 1

    for (ia, nm), leg_cnt in sorted(jonty_carriers.items(), key=lambda x: -x[1]):
        if ia in reassigned_iata:
            continue
        if ia in active_by_iata:
            # Add Jonty's exact carrier name string as an alias if compatible
            mapped_ic = active_by_iata[ia]
            nm_low = nm.lower()
            if not any(dp in nm_low for dp in defunct_patterns):
                if nm_low not in registry_by_icao[mapped_ic]["aliases"]:
                    registry_by_icao[mapped_ic]["aliases"].append(nm_low)
            continue

        nm_low = nm.lower()
        if any(dp in nm_low for dp in defunct_patterns) or "rail" in nm_low or "bus " in nm_low:
            continue

        # Match against npow for 3-letter ICAO & callsign if name shares prefix/tokens
        matched_np = None
        for cand in npow_by_iata.get(ia, []):
            c_low = cand["name"].lower()
            if nm_low == c_low or nm_low[:6] in c_low or c_low[:6] in nm_low:
                if cand["icao"] not in registry_by_icao and cand["icao"] not in historic_defunct:
                    matched_np = cand
                    break

        if matched_np:
            ic = matched_np["icao"]
            callsign = matched_np["callsign"]
            country = matched_np["country"]
        else:
            # Synthesize deterministic non-colliding 3-char code for regional IATA-only carriers
            letters = re.sub(r"[^A-Z]", "", nm.upper())
            base_ic = (letters[:3] if len(letters) >= 3 else f"{ia}X").ljust(3, "X")
            ic = base_ic
            suffix_chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
            s_idx = 0
            while ic in registry_by_icao or ic in historic_defunct:
                ic = base_ic[:2] + suffix_chars[s_idx % 26]
                s_idx += 1
                if s_idx > 26:
                    ic = f"Z{ia}"[:3]
                    break
            callsign = nm.upper()[:24]
            country = ""

        if ic not in registry_by_icao:
            registry_by_icao[ic] = {
                "icao": ic,
                "iata": ia,
                "name": nm,
                "callsign": callsign,
                "country": country,
                "active": True,
                "merged_into": "",
                "aliases": [nm_low],
            }
            active_by_iata[ia] = ic

    # 4. Add Historic / Defunct Simulator Livery Airlines with `active: False`
    for key_ic, info in historic_defunct.items():
        ic = info["icao"].strip().upper()
        # Never overwrite an active 2026 ICAO
        if ic in registry_by_icao and registry_by_icao[ic]["active"]:
            continue
        registry_by_icao[ic] = {
            "icao": ic,
            "iata": (info.get("iata") or "").strip().upper(),
            "name": info["name"].strip(),
            "callsign": (info.get("callsign") or "").strip().upper(),
            "country": (info.get("country") or "").strip(),
            "active": False,
            "merged_into": (info.get("merged_into") or "").strip().upper(),
            "aliases": sorted({a.strip().lower() for a in info.get("aliases", []) if a.strip()} | {info["name"].strip().lower()}),
        }

    # Save structured 2026 Airlines Registry
    airlines_payload = {
        "schema_version": "2026.1",
        "updated_at": time.strftime("%Y-%m-%d"),
        "airlines_by_icao": dict(sorted(registry_by_icao.items())),
        "defunct_name_patterns": defunct_patterns,
    }
    with open(AIRLINES_2026_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(airlines_payload, f, indent=2, ensure_ascii=False)

    # Update `web/airlines_iata.json` (preserving legacy Hangar logo lookups while ensuring 2026 names map cleanly!)
    existing_web_iata = {}
    if os.path.isfile(WEB_AIRLINES_IATA_PATH):
        with open(WEB_AIRLINES_IATA_PATH, "r", encoding="utf-8") as f:
            existing_web_iata = json.load(f)

    merged_web_iata = dict(existing_web_iata)
    # First write historic (`active: False`) names, then overwrite with `active: True` names so active 2026 carriers always win!
    for pass_active in (False, True):
        for ic, entry in registry_by_icao.items():
            if bool(entry["active"]) != pass_active:
                continue
            ia = entry.get("iata") or ""
            if len(ia) == 2:
                merged_web_iata[entry["name"]] = ia
                for al in entry.get("aliases", []):
                    if len(al) >= 4:
                        # Title-case and exact alias forms
                        merged_web_iata[al] = ia

    with open(WEB_AIRLINES_IATA_PATH, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(merged_web_iata.items())), f, indent=2, ensure_ascii=False)

    active_cnt = sum(1 for v in registry_by_icao.values() if v.get("active"))
    defunct_cnt = sum(1 for v in registry_by_icao.values() if not v.get("active"))
    print(f"  [Airlines] Generated airlines_2026.json: {len(registry_by_icao):,} total ({active_cnt:,} active 2026 operators, {defunct_cnt:,} historic/defunct Hangar carriers)")
    print(f"  [Web IATA] Updated web/airlines_iata.json: {len(existing_web_iata):,} -> {len(merged_web_iata):,} lookup keys")

    return {
        "airports_before": before_ap_keys,
        "airports_after": len(updated_airports),
        "scheduled_airports": sched_count,
        "commercial_closed_airports": comm_closed_count,
        "runways_before": before_rwy_keys,
        "runways_after": len(updated_runways),
        "active_airlines_2026": active_cnt,
        "historic_defunct_airlines": defunct_cnt,
        "web_iata_keys": len(merged_web_iata),
    }


def run_phase3_global_routes_rebuild(overrides: dict, force_download: bool = False) -> dict:
    print("\n===========================================================================")
    print("  PHASE 3: GLOBAL 2026 ROUTE NETWORK & HUB SCHEDULE RECONSTRUCTION")
    print("===========================================================================")

    # Ensure airlines_2026.json & airports.json reflect latest curated overrides
    run_phase2_airports_and_airlines(overrides, force_download=force_download)

    with open(AIRPORTS_JSON_PATH, "r", encoding="utf-8") as f:
        airports = json.load(f)
    with open(AIRLINES_2026_JSON_PATH, "r", encoding="utf-8") as f:
        al_reg_payload = json.load(f)

    by_icao = al_reg_payload.get("airlines_by_icao", {})
    defunct_patterns = [p.lower() for p in al_reg_payload.get("defunct_name_patterns", [])]
    excluded_iatas = set(overrides.get("excluded_non_airline_iatas", []))
    reassigned_iata = overrides.get("reassigned_iata_2026", {})
    hub_overrides = overrides.get("hub_route_overrides_2026", {})

    # Capture BEFORE metrics from existing airport_routes.json
    prev_routes = {}
    if os.path.isfile(AIRPORT_ROUTES_PATH):
        with open(AIRPORT_ROUTES_PATH, "r", encoding="utf-8") as f:
            prev_routes = json.load(f)

    prev_airports_cnt = len(prev_routes)
    prev_airlines_set = {al for cmap in prev_routes.values() for al in cmap.keys()}
    prev_legs_cnt = sum(len(arrs) for cmap in prev_routes.values() for arrs in cmap.values())
    prev_pairs_cnt = len({(dep, arr) for dep, cmap in prev_routes.items() for arrs in cmap.values() for arr in arrs})

    # 1. Build IATA -> Canonical Active Commercial Airport ICAO resolver
    allowed_ap_types = {"large_airport", "medium_airport", "small_airport", "seaplane_base"}
    type_prio = {"large_airport": 4, "medium_airport": 3, "small_airport": 2, "seaplane_base": 1}
    iata_to_ap_icao = {}
    for k, v in airports.items():
        if not isinstance(v, dict) or v.get("commercial_closed"):
            continue
        ap_t = v.get("type", "")
        if ap_t not in allowed_ap_types:
            continue
        ia = str(v.get("iata") or "").strip().upper()
        ic = str(v.get("ident") or k).strip().upper()
        if len(ia) == 3 and len(ic) in (3, 4):
            cand_score = (
                1 if v.get("scheduled_service") else 0,
                1 if (len(ic) == 4 and ic.isalpha()) else 0,
                type_prio.get(ap_t, 0),
            )
            prev_ic = iata_to_ap_icao.get(ia)
            if not prev_ic:
                iata_to_ap_icao[ia] = ic
            else:
                pv = airports.get(prev_ic, {})
                prev_score = (
                    1 if pv.get("scheduled_service") else 0,
                    1 if (len(prev_ic) == 4 and prev_ic.isalpha()) else 0,
                    type_prio.get(pv.get("type", ""), 0),
                )
                if cand_score > prev_score:
                    iata_to_ap_icao[ia] = ic

    jonty_data = json.loads(fetch_cached("jonty_routes", force_download=force_download).decode("utf-8"))

    jonty_iata_to_icao = {}
    for ia_key, obj in jonty_data.items():
        ia_up = str(ia_key or "").strip().upper()
        j_ic = str(obj.get("icao") or "").strip().upper()
        resolved_ic = ""
        if len(j_ic) == 4 and j_ic in airports:
            ap_m = airports[j_ic]
            if not ap_m.get("commercial_closed") and ap_m.get("type") in allowed_ap_types:
                resolved_ic = j_ic
            elif ap_m.get("replaced_by") and ap_m["replaced_by"] in airports and not airports[ap_m["replaced_by"]].get("commercial_closed"):
                resolved_ic = ap_m["replaced_by"]
        if not resolved_ic and ia_up in iata_to_ap_icao:
            resolved_ic = iata_to_ap_icao[ia_up]
        if resolved_ic and not airports.get(resolved_ic, {}).get("commercial_closed"):
            jonty_iata_to_icao[ia_up] = resolved_ic

    # 2. Build Active Carrier Resolver (IATA + Context -> Canonical 2026 Active Airline Name)
    # Explicit primary mainline ICAO for shared IATA codes
    primary_iata_to_icao = {}
    for ic, entry in by_icao.items():
        if not entry.get("active"):
            continue
        ia = str(entry.get("iata") or "").strip().upper()
        if len(ia) == 2 and ia not in primary_iata_to_icao:
            primary_iata_to_icao[ia] = ic

    explicit_mainline_iata = {
        "AF": "AFR",
        "KL": "KLM",
        "BA": "BAW",
        "LH": "DLH",
        "SK": "SAS",
        "QF": "QFA",
        "4Y": "DIS",
        "AZ": "ITY",
        "KM": "KMM",
        "TO": "TVF",
        "HV": "TRA",
        "U2": "EZY",
        "FR": "RYR",
        "RK": "RUK",
        "W6": "WZZ",
        "W4": "WMT",
        "W9": "WUK",
        "DY": "NOZ",
        "D8": "NSZ",
        "AI": "AIC",
        "IX": "AXB",
        "6E": "IGO",
        "QP": "AKJ",
        "RX": "RXI",
        "VL": "VLH",
        "BF": "FBU",
        "TX": "FWI",
        "SS": "CRL",
        "XK": "CCM",
        "BY": "TOM",
        "X3": "TUI",
        "OR": "TFL",
        "TB": "JAF",
        "6B": "BLX",
        "LA": "LAN",
        "JJ": "TAM",
        "LP": "LPE",
        "XL": "LNE",
    }
    for ia_k, ic_v in explicit_mainline_iata.items():
        if ic_v in by_icao and by_icao[ic_v].get("active"):
            primary_iata_to_icao[ia_k] = ic_v

    def resolve_operating_airline_2026(c_iata: str, c_raw_name: str, dep_ic: str, arr_ic: str, km_val: float) -> str | None:
        ia = str(c_iata or "").strip().upper()
        if not ia or ia in excluded_iatas:
            return None

        # Smart AOC splits for multi-subsidiary European groups marketed under a single IATA code:
        if ia == "U2":
            if dep_ic.startswith("EG") or arr_ic.startswith("EG"):
                return by_icao["EZY"]["name"]
            if dep_ic in ("LSGG", "LFSB") or arr_ic in ("LSGG", "LFSB"):
                return by_icao["EZS"]["name"]
            return by_icao["EJU"]["name"]

        if ia == "BA":
            if dep_ic == "EGLC" or arr_ic == "EGLC":
                return by_icao["CFE"]["name"]
            dist_nm = (float(km_val or 0.0) / 1.852) if km_val else 0.0
            if (dep_ic == "EGKK" or arr_ic == "EGKK") and 0 < dist_nm < 2150:
                return by_icao["EFW"]["name"]
            return by_icao["BAW"]["name"]

        if ia in reassigned_iata:
            r_ic = reassigned_iata[ia]["icao"]
            if r_ic in by_icao and by_icao[r_ic].get("active"):
                return by_icao[r_ic]["name"]

        target_ic = primary_iata_to_icao.get(ia)
        if not target_ic:
            return None
        entry = by_icao.get(target_ic)
        if not entry or not entry.get("active"):
            return None
        return entry["name"]

    # 3. Reconstruct worldwide direct routes map `{dep_icao: {airline_name: set(arr_icao)}}`
    new_routes_sets: dict[str, dict[str, set[str]]] = {}

    for dep_iata, ap_obj in jonty_data.items():
        dep_ic = jonty_iata_to_icao.get(str(dep_iata or "").strip().upper())
        if not dep_ic:
            continue
        for rt in ap_obj.get("routes", []):
            arr_iata = str(rt.get("iata") or "").strip().upper()
            arr_ic = jonty_iata_to_icao.get(arr_iata)
            if not arr_ic or arr_ic == dep_ic:
                continue
            km_val = float(rt.get("km") or 0.0)
            for c in rt.get("carriers", []):
                al_name = resolve_operating_airline_2026(
                    c.get("iata", ""),
                    c.get("name", ""),
                    dep_ic,
                    arr_ic,
                    km_val,
                )
                if not al_name:
                    continue
                new_routes_sets.setdefault(dep_ic, {}).setdefault(al_name, set()).add(arr_ic)

    # 4. Enforce Authoritative 2026 Hub Overrides (`hub_route_overrides_2026`)
    for hub_ic, al_rules in hub_overrides.items():
        hub_ic = hub_ic.strip().upper()
        if hub_ic not in airports or airports[hub_ic].get("commercial_closed"):
            continue
        for al_name, rule in al_rules.items():
            mode = rule.get("mode", "ensure_included")
            valid_dests = {
                d.strip().upper()
                for d in rule.get("destinations", [])
                if d.strip().upper() in airports and not airports[d.strip().upper()].get("commercial_closed") and d.strip().upper() != hub_ic
            }
            if mode == "exact_replace":
                new_routes_sets.setdefault(hub_ic, {})[al_name] = set(valid_dests)
                if rule.get("bidirectional_strict"):
                    # Remove any inbound leg from non-allowed origins for this airline into hub_ic,
                    # and ensure allowed origins have the return leg into hub_ic!
                    for other_ic, cmap in list(new_routes_sets.items()):
                        if other_ic == hub_ic:
                            continue
                        if al_name in cmap and hub_ic in cmap[al_name] and other_ic not in valid_dests:
                            cmap[al_name].discard(hub_ic)
                            if not cmap[al_name]:
                                del cmap[al_name]
                    for vd in valid_dests:
                        new_routes_sets.setdefault(vd, {}).setdefault(al_name, set()).add(hub_ic)
            elif mode == "ensure_included":
                new_routes_sets.setdefault(hub_ic, {}).setdefault(al_name, set()).update(valid_dests)
                if rule.get("bidirectional"):
                    for vd in valid_dests:
                        new_routes_sets.setdefault(vd, {}).setdefault(al_name, set()).add(hub_ic)
            elif mode == "exclude":
                if hub_ic in new_routes_sets and al_name in new_routes_sets[hub_ic]:
                    new_routes_sets[hub_ic][al_name].difference_update(valid_dests)
                    if not new_routes_sets[hub_ic][al_name]:
                        del new_routes_sets[hub_ic][al_name]
                if rule.get("bidirectional"):
                    for vd in valid_dests:
                        if vd in new_routes_sets and al_name in new_routes_sets[vd]:
                            new_routes_sets[vd][al_name].discard(hub_ic)
                            if not new_routes_sets[vd][al_name]:
                                del new_routes_sets[vd][al_name]

    # 5. Final Clean Serialization -> `airport_routes.json` & `airport_airlines.json`
    final_routes = {}
    final_airlines_by_ap = {}

    # Collect operating airlines per airport across BOTH departures and arrivals
    ap_airline_sets: dict[str, set[str]] = {}
    for dep_ic in sorted(new_routes_sets.keys()):
        cmap = new_routes_sets[dep_ic]
        clean_cmap = {}
        for al_name in sorted(cmap.keys()):
            dests_sorted = sorted(cmap[al_name])
            if dests_sorted:
                clean_cmap[al_name] = dests_sorted
                ap_airline_sets.setdefault(dep_ic, set()).add(al_name)
                for d_ic in dests_sorted:
                    ap_airline_sets.setdefault(d_ic, set()).add(al_name)
        if clean_cmap:
            final_routes[dep_ic] = clean_cmap

    for ap_ic in sorted(ap_airline_sets.keys()):
        if ap_airline_sets[ap_ic]:
            final_airlines_by_ap[ap_ic] = sorted(ap_airline_sets[ap_ic])

    with open(AIRPORT_ROUTES_PATH, "w", encoding="utf-8") as f:
        json.dump(final_routes, f, ensure_ascii=False, separators=(",", ":"))
    with open(AIRPORT_AIRLINES_PATH, "w", encoding="utf-8") as f:
        json.dump(final_airlines_by_ap, f, ensure_ascii=False, separators=(",", ":"))

    # Sync cached `installed_airports.json` (workspace + %APPDATA%\SceneryX) so top banner & map filters reflect 2026 immediately
    sync_installed_airports_caches(final_airlines_by_ap, final_routes)

    new_airports_cnt = len(final_routes)
    new_airlines_set = {al for cmap in final_routes.values() for al in cmap.values() if False} | {
        al for cmap in final_routes.values() for al in cmap.keys()
    }
    new_legs_cnt = sum(len(arrs) for cmap in final_routes.values() for arrs in cmap.values())
    new_pairs_cnt = len({(dep, arr) for dep, cmap in final_routes.items() for arrs in cmap.values() for arr in arrs})

    print(f"  [Routes]   Airports: {prev_airports_cnt:,} -> {new_airports_cnt:,}")
    print(f"  [Routes]   Active Airlines: {len(prev_airlines_set):,} -> {len(new_airlines_set):,}")
    print(f"  [Routes]   Directed Carrier Legs: {prev_legs_cnt:,} -> {new_legs_cnt:,}")
    print(f"  [Routes]   Unique Airport Pairs:  {prev_pairs_cnt:,} -> {new_pairs_cnt:,}")
    print(f"  [LFPO]     Air France dests: {final_routes.get('LFPO', {}).get('Air France', [])}")
    print(f"  [LFPO]     Transavia France dests count: {len(final_routes.get('LFPO', {}).get('Transavia France', []))}")

    return {
        "airports_before": prev_airports_cnt,
        "airports_after": new_airports_cnt,
        "airlines_before": len(prev_airlines_set),
        "airlines_after": len(new_airlines_set),
        "directed_legs_before": prev_legs_cnt,
        "directed_legs_after": new_legs_cnt,
        "unique_pairs_before": prev_pairs_cnt,
        "unique_pairs_after": new_pairs_cnt,
        "lfpo_air_france": final_routes.get("LFPO", {}).get("Air France", []),
        "lfpo_transavia_france_count": len(final_routes.get("LFPO", {}).get("Transavia France", [])),
    }


def sync_installed_airports_caches(airlines_db: dict, routes_db: dict):
    with open(RUNWAYS_JSON_PATH, "r", encoding="utf-8") as f:
        runways_db = json.load(f)

    candidate_paths = [INSTALLED_AIRPORTS_PATH]
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        ap_cache = os.path.join(appdata, "SceneryX", "installed_airports.json")
        if os.path.isfile(ap_cache) and os.path.abspath(ap_cache) != os.path.abspath(INSTALLED_AIRPORTS_PATH):
            candidate_paths.append(ap_cache)

    for p in candidate_paths:
        if not os.path.isfile(p):
            continue
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, list):
                continue
            updated_cnt = 0
            for ap in data:
                if not isinstance(ap, dict):
                    continue
                ic = str(ap.get("icao") or "").strip().upper()
                if not ic:
                    continue
                new_al = airlines_db.get(ic, [])
                new_rt = routes_db.get(ic, {})
                if ap.get("operating_airlines") != new_al or ap.get("routes") != new_rt:
                    ap["operating_airlines"] = new_al
                    ap["routes"] = new_rt
                    updated_cnt += 1
                if ic in runways_db and not ap.get("runways"):
                    ap["runways"] = runways_db[ic]
            with open(p, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
            print(f"  [CacheSync] Reconciled {updated_cnt:,}/{len(data):,} airports in {p}")
        except Exception as e:
            print(f"  [Warn] Failed syncing {p}: {e}")


def run_automated_sanity_checks() -> dict:
    sys.path.insert(0, ROOT_DIR)
    import dispatch_engine as de

    with open(AIRPORTS_JSON_PATH, "r", encoding="utf-8") as f:
        airports = json.load(f)
    with open(AIRLINES_2026_JSON_PATH, "r", encoding="utf-8") as f:
        al_reg = json.load(f)["airlines_by_icao"]
    with open(AIRPORT_ROUTES_PATH, "r", encoding="utf-8") as f:
        routes = json.load(f)

    # 1. LFPO Air France (AFR) strictly LFKJ, LFKB, LFKC, LFKF (outbound & inbound)
    lfpo_af = sorted(routes.get("LFPO", {}).get("Air France", []))
    assert lfpo_af == ["LFKB", "LFKC", "LFKF", "LFKJ"], f"LFPO Air France mismatch: {lfpo_af}"
    af_inbound_lfpo = sorted([dep for dep, cmap in routes.items() if "LFPO" in cmap.get("Air France", [])])
    assert af_inbound_lfpo == ["LFKB", "LFKC", "LFKF", "LFKJ"], f"LFPO Air France inbound mismatch: {af_inbound_lfpo}"

    # 2. LFPO Transavia France (TVF) includes LFBO, LFMN, LFML + Mediterranean network
    lfpo_tvf = set(routes.get("LFPO", {}).get("Transavia France", []))
    req_tvf = {"LFBO", "LFMN", "LFML", "LPPT", "LPPR", "LEBL", "LEMD", "LIRF", "LICJ", "LGAV", "GMMN", "DTTA", "DAAG"}
    assert req_tvf.issubset(lfpo_tvf), f"LFPO Transavia France missing required routes: {req_tvf - lfpo_tvf}"

    # 3. Zero routes operated by AAF, BER, AZA, TCX, MON, BEE (or any active=false airline)
    defunct_codes_check = ["AAF", "BER", "AZA", "TCX", "MON", "BEE"]
    defunct_route_counts = {}
    for code in defunct_codes_check:
        nm = al_reg[code]["name"]
        cnt = sum(len(cmap.get(nm, [])) for cmap in routes.values())
        defunct_route_counts[code] = cnt
        assert cnt == 0, f"Defunct airline {code} ({nm}) still has {cnt} routes!"

    for dep, cmap in routes.items():
        for al_name in cmap:
            assert de.is_active_2026_airline(al_name), f"Inactive airline found in routes: {al_name} at {dep}"

    # 4. Zero passenger airline routes departing or arriving EDDT or LTBA
    eddt_dep = len(routes.get("EDDT", {}))
    ltba_dep = len(routes.get("LTBA", {}))
    eddt_arr = sum(1 for cmap in routes.values() for arrs in cmap.values() if "EDDT" in arrs)
    ltba_arr = sum(1 for cmap in routes.values() for arrs in cmap.values() if "LTBA" in arrs)
    assert eddt_dep == 0 and eddt_arr == 0, f"EDDT still has routes: dep={eddt_dep}, arr={eddt_arr}"
    assert ltba_dep == 0 and ltba_arr == 0, f"LTBA still has routes: dep={ltba_dep}, arr={ltba_arr}"

    res = {
        "status": "PASS",
        "lfpo_air_france_outbound": lfpo_af,
        "lfpo_air_france_inbound": af_inbound_lfpo,
        "lfpo_transavia_france_total": len(lfpo_tvf),
        "lfpo_transavia_core_verified": sorted(req_tvf),
        "defunct_airline_route_counts": defunct_route_counts,
        "eddt_routes": {"departures": eddt_dep, "arrivals": eddt_arr},
        "ltba_routes": {"departures": ltba_dep, "arrivals": ltba_arr},
    }
    print("\n[Sanity Check Suite] ALL ASSERTIONS PASSED:", json.dumps(res, indent=2))
    return res


def _load_merged_overrides() -> dict:
    if not os.path.isfile(OVERRIDES_PATH):
        print(f"[ERROR] Missing overrides file: {OVERRIDES_PATH}")
        sys.exit(1)
    with open(OVERRIDES_PATH, "r", encoding="utf-8") as f:
        overrides = json.load(f)
    if os.path.isfile(HUB_OVERRIDES_PATH):
        with open(HUB_OVERRIDES_PATH, "r", encoding="utf-8") as f:
            hub_ovr = json.load(f)
        if isinstance(hub_ovr.get("hub_route_overrides_2026"), dict):
            overrides.setdefault("hub_route_overrides_2026", {}).update(hub_ovr["hub_route_overrides_2026"])
        if isinstance(hub_ovr.get("commercial_closed_airports"), dict):
            overrides.setdefault("commercial_closed_airports", {}).update(hub_ovr["commercial_closed_airports"])
        if isinstance(hub_ovr.get("airport_icao_redirects"), dict):
            overrides.setdefault("airport_icao_redirects", {}).update(hub_ovr["airport_icao_redirects"])
    return overrides


def main():
    parser = argparse.ArgumentParser(description="SceneryX 2.0 — 2026 Aviation Database Refresh Pipeline")
    parser.add_argument("--phase2", action="store_true", help="Refresh global 2026 airports, runways, and active vs historic airlines registry")
    parser.add_argument("--phase3", action="store_true", help="Rebuild global 2026 direct route network & hub overrides")
    parser.add_argument("--all", action="store_true", help="Run full 2026 Aviation Database refresh + cache sync + sanity check suite")
    parser.add_argument("--verify", action="store_true", help="Run automated 2026 database sanity test suite only")
    parser.add_argument("--force-download", action="store_true", help="Bypass 24h upstream cache and re-download fresh data")
    args = parser.parse_args()

    overrides = _load_merged_overrides()

    if args.verify and not (args.all or args.phase2 or args.phase3):
        run_automated_sanity_checks()
        return

    if args.all or args.phase3:
        summary = run_phase3_global_routes_rebuild(overrides, force_download=args.force_download)
        print("\n[Phase 3 Summary]", json.dumps(summary, indent=2))
        run_automated_sanity_checks()
    elif args.phase2:
        summary = run_phase2_airports_and_airlines(overrides, force_download=args.force_download)
        print("\n[Phase 2 Summary]", json.dumps(summary, indent=2))
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
