import os
import re
import json
import time
import hashlib
import threading
from datetime import datetime

from scanner import (
    USER_DATA_DIR,
    get_resource_file_path,
    get_settings,
    save_settings,
)

HANGAR_CACHE_JSON_PATH = os.path.join(USER_DATA_DIR, "hangar_cache.json")
SAVED_SIMBRIEF_AIRFRAMES_PATH = os.path.join(USER_DATA_DIR, "simbrief_saved_airframes.json")
_HANGAR_LOCK = threading.RLock()
_HANGAR_SCAN_LOCK = threading.RLock()
_LAST_FP_CHECK_TS = 0.0
_FP_CHECK_COOLDOWN_SEC = 3.0

# ==============================================================================
# 1. POPULAR MSFS 2020 & MSFS 2024 BASE AIRCRAFT CATALOG
# ==============================================================================
BASE_AIRCRAFT_CATALOG = [
    # --- Fenix Simulations ---
    {
        "id": "fenix_a319",
        "name": "Fenix A319",
        "developer": "Fenix Simulations",
        "manufacturer": "Airbus",
        "icao_type": "A319",
        "family_group": "A320_FAM",
        "category": "Narrowbody",
        "cruise_kts": 450,
        "min_runway_ft": 4800,
        "max_range_nm": 3700,
        "default_favorite": False,
    },
    {
        "id": "fenix_a320",
        "name": "Fenix A320",
        "developer": "Fenix Simulations",
        "manufacturer": "Airbus",
        "icao_type": "A320",
        "family_group": "A320_FAM",
        "category": "Narrowbody",
        "cruise_kts": 455,
        "min_runway_ft": 5200,
        "max_range_nm": 3300,
        "default_favorite": True,
    },
    {
        "id": "fenix_a321",
        "name": "Fenix A321",
        "developer": "Fenix Simulations",
        "manufacturer": "Airbus",
        "icao_type": "A321",
        "family_group": "A320_FAM",
        "category": "Narrowbody",
        "cruise_kts": 455,
        "min_runway_ft": 6200,
        "max_range_nm": 3200,
        "default_favorite": True,
    },
    # --- Flight Sim Labs (FSLabs) ---
    {
        "id": "fsl_a321",
        "name": "FSLabs A321neo / A321",
        "developer": "Flight Sim Labs",
        "manufacturer": "Airbus",
        "icao_type": "A21N",
        "family_group": "A320_FAM",
        "category": "Narrowbody",
        "cruise_kts": 460,
        "min_runway_ft": 6200,
        "max_range_nm": 4000,
        "default_favorite": False,
    },
    {
        "id": "fsl_a320",
        "name": "FSLabs A320",
        "developer": "Flight Sim Labs",
        "manufacturer": "Airbus",
        "icao_type": "A320",
        "family_group": "A320_FAM",
        "category": "Narrowbody",
        "cruise_kts": 455,
        "min_runway_ft": 5200,
        "max_range_nm": 3300,
        "default_favorite": False,
    },
    # --- iniBuilds ---
    {
        "id": "inibuilds_a359",
        "name": "iniBuilds A350-900",
        "developer": "iniBuilds",
        "manufacturer": "Airbus",
        "icao_type": "A359",
        "family_group": "A350_FAM",
        "category": "Widebody",
        "cruise_kts": 488,
        "min_runway_ft": 7800,
        "max_range_nm": 9700,
        "default_favorite": True,
    },
    {
        "id": "inibuilds_a35k",
        "name": "iniBuilds A350-1000",
        "developer": "iniBuilds",
        "manufacturer": "Airbus",
        "icao_type": "A35K",
        "family_group": "A350_FAM",
        "category": "Widebody",
        "cruise_kts": 488,
        "min_runway_ft": 8400,
        "max_range_nm": 8700,
        "default_favorite": False,
    },
    {
        "id": "inibuilds_a306",
        "name": "iniBuilds A300-600R",
        "developer": "iniBuilds",
        "manufacturer": "Airbus",
        "icao_type": "A306",
        "family_group": "A300_FAM",
        "category": "Widebody",
        "cruise_kts": 465,
        "min_runway_ft": 7200,
        "max_range_nm": 4050,
        "default_favorite": False,
    },
    {
        "id": "inibuilds_a310",
        "name": "Asobo / iniBuilds A310-300",
        "developer": "Microsoft / Asobo / iniBuilds",
        "manufacturer": "Airbus",
        "icao_type": "A310",
        "family_group": "A300_FAM",
        "category": "Widebody",
        "cruise_kts": 460,
        "min_runway_ft": 6800,
        "max_range_nm": 5150,
        "default_favorite": False,
    },
    {
        "id": "inibuilds_a320neo",
        "name": "Asobo / iniBuilds A320neo (v2)",
        "developer": "Microsoft / Asobo / iniBuilds",
        "manufacturer": "Airbus",
        "icao_type": "A20N",
        "family_group": "A320_FAM",
        "category": "Narrowbody",
        "cruise_kts": 455,
        "min_runway_ft": 5200,
        "max_range_nm": 3500,
        "default_favorite": False,
    },
    {
        "id": "inibuilds_a321lr",
        "name": "Asobo / iniBuilds A321LR (MSFS 2024)",
        "developer": "Microsoft / Asobo / iniBuilds",
        "manufacturer": "Airbus",
        "icao_type": "A21N",
        "family_group": "A320_FAM",
        "category": "Narrowbody",
        "cruise_kts": 458,
        "min_runway_ft": 6200,
        "max_range_nm": 4000,
        "default_favorite": False,
    },
    {
        "id": "inibuilds_a330",
        "name": "Asobo / iniBuilds A330-200 / -300 (MSFS 2024)",
        "developer": "Microsoft / Asobo / iniBuilds",
        "manufacturer": "Airbus",
        "icao_type": "A333",
        "family_group": "A330_FAM",
        "category": "Widebody",
        "cruise_kts": 475,
        "min_runway_ft": 7500,
        "max_range_nm": 6350,
        "default_favorite": False,
    },
    # --- Synaptic Simulations ---
    {
        "id": "synaptic_a220",
        "name": "Synaptic A220-300",
        "developer": "Synaptic Simulations",
        "manufacturer": "Airbus",
        "icao_type": "BCS3",
        "family_group": "A220_FAM",
        "category": "Narrowbody",
        "cruise_kts": 447,
        "min_runway_ft": 4800,
        "max_range_nm": 3400,
        "default_favorite": True,
    },
    # --- FlyByWire Simulations ---
    {
        "id": "fbw_a320",
        "name": "FlyByWire A32NX",
        "developer": "FlyByWire Simulations",
        "manufacturer": "Airbus",
        "icao_type": "A20N",
        "family_group": "A320_FAM",
        "category": "Narrowbody",
        "cruise_kts": 455,
        "min_runway_ft": 5200,
        "max_range_nm": 3500,
        "default_favorite": False,
    },
    {
        "id": "fbw_a380",
        "name": "FlyByWire A380X",
        "developer": "FlyByWire Simulations",
        "manufacturer": "Airbus",
        "icao_type": "A388",
        "family_group": "A380_FAM",
        "category": "Widebody",
        "cruise_kts": 490,
        "min_runway_ft": 9000,
        "max_range_nm": 8000,
        "default_favorite": False,
    },
    # --- PMDG ---
    {
        "id": "pmdg_736",
        "name": "PMDG 737-600",
        "developer": "PMDG",
        "manufacturer": "Boeing",
        "icao_type": "B736",
        "family_group": "B737_FAM",
        "category": "Narrowbody",
        "cruise_kts": 453,
        "min_runway_ft": 5000,
        "max_range_nm": 3050,
        "default_favorite": False,
    },
    {
        "id": "pmdg_737",
        "name": "PMDG 737-700",
        "developer": "PMDG",
        "manufacturer": "Boeing",
        "icao_type": "B737",
        "family_group": "B737_FAM",
        "category": "Narrowbody",
        "cruise_kts": 455,
        "min_runway_ft": 5300,
        "max_range_nm": 3365,
        "default_favorite": False,
    },
    {
        "id": "pmdg_738",
        "name": "PMDG 737-800",
        "developer": "PMDG",
        "manufacturer": "Boeing",
        "icao_type": "B738",
        "family_group": "B737_FAM",
        "category": "Narrowbody",
        "cruise_kts": 458,
        "min_runway_ft": 5800,
        "max_range_nm": 3115,
        "default_favorite": False,
    },
    {
        "id": "pmdg_739",
        "name": "PMDG 737-900ER",
        "developer": "PMDG",
        "manufacturer": "Boeing",
        "icao_type": "B739",
        "family_group": "B737_FAM",
        "category": "Narrowbody",
        "cruise_kts": 458,
        "min_runway_ft": 6400,
        "max_range_nm": 3200,
        "default_favorite": False,
    },
    {
        "id": "pmdg_772",
        "name": "PMDG 777-200ER / 777F",
        "developer": "PMDG",
        "manufacturer": "Boeing",
        "icao_type": "B772",
        "family_group": "B777_FAM",
        "category": "Widebody",
        "cruise_kts": 485,
        "min_runway_ft": 7800,
        "max_range_nm": 7065,
        "default_favorite": False,
    },
    {
        "id": "pmdg_77w",
        "name": "PMDG 777-300ER",
        "developer": "PMDG",
        "manufacturer": "Boeing",
        "icao_type": "B77W",
        "family_group": "B777_FAM",
        "category": "Widebody",
        "cruise_kts": 488,
        "min_runway_ft": 8400,
        "max_range_nm": 7370,
        "default_favorite": False,
    },
    # --- Headwind / Horizon / Salty ---
    {
        "id": "headwind_a339",
        "name": "Headwind A330-900neo",
        "developer": "Headwind Simulations",
        "manufacturer": "Airbus",
        "icao_type": "A339",
        "family_group": "A330_FAM",
        "category": "Widebody",
        "cruise_kts": 478,
        "min_runway_ft": 7500,
        "max_range_nm": 7200,
        "default_favorite": False,
    },
    {
        "id": "horizon_789",
        "name": "Horizon / Asobo 787-9 & 787-10",
        "developer": "Horizon / Working Title",
        "manufacturer": "Boeing",
        "icao_type": "B789",
        "family_group": "B787_FAM",
        "category": "Widebody",
        "cruise_kts": 488,
        "min_runway_ft": 7800,
        "max_range_nm": 7565,
        "default_favorite": False,
    },
    {
        "id": "salty_748",
        "name": "Asobo / Working Title Boeing 747-8i",
        "developer": "Asobo / Working Title / Salty",
        "manufacturer": "Boeing",
        "icao_type": "B748",
        "family_group": "B747_FAM",
        "category": "Widebody",
        "cruise_kts": 493,
        "min_runway_ft": 8800,
        "max_range_nm": 7730,
        "default_favorite": False,
    },
    # --- Regional Jets & Turboprops ---
    {
        "id": "aerosoft_crj",
        "name": "Aerosoft CRJ 550/700/900/1000",
        "developer": "Aerosoft",
        "manufacturer": "Bombardier",
        "icao_type": "CRJ9",
        "family_group": "REGIONAL_JET",
        "category": "Regional",
        "cruise_kts": 440,
        "min_runway_ft": 4800,
        "max_range_nm": 1550,
        "default_favorite": False,
    },
    {
        "id": "asobo_atr72",
        "name": "Asobo / Microsoft ATR 42-600 / 72-600",
        "developer": "Microsoft / Asobo / Hans Hartmann",
        "manufacturer": "ATR",
        "icao_type": "AT76",
        "family_group": "TURBOPROP",
        "category": "Turboprop",
        "cruise_kts": 275,
        "min_runway_ft": 3800,
        "max_range_nm": 825,
        "default_favorite": False,
    },
    {
        "id": "fss_ejets",
        "name": "FSS Embraer E170 / E175 / E190 / E195",
        "developer": "FlightSim Studio",
        "manufacturer": "Embraer",
        "icao_type": "E190",
        "family_group": "REGIONAL_JET",
        "category": "Regional",
        "cruise_kts": 445,
        "min_runway_ft": 4600,
        "max_range_nm": 2400,
        "default_favorite": False,
    },
    {
        "id": "jf_bae146",
        "name": "Just Flight BAe 146 / Avro RJ",
        "developer": "Just Flight",
        "manufacturer": "British Aerospace",
        "icao_type": "B463",
        "family_group": "REGIONAL_JET",
        "category": "Regional",
        "cruise_kts": 410,
        "min_runway_ft": 4000,
        "max_range_nm": 1600,
        "default_favorite": False,
    },
    {
        "id": "jf_f28",
        "name": "Just Flight Fokker F28 Fellowship",
        "developer": "Just Flight",
        "manufacturer": "Fokker",
        "icao_type": "F28",
        "family_group": "REGIONAL_JET",
        "category": "Regional",
        "cruise_kts": 420,
        "min_runway_ft": 4500,
        "max_range_nm": 1500,
        "default_favorite": False,
    },
    {
        "id": "tfdi_md11",
        "name": "TFDi Design MD-11",
        "developer": "TFDi Design",
        "manufacturer": "McDonnell Douglas",
        "icao_type": "MD11",
        "family_group": "A330_FAM",
        "category": "Widebody",
        "cruise_kts": 475,
        "min_runway_ft": 8000,
        "max_range_nm": 6700,
        "default_favorite": False,
    },
    {
        "id": "maddog_md82",
        "name": "Leonardo Fly the Maddog X (MD-82/83/88)",
        "developer": "Leonardo Software",
        "manufacturer": "McDonnell Douglas",
        "icao_type": "MD82",
        "family_group": "A320_FAM",
        "category": "Narrowbody",
        "cruise_kts": 440,
        "min_runway_ft": 5500,
        "max_range_nm": 2050,
        "default_favorite": False,
    },
    {
        "id": "ifly_b38m",
        "name": "iFly / Asobo Boeing 737 MAX 8",
        "developer": "iFly / Microsoft",
        "manufacturer": "Boeing",
        "icao_type": "B38M",
        "family_group": "B737_FAM",
        "category": "Narrowbody",
        "cruise_kts": 458,
        "min_runway_ft": 5800,
        "max_range_nm": 3550,
        "default_favorite": False,
    },
    # --- Business Jets ---
    {
        "id": "wt_cj4",
        "name": "Working Title Citation CJ4 / Longitude",
        "developer": "Working Title / Asobo",
        "manufacturer": "Cessna",
        "icao_type": "C25C",
        "family_group": "BIZJET",
        "category": "Business Jet",
        "cruise_kts": 451,
        "min_runway_ft": 3400,
        "max_range_nm": 2165,
        "default_favorite": False,
    },
    # --- Official / Streamed MSFS 2020 & MSFS 2024 Aircraft (Catalog-Inactive until added to Active Hangar) ---
    {
        "id": "asobo_b38m",
        "name": "Asobo Boeing 737 MAX 8 (MSFS 2024)",
        "developer": "Asobo / Working Title",
        "manufacturer": "Boeing",
        "icao_type": "B38M",
        "family_group": "B737_FAM",
        "category": "Narrowbody",
        "cruise_kts": 458,
        "min_runway_ft": 5800,
        "max_range_nm": 3550,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "inibuilds_a220_msfs",
        "name": "Asobo / iniBuilds Airbus A220 (MSFS 2024)",
        "developer": "Microsoft / Asobo / iniBuilds",
        "manufacturer": "Airbus",
        "icao_type": "BCS3",
        "family_group": "A220_FAM",
        "category": "Narrowbody",
        "cruise_kts": 447,
        "min_runway_ft": 4800,
        "max_range_nm": 3400,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "ms_belugaxl",
        "name": "Asobo / iniBuilds Airbus BelugaXL (A330-743L)",
        "developer": "Microsoft / Asobo / iniBuilds",
        "manufacturer": "Airbus",
        "icao_type": "A337",
        "family_group": "A330_FAM",
        "category": "Widebody",
        "cruise_kts": 430,
        "min_runway_ft": 7200,
        "max_range_nm": 2300,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "ms_a400m",
        "name": "Asobo / iniBuilds Airbus A400M Atlas",
        "developer": "Microsoft / Asobo / iniBuilds",
        "manufacturer": "Airbus",
        "icao_type": "A400",
        "family_group": "TURBOPROP",
        "category": "Transport",
        "cruise_kts": 420,
        "min_runway_ft": 3500,
        "max_range_nm": 4700,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "ms_es30",
        "name": "Heart Aerospace ES-30",
        "developer": "Microsoft / Working Title",
        "manufacturer": "Heart Aerospace",
        "icao_type": "ES30",
        "family_group": "TURBOPROP",
        "category": "Regional",
        "cruise_kts": 215,
        "min_runway_ft": 3600,
        "max_range_nm": 430,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "ms_sf50",
        "name": "FlightFX Cirrus Vision Jet SF50",
        "developer": "FlightFX / Microsoft",
        "manufacturer": "Cirrus",
        "icao_type": "SF50",
        "family_group": "BIZJET",
        "category": "Business Jet",
        "cruise_kts": 305,
        "min_runway_ft": 2100,
        "max_range_nm": 1275,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "ms_pc12",
        "name": "Pilatus PC-12 NGX",
        "developer": "Carenado / Working Title",
        "manufacturer": "Pilatus",
        "icao_type": "PC12",
        "family_group": "TURBOPROP",
        "category": "Turboprop",
        "cruise_kts": 285,
        "min_runway_ft": 2600,
        "max_range_nm": 1800,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "asobo_tbm930",
        "name": "Daher TBM 930",
        "developer": "Working Title / Asobo",
        "manufacturer": "Daher",
        "icao_type": "TBM9",
        "family_group": "TURBOPROP",
        "category": "Turboprop",
        "cruise_kts": 330,
        "min_runway_ft": 2400,
        "max_range_nm": 1730,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "asobo_kingair350",
        "name": "Beechcraft King Air 350i",
        "developer": "Asobo Studio",
        "manufacturer": "Beechcraft",
        "icao_type": "B350",
        "family_group": "TURBOPROP",
        "category": "Turboprop",
        "cruise_kts": 310,
        "min_runway_ft": 3300,
        "max_range_nm": 1800,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "asobo_c208b",
        "name": "Cessna 208B Grand Caravan EX",
        "developer": "Asobo / Working Title",
        "manufacturer": "Cessna",
        "icao_type": "C208",
        "family_group": "TURBOPROP",
        "category": "Turboprop",
        "cruise_kts": 185,
        "min_runway_ft": 2100,
        "max_range_nm": 1070,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "ms_dhc6",
        "name": "De Havilland DHC-6 Twin Otter",
        "developer": "Hans Hartmann / Microsoft",
        "manufacturer": "De Havilland Canada",
        "icao_type": "DHC6",
        "family_group": "TURBOPROP",
        "category": "Turboprop",
        "cruise_kts": 170,
        "min_runway_ft": 1500,
        "max_range_nm": 775,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "ms_pc6",
        "name": "Pilatus PC-6 Porter",
        "developer": "Microsoft / Asobo",
        "manufacturer": "Pilatus",
        "icao_type": "PC6T",
        "family_group": "TURBOPROP",
        "category": "Turboprop",
        "cruise_kts": 125,
        "min_runway_ft": 1000,
        "max_range_nm": 730,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "asobo_cl415",
        "name": "De Havilland CL-415 Firefighter",
        "developer": "Asobo Studio",
        "manufacturer": "De Havilland Canada",
        "icao_type": "CL2T",
        "family_group": "TURBOPROP",
        "category": "Special",
        "cruise_kts": 180,
        "min_runway_ft": 2700,
        "max_range_nm": 1300,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "ms_c400",
        "name": "Cessna C400 Corvalis TT",
        "developer": "Working Title / Carenado",
        "manufacturer": "Cessna",
        "icao_type": "COL4",
        "family_group": "GA_PISTON",
        "category": "General Aviation",
        "cruise_kts": 235,
        "min_runway_ft": 2200,
        "max_range_nm": 1250,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "asobo_da62",
        "name": "Diamond DA62",
        "developer": "Asobo / Working Title",
        "manufacturer": "Diamond",
        "icao_type": "DA62",
        "family_group": "GA_PISTON",
        "category": "General Aviation",
        "cruise_kts": 192,
        "min_runway_ft": 1800,
        "max_range_nm": 1280,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "asobo_da40",
        "name": "Diamond DA40 NG",
        "developer": "Asobo / Working Title",
        "manufacturer": "Diamond",
        "icao_type": "DA40",
        "family_group": "GA_PISTON",
        "category": "General Aviation",
        "cruise_kts": 150,
        "min_runway_ft": 1700,
        "max_range_nm": 940,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "asobo_g36",
        "name": "Beechcraft Bonanza G36",
        "developer": "Asobo / Working Title",
        "manufacturer": "Beechcraft",
        "icao_type": "BE36",
        "family_group": "GA_PISTON",
        "category": "General Aviation",
        "cruise_kts": 176,
        "min_runway_ft": 1950,
        "max_range_nm": 920,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "jf_pa28",
        "name": "Piper PA-28R Turbo Arrow / Dakota",
        "developer": "Just Flight / Carenado",
        "manufacturer": "Piper",
        "icao_type": "P28A",
        "family_group": "GA_PISTON",
        "category": "General Aviation",
        "cruise_kts": 165,
        "min_runway_ft": 1800,
        "max_range_nm": 880,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "asobo_c172",
        "name": "Cessna 172SP Skyhawk (G1000)",
        "developer": "Asobo / Working Title",
        "manufacturer": "Cessna",
        "icao_type": "C172",
        "family_group": "GA_PISTON",
        "category": "General Aviation",
        "cruise_kts": 124,
        "min_runway_ft": 1650,
        "max_range_nm": 640,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "asobo_c152",
        "name": "Cessna 152",
        "developer": "Asobo Studio",
        "manufacturer": "Cessna",
        "icao_type": "C152",
        "family_group": "GA_PISTON",
        "category": "General Aviation",
        "cruise_kts": 107,
        "min_runway_ft": 1400,
        "max_range_nm": 415,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "asobo_dr400",
        "name": "Robin DR400-100 Cadet",
        "developer": "Asobo Studio",
        "manufacturer": "Robin",
        "icao_type": "DR40",
        "family_group": "GA_PISTON",
        "category": "General Aviation",
        "cruise_kts": 115,
        "min_runway_ft": 1500,
        "max_range_nm": 585,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "ms_dhc2",
        "name": "De Havilland DHC-2 Beaver",
        "developer": "Blackbird / Microsoft",
        "manufacturer": "De Havilland Canada",
        "icao_type": "DHC2",
        "family_group": "GA_PISTON",
        "category": "General Aviation",
        "cruise_kts": 125,
        "min_runway_ft": 1250,
        "max_range_nm": 455,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "ms_dc3",
        "name": "Douglas DC-3",
        "developer": "Aeroplane Heaven / Microsoft",
        "manufacturer": "Douglas",
        "icao_type": "DC3",
        "family_group": "GA_PISTON",
        "category": "Historic",
        "cruise_kts": 180,
        "min_runway_ft": 3200,
        "max_range_nm": 1200,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
    {
        "id": "ms_ju52",
        "name": "Junkers Ju 52",
        "developer": "Microsoft / Oliver Moser",
        "manufacturer": "Junkers",
        "icao_type": "JU52",
        "family_group": "GA_PISTON",
        "category": "Historic",
        "cruise_kts": 135,
        "min_runway_ft": 2200,
        "max_range_nm": 700,
        "default_favorite": False,
        "catalog_only_until_activated": True,
    },
]

CATALOG_BY_ID = {item["id"]: item for item in BASE_AIRCRAFT_CATALOG}


# ==============================================================================
# 2. 2-TIER AIRLINE KNOWLEDGE BASE (ICAO, IATA, CALLSIGNS & ROUTE DB ALIASES)
# ==============================================================================
# Maps canonical ICAO 3-letter code -> {
#   "icao": "AFR", "iata": "AF", "name": "Air France",
#   "route_db_names": ["Air France"], "aliases": [...]
# }
AIRLINE_KNOWLEDGE_BASE = {
    "AFR": {"icao": "AFR", "iata": "AF", "name": "Air France", "route_db_names": ["Air France"], "aliases": ["airfrance", "air france", "airfrans", "afkl"]},
    "KLM": {"icao": "KLM", "iata": "KL", "name": "KLM", "route_db_names": ["KLM", "KLM Cityhopper"], "aliases": ["klm royal dutch", "cityhopper"]},
    "BEL": {"icao": "BEL", "iata": "SN", "name": "Brussels Airlines", "route_db_names": ["Brussels Airlines"], "aliases": ["brussels airlines", "beeline"]},
    "TFL": {"icao": "TFL", "iata": "OR", "name": "TUI fly Netherlands", "route_db_names": ["Arkefly", "TUIfly"], "aliases": ["tui fly netherlands", "arkefly", "orange"]},
    "TUI": {"icao": "TUI", "iata": "X3", "name": "TUIfly", "route_db_names": ["TUIfly", "Arkefly"], "aliases": ["tuifly", "tui airlines", "yellowcab"]},
    "TOM": {"icao": "TOM", "iata": "BY", "name": "TUI Airways", "route_db_names": ["Thomsonfly", "TUIfly"], "aliases": ["tui airways", "thomson", "tomjet"]},
    "BLX": {"icao": "BLX", "iata": "6B", "name": "TUIfly Nordic", "route_db_names": ["TUIfly Nordic", "TUIfly"], "aliases": ["tuifly nordic", "bluescan"]},
    "JAF": {"icao": "JAF", "iata": "TB", "name": "TUI fly Belgium", "route_db_names": ["Jetairfly", "TUIfly"], "aliases": ["tui fly belgium", "jetairfly", "beauty"]},
    "AAL": {"icao": "AAL", "iata": "AA", "name": "American Airlines", "route_db_names": ["American Airlines", "US Airways"], "aliases": ["american airlines", "american"]},
    "DAL": {"icao": "DAL", "iata": "DL", "name": "Delta Air Lines", "route_db_names": ["Delta Air Lines"], "aliases": ["delta air lines", "delta"]},
    "UAL": {"icao": "UAL", "iata": "UA", "name": "United Airlines", "route_db_names": ["United Airlines"], "aliases": ["united airlines", "united"]},
    "SWA": {"icao": "SWA", "iata": "WN", "name": "Southwest Airlines", "route_db_names": ["Southwest Airlines"], "aliases": ["southwest airlines", "southwest", "canyon blue"]},
    "JBU": {"icao": "JBU", "iata": "B6", "name": "JetBlue Airways", "route_db_names": ["JetBlue Airways"], "aliases": ["jetblue airways", "jetblue"]},
    "ASA": {"icao": "ASA", "iata": "AS", "name": "Alaska Airlines", "route_db_names": ["Alaska Airlines"], "aliases": ["alaska airlines", "alaska"]},
    "NKS": {"icao": "NKS", "iata": "NK", "name": "Spirit Airlines", "route_db_names": ["Spirit Airlines"], "aliases": ["spirit airlines", "spirit wings"]},
    "FFT": {"icao": "FFT", "iata": "F9", "name": "Frontier Airlines", "route_db_names": ["Frontier Airlines"], "aliases": ["frontier airlines", "frontier flight"]},
    "AAY": {"icao": "AAY", "iata": "G4", "name": "Allegiant Air", "route_db_names": ["Allegiant Air"], "aliases": ["allegiant air", "allegiant"]},
    "ACA": {"icao": "ACA", "iata": "AC", "name": "Air Canada", "route_db_names": ["Air Canada"], "aliases": ["air canada", "aircanada"]},
    "WJA": {"icao": "WJA", "iata": "WS", "name": "WestJet", "route_db_names": ["WestJet"], "aliases": ["westjet"]},
    "TSC": {"icao": "TSC", "iata": "TS", "name": "Air Transat", "route_db_names": ["Air Transat"], "aliases": ["air transat", "transat"]},
    "SWR": {"icao": "SWR", "iata": "LX", "name": "SWISS", "route_db_names": ["SWISS", "Swiss European Air Lines"], "aliases": ["swiss international", "swiss air lines", "swiss"]},
    "EDW": {"icao": "EDW", "iata": "WK", "name": "Edelweiss Air", "route_db_names": ["Edelweiss Air", "SWISS"], "aliases": ["edelweiss air", "edelweiss"]},
    "CCM": {"icao": "CCM", "iata": "XK", "name": "Air Corsica", "route_db_names": ["Corse-Mediterranee"], "aliases": ["air corsica", "corsica", "corse-mediterranee", "ccm airlines"]},
    "SAS": {"icao": "SAS", "iata": "SK", "name": "SAS", "route_db_names": ["SAS"], "aliases": ["scandinavian airlines", "scandinavian", "sas"]},
    "UAE": {"icao": "UAE", "iata": "EK", "name": "Emirates", "route_db_names": ["Emirates"], "aliases": ["emirates"]},
    "QTR": {"icao": "QTR", "iata": "QR", "name": "Qatar Airways", "route_db_names": ["Qatar Airways"], "aliases": ["qatar airways", "qatari"]},
    "ETD": {"icao": "ETD", "iata": "EY", "name": "Etihad Airways", "route_db_names": ["Etihad Airways"], "aliases": ["etihad airways", "etihad"]},
    "SVA": {"icao": "SVA", "iata": "SV", "name": "Saudi Arabian Airlines", "route_db_names": ["Saudi Arabian Airlines"], "aliases": ["saudia", "saudi arabian"]},
    "RJA": {"icao": "RJA", "iata": "RJ", "name": "Royal Jordanian", "route_db_names": ["Royal Jordanian"], "aliases": ["royal jordanian", "jordanian"]},
    "MEA": {"icao": "MEA", "iata": "ME", "name": "Middle East Airlines", "route_db_names": ["Middle East Airlines"], "aliases": ["middle east airlines", "cedar jet"]},
    "GFA": {"icao": "GFA", "iata": "GF", "name": "Gulf Air", "route_db_names": ["Gulf Air"], "aliases": ["gulf air"]},
    "OMA": {"icao": "OMA", "iata": "WY", "name": "Oman Air", "route_db_names": ["Oman Air"], "aliases": ["oman air"]},
    "KAC": {"icao": "KAC", "iata": "KU", "name": "Kuwait Airways", "route_db_names": ["Kuwait Airways"], "aliases": ["kuwait airways", "kuwaiti"]},
    "ELY": {"icao": "ELY", "iata": "LY", "name": "El Al Israel Airlines", "route_db_names": ["El Al Israel Airlines"], "aliases": ["el al"]},
    "TRA": {"icao": "TRA", "iata": "HV", "name": "Transavia", "route_db_names": ["Transavia"], "aliases": ["transavia", "transavia holland", "transavia airlines"], "active": True},
    "TVF": {"icao": "TVF", "iata": "TO", "name": "Transavia France", "route_db_names": ["Transavia France", "Transavia"], "aliases": ["transavia france", "france soleil"], "active": True},
    "EZY": {"icao": "EZY", "iata": "U2", "name": "easyJet", "route_db_names": ["easyJet"], "aliases": ["easyjet", "easy"]},
    "EJU": {"icao": "EJU", "iata": "EC", "name": "easyJet Europe", "route_db_names": ["easyJet"], "aliases": ["easyjet europe", "alpine"]},
    "EZS": {"icao": "EZS", "iata": "DS", "name": "easyJet Switzerland", "route_db_names": ["easyJet"], "aliases": ["easyjet switzerland", "topswiss"]},
    "RYR": {"icao": "RYR", "iata": "FR", "name": "Ryanair", "route_db_names": ["Ryanair"], "aliases": ["ryanair"]},
    "RUK": {"icao": "RUK", "iata": "RK", "name": "Ryanair UK", "route_db_names": ["Ryanair"], "aliases": ["ryanair uk", "bluemax"]},
    "MAY": {"icao": "MAY", "iata": "AL", "name": "Malta Air (Ryanair)", "route_db_names": ["Ryanair"], "aliases": ["malta air"]},
    "BAW": {"icao": "BAW", "iata": "BA", "name": "British Airways", "route_db_names": ["British Airways"], "aliases": ["british airways", "speedbird"]},
    "CFE": {"icao": "CFE", "iata": "CJ", "name": "BA CityFlyer", "route_db_names": ["British Airways", "BA CityFlyer"], "aliases": ["cityflyer", "flyer"]},
    "VIR": {"icao": "VIR", "iata": "VS", "name": "Virgin Atlantic", "route_db_names": ["Virgin Atlantic"], "aliases": ["virgin atlantic", "virgin"]},
    "EXS": {"icao": "EXS", "iata": "LS", "name": "Jet2.com", "route_db_names": ["Jet2.com"], "aliases": ["jet2.com", "jet2", "channex"]},
    "EIN": {"icao": "EIN", "iata": "EI", "name": "Aer Lingus", "route_db_names": ["Aer Lingus"], "aliases": ["aer lingus", "shamrock"]},
    "LOG": {"icao": "LOG", "iata": "LM", "name": "Loganair", "route_db_names": ["Loganair"], "aliases": ["loganair", "logan"]},
    "DLH": {"icao": "DLH", "iata": "LH", "name": "Lufthansa", "route_db_names": ["Lufthansa", "Lufthansa CityLine"], "aliases": ["lufthansa", "cityline"]},
    "EWG": {"icao": "EWG", "iata": "EW", "name": "Eurowings", "route_db_names": ["Eurowings"], "aliases": ["eurowings"]},
    "CFG": {"icao": "CFG", "iata": "DE", "name": "Condor", "route_db_names": ["Condor Flugdienst"], "aliases": ["condor", "condor flugdienst"]},
    "AUA": {"icao": "AUA", "iata": "OS", "name": "Austrian Airlines", "route_db_names": ["Austrian Airlines"], "aliases": ["austrian airlines", "austrian"]},
    "LGL": {"icao": "LGL", "iata": "LG", "name": "Luxair", "route_db_names": ["Luxair"], "aliases": ["luxair"]},
    "VLG": {"icao": "VLG", "iata": "VY", "name": "Vueling", "route_db_names": ["Vueling"], "aliases": ["vueling", "vueling airlines"]},
    "IBE": {"icao": "IBE", "iata": "IB", "name": "Iberia", "route_db_names": ["Iberia", "Iberia Express"], "aliases": ["iberia", "iberia express"]},
    "AEA": {"icao": "AEA", "iata": "UX", "name": "Air Europa", "route_db_names": ["Air Europa"], "aliases": ["air europa", "europa"]},
    "VOE": {"icao": "VOE", "iata": "V7", "name": "Volotea", "route_db_names": ["VOLOTEA Airways"], "aliases": ["volotea", "volotea airways"]},
    "BBB": {"icao": "BBB", "iata": "NT", "name": "Binter Canarias", "route_db_names": ["Binter Canarias"], "aliases": ["binter canarias", "binter"]},
    "TAP": {"icao": "TAP", "iata": "TP", "name": "TAP Air Portugal", "route_db_names": ["TAP Air Portugal"], "aliases": ["tap air portugal", "air portugal", "tap"]},
    "ITY": {"icao": "ITY", "iata": "AZ", "name": "ITA Airways", "route_db_names": ["ITA Airways"], "aliases": ["ita airways", "italia trasporto aereo", "itarrow"], "active": True},
    "AZA": {"icao": "AZA", "iata": "AZ", "name": "Alitalia", "route_db_names": ["Alitalia"], "aliases": ["alitalia", "alitalia cityliner"], "active": False},
    "NOS": {"icao": "NOS", "iata": "NO", "name": "Neos", "route_db_names": ["Neos"], "aliases": ["neos", "moonflower"]},
    "WZZ": {"icao": "WZZ", "iata": "W6", "name": "Wizz Air", "route_db_names": ["Wizz Air", "Wizz Air Ukraine"], "aliases": ["wizz air", "wizzair", "wizz"]},
    "WMT": {"icao": "WMT", "iata": "W4", "name": "Wizz Air Malta", "route_db_names": ["Wizz Air"], "aliases": ["wizz air malta"]},
    "WUK": {"icao": "WUK", "iata": "W9", "name": "Wizz Air UK", "route_db_names": ["Wizz Air"], "aliases": ["wizz air uk"]},
    "NAX": {"icao": "NAX", "iata": "DY", "name": "Norwegian", "route_db_names": ["Norwegian"], "aliases": ["norwegian", "nor shuttle", "norwegian air"]},
    "NSZ": {"icao": "NSZ", "iata": "D8", "name": "Norwegian Air Sweden", "route_db_names": ["Norwegian"], "aliases": ["norwegian air sweden", "rednose"]},
    "FIN": {"icao": "FIN", "iata": "AY", "name": "Finnair", "route_db_names": ["Finnair"], "aliases": ["finnair"]},
    "ICE": {"icao": "ICE", "iata": "FI", "name": "Icelandair", "route_db_names": ["Icelandair"], "aliases": ["icelandair", "iceair"]},
    "BTI": {"icao": "BTI", "iata": "BT", "name": "airBaltic", "route_db_names": ["Air Baltic"], "aliases": ["airbaltic", "air baltic"]},
    "LOT": {"icao": "LOT", "iata": "LO", "name": "LOT Polish Airlines", "route_db_names": ["LOT Polish Airlines"], "aliases": ["lot polish airlines", "lot"]},
    "CSA": {"icao": "CSA", "iata": "OK", "name": "Czech Airlines", "route_db_names": ["Czech Airlines"], "aliases": ["czech airlines", "csa"]},
    "TVS": {"icao": "TVS", "iata": "QS", "name": "Smartwings", "route_db_names": ["Travel Service", "SmartWings"], "aliases": ["smartwings", "travel service", "skytravel"]},
    "ROT": {"icao": "ROT", "iata": "RO", "name": "TAROM", "route_db_names": ["Tarom"], "aliases": ["tarom"]},
    "LZB": {"icao": "LZB", "iata": "FB", "name": "Bulgaria Air", "route_db_names": ["Bulgaria Air"], "aliases": ["bulgaria air"]},
    "ASL": {"icao": "ASL", "iata": "JU", "name": "Air Serbia", "route_db_names": ["Jat Airways", "Air Serbia"], "aliases": ["air serbia", "jat airways"]},
    "CTN": {"icao": "CTN", "iata": "OU", "name": "Croatia Airlines", "route_db_names": ["Croatia Airlines"], "aliases": ["croatia airlines", "croatia"]},
    "AEE": {"icao": "AEE", "iata": "A3", "name": "Aegean Airlines", "route_db_names": ["Aegean Airlines"], "aliases": ["aegean airlines", "aegean"]},
    "THY": {"icao": "THY", "iata": "TK", "name": "Turkish Airlines", "route_db_names": ["Turkish Airlines"], "aliases": ["turkish airlines", "turkish"]},
    "PGT": {"icao": "PGT", "iata": "PC", "name": "Pegasus Airlines", "route_db_names": ["Pegasus Airlines"], "aliases": ["pegasus airlines", "pegasus", "sunturk"]},
    "SXS": {"icao": "SXS", "iata": "XQ", "name": "SunExpress", "route_db_names": ["SunExpress"], "aliases": ["sunexpress", "sun express"]},
    "RAM": {"icao": "RAM", "iata": "AT", "name": "Royal Air Maroc", "route_db_names": ["Royal Air Maroc"], "aliases": ["royal air maroc", "maroc"]},
    "DAH": {"icao": "DAH", "iata": "AH", "name": "Air Algerie", "route_db_names": ["Air Algerie"], "aliases": ["air algerie", "algerie"]},
    "TAR": {"icao": "TAR", "iata": "TU", "name": "Tunisair", "route_db_names": ["Tunisair"], "aliases": ["tunisair"]},
    "MSR": {"icao": "MSR", "iata": "MS", "name": "EgyptAir", "route_db_names": ["Egyptair"], "aliases": ["egyptair"]},
    "ETH": {"icao": "ETH", "iata": "ET", "name": "Ethiopian Airlines", "route_db_names": ["Ethiopian Airlines"], "aliases": ["ethiopian airlines", "ethiopian"]},
    "KQA": {"icao": "KQA", "iata": "KQ", "name": "Kenya Airways", "route_db_names": ["Kenya Airways"], "aliases": ["kenya airways", "kenya"]},
    "SAA": {"icao": "SAA", "iata": "SA", "name": "South African Airways", "route_db_names": ["South African Airways"], "aliases": ["south african airways", "springbok"]},
    "MAU": {"icao": "MAU", "iata": "MK", "name": "Air Mauritius", "route_db_names": ["Air Mauritius"], "aliases": ["air mauritius"]},
    "REU": {"icao": "REU", "iata": "UU", "name": "Air Austral", "route_db_names": ["Air Austral"], "aliases": ["air austral"]},
    "FWI": {"icao": "FWI", "iata": "TX", "name": "Air Caraïbes", "route_db_names": ["Air Caraïbes", "Air Caraibes"], "aliases": ["air caraibes", "air caraïbes", "french west"]},
    "FBU": {"icao": "FBU", "iata": "BF", "name": "French bee", "route_db_names": ["Air Caraïbes", "French bee"], "aliases": ["french bee", "french blue"]},
    "CRL": {"icao": "CRL", "iata": "SS", "name": "Corsair International", "route_db_names": ["Corsairfly"], "aliases": ["corsair", "corsairfly"]},
    "SIA": {"icao": "SIA", "iata": "SQ", "name": "Singapore Airlines", "route_db_names": ["Singapore Airlines"], "aliases": ["singapore airlines", "singapore"]},
    "CPA": {"icao": "CPA", "iata": "CX", "name": "Cathay Pacific", "route_db_names": ["Cathay Pacific"], "aliases": ["cathay pacific", "cathay"]},
    "ANA": {"icao": "ANA", "iata": "NH", "name": "ANA (All Nippon Airways)", "route_db_names": ["ANA (All Nippon Airways)", "Air Nippon"], "aliases": ["all nippon airways", "ana"]},
    "JAL": {"icao": "JAL", "iata": "JL", "name": "Japan Airlines", "route_db_names": ["Japan Airlines"], "aliases": ["japan airlines", "jal", "japan air"]},
    "KAL": {"icao": "KAL", "iata": "KE", "name": "Korean Air", "route_db_names": ["Korean Air"], "aliases": ["korean air"]},
    "AAR": {"icao": "AAR", "iata": "OZ", "name": "Asiana Airlines", "route_db_names": ["Asiana Airlines"], "aliases": ["asiana airlines", "asiana"]},
    "EVA": {"icao": "EVA", "iata": "BR", "name": "EVA Air", "route_db_names": ["EVA Air"], "aliases": ["eva air"]},
    "CAL": {"icao": "CAL", "iata": "CI", "name": "China Airlines", "route_db_names": ["China Airlines"], "aliases": ["china airlines", "dynasty"]},
    "CCA": {"icao": "CCA", "iata": "CA", "name": "Air China", "route_db_names": ["Air China"], "aliases": ["air china"]},
    "CSN": {"icao": "CSN", "iata": "CZ", "name": "China Southern Airlines", "route_db_names": ["China Southern Airlines"], "aliases": ["china southern"]},
    "CES": {"icao": "CES", "iata": "MU", "name": "China Eastern Airlines", "route_db_names": ["China Eastern Airlines"], "aliases": ["china eastern"]},
    "CHH": {"icao": "CHH", "iata": "HU", "name": "Hainan Airlines", "route_db_names": ["Hainan Airlines"], "aliases": ["hainan airlines"]},
    "THA": {"icao": "THA", "iata": "TG", "name": "Thai Airways", "route_db_names": ["Thai Airways International"], "aliases": ["thai airways", "thai"]},
    "MAS": {"icao": "MAS", "iata": "MH", "name": "Malaysia Airlines", "route_db_names": ["Malaysia Airlines"], "aliases": ["malaysia airlines", "malaysian"]},
    "GIA": {"icao": "GIA", "iata": "GA", "name": "Garuda Indonesia", "route_db_names": ["Garuda Indonesia"], "aliases": ["garuda indonesia", "garuda"]},
    "HVN": {"icao": "HVN", "iata": "VN", "name": "Vietnam Airlines", "route_db_names": ["Vietnam Airlines"], "aliases": ["vietnam airlines"]},
    "PAL": {"icao": "PAL", "iata": "PR", "name": "Philippine Airlines", "route_db_names": ["Philippine Airlines"], "aliases": ["philippine airlines"]},
    "AIC": {"icao": "AIC", "iata": "AI", "name": "Air India", "route_db_names": ["Air India"], "aliases": ["air india"]},
    "IGO": {"icao": "IGO", "iata": "6E", "name": "IndiGo", "route_db_names": ["IndiGo Airlines"], "aliases": ["indigo", "indigo airlines", "ifly"]},
    "QFA": {"icao": "QFA", "iata": "QF", "name": "Qantas", "route_db_names": ["Qantas"], "aliases": ["qantas"]},
    "JST": {"icao": "JST", "iata": "JQ", "name": "Jetstar Airways", "route_db_names": ["Jetstar Airways"], "aliases": ["jetstar"]},
    "VOZ": {"icao": "VOZ", "iata": "VA", "name": "Virgin Australia", "route_db_names": ["Virgin Australia"], "aliases": ["virgin australia"]},
    "ANZ": {"icao": "ANZ", "iata": "NZ", "name": "Air New Zealand", "route_db_names": ["Air New Zealand"], "aliases": ["air new zealand"]},
    "LAN": {"icao": "LAN", "iata": "LA", "name": "LATAM Airlines", "route_db_names": ["LAN Airlines", "TAM Brazilian Airlines"], "aliases": ["latam", "lan airlines", "tam"]},
    "TAM": {"icao": "TAM", "iata": "JJ", "name": "LATAM Brasil", "route_db_names": ["TAM Brazilian Airlines", "LAN Airlines"], "aliases": ["latam brasil", "tam brazilian"]},
    "AZU": {"icao": "AZU", "iata": "AD", "name": "Azul Brazilian Airlines", "route_db_names": ["Azul"], "aliases": ["azul", "azul linheas"]},
    "GLO": {"icao": "GLO", "iata": "G3", "name": "GOL Linhas Aereas", "route_db_names": ["Gol Transportes Aéreos"], "aliases": ["gol linhas", "gol transportes"]},
    "AVA": {"icao": "AVA", "iata": "AV", "name": "Avianca", "route_db_names": ["Avianca - Aerovias Nacionales de Colombia"], "aliases": ["avianca"]},
    "CMP": {"icao": "CMP", "iata": "CM", "name": "Copa Airlines", "route_db_names": ["Copa Airlines"], "aliases": ["copa airlines", "copa"]},
    "AMX": {"icao": "AMX", "iata": "AM", "name": "Aeromexico", "route_db_names": ["AeroMéxico"], "aliases": ["aeromexico", "aeroméxico"]},
    "ARG": {"icao": "ARG", "iata": "AR", "name": "Aerolineas Argentinas", "route_db_names": ["Aerolineas Argentinas"], "aliases": ["aerolineas argentinas", "argentinas"]},
    "AFL": {"icao": "AFL", "iata": "SU", "name": "Aeroflot", "route_db_names": ["Aeroflot Russian Airlines", "Aeroflot"], "aliases": ["aeroflot", "aeroflot russian airlines"]},
    "SBI": {"icao": "SBI", "iata": "S7", "name": "S7 Airlines", "route_db_names": ["S7 Airlines"], "aliases": ["s7 airlines", "siberian"]},
    "RZO": {"icao": "RZO", "iata": "S4", "name": "Azores Airlines", "route_db_names": ["SATA International", "Azores Airlines"], "aliases": ["air azores", "azores airlines", "sata international"]},
    "SAT": {"icao": "SAT", "iata": "SP", "name": "SATA Air Açores", "route_db_names": ["SATA Air Acores"], "aliases": ["sata air acores", "sata air açores"]},
    "MSC": {"icao": "MSC", "iata": "SM", "name": "Air Cairo", "route_db_names": ["Air Cairo"], "aliases": ["air cairo"]},
    "ACI": {"icao": "ACI", "iata": "SB", "name": "Aircalin", "route_db_names": ["Air Caledonie International", "Aircalin"], "aliases": ["air calin", "aircalin", "air caledonie international"]},
    "BER": {"icao": "BER", "iata": "AB", "name": "Air Berlin", "route_db_names": ["Air Berlin"], "aliases": ["air berlin", "airberlin"]},
    "ANK": {"icao": "ANK", "iata": "EL", "name": "Air Nippon", "route_db_names": ["Air Nippon", "ANA (All Nippon Airways)"], "aliases": ["ank air", "air nippon"]},
    "ASV": {"icao": "ASV", "iata": "RS", "name": "Air Seoul", "route_db_names": ["Air Seoul"], "aliases": ["air seoul"]},
    "KZR": {"icao": "KZR", "iata": "KC", "name": "Air Astana", "route_db_names": ["Air Astana"], "aliases": ["astanaline", "air astana"]},
    "BGH": {"icao": "BGH", "iata": "8H", "name": "BH Air", "route_db_names": ["BH Air", "Balkan Holidays"], "aliases": ["balkan holidays", "bh air"]},
    "BAV": {"icao": "BAV", "iata": "QH", "name": "Bamboo Airways", "route_db_names": ["Bamboo Airways"], "aliases": ["bamboo", "bamboo airways"]},
    "BKP": {"icao": "BKP", "iata": "PG", "name": "Bangkok Airways", "route_db_names": ["Bangkok Airways"], "aliases": ["bangkok air", "bangkok airways"]},
    "BRX": {"icao": "BRX", "iata": "TF", "name": "Braathens Regional", "route_db_names": ["Braathens", "Malmo Aviation"], "aliases": ["braathens", "braathens regional"]},
    "BIX": {"icao": "BIX", "iata": "TF", "name": "Braathens International", "route_db_names": ["Braathens"], "aliases": ["sun trip", "braathens international"]},
    "BNF": {"icao": "BNF", "iata": "BN", "name": "Braniff International", "route_db_names": ["Braniff"], "aliases": ["braniff", "braniff airways"]},
    "CEB": {"icao": "CEB", "iata": "5J", "name": "Cebu Pacific", "route_db_names": ["Cebu Pacific"], "aliases": ["cebu", "cebu pacific"]},
    "HXA": {"icao": "HXA", "iata": "G5", "name": "China Express Airlines", "route_db_names": ["China Express Airlines"], "aliases": ["china express"]},
    "AAF": {"icao": "AAF", "iata": "ZI", "name": "Aigle Azur", "route_db_names": ["Aigle Azur"], "aliases": ["aigle azur"]},
    "CAI": {"icao": "CAI", "iata": "XC", "name": "Corendon Airlines", "route_db_names": ["Corendon Airlines"], "aliases": ["corendon", "corendon airlines"]},
    "CXI": {"icao": "CXI", "iata": "XR", "name": "Corendon Airlines Europe", "route_db_names": ["Corendon Airlines"], "aliases": ["corendon europe", "touristic"]},
    "CND": {"icao": "CND", "iata": "CD", "name": "Corendon Dutch Airlines", "route_db_names": ["Corendon Airlines"], "aliases": ["corendon dutch", "dutch corendon"]},
    "VRE": {"icao": "VRE", "iata": "HF", "name": "Air Côte d'Ivoire", "route_db_names": ["Air Cote d'Ivoire"], "aliases": ["cote d'ivoire", "air cote d'ivoire", "air côte d'ivoire"]},
    "MPH": {"icao": "MPH", "iata": "MP", "name": "Martinair", "route_db_names": ["Martinair"], "aliases": ["martinair", "martinair holland"]},
    "EEZ": {"icao": "EEZ", "iata": "GJ", "name": "Eurofly", "route_db_names": ["Eurofly"], "aliases": ["e-fly", "eurofly"]},
    "AXB": {"icao": "AXB", "iata": "IX", "name": "Air India Express", "route_db_names": ["Air India Express"], "aliases": ["express india", "air india express"]},
    "FLI": {"icao": "FLI", "iata": "RC", "name": "Atlantic Airways", "route_db_names": ["Atlantic Airways"], "aliases": ["faroeline", "atlantic airways"]},
    "GXA": {"icao": "GXA", "iata": "G6", "name": "GlobalX Airlines", "route_db_names": ["Global Crossing Airlines"], "aliases": ["gemini", "globalx", "global crossing"]},
    "EFW": {"icao": "EFW", "iata": "BA", "name": "BA Euroflyer", "route_db_names": ["British Airways"], "aliases": ["griffin", "ba euroflyer", "euroflyer"]},
    "OAW": {"icao": "OAW", "iata": "2L", "name": "Helvetic Airways", "route_db_names": ["Helvetic Airways", "SWISS"], "aliases": ["helvetic", "helvetic airways"]},
    "IBS": {"icao": "IBS", "iata": "I2", "name": "Iberia Express", "route_db_names": ["Iberia Express", "Iberia"], "aliases": ["iberexpres", "iberia express"]},
    "ANE": {"icao": "ANE", "iata": "YW", "name": "Air Nostrum", "route_db_names": ["Air Nostrum", "Iberia"], "aliases": ["air nostrum", "nostrum air"]},
    "JZR": {"icao": "JZR", "iata": "J9", "name": "Jazeera Airways", "route_db_names": ["Jazeera Airways"], "aliases": ["jazeera", "jazeera airways"]},
    "DSM": {"icao": "DSM", "iata": "4M", "name": "LATAM Argentina", "route_db_names": ["LAN Argentina", "LAN Airlines"], "aliases": ["lanar", "latam argentina", "lan argentina"]},
    "LNE": {"icao": "LNE", "iata": "XL", "name": "LATAM Ecuador", "route_db_names": ["LAN Ecuador", "LAN Airlines"], "aliases": ["lan ecuador", "latam ecuador"]},
    "LPE": {"icao": "LPE", "iata": "LP", "name": "LATAM Peru", "route_db_names": ["LAN Peru", "LAN Airlines"], "aliases": ["lan peru", "latam peru"]},
    "BMA": {"icao": "BMA", "iata": "BD", "name": "bmi British Midland", "route_db_names": ["bmi", "British Midland"], "aliases": ["midland", "british midland", "bmi"]},
    "NWK": {"icao": "NWK", "iata": "QF", "name": "QantasLink", "route_db_names": ["Qantas", "QantasLink"], "aliases": ["netlink", "network aviation", "qantaslink"]},
    "QLK": {"icao": "QLK", "iata": "QF", "name": "QantasLink", "route_db_names": ["Qantas", "QantasLink"], "aliases": ["q link", "qantaslink"]},
    "LBT": {"icao": "LBT", "iata": "BJ", "name": "Nouvelair", "route_db_names": ["Nouvelair"], "aliases": ["nouvelair", "nouvelair tunisie"]},
    "AXM": {"icao": "AXM", "iata": "AK", "name": "AirAsia", "route_db_names": ["AirAsia"], "aliases": ["red cap", "airasia", "air asia"]},
    "AWQ": {"icao": "AWQ", "iata": "QZ", "name": "Indonesia AirAsia", "route_db_names": ["Indonesia AirAsia", "AirAsia"], "aliases": ["wagon air", "indonesia airasia"]},
    "AIQ": {"icao": "AIQ", "iata": "FD", "name": "Thai AirAsia", "route_db_names": ["Thai AirAsia", "AirAsia"], "aliases": ["thai airasia"]},
    "XAX": {"icao": "XAX", "iata": "D7", "name": "AirAsia X", "route_db_names": ["AirAsia X"], "aliases": ["xanadu", "airasia x"]},
    "ROU": {"icao": "ROU", "iata": "RV", "name": "Air Canada Rouge", "route_db_names": ["Air Canada", "Air Canada Rouge"], "aliases": ["rouge", "air canada rouge"]},
    "DRK": {"icao": "DRK", "iata": "KB", "name": "Drukair", "route_db_names": ["Druk Air"], "aliases": ["royal bhutan", "drukair", "druk air"]},
    "SZN": {"icao": "SZN", "iata": "HC", "name": "Air Sénégal", "route_db_names": ["Air Senegal"], "aliases": ["sensa", "air senegal", "air sénégal"]},
    "TCX": {"icao": "TCX", "iata": "MT", "name": "Thomas Cook Airlines", "route_db_names": ["Thomas Cook Airlines"], "aliases": ["thomas cook", "kestrel"]},
    "OAL": {"icao": "OAL", "iata": "OA", "name": "Olympic Air", "route_db_names": ["Olympic Air", "Olympic Airlines"], "aliases": ["olympic", "olympic air", "olympic airlines"]},
    "SEH": {"icao": "SEH", "iata": "GQ", "name": "Sky Express", "route_db_names": ["Sky Express"], "aliases": ["sky express", "air crete"]},
    "CYP": {"icao": "CYP", "iata": "CY", "name": "Cyprus Airways", "route_db_names": ["Cyprus Airways"], "aliases": ["cyprus airways", "cyprus"], "active": True},
    "KMM": {"icao": "KMM", "iata": "KM", "name": "KM Malta Airlines", "route_db_names": ["KM Malta Airlines"], "aliases": ["km malta", "km malta airlines"], "active": True},
    "AMC": {"icao": "AMC", "iata": "KM", "name": "Air Malta", "route_db_names": ["Air Malta"], "aliases": ["air malta"], "active": False},
    "KNE": {"icao": "KNE", "iata": "XY", "name": "flynas", "route_db_names": ["Nas Air", "flynas"], "aliases": ["flynas", "nas air"]},
    "FDB": {"icao": "FDB", "iata": "FZ", "name": "flydubai", "route_db_names": ["flydubai", "Fly Dubai"], "aliases": ["flydubai", "fly dubai", "sky dubai"]},
    "ABY": {"icao": "ABY", "iata": "G9", "name": "Air Arabia", "route_db_names": ["Air Arabia"], "aliases": ["air arabia", "arabia"]},
    "TGW": {"icao": "TGW", "iata": "TR", "name": "Scoot", "route_db_names": ["Scoot", "Tigerair"], "aliases": ["scoot", "scooter"]},
    "HKE": {"icao": "HKE", "iata": "UO", "name": "HK Express", "route_db_names": ["Hong Kong Express Airways"], "aliases": ["hk express", "hong kong express"]},
    "APJ": {"icao": "APJ", "iata": "MM", "name": "Peach Aviation", "route_db_names": ["Peach"], "aliases": ["peach", "peach aviation", "air peach"]},
    "JJP": {"icao": "JJP", "iata": "GK", "name": "Jetstar Japan", "route_db_names": ["Jetstar Japan"], "aliases": ["jetstar japan", "orange liner"]},
    "SJX": {"icao": "SJX", "iata": "JX", "name": "STARLUX Airlines", "route_db_names": ["STARLUX Airlines"], "aliases": ["starlux", "starwalker"]},
    "VJC": {"icao": "VJC", "iata": "VJ", "name": "VietJet Air", "route_db_names": ["VietJet Air"], "aliases": ["vietjet", "vietjet air"]},
    "FJI": {"icao": "FJI", "iata": "FJ", "name": "Fiji Airways", "route_db_names": ["Fiji Airways", "Air Pacific"], "aliases": ["fiji airways", "fiji", "air pacific"]},
    "RWD": {"icao": "RWD", "iata": "WB", "name": "RwandAir", "route_db_names": ["RwandAir"], "aliases": ["rwandair"]},
    "VOI": {"icao": "VOI", "iata": "Y4", "name": "Volaris", "route_db_names": ["Volaris"], "aliases": ["volaris"]},
    "VIV": {"icao": "VIV", "iata": "VB", "name": "VivaAerobus", "route_db_names": ["VivaAerobus"], "aliases": ["vivaaerobus", "aeroenlaces"]},
    "SKU": {"icao": "SKU", "iata": "H2", "name": "SKY Airline", "route_db_names": ["Sky Airline"], "aliases": ["sky airline", "aerosky"]},
    "JAT": {"icao": "JAT", "iata": "JA", "name": "JetSMART", "route_db_names": ["JetSMART"], "aliases": ["jetsmart", "rocksmart"]},
    "POE": {"icao": "POE", "iata": "PD", "name": "Porter Airlines", "route_db_names": ["Porter Airlines"], "aliases": ["porter", "porter airlines"]},
    "FLE": {"icao": "FLE", "iata": "F8", "name": "Flair Airlines", "route_db_names": ["Flair Airlines"], "aliases": ["flair", "flair airlines"]},
    "SCX": {"icao": "SCX", "iata": "SY", "name": "Sun Country Airlines", "route_db_names": ["Sun Country Airlines"], "aliases": ["sun country"]},
    "MXY": {"icao": "MXY", "iata": "MX", "name": "Breeze Airways", "route_db_names": ["Breeze Airways"], "aliases": ["breeze", "breeze airways", "moxy"]},
    "HAL": {"icao": "HAL", "iata": "HA", "name": "Hawaiian Airlines", "route_db_names": ["Hawaiian Airlines"], "aliases": ["hawaiian", "hawaiian airlines"]},
    "SKW": {"icao": "SKW", "iata": "OO", "name": "SkyWest Airlines", "route_db_names": ["SkyWest Airlines"], "aliases": ["skywest"]},
    "RPA": {"icao": "RPA", "iata": "YX", "name": "Republic Airways", "route_db_names": ["Republic Airlines"], "aliases": ["republic", "brickyard"]},
    "ENY": {"icao": "ENY", "iata": "MQ", "name": "Envoy Air", "route_db_names": ["American Eagle", "Envoy Air"], "aliases": ["envoy", "envoy air"]},
    "EDV": {"icao": "EDV", "iata": "9E", "name": "Endeavor Air", "route_db_names": ["Endeavor Air"], "aliases": ["endeavor"]},
    "QXE": {"icao": "QXE", "iata": "QX", "name": "Horizon Air", "route_db_names": ["Horizon Air"], "aliases": ["horizon air"]},
    "DIS": {"icao": "DIS", "iata": "4Y", "name": "Discover Airlines", "callsign": "OCEAN", "route_db_names": ["Discover Airlines", "Eurowings Discover"], "aliases": ["discover airlines", "eurowings discover", "ocean"]},
    "OCN": {"icao": "DIS", "iata": "4Y", "name": "Discover Airlines", "callsign": "OCEAN", "route_db_names": ["Discover Airlines", "Eurowings Discover"], "aliases": ["eurowings discover", "discover airlines", "ocean"]},
    "CLH": {"icao": "CLH", "iata": "CL", "name": "Lufthansa CityLine", "route_db_names": ["Lufthansa CityLine", "Lufthansa"], "aliases": ["lufthansa cityline", "hansaline"]},
    "KLC": {"icao": "KLC", "iata": "WA", "name": "KLM Cityhopper", "route_db_names": ["KLM Cityhopper", "KLM"], "aliases": ["klm cityhopper", "city"]},
    "HOP": {"icao": "HOP", "iata": "A5", "name": "Air France HOP", "route_db_names": ["Air France HOP", "HOP!"], "aliases": ["air france hop", "air hop", "hop!"]},
    "AUR": {"icao": "AUR", "iata": "GR", "name": "Aurigny Air Services", "route_db_names": ["Aurigny Air Services"], "aliases": ["aurigny", "ayline"]},
    "WIF": {"icao": "WIF", "iata": "WF", "name": "Widerøe", "route_db_names": ["Wideroe", "Widerøe"], "aliases": ["wideroe", "widerøe"]},
    "FPY": {"icao": "FPY", "iata": "OG", "name": "PLAY", "route_db_names": ["PLAY"], "aliases": ["fly play", "play airlines"]},
    "CSZ": {"icao": "CSZ", "iata": "ZH", "name": "Shenzhen Airlines", "route_db_names": ["Shenzhen Airlines"], "aliases": ["shenzhen airlines", "shenzhen"]},
    "CSC": {"icao": "CSC", "iata": "3U", "name": "Sichuan Airlines", "route_db_names": ["Sichuan Airlines"], "aliases": ["sichuan airlines", "sichuan"]},
    "CXA": {"icao": "CXA", "iata": "MF", "name": "XiamenAir", "route_db_names": ["Xiamen Airlines", "XiamenAir"], "aliases": ["xiamen airlines", "xiamenair"]},
    "CDG": {"icao": "CDG", "iata": "SC", "name": "Shandong Airlines", "route_db_names": ["Shandong Airlines"], "aliases": ["shandong airlines", "shandong"]},
    "CSH": {"icao": "CSH", "iata": "FM", "name": "Shanghai Airlines", "route_db_names": ["Shanghai Airlines"], "aliases": ["shanghai airlines"]},
    "DKH": {"icao": "DKH", "iata": "HO", "name": "Juneyao Air", "route_db_names": ["Juneyao Airlines", "Juneyao Air"], "aliases": ["juneyao airlines", "juneyao air", "juneyao"]},
    "CQH": {"icao": "CQH", "iata": "9C", "name": "Spring Airlines", "route_db_names": ["China SSS", "Spring Airlines"], "aliases": ["spring airlines", "china sss"]},
    "SVR": {"icao": "SVR", "iata": "U6", "name": "Ural Airlines", "route_db_names": ["Ural Airlines"], "aliases": ["ural airlines", "sverdlovsk"]},
    "UZB": {"icao": "UZB", "iata": "HY", "name": "Uzbekistan Airways", "route_db_names": ["Uzbekistan Airways"], "aliases": ["uzbekistan airways", "uzbek"]},
    "PIA": {"icao": "PIA", "iata": "PK", "name": "Pakistan International Airlines", "route_db_names": ["Pakistan International Airlines"], "aliases": ["pakistan international airlines", "pakistan"]},
    "IRA": {"icao": "IRA", "iata": "IR", "name": "Iran Air", "route_db_names": ["Iran Air"], "aliases": ["iran air"]},
    "LNI": {"icao": "LNI", "iata": "JT", "name": "Lion Air", "route_db_names": ["Lion Mentari Airlines", "Lion Air"], "aliases": ["lion air", "lion mentari", "mentari"]},
    "SEJ": {"icao": "SEJ", "iata": "SG", "name": "SpiceJet", "route_db_names": ["Spicejet", "SpiceJet"], "aliases": ["spicejet"]},
    "VTA": {"icao": "VTA", "iata": "VT", "name": "Air Tahiti", "route_db_names": ["Air Tahiti"], "aliases": ["air tahiti"]},
    "FDX": {"icao": "FDX", "iata": "FX", "name": "FedEx Express", "route_db_names": ["FedEx"], "aliases": ["fedex", "fedex express"]},
    "UPS": {"icao": "UPS", "iata": "5X", "name": "UPS Airlines", "route_db_names": ["UPS"], "aliases": ["ups", "ups airlines"]},
    "DHK": {"icao": "DHK", "iata": "D0", "name": "DHL Air UK", "route_db_names": ["DHL"], "aliases": ["dhl air", "world express"]},
    "BCS": {"icao": "BCS", "iata": "QY", "name": "European Air Transport (DHL)", "route_db_names": ["DHL"], "aliases": ["eurotrans", "european air transport"]},
    "CLX": {"icao": "CLX", "iata": "CV", "name": "Cargolux", "route_db_names": ["Cargolux"], "aliases": ["cargolux"]},
    "GTI": {"icao": "GTI", "iata": "5Y", "name": "Atlas Air", "route_db_names": ["Atlas Air"], "aliases": ["atlas air", "giant"]},
}


def _sync_airlines_2026_into_kb():
    """
    Merges `airlines_2026.json` (both `active: true` 2026 operators and `active: false`
    historic/defunct simulator livery carriers) into `AIRLINE_KNOWLEDGE_BASE`.
    """
    for entry in AIRLINE_KNOWLEDGE_BASE.values():
        if "active" not in entry:
            entry["active"] = True
        if "callsign" not in entry:
            entry["callsign"] = ""

    path = get_resource_file_path("airlines_2026.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                payload = json.load(f)
            by_icao = payload.get("airlines_by_icao") if isinstance(payload, dict) else {}
            if isinstance(by_icao, dict):
                for ic_raw, item in by_icao.items():
                    ic = str(item.get("icao") or ic_raw or "").strip().upper()
                    if not ic:
                        continue
                    is_act = bool(item.get("active", True))
                    nm = str(item.get("name") or ic).strip()
                    ia = str(item.get("iata") or "").strip().upper()
                    cs = str(item.get("callsign") or "").strip().upper()
                    raw_aliases = [str(a).strip().lower() for a in (item.get("aliases") or []) if str(a).strip()]

                    if ic in AIRLINE_KNOWLEDGE_BASE:
                        existing = AIRLINE_KNOWLEDGE_BASE[ic]
                        existing["active"] = is_act
                        if ia:
                            existing["iata"] = ia
                        if nm:
                            existing["name"] = nm
                        if cs:
                            existing["callsign"] = cs
                        merged_al = list(existing.get("aliases") or [])
                        for a in raw_aliases:
                            if a not in merged_al:
                                merged_al.append(a)
                        existing["aliases"] = merged_al
                        r_names = list(existing.get("route_db_names") or [])
                        if nm and nm not in r_names:
                            r_names.insert(0, nm)
                        existing["route_db_names"] = r_names
                    else:
                        AIRLINE_KNOWLEDGE_BASE[ic] = {
                            "icao": ic,
                            "iata": ia,
                            "name": nm,
                            "callsign": cs,
                            "active": is_act,
                            "route_db_names": [nm],
                            "aliases": raw_aliases or [nm.lower()],
                        }

                # Ensure popular alternate/legacy ICAO aliases used in MSFS aircraft.cfg resolve cleanly
                icao_alias_bridges = {
                    "OCN": "DIS",   # Eurowings Discover -> Discover Airlines
                    "ROJ": "RXI",   # Riyadh Air alternate ICAO tag
                    "ARA": "VXP",   # Avelo Airlines alternate ICAO tag
                    "IBK": "NOZ",   # Norwegian Air International -> Norwegian
                }
                for alt_ic, target_ic in icao_alias_bridges.items():
                    if target_ic in AIRLINE_KNOWLEDGE_BASE and alt_ic not in AIRLINE_KNOWLEDGE_BASE:
                        base_e = dict(AIRLINE_KNOWLEDGE_BASE[target_ic])
                        base_e["icao"] = target_ic
                        AIRLINE_KNOWLEDGE_BASE[alt_ic] = base_e
                    elif alt_ic in AIRLINE_KNOWLEDGE_BASE and target_ic in AIRLINE_KNOWLEDGE_BASE:
                        AIRLINE_KNOWLEDGE_BASE[alt_ic]["active"] = AIRLINE_KNOWLEDGE_BASE[target_ic]["active"]
        except Exception as e:
            print(f"[HangarScanner] Notice loading airlines_2026.json: {e}")


_sync_airlines_2026_into_kb()

# Build fast lookup maps
_IATA_MAP_CACHE = None


def _get_airlines_iata_map():
    global _IATA_MAP_CACHE
    if _IATA_MAP_CACHE is not None:
        return _IATA_MAP_CACHE
    path = get_resource_file_path(os.path.join("web", "airlines_iata.json"))
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                _IATA_MAP_CACHE = json.load(f)
                return _IATA_MAP_CACHE
        except Exception:
            pass
    _IATA_MAP_CACHE = {}
    return _IATA_MAP_CACHE


def resolve_airline_2tier(cfg_fields: dict, folder_hint: str = "", pkg_hint: str = "") -> dict | None:
    """
    2-Tier Airline Matcher:
      - Tier 1: Direct config tags (`icao_airline`, `atc_parking_codes`, `airline_iata_code`, `atc_airline`, `param.0 = "airline,..."`)
      - Tier 2 (Fallback): Match `name`, `title`, `ui_variation`, livery folder name, and package folder name
        against our 386/563 airlines database (ICAO, IATA, and Airline Name).
    """
    iata_db = _get_airlines_iata_map()

    # --- TIER 1: Explicit Config Tags ---
    icao_candidates = []
    for k in ("icao_airline", "atc_parking_codes"):
        raw = (cfg_fields.get(k) or "").strip().strip('"').strip("'").upper()
        if raw and " " not in raw:
            for tok in re.split(r"[,;\s]+", raw):
                tok = tok.strip()
                if len(tok) == 3 and tok.isalpha() and tok not in ("GAT", "RAM", "CAR", "PAR", "NON", "XXX", "AIR", "JET", "FLY"):
                    icao_candidates.append(tok)

    for icao in icao_candidates:
        if icao in AIRLINE_KNOWLEDGE_BASE:
            kb = AIRLINE_KNOWLEDGE_BASE[icao]
            return {
                "airline_icao": kb["icao"],
                "airline_iata": kb["iata"],
                "airline_name": kb["name"],
                "callsign": kb.get("callsign", ""),
                "active": bool(kb.get("active", True)),
                "route_db_names": list(kb["route_db_names"]),
                "match_tier": "TIER_1_CFG",
            }

    # Check airline_iata_code or param.0 = "airline,AirFrance" (prefer active 2026 carrier when IATA was reassigned)
    iata_tag = (cfg_fields.get("airline_iata_code") or "").strip().strip('"').strip("'").upper()
    if len(iata_tag) == 2:
        iata_hits = [kb for kb in AIRLINE_KNOWLEDGE_BASE.values() if kb["iata"] == iata_tag]
        if iata_hits:
            iata_hits.sort(key=lambda x: (not bool(x.get("active", True)), x["icao"]))
            kb = iata_hits[0]
            return {
                "airline_icao": kb["icao"],
                "airline_iata": kb["iata"],
                "airline_name": kb["name"],
                "callsign": kb.get("callsign", ""),
                "active": bool(kb.get("active", True)),
                "route_db_names": list(kb["route_db_names"]),
                "match_tier": "TIER_1_CFG",
            }

    atc_airline = (cfg_fields.get("atc_airline") or "").strip().strip('"').strip("'").lower()
    dyn_param = (cfg_fields.get("param.0") or "").strip().strip('"').strip("'").lower()
    if dyn_param.startswith("airline,"):
        dyn_airline = dyn_param.split(",", 1)[1].strip()
    else:
        dyn_airline = ""

    for tag_val in (atc_airline, dyn_airline):
        if not tag_val or tag_val in ("", "none", "default", "orbit", "world travel"):
            continue
        exact_name_hits = []
        alias_hits = []
        for icao, kb in AIRLINE_KNOWLEDGE_BASE.items():
            if tag_val == kb["name"].lower():
                exact_name_hits.append(kb)
            elif tag_val in kb["aliases"] or any(tag_val == rn.lower() for rn in kb.get("route_db_names", [])):
                alias_hits.append(kb)
        chosen_pool = exact_name_hits or alias_hits
        if chosen_pool:
            chosen_pool.sort(key=lambda x: (not bool(x.get("active", True)), x["icao"]))
            kb = chosen_pool[0]
            return {
                "airline_icao": kb["icao"],
                "airline_iata": kb["iata"],
                "airline_name": kb["name"],
                "callsign": kb.get("callsign", ""),
                "active": bool(kb.get("active", True)),
                "route_db_names": list(kb["route_db_names"]),
                "match_tier": "TIER_1_CFG",
            }
        # Also check exact match in airlines_iata.json
        for db_name, db_iata in iata_db.items():
            if tag_val == db_name.lower():
                return {
                    "airline_icao": icao_candidates[0] if icao_candidates else db_iata,
                    "airline_iata": db_iata,
                    "airline_name": db_name,
                    "route_db_names": [db_name],
                    "match_tier": "TIER_1_CFG",
                }

    # If we had a valid 3-letter ICAO candidate not yet in AIRLINE_KNOWLEDGE_BASE, still return it as Tier 1
    if icao_candidates:
        code = icao_candidates[0]
        return {
            "airline_icao": code,
            "airline_iata": iata_tag or "",
            "airline_name": (cfg_fields.get("atc_airline") or code).strip().strip('"') or code,
            "route_db_names": [(cfg_fields.get("atc_airline") or code).strip().strip('"')],
            "match_tier": "TIER_1_CFG",
        }

    # --- TIER 2: Fallback Text & Folder Name Matching ---
    title_str = (cfg_fields.get("name") or cfg_fields.get("title") or cfg_fields.get("ui_variation") or "").strip().strip('"')
    combined_text = f" {title_str} {folder_hint} {pkg_hint} ".lower()
    combined_tokens = set(re.findall(r"[a-z0-9]{3,}", combined_text))

    # 2A. Check multi-word or exact airline aliases in title/folder
    best_kb = None
    best_score = (0, 0)
    for icao, kb in AIRLINE_KNOWLEDGE_BASE.items():
        for alias in [kb["name"].lower()] + kb["aliases"]:
            if len(alias) >= 4 and alias in combined_text:
                if len(alias) <= 6 and " " not in alias:
                    if not re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", combined_text):
                        continue
                sc = (len(alias), 1 if kb.get("active", True) else 0)
                if sc > best_score:
                    best_kb = kb
                    best_score = sc
    if best_kb:
        return {
            "airline_icao": best_kb["icao"],
            "airline_iata": best_kb["iata"],
            "airline_name": best_kb["name"],
            "callsign": best_kb.get("callsign", ""),
            "active": bool(best_kb.get("active", True)),
            "route_db_names": list(best_kb["route_db_names"]),
            "match_tier": "TIER_2_FALLBACK",
        }

    # 2B. Check 3-letter ICAO token in folder name or package name (e.g. "afr-f-hepi", "A359_AFR_UVG", "inibuilds-aircraft-a350-900-uae-exa", "synaptic-a220-livery-swr-jco")
    folder_tokens = [t.upper() for t in re.split(r"[-_\s.]+", f"{folder_hint} {pkg_hint}") if len(t) == 3 and t.isalpha()]
    ignore_3letter = {"FNX", "INI", "FBW", "PMD", "SYN", "FSL", "CFM", "IAE", "NEO", "CEO", "SIM", "LIV", "AIR", "MOD", "EXT", "CAB", "WIP"}
    for tok in folder_tokens:
        if tok in ignore_3letter:
            continue
        if tok in AIRLINE_KNOWLEDGE_BASE:
            kb = AIRLINE_KNOWLEDGE_BASE[tok]
            return {
                "airline_icao": kb["icao"],
                "airline_iata": kb["iata"],
                "airline_name": kb["name"],
                "callsign": kb.get("callsign", ""),
                "active": bool(kb.get("active", True)),
                "route_db_names": list(kb["route_db_names"]),
                "match_tier": "TIER_2_FALLBACK",
            }

    # 2C. Check against the full 560 airlines in airlines_iata.json
    for db_name, db_iata in iata_db.items():
        clean_db = db_name.lower()
        if len(clean_db) >= 5 and clean_db in combined_text:
            return {
                "airline_icao": db_iata,
                "airline_iata": db_iata,
                "airline_name": db_name,
                "route_db_names": [db_name],
                "match_tier": "TIER_2_FALLBACK",
            }

    return None


# ==============================================================================
# 3. CFG PARSER & AIRCRAFT FAMILY IDENTIFIER
# ==============================================================================
_EXCLUDED_PACKAGE_KEYWORDS = (
    "fsltl-traffic",
    "aig-aitraffic",
    "fs-base-ai-traffic",
    "justflight-aircraft-traffic",
    "apronlife-jetway",
    "gsx-",
    "fsdreamteam-gsx",
    "beyondatc",
    "inibuilds-airport-",
    "inibuilds-tool-",
    "flybywire-externaltools",
    "p42-util-",
    "liz3-a220-acars",
    "sceneryx-ingame-panel",
    "navigraph-",
)


def _is_excluded_package(pkg_name: str) -> bool:
    low = pkg_name.lower()
    if low.endswith(".disabled"):
        return True
    for kw in _EXCLUDED_PACKAGE_KEYWORDS:
        if kw in low:
            return True
    return False


def _parse_cfg_sections(filepath: str) -> dict[str, dict[str, str]]:
    """Lightweight, resilient parser for MSFS aircraft.cfg / livery.cfg files."""
    sections: dict[str, dict[str, str]] = {"__root__": {}}
    current_sec = "__root__"
    try:
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            for raw_line in f:
                line = raw_line.strip().lstrip("\ufeff")
                if not line or line.startswith(";") or line.startswith("//"):
                    continue
                # Strip inline comments
                if ";" in line:
                    line = line.split(";", 1)[0].strip()
                if "//" in line and "http" not in line:
                    line = line.split("//", 1)[0].strip()
                if line.startswith("[") and "]" in line:
                    current_sec = line[1:line.index("]")].strip().upper()
                    if current_sec not in sections:
                        sections[current_sec] = {}
                elif "=" in line:
                    k, v = line.split("=", 1)
                    k = k.strip().lower()
                    v = v.strip()
                    if (v.startswith('"') and v.endswith('"')) or (v.startswith("'") and v.endswith("'")):
                        v = v[1:-1].strip()
                    sections[current_sec][k] = v
    except Exception:
        pass
    return sections


def _identify_catalog_aircraft_id(
    pkg_name: str,
    rel_path: str,
    general_sec: dict,
    fltsim_sec: dict,
    selection_sec: dict,
) -> str | None:
    """Maps a SimObjects/Airplanes config path & metadata to a canonical BASE_AIRCRAFT_CATALOG id."""
    combined = f"{pkg_name} {rel_path}".lower().replace("\\", "/")
    req_tags = (selection_sec.get("required_tags") or "").upper()
    title = (fltsim_sec.get("title") or general_sec.get("name") or "").upper()
    ui_type = (fltsim_sec.get("ui_type") or "").upper()
    icao_desig = (general_sec.get("icao_type_designator") or fltsim_sec.get("icao_type_designator") or "").upper()
    created_by = (fltsim_sec.get("ui_createdby") or "").lower()

    # 1. Fenix A319 / A320 / A321
    if "fnx_32x" in combined or "fnx-aircraft" in combined or "fnx-livery" in combined or "fenix" in combined or "fnxa32" in combined:
        if "A319" in req_tags or "FNX_319" in combined.upper() or "319" in pkg_name and "321" not in pkg_name or "A319" in title or "A319" in ui_type:
            return "fenix_a319"
        if "A321" in req_tags or "FNX_321" in combined.upper() or "321-liveries" in combined or "A321" in title or "A321" in ui_type:
            return "fenix_a321"
        if "A320" in req_tags or "FNX_320" in combined.upper() or "320" in combined or "A320" in title or "A320" in ui_type:
            return "fenix_a320"
        return "fenix_a320"

    # 2. FSLabs A321 / A320
    if "fslabs" in combined or "fsl-a32x" in combined or "flight sim labs" in created_by:
        if "320" in title and "321" not in title:
            return "fsl_a320"
        return "fsl_a321"

    # 3. Synaptic A220
    if "synaptic" in combined or "a220" in combined or icao_desig in ("BCS3", "BCS1"):
        return "synaptic_a220"

    # 4. iniBuilds A350-900 / A350-1000
    if "airplanes/a350" in combined or "inibuilds-aircraft-a350" in combined or icao_desig in ("A359", "A35K"):
        if "EXT_A35K" in req_tags or "A35K" in combined.upper() or "A350-1000" in combined.upper() or icao_desig == "A35K":
            return "inibuilds_a35k"
        return "inibuilds_a359"

    # 5. iniBuilds A300 / A310 / A320neo / A321LR / A330
    if "inibuilds" in combined or "ini-" in combined:
        if "a300" in combined or icao_desig == "A306":
            return "inibuilds_a306"
        if "a310" in combined or icao_desig == "A310":
            return "inibuilds_a310"
        if "a321" in combined:
            return "inibuilds_a321lr"
        if "a320" in combined:
            return "inibuilds_a320neo"
        if "a330" in combined or icao_desig in ("A332", "A333"):
            return "inibuilds_a330"

    # 6. FlyByWire A32NX / A380X
    if "flybywire" in combined or "fbw" in combined:
        if "a380" in combined or icao_desig == "A388":
            return "fbw_a380"
        return "fbw_a320"

    # 7. PMDG 737 / 777
    if "pmdg" in combined:
        if "736" in combined or "737-600" in combined or icao_desig == "B736":
            return "pmdg_736"
        if "737-700" in combined or "pmdg-aircraft-737" in combined or icao_desig == "B737":
            return "pmdg_737"
        if "739" in combined or "737-900" in combined or icao_desig == "B739":
            return "pmdg_739"
        if "738" in combined or "737-800" in combined or icao_desig == "B738":
            return "pmdg_738"
        if "77w" in combined or "777-300" in combined or icao_desig == "B77W":
            return "pmdg_77w"
        if "772" in combined or "777-200" in combined or "777f" in combined or icao_desig in ("B772", "B77L"):
            return "pmdg_772"

    # 8. Headwind A339X
    if "headwind" in combined or "a339" in combined or icao_desig == "A339":
        return "headwind_a339"

    # 9. Aerosoft CRJ
    if "aerosoft-crj" in combined or "/crj" in combined or icao_desig in ("CRJ5", "CRJ7", "CRJ9", "CRJX"):
        return "aerosoft_crj"

    # 10. ATR 42 / 72
    if "atr" in combined or icao_desig in ("AT45", "AT46", "AT75", "AT76"):
        return "asobo_atr72"

    # 11. FSS E-Jets
    if "ejets" in combined or icao_desig in ("E170", "E75L", "E75S", "E190", "E195"):
        return "fss_ejets"

    # 12. Just Flight BAe 146 / F28
    if "bae146" in combined or "bae-146" in combined or "avro" in combined or icao_desig in ("B461", "B462", "B463", "RJ70", "RJ85", "RJ1H"):
        return "jf_bae146"
    if "f28" in combined or icao_desig == "F28":
        return "jf_f28"

    # 13. TFDi MD-11 & Maddog MD-82
    if "md11" in combined or "md-11" in combined or icao_desig == "MD11":
        return "tfdi_md11"
    if "maddog" in combined or "md82" in combined or "md-8" in combined or icao_desig in ("MD82", "MD83", "MD88"):
        return "maddog_md82"

    # 14. 787 / 747 / 737 MAX / CJ4
    if "787" in combined or icao_desig in ("B788", "B789", "B78X"):
        return "horizon_789"
    if "747" in combined or icao_desig == "B748":
        return "salty_748"
    if "737max" in combined or "b38m" in combined or icao_desig == "B38M":
        return "ifly_b38m"
    if "cj4" in combined or "longitude" in combined or icao_desig in ("C25C", "C700"):
        return "wt_cj4"

    return None


def _is_factory_house_livery(livery_folder: str, display_name: str, variation: str) -> bool:
    """Detects manufacturer default/house/white unpainted liveries so they don't count as airline liveries."""
    low_f = livery_folder.lower()
    low_n = display_name.lower()
    low_v = variation.lower()
    if low_f in ("white", "a359_ini", "a359_white", "a35k_ini", "a35k_white", "a_bcs3_syn_house"):
        return True
    if low_f.startswith("fnx_319_fenix") or low_f.startswith("fnx_320_fenix") or low_f.startswith("fnx_321_fenix"):
        return True
    if low_v in ("standard", "two class", "single class", "house", "white") or "no cabin" in low_v:
        return True
    if "fenix" in low_n and ("standard" in low_n or "house" in low_n):
        return True
    if "inibuilds" in low_n and ("house" in low_n or "white" in low_n):
        return True
    return False


def _extract_registration(cfg_fields: dict, display_name: str, folder_name: str) -> str:
    atc_id = (cfg_fields.get("atc_id") or "").strip().strip('"').strip("'")
    atc_id = re.sub(r"^[\[\(\s]+|[\]\)\s]+$", "", atc_id)
    if (
        atc_id
        and atc_id.upper() not in ("", "G-FENX", "G-FBIG", "N000AA", "ASXGS")
        and not re.search(r"\[\s*credit\s*:", atc_id, re.IGNORECASE)
        and is_valid_aircraft_registration(atc_id, allow_unhyphenated_icao=True)
    ):
        return format_canonical_registration(atc_id)
    # Look for registration pattern like F-HEPI, OO-SNL, HB-IOO, PH-YHA, A6-EXA, N509AY in display_name or folder_name
    # Always strip bracketed metadata like '[credit: Rodeo314]' first so author tags never match!
    for source in (display_name, folder_name):
        cleaned_src = re.sub(r"\[[^\]]*\]", " ", str(source or ""))
        for m in re.finditer(
            r"\b([A-Z0-9]{1,2}-[A-Z]{3,5}|[A-Z]{1,2}-[A-Z0-9]{3,5}|N[1-9][0-9]{0,4}[A-Z]{0,2}|JA[0-9]{2,4}[A-Z0-9]{0,2}|HL[0-9]{4}|UK[0-9]{5})\b",
            cleaned_src.upper(),
        ):
            cand = m.group(1)
            if not cand.startswith(("A3", "B7", "MD-", "CRJ", "ATR")) and is_valid_aircraft_registration(
                cand, allow_unhyphenated_icao=False
            ):
                return format_canonical_registration(cand)
    return ""


def _extract_selcal(cfg_fields: dict, display_name: str = "") -> str:
    """Extracts 4-letter ICAO SELCAL code (e.g. 'ABCD' from 'AB-CD') if present in livery/aircraft cfg."""
    candidates = []
    for k, v in cfg_fields.items():
        kl = str(k or "").lower()
        if "selcal" in kl and v:
            candidates.append(str(v))
    if display_name and "selcal" in display_name.lower():
        candidates.append(display_name)
    for raw in candidates:
        cleaned = str(raw).strip().strip('"').strip("'").upper()
        # Handle Fenix dynamic parameter tuples like "fnx_selcal_code, 'AB-CD'" or plain "AB-CD" / "ABCD"
        m = re.search(r"\b([A-HJ-MP-S]{2})-?([A-HJ-MP-S]{2})\b", cleaned)
        if m:
            code = f"{m.group(1)}{m.group(2)}"
            # Standard SELCAL pairs are distinct letters in alphabetical order within each pair
            if code not in ("NONE", "NULL", "TEST", "AUTO", "CFMS", "LEAP"):
                return code
    return ""


def _extract_livery_variant_tags(
    cfg_fields: dict, display_name: str = "", folder_name: str = "", rel_path: str = ""
) -> tuple[str, str]:
    """
    Extracts (engine_variant, wingtip_variant) from MSFS 2020/2024 livery metadata.
    Example: Fenix livery.cfg `required_tags = "A320,CFM,SL"` -> ('CFM', 'SL').
    """
    req_tags = str(cfg_fields.get("required_tags") or "").upper()
    tag_tokens = {t.strip().strip('"').strip("'") for t in re.split(r"[,;/|\s]+", req_tags) if t.strip()}

    combined = " ".join([
        req_tags,
        str(cfg_fields.get("ui_type") or ""),
        str(cfg_fields.get("atc_model") or ""),
        str(cfg_fields.get("variation_base_container") or ""),
        str(display_name or ""),
        str(folder_name or ""),
        str(rel_path or ""),
    ]).upper()

    engine_variant = ""
    if "IAE" in tag_tokens or re.search(r"(?<![A-Z])(IAE|V2500|V252|V253)(?![A-Z])", combined):
        engine_variant = "IAE"
    elif "CFM" in tag_tokens or re.search(r"(?<![A-Z])(CFM|CFM56)(?![A-Z])", combined):
        engine_variant = "CFM"
    elif "LEAP" in tag_tokens or re.search(r"(?<![A-Z])(LEAP|A20N|A21N|251N|252N|253N)(?![A-Z0-9])", combined):
        engine_variant = "LEAP"
    elif "PW" in tag_tokens or re.search(r"(?<![A-Z])(PW|PW11|PW40|PRATT|271N|272N)(?![A-Z])", combined):
        engine_variant = "PW"
    elif "RR" in tag_tokens or re.search(r"(?<![A-Z])(RR|TRENT)(?![A-Z])", combined):
        engine_variant = "RR"
    elif "GE" in tag_tokens or re.search(r"(?<![A-Z])(GE|GE90|GENX|CF6)(?![A-Z])", combined):
        engine_variant = "GE"

    wingtip_variant = ""
    if "SL" in tag_tokens or re.search(r"(?<![A-Z])(SL|SHARKLET|SHARKLETS)(?![A-Z])", combined):
        wingtip_variant = "SL"
    elif "WT" in tag_tokens or "WF" in tag_tokens or re.search(r"(?<![A-Z])(WT|WF|FENCE)(?![A-Z])", combined):
        wingtip_variant = "WT"

    return engine_variant, wingtip_variant


# ==============================================================================
# 3B. OFFICIAL SIMBRIEF AIRFRAME PRESETS (VERIFIED FROM SIMBRIEF AIRFRAMES API)
# ==============================================================================
OFFICIAL_SIMBRIEF_AIRFRAME_PRESETS: dict[str, list[dict]] = {
    "fenix_a319": [
        {"id": "80_1722530034323", "label": "Fenix CFM (A319)", "basetype": "A319", "engine": "CFM", "wingtip": "WT"},
        {"id": "80_1738576840218", "label": "Fenix CFM [SL] (A319)", "basetype": "A319", "engine": "CFM", "wingtip": "SL"},
        {"id": "80_1722530055241", "label": "Fenix IAE (A319)", "basetype": "A319", "engine": "IAE", "wingtip": "WT"},
        {"id": "80_1738576986208", "label": "Fenix IAE [SL] (A319)", "basetype": "A319", "engine": "IAE", "wingtip": "SL"},
    ],
    "fenix_a320": [
        {"id": "80_1709125568637", "label": "Fenix CFM (A320)", "basetype": "A320", "engine": "CFM", "wingtip": "WT"},
        {"id": "80_1730058463659", "label": "Fenix CFM [SL] (A320)", "basetype": "A320", "engine": "CFM", "wingtip": "SL"},
        {"id": "80_1707996202186", "label": "Fenix IAE (A320)", "basetype": "A320", "engine": "IAE", "wingtip": "WT"},
        {"id": "80_1730058455324", "label": "Fenix IAE [SL] (A320)", "basetype": "A320", "engine": "IAE", "wingtip": "SL"},
    ],
    "fenix_a321": [
        {"id": "80_1722529640343", "label": "Fenix CFM (A321)", "basetype": "A321", "engine": "CFM", "wingtip": "WT"},
        {"id": "80_1730059308794", "label": "Fenix CFM [SL] (A321)", "basetype": "A321", "engine": "CFM", "wingtip": "SL"},
        {"id": "80_1722529734976", "label": "Fenix IAE (A321)", "basetype": "A321", "engine": "IAE", "wingtip": "WT"},
        {"id": "80_1730058652195", "label": "Fenix IAE [SL] (A321)", "basetype": "A321", "engine": "IAE", "wingtip": "SL"},
    ],
    "fsl_a320": [
        {"id": "A320", "label": "FSLabs A320 CFM / IAE", "basetype": "A320", "engine": "CFM", "wingtip": "WT"},
    ],
    "fsl_a321": [
        {"id": "2851_1750291932972", "label": "FSLabs A321 CFM", "basetype": "A321", "engine": "CFM", "wingtip": "WT"},
        {"id": "2851_1750291983114", "label": "FSLabs A321 CFM [SL]", "basetype": "A321", "engine": "CFM", "wingtip": "SL"},
        {"id": "2851_1750291782559", "label": "FSLabs A321 IAE", "basetype": "A321", "engine": "IAE", "wingtip": "WT"},
        {"id": "2851_1750291646993", "label": "FSLabs A321 IAE [SL]", "basetype": "A321", "engine": "IAE", "wingtip": "SL"},
        {"id": "2851_1750290541399", "label": "FSLabs A321NX LEAP [SL]", "basetype": "A21N", "engine": "LEAP", "wingtip": "SL"},
        {"id": "2851_1750290866415", "label": "FSLabs A321NX LR (3 ACT)", "basetype": "A21N", "engine": "LEAP", "wingtip": "SL"},
        {"id": "2851_1750293323576", "label": "FSLabs A321NX PW1133G [SL]", "basetype": "A21N", "engine": "PW", "wingtip": "SL"},
    ],
    "inibuilds_a359": [
        {"id": "347385_1734345124322", "label": "iniBuilds A350-900", "basetype": "A359", "engine": "RR", "wingtip": ""},
        {"id": "347385_1749476755253", "label": "iniBuilds A350-900ULR", "basetype": "A359", "engine": "RR", "wingtip": ""},
    ],
    "inibuilds_a35k": [
        {"id": "347385_1734345584724", "label": "iniBuilds A350-1000", "basetype": "A35K", "engine": "RR", "wingtip": ""},
    ],
    "synaptic_a220": [
        {"id": "347385_1783098201479", "label": "Synaptic A220-300 (BCS3)", "basetype": "BCS3", "engine": "PW", "wingtip": ""},
    ],
    "inibuilds_a306": [
        {"id": "347385_1702657155316", "label": "iniBuilds A300-600R GE", "basetype": "A306", "engine": "GE", "wingtip": ""},
        {"id": "347385_1711546435461", "label": "iniBuilds A300-600R PW", "basetype": "A306", "engine": "PW", "wingtip": ""},
    ],
    "inibuilds_a310": [
        {"id": "A310", "label": "iniBuilds A310-300", "basetype": "A310", "engine": "GE", "wingtip": ""},
    ],
    "inibuilds_a320neo": [
        {"id": "347385_1701976694015", "label": "iniBuilds A320neo V2 [SL]", "basetype": "A20N", "engine": "LEAP", "wingtip": "SL"},
    ],
    "inibuilds_a321lr": [
        {"id": "347385_1706702257237", "label": "iniBuilds A321LR LEAP-1A [SL]", "basetype": "A21N", "engine": "LEAP", "wingtip": "SL"},
    ],
    "inibuilds_a330": [
        {"id": "347385_1731589289356", "label": "iniBuilds A330-300 GE", "basetype": "A333", "engine": "GE", "wingtip": ""},
        {"id": "347385_1685113731446", "label": "iniBuilds A330-300 RR", "basetype": "A333", "engine": "RR", "wingtip": ""},
        {"id": "347385_1685113571749", "label": "iniBuilds A330-200 GE", "basetype": "A332", "engine": "GE", "wingtip": ""},
        {"id": "347385_1685114003147", "label": "iniBuilds A330-200 RR", "basetype": "A332", "engine": "RR", "wingtip": ""},
    ],
    "fbw_a320": [
        {"id": "337364_1631550522735", "label": "FlyByWire A32NX [SL]", "basetype": "A20N", "engine": "LEAP", "wingtip": "SL"},
    ],
    "fbw_a380": [
        {"id": "572703_1747030762094", "label": "FlyByWire A380X", "basetype": "A388", "engine": "RR", "wingtip": ""},
    ],
    "pmdg_736": [
        {"id": "746599_1776107880103", "label": "PMDG 737-600 Single Class", "basetype": "B736", "engine": "CFM", "wingtip": ""},
        {"id": "746599_1776108256665", "label": "PMDG 737-600 Dual Class", "basetype": "B736", "engine": "CFM", "wingtip": ""},
    ],
    "pmdg_737": [
        {"id": "746599_1776104910153", "label": "PMDG 737-700 Single Class", "basetype": "B737", "engine": "CFM", "wingtip": ""},
        {"id": "746599_1776105415884", "label": "PMDG 737-700 Dual Class", "basetype": "B737", "engine": "CFM", "wingtip": ""},
    ],
    "pmdg_738": [
        {"id": "746599_1761165330356", "label": "PMDG 737-800 Single Class", "basetype": "B738", "engine": "CFM", "wingtip": ""},
        {"id": "746599_1761165451022", "label": "PMDG 737-800 Dual Class", "basetype": "B738", "engine": "CFM", "wingtip": ""},
        {"id": "746599_1761163464850", "label": "PMDG 737-800 High Density", "basetype": "B738", "engine": "CFM", "wingtip": ""},
    ],
    "pmdg_739": [
        {"id": "746599_1768335405681", "label": "PMDG 737-900ER Single Class", "basetype": "B739", "engine": "CFM", "wingtip": ""},
        {"id": "746599_1768334576522", "label": "PMDG 737-900ER Dual Class", "basetype": "B739", "engine": "CFM", "wingtip": ""},
    ],
    "pmdg_772": [
        {"id": "746599_1746124710590", "label": "PMDG 777-200ER GE90-94B", "basetype": "B772", "engine": "GE", "wingtip": ""},
        {"id": "746599_1746124786757", "label": "PMDG 777-200ER PW4092", "basetype": "B772", "engine": "PW", "wingtip": ""},
        {"id": "746599_1746124811511", "label": "PMDG 777-200ER Trent 892", "basetype": "B772", "engine": "RR", "wingtip": ""},
        {"id": "746599_1746819859336", "label": "PMDG 777F Freighter", "basetype": "B77F", "engine": "GE", "wingtip": ""},
    ],
    "pmdg_77w": [
        {"id": "746599_1746818579488", "label": "PMDG 777-300ER", "basetype": "B77W", "engine": "GE", "wingtip": ""},
    ],
    "headwind_a339": [
        {"id": "352855_1683790837790", "label": "Headwind A339X", "basetype": "A339", "engine": "RR", "wingtip": ""},
    ],
    "horizon_789": [
        {"id": "444203_1731579644533", "label": "Horizon 787-9 GEnx-1B", "basetype": "B789", "engine": "GE", "wingtip": ""},
        {"id": "444203_1731579635949", "label": "Horizon 787-9 Trent 1000", "basetype": "B789", "engine": "RR", "wingtip": ""},
    ],
    "salty_748": [
        {"id": "B748", "label": "Salty / Working Title 747-8i", "basetype": "B748", "engine": "GE", "wingtip": ""},
    ],
    "fss_ejets": [
        {"id": "E190", "label": "FSS E-Jets E190", "basetype": "E190", "engine": "GE", "wingtip": ""},
        {"id": "E175", "label": "FSS E-Jets E175", "basetype": "E75L", "engine": "GE", "wingtip": ""},
        {"id": "E195", "label": "FSS E-Jets E195", "basetype": "E195", "engine": "GE", "wingtip": ""},
    ],
    "aerosoft_crj": [
        {"id": "349674_1664065949974", "label": "Aerosoft CRJ-900", "basetype": "CRJ9", "engine": "GE", "wingtip": ""},
        {"id": "349674_1664064088827", "label": "Aerosoft CRJ-700", "basetype": "CRJ7", "engine": "GE", "wingtip": ""},
        {"id": "349674_1664067511837", "label": "Aerosoft CRJ-1000", "basetype": "CRJX", "engine": "GE", "wingtip": ""},
    ],
    "asobo_atr72": [
        {"id": "349674_1682504211078", "label": "Microsoft ATR 72-600", "basetype": "AT76", "engine": "PW", "wingtip": ""},
        {"id": "349674_1682505597349", "label": "Microsoft ATR 42-600", "basetype": "AT46", "engine": "PW", "wingtip": ""},
    ],
    "jf_bae146": [
        {"id": "3_1716156812814", "label": "Just Flight BAe 146-300", "basetype": "B463", "engine": "", "wingtip": ""},
        {"id": "624280_1720180848486", "label": "Just Flight Avro RJ100", "basetype": "RJ1H", "engine": "", "wingtip": ""},
        {"id": "624280_1720180363822", "label": "Just Flight Avro RJ85", "basetype": "RJ85", "engine": "", "wingtip": ""},
    ],
    "jf_f28": [
        {"id": "624280_1683743102001", "label": "Just Flight Fokker F28 Mk.4000", "basetype": "F28", "engine": "RR", "wingtip": ""},
    ],
    "tfdi_md11": [
        {"id": "81536_1694462896486", "label": "TFDi Design MD-11 GE", "basetype": "MD11", "engine": "GE", "wingtip": ""},
        {"id": "81536_1716573730074", "label": "TFDi Design MD-11 PW", "basetype": "MD11", "engine": "PW", "wingtip": ""},
    ],
    "maddog_md82": [
        {"id": "144968_1676966319407", "label": "Leonardo Maddog MD-82", "basetype": "MD82", "engine": "PW", "wingtip": ""},
    ],
    "ifly_b38m": [
        {"id": "3689_1764487256314", "label": "iFly 737 MAX 8 (178 Seats)", "basetype": "B38M", "engine": "LEAP", "wingtip": ""},
        {"id": "3689_1764487349143", "label": "iFly 737 MAX 8 (189 Seats)", "basetype": "B38M", "engine": "LEAP", "wingtip": ""},
    ],
    "asobo_b38m": [
        {"id": "B38M", "label": "Asobo Boeing 737 MAX 8", "basetype": "B38M", "engine": "LEAP", "wingtip": ""},
    ],
    "inibuilds_a220_msfs": [
        {"id": "BCS3", "label": "Asobo / iniBuilds Airbus A220-300", "basetype": "BCS3", "engine": "PW", "wingtip": ""},
        {"id": "BCS1", "label": "Asobo / iniBuilds Airbus A220-100", "basetype": "BCS1", "engine": "PW", "wingtip": ""},
    ],
}


_OFFICIAL_PRESET_ID_SET: set[str] = {
    p["id"]
    for plist in OFFICIAL_SIMBRIEF_AIRFRAME_PRESETS.values()
    for p in plist
    if p.get("id") and "_" in p["id"]
}

# Authoritative mapping of known SimBrief preset IDs -> exact ICAO basetype (including Fenix ACT & FSLabs/LVFR public variants)
_OFFICIAL_PRESET_BASETYPE_BY_ID: dict[str, str] = {
    **{
        p["id"]: str(p.get("basetype") or "").strip().upper()
        for plist in OFFICIAL_SIMBRIEF_AIRFRAME_PRESETS.values()
        for p in plist
        if p.get("id") and "_" in p["id"] and p.get("basetype")
    },
    # Fenix A321 ACT official SimBrief presets (author 80)
    "80_1730058526391": "A321",
    "80_1730058602642": "A321",
    "80_1730058743243": "A321",
    "80_1730058769925": "A321",
    "80_1730058817608": "A321",
    "80_1730059159445": "A321",
    "80_1730059202090": "A321",
    "80_1730059217412": "A321",
    # FSLabs A321 CEO ACT official SimBrief presets (author 2851)
    "2851_1750291497084": "A321",
    "2851_1750291537302": "A321",
    "2851_1750291601695": "A321",
    "2851_1750291624879": "A321",
    "2851_1750292271630": "A321",
    "2851_1750292386034": "A321",
    "2851_1750292465869": "A321",
    "2851_1750292528364": "A321",
    # LatinVFR official SimBrief presets (author 129100)
    "129100_1749416807301": "A319",
    "129100_1740749042728": "A321",
}

# Known third-party addon studio SimBrief user IDs whose public presets must NEVER be treated as personal Saved Airframes
_KNOWN_PUBLIC_PRESET_AUTHOR_IDS: set[str] = {
    "3", "80", "2851", "3689", "81536", "129100", "144968",
    "337364", "347385", "349674", "352855", "444203", "572703", "624280", "746599",
}

_COMPATIBLE_BASETYPE_MAP: dict[str, set[str]] = {
    "A319": {"A319", "A19N"},
    "A320": {"A320", "A20N"},
    "A20N": {"A20N", "A320"},
    "A321": {"A321", "A21N"},
    "A21N": {"A21N", "A321"},
    "BCS3": {"BCS3", "BCS1"},
    "A333": {"A333", "A332", "A339", "A338"},
    "A359": {"A359", "A35K"},
    "A35K": {"A35K", "A359"},
    "B736": {"B736"},
    "B737": {"B737"},
    "B738": {"B738", "B38M"},
    "B38M": {"B38M", "B738"},
    "B739": {"B739", "B39M"},
    "B772": {"B772", "B77L", "B77F"},
    "B77W": {"B77W"},
    "B789": {"B789", "B788", "B78X"},
    "CRJ9": {"CRJ9", "CRJ7", "CRJX"},
    "AT76": {"AT76", "AT75", "AT46"},
    "E190": {"E190", "E195", "E170", "E75L", "E75S"},
    "B463": {"B463", "B462", "B461", "RJ1H", "RJ85", "RJ70"},
}


_BOGUS_REGISTRATION_WORDS: set[str] = {
    "CREDIT", "CUSTOM", "SAVED", "DEFAULT", "SELECT", "NONE", "GENERIC", "UNKNOWN",
    "AIRBUS", "BOEING", "FENIX", "TOLISS", "XPLANE", "PMDG", "FSLABS", "INIBUILDS",
    "FLYBYWIRE", "SYNAPTIC", "HEADWIND", "HORIZON", "AEROSOFT", "LEONARDO", "MADDOG",
    "SHARKLET", "SHARKLETS", "WINGTIP", "FENCE", "MODERN", "CLASSIC", "STANDARD",
    "SINGLE", "CABIN", "CARGO", "FREIGHT", "FREIGHTER", "FLEET", "LIVERY", "AIRFRAME",
    "CFM56", "V2500", "V2527", "V2533", "LEAP1A", "LEAP1B", "PW1100", "TRENT", "GE90",
    "SERIES", "SPIRIT", "SPECIAL", "PRIVATE", "SUPER", "PRIME", "SPAIN", "SWISS",
    "FRENCH", "FRANCE", "GERMAN", "GLOBAL", "PRESET", "AUTHOR", "SHARED", "OPTION", "OPTIONS",
    "NORMAL", "MEDIUM", "WEIGHT", "EUROPE", "SYSTEM", "GROUP", "GREAT", "GREEN", "GLASS", "GLIDE", "GUARD",
}

_TWO_CHAR_ITU_PREFIXES = (
    "OO|HB|OE|PH|EC|EI|CS|SE|LN|OY|OH|SP|OK|HA|YR|LZ|SX|TC|SU|CN|"
    "VH|ZK|VT|PK|A6|A7|9V|9M|HS|VN|XA|XB|XC|PR|PT|PP|LV|CC|TS|ET|4X|JY|OD|ZS|RP|HK|HZ|3B|5N|5Y|7T|9H|YL|ES|LY"
)


def normalize_registration(raw_reg: str) -> str:
    """
    Normalizes an aircraft tail registration for exact cross-matching by stripping
    hyphens, spaces, and punctuation (e.g. 'F-GKXS' -> 'FGKXS', 'F-HEPI' -> 'FHEPI').
    """
    return re.sub(r"[^A-Z0-9]", "", str(raw_reg or "").upper())


def is_valid_aircraft_registration(raw_reg: str, allow_unhyphenated_icao: bool = True) -> bool:
    """
    Validates that `raw_reg` is a genuine civil aircraft registration (e.g. 'F-HEPC',
    'HB-IOO', 'OO-SNL', 'N106NN', 'JA896A') and NEVER a bracketed author credit or word
    like 'CREDIT' from '[credit: Rodeo314]'.
    """
    s = str(raw_reg or "").strip().upper()
    if not s or len(s) < 4 or len(s) > 10:
        return False
    norm = normalize_registration(s)
    if len(norm) < 4 or len(norm) > 8 or norm in _BOGUS_REGISTRATION_WORDS:
        return False
    if norm.isalpha() and norm in _BOGUS_REGISTRATION_WORDS:
        return False

    # 1. Explicit hyphenated ITU civil registrations (e.g. F-HEPC, HB-IOO, OO-SNL, A6-EXA, B-18901, RP-C3201)
    if "-" in s:
        if re.match(r"^(?:[FGDBCI]-[A-Z]{4}|B-[0-9]{4,5}|B-[A-Z0-9]{3,4}|M-[A-Z]{4}|I-[A-Z]{4})$", s):
            return True
        if re.match(r"^(?:[A-Z]{2}|[0-9][A-Z]|[A-Z][0-9])-[A-Z0-9]{2,5}$", s):
            prefix, suffix = s.split("-", 1)
            if prefix in ("CF", "IA", "PW", "GE", "RR", "SL", "WT", "WF", "AC", "FL"):
                return False
            # Reject aircraft model numbers misparsed as registrations (e.g. 'AN-148', 'MD-11', 'MD-82', 'DC-10', 'IL-76', 'TU-154')
            if prefix in ("AN", "TU", "IL", "MD", "DC", "CR", "ER", "AT", "DH", "RJ") and suffix.isdigit():
                return False
            return True
        return False

    # 2. Standard unhyphenated national formats (US N-numbers, Japan JA, Korea HL)
    if re.match(r"^N[1-9][0-9]{0,4}[A-Z]{0,2}$", s):
        return True
    if re.match(r"^(?:JA[0-9]{2,4}[A-Z0-9]{0,2}|HL[0-9]{4}|UK[0-9]{5})$", s):
        return True

    # 3. Unhyphenated MSFS atc_id values for known civil prefixes (strictly constrained to avoid English words!)
    if allow_unhyphenated_icao:
        if re.match(r"^F[BCFGHO][A-Z]{3}$", s):  # French civil: F-Bxxx, F-Cxxx, F-Fxxx, F-Gxxx, F-Hxxx, F-Oxxx
            return True
        if re.match(r"^D[ABCEIHK][A-Z]{3}$", s):  # German civil: D-Axxx .. D-Ixxx
            return True
        if re.match(r"^C[FGI][A-Z]{3}$", s):  # Canadian civil: C-Fxxx, C-Gxxx, C-Ixxx (rejects CREDIT!)
            return True
        if re.match(r"^G[A-Z]{4}$", s) and s not in ("GROUP", "GREAT", "GREEN", "GLASS", "GLIDE", "GUARD"):
            return True
        if re.match(rf"^(?:{_TWO_CHAR_ITU_PREFIXES})[A-Z0-9]{{3,4}}$", s):
            return True

    return False


def format_canonical_registration(raw_reg: str) -> str:
    """
    Formats valid aircraft registrations cleanly with standard ITU hyphenation so
    'FHEPI' and 'F-HEPI' both normalize & display as 'F-HEPI' (while keeping US 'N106NN',
    'JA896A', 'HL7764' unhyphenated).
    """
    s = str(raw_reg or "").strip().upper()
    s = re.sub(r"\s*-\s*", "-", s)
    if not s:
        return ""
    if "-" in s:
        return s
    # Keep US / Japan / Korea unhyphenated
    if re.match(r"^(?:N[1-9][0-9]{0,4}[A-Z]{0,2}|JA[0-9]{2,4}[A-Z0-9]{0,2}|HL[0-9]{4}|UK[0-9]{5})$", s):
        return s
    # 1-letter + 4-char civil prefixes
    m1 = re.match(r"^(F[BCFGHO][A-Z]{3}|D[ABCEIHK][A-Z]{3}|C[FGI][A-Z]{3}|G[A-Z]{4}|I[A-Z]{4}|B[0-9]{4,5})$", s)
    if m1 and s not in _BOGUS_REGISTRATION_WORDS:
        return f"{s[0]}-{s[1:]}"
    # 2-char ITU prefixes + 3..4 chars
    m2 = re.match(rf"^({_TWO_CHAR_ITU_PREFIXES})([A-Z0-9]{{3,4}})$", s)
    if m2 and s not in _BOGUS_REGISTRATION_WORDS:
        return f"{m2.group(1)}-{m2.group(2)}"
    return s


def _infer_basetype_from_airframe_label(label: str) -> str:
    """Infers unambiguous ICAO base_type from SimBrief airframe label / engine strings when missing or generic."""
    up = str(label or "").upper()
    if not up:
        return ""
    # 1. Explicit full series / model sub-variant patterns first (more specific than family tokens like A320/A350/A380)
    if re.search(r"\bAN[-\s]?148\b", up):
        return "A148"
    if re.search(r"\bA320[-\s]?2[57]\dN\b|\bA320\s*NEO\b|\bA32NX\b|\bLEAP[-\s]?1A\b", up):
        return "A20N"
    if re.search(r"\bA321[-\s]?2[57]\dN[X]?\b|\bA321\s*NEO\b|\bA321\s*(?:LR|XLR)\b", up):
        return "A21N"
    if re.search(r"\bA319[-\s]?1[57]\dN\b|\bA319\s*NEO\b", up):
        return "A19N"
    if re.search(r"\bA350[-\s]?1000\b", up):
        return "A35K"
    if re.search(r"\bA350[-\s]?900\b", up):
        return "A359"
    if re.search(r"\bA380[-\s]?800\b", up):
        return "A388"
    if re.search(r"\bA330[-\s]?900\b|\bA339X\b", up):
        return "A339"
    if re.search(r"\bA330[-\s]?800\b", up):
        return "A338"
    if re.search(r"\bA330[-\s]?300\b", up):
        return "A333"
    if re.search(r"\bA330[-\s]?200\b", up):
        return "A332"
    if re.search(r"\bA220[-\s]?300\b", up):
        return "BCS3"
    if re.search(r"\bA220[-\s]?100\b", up):
        return "BCS1"
    # 2. Explicit ICAO type token
    for tok in re.split(r"[^A-Z0-9]+", up):
        if tok in (
            "A318", "A319", "A19N", "A320", "A20N", "A321", "A21N", "BCS1", "BCS3",
            "A306", "A310", "A332", "A333", "A338", "A339", "A343", "A346", "A359", "A35K", "A388",
            "B736", "B737", "B738", "B739", "B38M", "B39M", "B744", "B748", "B752", "B763",
            "B772", "B77L", "B77W", "B77F", "B788", "B789", "B78X",
            "CRJ7", "CRJ9", "CRJX", "AT46", "AT76", "E170", "E75L", "E75S", "E190", "E195",
            "B463", "RJ85", "RJ1H", "F28", "MD11", "MD82", "A148",
        ):
            return tok
    # 3. Unambiguous engine sub-variants used by SimBrief
    if "V2533" in up or "V2530" in up or "CFM56-5B3" in up or "CFM56-5B1" in up or "CFM56-5B2" in up:
        return "A321"
    if "V2527" in up or "CFM56-5B4" in up or "CFM56-5A1" in up or "CFM56-5A3" in up:
        return "A320"
    if "V2522" in up or "V2524" in up or "CFM56-5B5" in up or "CFM56-5B6" in up or "CFM56-5B7" in up:
        return "A319"
    if "XWB-97" in up:
        return "A35K"
    if "XWB-84" in up:
        return "A359"
    return ""


def _build_hangar_reg_lookup_from_cache() -> dict[str, dict]:
    """Maps normalized installed livery registrations -> {'icao_type': ..., 'airline_icao': ..., 'reg': ...}."""
    lookup: dict[str, dict] = {}
    if not os.path.isfile(HANGAR_CACHE_JSON_PATH):
        return lookup
    ac_icao_by_id = {c["id"]: c.get("icao_type", "") for c in BASE_AIRCRAFT_CATALOG}
    try:
        with open(HANGAR_CACHE_JSON_PATH, "r", encoding="utf-8") as f:
            raw = json.load(f)
        liv_map = (raw.get("liveries_by_aircraft") or {}) if isinstance(raw, dict) else {}
        for ac_id, livs in liv_map.items():
            ic_type = ac_icao_by_id.get(ac_id, "")
            for lv in (livs or []):
                if not isinstance(lv, dict):
                    continue
                nr = normalize_registration(lv.get("registration") or "")
                if len(nr) >= 4 and nr not in lookup:
                    lookup[nr] = {
                        "icao_type": ic_type,
                        "airline_icao": str(lv.get("airline_icao") or "").strip().upper(),
                        "reg": format_canonical_registration(lv.get("registration") or ""),
                    }
    except Exception:
        pass
    return lookup


def make_livery_tail_key(ac_id: str, airline_icao: str, registration: str = "", title: str = "") -> str:
    """Builds a deterministic unique key for an individual installed livery / registration."""
    norm_r = normalize_registration(registration)
    if norm_r:
        token = norm_r
    else:
        token = re.sub(r"[^A-Z0-9]+", "_", str(title or "").upper()).strip("_")[:36] or "DEFAULT"
    return f"{ac_id}:{str(airline_icao or '').strip().upper()}:{token}"


def _infer_airline_icao_from_airframe_label(label: str) -> str:
    """Infers 3-letter Airline ICAO from a user's SimBrief Saved Airframe name/comment (e.g. 'AFR - Fenix A320' or 'Air France CFM')."""
    cleaned = re.sub(r"\[[^\]]*\]", " ", str(label or "")).strip()
    if not cleaned:
        return ""
    # 1. Check standalone 3-letter airline ICAO tokens in AIRLINE_KNOWLEDGE_BASE
    ignored_3char = {"CFM", "IAE", "NEO", "CEO", "MAX", "ULR", "VIP", "PAX", "SLX", "F28"}
    for tok in re.split(r"[^A-Z0-9]+", cleaned.upper()):
        if len(tok) == 3 and tok.isalpha() and tok not in ignored_3char and tok in AIRLINE_KNOWLEDGE_BASE:
            return tok
    # 2. Fallback to 2-Tier Airline Name / Alias matcher
    resolved = resolve_airline_2tier({"title": cleaned})
    if resolved and resolved.get("airline_icao"):
        return str(resolved["airline_icao"]).strip().upper()
    return ""


def _sanitize_saved_airframe_record(item: dict, reg_lookup: dict[str, dict] | None = None) -> dict | None:
    """
    Validates & normalizes a single SimBrief Saved Airframe dict.
    Strictly rejects community/addon presets (`[credit: ...]`, `_OFFICIAL_PRESET_ID_SET`)
    and bogus registrations (`CREDIT`).
    """
    if not isinstance(item, dict):
        return None
    af_id = normalize_simbrief_airframe_id(
        item.get("airframe_id") or item.get("internal_id") or item.get("id") or ""
    )
    if not af_id or not re.match(r"^\d+_\d+$", af_id):
        return None
    if af_id in _OFFICIAL_PRESET_ID_SET or af_id in _OFFICIAL_PRESET_BASETYPE_BY_ID:
        return None
    author_prefix = af_id.split("_", 1)[0]
    if author_prefix in _KNOWN_PUBLIC_PRESET_AUTHOR_IDS:
        return None

    # Never import SimBrief community/author presets carrying '[credit: ...]' in any text field
    for txt_key in ("label", "airframe_name", "comments", "name", "engines", "description", "title"):
        val_txt = str(item.get(txt_key) or "")
        if val_txt and re.search(r"\[\s*credit\s*:", val_txt, re.IGNORECASE):
            return None

    raw_lbl = str(
        item.get("label")
        or item.get("airframe_name")
        or item.get("comments")
        or item.get("name")
        or item.get("engines")
        or ""
    ).strip()

    raw_reg = str(item.get("reg") or item.get("registration") or item.get("tail") or "").strip().upper()
    raw_reg = re.sub(r"^[\[\(\s]+|[\]\)\s]+$", "", raw_reg)
    if raw_reg and not is_valid_aircraft_registration(raw_reg, allow_unhyphenated_icao=True):
        raw_reg = ""

    # Reject SimBrief community airframe JSON objects carrying an explicit author 'credit' field and no personal tail
    author_credit = str(item.get("credit") or "").strip()
    if author_credit and not raw_reg:
        return None

    # If reg wasn't explicitly set, scan label (after stripping brackets) for a valid registration token
    if not raw_reg and raw_lbl:
        lbl_no_brackets = re.sub(r"\[[^\]]*\]", " ", raw_lbl).upper()
        # Pass 1: Prefer explicit hyphenated / US / JP / KR / UK tail tokens
        for m_reg in re.finditer(
            r"\b([A-Z0-9]{1,2}-[A-Z0-9]{2,5}|N[1-9][0-9]{0,4}[A-Z]{0,2}|JA[0-9]{2,4}[A-Z0-9]{0,2}|HL[0-9]{4}|UK[0-9]{5})\b",
            lbl_no_brackets,
        ):
            if is_valid_aircraft_registration(m_reg.group(1), allow_unhyphenated_icao=False):
                raw_reg = m_reg.group(1)
                break
        # Pass 2: Also support unhyphenated ITU civil tails (e.g. 'FHEPC', 'GEZUI') strictly validated
        if not raw_reg:
            for m_unhyp in re.finditer(r"\b([A-Z0-9]{5,7})\b", lbl_no_brackets):
                cand_tok = m_unhyp.group(1)
                if is_valid_aircraft_registration(cand_tok, allow_unhyphenated_icao=True):
                    raw_reg = cand_tok
                    break

    reg_disp = format_canonical_registration(raw_reg) if raw_reg else ""
    norm_r = normalize_registration(reg_disp)

    base_t = str(
        item.get("base_type")
        or item.get("basetype")
        or item.get("icao")
        or item.get("aircraft_icao")
        or ""
    ).strip().upper()
    base_t = re.sub(r"[^A-Z0-9]", "", base_t)[:4]

    selcal_v = re.sub(r"[^A-Z]", "", str(item.get("selcal") or "").upper())[:4]
    al_ic = re.sub(r"[^A-Z0-9]", "", str(item.get("airline_icao") or item.get("airline") or "").upper())[:3]

    # Reject studio/developer public presets lacking any personal tail registration
    if not norm_r and raw_lbl and re.match(
        r"^(?:Fenix\s+Simulations|FSLabs|LatinVFR|iniBuilds|PMDG|FlyByWire|Aerosoft|Just\s+Flight|Leonardo|TFDi|Horizon|Headwind|Black\s+Square|FSS)\s*\(",
        raw_lbl,
        re.IGNORECASE,
    ):
        return None

    # Enrich or correct base_type & airline_icao from unambiguous label model signature, Hangar registration match, or Airline KB
    inferred_bt = _infer_basetype_from_airframe_label(raw_lbl) if raw_lbl else ""
    if inferred_bt:
        # Override non-ICAO family placeholders ('A350', 'A380', 'A330', 'A220') or page-inherited mismatches (e.g. 'AN-148' or 'A320-251N' marked as 'A320')
        if (
            not base_t
            or base_t in ("A350", "A380", "A330", "A220", "B737")
            or (base_t == "A320" and inferred_bt in ("A20N", "A148", "A319", "A321", "A21N"))
            or (base_t == "A321" and inferred_bt in ("A21N", "A320", "A319"))
            or (base_t == "A319" and inferred_bt in ("A19N", "A320", "A321"))
        ):
            base_t = inferred_bt

    if reg_lookup and norm_r and norm_r in reg_lookup:
        h_info = reg_lookup[norm_r]
        if not base_t and h_info.get("icao_type"):
            base_t = h_info["icao_type"]
        if not al_ic and h_info.get("airline_icao"):
            al_ic = h_info["airline_icao"]

    clean_lbl = re.sub(r"\[\s*credit\s*:[^\]]*\]", "", raw_lbl, flags=re.IGNORECASE).strip(" -—")
    if not al_ic and clean_lbl:
        al_ic = _infer_airline_icao_from_airframe_label(clean_lbl)

    # Reject completely unidentifiable entries with neither valid registration nor base_type
    if not norm_r and not base_t:
        return None
    if reg_disp and clean_lbl and reg_disp not in clean_lbl.upper() and norm_r not in normalize_registration(clean_lbl):
        final_lbl = f"{reg_disp} — {clean_lbl}"
    elif clean_lbl:
        final_lbl = clean_lbl
    elif reg_disp and base_t:
        final_lbl = f"{reg_disp} ({base_t})"
    elif reg_disp:
        final_lbl = reg_disp
    else:
        final_lbl = f"{base_t} ({af_id})"

    return {
        "airframe_id": af_id,
        "base_type": base_t,
        "reg": reg_disp,
        "norm_reg": norm_r,
        "label": final_lbl,
        "selcal": selcal_v,
        "airline_icao": al_ic,
    }


def load_saved_simbrief_airframes() -> tuple[list[dict], str]:
    """
    Loads cached personal SimBrief Saved Airframes from disk (filtering out any community
    `[credit: ...]` or bogus `CREDIT` entries).
    Returns `(airframes_list, synced_at_str)`. Gracefully returns `([], "")` if none synced yet.
    """
    if not os.path.isfile(SAVED_SIMBRIEF_AIRFRAMES_PATH):
        return [], ""
    reg_lookup = _build_hangar_reg_lookup_from_cache()
    with _HANGAR_LOCK:
        try:
            with open(SAVED_SIMBRIEF_AIRFRAMES_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                raw_list = data.get("airframes") or []
                synced_at = str(data.get("synced_at") or "")
            elif isinstance(data, list):
                raw_list = data
                synced_at = ""
            else:
                return [], ""

            cleaned = []
            seen_ids = set()
            dirty = False
            for item in raw_list:
                san = _sanitize_saved_airframe_record(item, reg_lookup)
                if not san:
                    dirty = True
                    continue
                af_id = san["airframe_id"]
                if af_id in seen_ids:
                    dirty = True
                    continue
                seen_ids.add(af_id)
                if item.get("reg") != san["reg"] or item.get("base_type") != san["base_type"] or item.get("airline_icao") != san["airline_icao"]:
                    dirty = True
                cleaned.append(san)

            # Self-heal legacy polluted cache on disk if bogus entries were stripped
            if dirty:
                try:
                    tmp_p = SAVED_SIMBRIEF_AIRFRAMES_PATH + ".tmp"
                    with open(tmp_p, "w", encoding="utf-8") as wf:
                        json.dump({
                            "schema_version": 2,
                            "synced_at": synced_at,
                            "count": len(cleaned),
                            "airframes": cleaned,
                        }, wf, indent=2, ensure_ascii=False)
                    os.replace(tmp_p, SAVED_SIMBRIEF_AIRFRAMES_PATH)
                except Exception:
                    pass

            return cleaned, synced_at
        except Exception:
            return [], ""


def save_synced_simbrief_airframes(raw_items: list, merge: bool = True) -> dict:
    """
    Validates, deduplicates, and persists personal SimBrief Saved Airframes extracted from the
    user's authenticated SimBrief session. Strictly rejects `[credit: ...]` community presets
    and invalid registrations.
    """
    reg_lookup = _build_hangar_reg_lookup_from_cache()
    existing, prev_synced_at = load_saved_simbrief_airframes()
    by_id: dict[str, dict] = {}
    if merge:
        for ex in existing:
            by_id[ex["airframe_id"]] = ex

    added_or_updated = 0
    if isinstance(raw_items, list):
        for item in raw_items:
            san = _sanitize_saved_airframe_record(item, reg_lookup)
            if not san:
                continue
            af_id = san["airframe_id"]
            prev = by_id.get(af_id)
            if prev:
                merged_entry = {
                    "airframe_id": af_id,
                    "base_type": san["base_type"] or prev.get("base_type", ""),
                    "reg": san["reg"] or prev.get("reg", ""),
                    "norm_reg": san["norm_reg"] or prev.get("norm_reg", ""),
                    "label": san["label"] if (san["label"] and san["label"] != af_id) else prev.get("label", san["label"]),
                    "selcal": san["selcal"] or prev.get("selcal", ""),
                    "airline_icao": san["airline_icao"] or prev.get("airline_icao", ""),
                }
            else:
                merged_entry = san
            by_id[af_id] = merged_entry
            added_or_updated += 1

    final_list = sorted(
        by_id.values(),
        key=lambda x: (x.get("base_type") or "ZZZZ", x.get("reg") or "ZZZZ", x.get("airframe_id") or ""),
    )
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S") if (added_or_updated > 0 or not prev_synced_at) else prev_synced_at

    if added_or_updated > 0 or not os.path.isfile(SAVED_SIMBRIEF_AIRFRAMES_PATH):
        payload = {
            "schema_version": 2,
            "synced_at": now_str,
            "count": len(final_list),
            "airframes": final_list,
        }
        with _HANGAR_LOCK:
            tmp_p = SAVED_SIMBRIEF_AIRFRAMES_PATH + ".tmp"
            try:
                with open(tmp_p, "w", encoding="utf-8") as f:
                    json.dump(payload, f, indent=2, ensure_ascii=False)
                os.replace(tmp_p, SAVED_SIMBRIEF_AIRFRAMES_PATH)
            except Exception:
                pass

    return {
        "status": "ok",
        "synced_count": len(final_list),
        "updated_in_pass": added_or_updated,
        "synced_at": now_str,
        "airframes": final_list,
    }


def get_saved_airframes_for_aircraft(icao_type: str, saved_airframes: list[dict] | None = None) -> list[dict]:
    """Returns synced SimBrief Saved Airframes strictly matching `icao_type` (`base_type`)."""
    if saved_airframes is None:
        saved_airframes, _ = load_saved_simbrief_airframes()
    if not saved_airframes:
        return []
    target = str(icao_type or "").strip().upper()
    if not target:
        return []
    return [
        sa for sa in saved_airframes
        if isinstance(sa, dict) and str(sa.get("base_type") or "").strip().upper() == target
    ]


def match_saved_simbrief_airframe(
    icao_type: str,
    registration: str,
    saved_airframes: list[dict] | None = None,
    airline_icao: str = "",
) -> dict | None:
    """
    Cross-matches an installed livery against the user's synced personal SimBrief Saved Airframes:
      - Priority 1: Exact normalized registration (`FHEPC` == `F-HEPC`) for `icao_type` (or unambiguous tail match).
      - Priority 2 (when `airline_icao` is passed): Same Aircraft `base_type` + Same `airline_icao`.
    """
    if saved_airframes is None:
        saved_airframes, _ = load_saved_simbrief_airframes()
    if not saved_airframes:
        return None

    base_icao = str(icao_type or "").strip().upper()
    norm_target = normalize_registration(registration)

    if base_icao and len(norm_target) >= 3:
        # 1A. Exact registration + strict exact base_type match (never match empty or cross-variant base_type!)
        for sa in saved_airframes:
            if sa.get("norm_reg") == norm_target and str(sa.get("base_type") or "").strip().upper() == base_icao:
                return sa

    # Priority 2: Same Aircraft Type + Same Airline ICAO
    al_target = str(airline_icao or "").strip().upper()
    if base_icao and len(al_target) == 3:
        for sa in saved_airframes:
            if (
                str(sa.get("base_type") or "").upper() == base_icao
                and str(sa.get("airline_icao") or "").upper() == al_target
            ):
                return sa

    return None


def normalize_simbrief_airframe_id(raw_val: str) -> str:
    """
    Normalizes a user-provided SimBrief Airframe ID or Share URL.
    Accepts e.g. '80_1709125568637', '123456_1710000000',
    'https://dispatch.simbrief.com/airframes/share/80_1709125568637', or '' (AUTO).
    """
    s = str(raw_val or "").strip()
    if not s or s.upper() in ("AUTO", "DEFAULT_ADDON"):
        return ""
    m_url = re.search(r"(?:share|airframes|type)[=/]([0-9]+_[0-9]+)", s, re.IGNORECASE)
    if m_url:
        return m_url.group(1)
    m_id = re.search(r"\b([0-9]+_[0-9]+)\b", s)
    if m_id:
        return m_id.group(1)
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "", s)
    return cleaned[:48]


def resolve_simbrief_airframe_spec(
    aircraft_id: str,
    icao_type: str,
    engine_variant: str = "",
    wingtip_variant: str = "",
    user_airframes: dict | None = None,
    registration: str = "",
    saved_airframes: list[dict] | None = None,
    airline_icao: str = "",
) -> tuple[str, str]:
    """
    Returns `(basetype, simbrief_type)` using the Smart 3-Tier SimBrief Priority:
      - Priority 1 (Exact Tail Match): `registration` matches a synced Saved Airframe for `icao_type`.
      - Priority 2 (Same Airline ICAO Match): `airline_icao` + `icao_type` matches a synced Saved Airframe.
      - Priority 3 (Auto Engine/Wingtip Variant Preset): Matches livery `[CFM SL]` / `[CFM]` / `[IAE SL]` / `[IAE]`
        against `OFFICIAL_SIMBRIEF_AIRFRAME_PRESETS` (or explicit user Hangar override if configured).
    """
    ac_id = str(aircraft_id or "").strip()
    base_icao = str(icao_type or "A320").strip().upper() or "A320"
    eng = str(engine_variant or "").strip().upper()
    wt = str(wingtip_variant or "").strip().upper()
    presets = OFFICIAL_SIMBRIEF_AIRFRAME_PRESETS.get(ac_id, [])

    if saved_airframes is None and (registration or airline_icao):
        saved_airframes, _ = load_saved_simbrief_airframes()

    # Priority 1: Exact Tail Match in Saved Airframes
    if registration:
        matched_tail = match_saved_simbrief_airframe(base_icao, registration, saved_airframes, airline_icao="")
        if matched_tail and matched_tail.get("airframe_id"):
            return (matched_tail.get("base_type") or base_icao, matched_tail["airframe_id"])

    # Priority 2: Same Aircraft Type + Same Airline ICAO in Saved Airframes
    al_clean = str(airline_icao or "").strip().upper()
    if len(al_clean) == 3 and saved_airframes:
        al_candidates = [
            sa for sa in saved_airframes
            if str(sa.get("base_type") or "").upper() == base_icao
            and str(sa.get("airline_icao") or "").upper() == al_clean
            and sa.get("airframe_id")
        ]
        if al_candidates:
            # Prefer candidate matching engine / SL if multiple exist for same airline
            best_al = al_candidates[0]
            if len(al_candidates) > 1 and (eng or wt):
                for cand_sa in al_candidates:
                    lbl_up = str(cand_sa.get("label") or "").upper()
                    eng_ok = (not eng) or (eng in lbl_up) or (eng == "IAE" and "V25" in lbl_up)
                    wt_ok = (wt == "SL" and "SL" in lbl_up) or (wt != "SL" and "SL" not in lbl_up)
                    if eng_ok and wt_ok:
                        best_al = cand_sa
                        break
            return (best_al.get("base_type") or base_icao, best_al["airframe_id"])

    # Explicit user Hangar override (strictly validated against this aircraft's presets & ICAO base_type!)
    if isinstance(user_airframes, dict):
        custom_id = normalize_simbrief_airframe_id(user_airframes.get(ac_id, ""))
        if custom_id:
            if custom_id.upper() == "ICAO_DEFAULT" or custom_id.upper() == base_icao:
                return (base_icao, base_icao)
            for p in presets:
                if p["id"] == custom_id:
                    return (p.get("basetype") or base_icao, custom_id)
            known_preset_bt = _OFFICIAL_PRESET_BASETYPE_BY_ID.get(custom_id)
            if known_preset_bt and known_preset_bt == base_icao:
                return (base_icao, custom_id)
            if not known_preset_bt:
                if saved_airframes is None:
                    saved_airframes, _ = load_saved_simbrief_airframes()
                for sa in (saved_airframes or []):
                    if sa.get("airframe_id") == custom_id and str(sa.get("base_type") or "").strip().upper() == base_icao:
                        sa_al = str(sa.get("airline_icao") or "").strip().upper()
                        # Never cross-contaminate a flight with a saved airframe tagged for a different airline
                        if sa_al and al_clean and sa_al != al_clean:
                            break
                        return (base_icao, custom_id)
            # Reject cross-contaminated override (e.g. A321 or A319 airframe ID on an A320) -> fall through to Priority 3 preset!

    # Priority 3: Auto Engine / Wingtip Variant Preset (`[CFM SL]` -> `Fenix CFM [SL]`, etc.)
    if presets:
        eff_wt = "SL" if wt == "SL" else "WT"
        # 3A. Exact engine + wingtip match (treating unspecified wingtip "" as standard fence "WT")
        if eng:
            for p in presets:
                if p.get("engine") == eng and p.get("wingtip") == eff_wt:
                    return (p.get("basetype") or base_icao, p["id"])
            for p in presets:
                p_wt = p.get("wingtip") or ""
                if p.get("engine") == eng and ((eff_wt == "SL" and p_wt == "SL") or (eff_wt != "SL" and p_wt != "SL")):
                    return (p.get("basetype") or base_icao, p["id"])
            for p in presets:
                if p.get("engine") == eng:
                    return (p.get("basetype") or base_icao, p["id"])
        # 3B. Sharklet match when engine was unspecified
        if wt == "SL":
            for p in presets:
                if p.get("wingtip") == "SL":
                    return (p.get("basetype") or base_icao, p["id"])
        # 3C. Primary official addon preset
        first = presets[0]
        return (first.get("basetype") or base_icao, first["id"])

    return (base_icao, base_icao)


# ==============================================================================
# 4. MAIN DUAL-STRUCTURE HANGAR & LIVERY SCANNER
# ==============================================================================
_CONTENT_XML_PACKAGE_RULES: list[tuple[str, str]] = [
    ("microsoft-aircraft-a320neo", "inibuilds_a320neo"),
    ("asobo-aircraft-a320-neo", "inibuilds_a320neo"),
    ("microsoft-aircraft-a321", "inibuilds_a321lr"),
    ("microsoft-aircraft-a330", "inibuilds_a330"),
    ("microsoft-aircraft-a310", "inibuilds_a310"),
    ("microsoft-aircraft-a300", "inibuilds_a306"),
    ("inibuilds-aircraft-a220", "inibuilds_a220_msfs"),
    ("asobo-aircraft-b737max", "asobo_b38m"),
    ("asobo-aircraft-b7478i", "salty_748"),
    ("asobo-aircraft-b787-10", "horizon_789"),
    ("microsoft-aircraft-atr", "asobo_atr72"),
    ("asobo-aircraft-cj4", "wt_cj4"),
    ("asobo-aircraft-longitude", "wt_cj4"),
    ("microsoft-aircraft-belugaxl", "ms_belugaxl"),
    ("microsoft-aircraft-a400m", "ms_a400m"),
    ("asobo-aircraft-es30", "ms_es30"),
    ("microsoft-aircraft-sf50", "ms_sf50"),
    ("microsoft-aircraft-pc12", "ms_pc12"),
    ("asobo-aircraft-tbm930", "asobo_tbm930"),
    ("asobo-aircraft-kingair350", "asobo_kingair350"),
    ("asobo-aircraft-208b", "asobo_c208b"),
    ("microsoft-aircraft-dhc6", "ms_dhc6"),
    ("microsoft-aircraft-pilatus-pc6", "ms_pc6"),
    ("asobo-aircraft-cl415", "asobo_cl415"),
    ("microsoft-aircraft-c400", "ms_c400"),
    ("asobo-aircraft-da62", "asobo_da62"),
    ("asobo-aircraft-da40", "asobo_da40"),
    ("asobo-aircraft-bonanza-g36", "asobo_g36"),
    ("justflight-aircraft-pa28", "jf_pa28"),
    ("microsoft-aircraft-pa28", "jf_pa28"),
    ("asobo-aircraft-c172", "asobo_c172"),
    ("asobo-aircraft-c152", "asobo_c152"),
    ("asobo-aircraft-dr400", "asobo_dr400"),
    ("microsoft-aircraft-dhc2", "ms_dhc2"),
    ("microsoft-aircraft-dc3", "ms_dc3"),
    ("microsoft-aircraft-junkers-ju52", "ms_ju52"),
]


_CONTENT_XML_EXTRA_LIBRARY_MAP: dict[str, tuple[str, str, str, str, int, int, int]] = {
    "baron-g58": ("Beechcraft Baron G58", "Asobo / Working Title", "BE58", "General Aviation", 195, 2300, 1480),
    "sr22": ("Cirrus SR22T G6", "Asobo / Working Title", "SR22", "General Aviation", 210, 2100, 1020),
    "c185f": ("Cessna 185F Skywagon", "Carenado / Microsoft", "C185", "General Aviation", 145, 1350, 720),
    "dv20": ("Diamond DV20 Katana", "Asobo Studio", "DV20", "General Aviation", 115, 1600, 510),
    "pipistrel": ("Pipistrel Virus SW 121", "Asobo Studio", "PIVI", "General Aviation", 140, 1200, 790),
    "xcub": ("CubCrafters XCub", "Asobo / Working Title", "CC19", "General Aviation", 126, 900, 690),
    "nxcub": ("CubCrafters NXCub", "Asobo / Working Title", "CC19", "General Aviation", 122, 950, 650),
    "savage-cub": ("Zlin Savage Cub", "Asobo Studio", "SAVG", "General Aviation", 95, 750, 380),
    "savage-shockultra": ("Zlin Shock Ultra", "Asobo Studio", "SHOK", "General Aviation", 88, 500, 340),
    "vl3": ("JMB VL-3", "Asobo Studio", "VL3", "General Aviation", 155, 1150, 1050),
    "icon": ("ICON A5", "Asobo Studio", "A5", "General Aviation", 95, 1100, 425),
    "flightdesignct": ("Flight Design CTSL", "Asobo Studio", "FDCT", "General Aviation", 118, 1000, 750),
    "cap10c": ("Robin CAP 10C", "Asobo Studio", "CP10", "General Aviation", 135, 1500, 540),
    "e330": ("Extra 330LT", "Asobo Studio", "E300", "General Aviation", 180, 1600, 510),
    "at802": ("Air Tractor AT-802", "Asobo Studio", "AT8T", "Turboprop", 175, 2200, 690),
    "g-21": ("Grumman G-21A Goose", "IniBuilds / Microsoft", "G21", "Historic", 160, 2400, 1050),
    "optica": ("Edgley EA-7 Optica", "Got Friends / Microsoft", "OPCA", "General Aviation", 110, 1300, 570),
    "archer": ("Archer Midnight eVTOL", "FlightFX / Microsoft", "ARCH", "Special", 130, 500, 90),
    "joby": ("Joby S4 eVTOL", "FlightFX / Microsoft", "JOBY", "Special", 165, 500, 130),
    "cabri-g2": ("Guimbal Cabri G2 (Helicopter)", "Asobo Studio", "G2CA", "Special", 95, 300, 380),
    "h125": ("Airbus H125 (Helicopter)", "Asobo Studio", "AS50", "Special", 135, 300, 355),
    "bell407": ("Bell 407 (Helicopter)", "Nemeth / Microsoft", "B407", "Special", 133, 300, 330),
    "ec135": ("Airbus H135 / EC135 (Helicopter)", "Nemeth / Microsoft", "EC35", "Special", 138, 300, 340),
    "r66": ("Robinson R66 Turbine (Helicopter)", "Carenado / Microsoft", "R66", "Special", 120, 300, 350),
    "uh1h": ("Bell UH-1H Huey (Helicopter)", "Blackbird / Microsoft", "UH1", "Special", 110, 300, 275),
    "fa18e": ("Boeing F/A-18E Super Hornet", "Asobo Studio", "F18S", "Special", 560, 4500, 1250),
    "a10c": ("Fairchild Republic A-10C Thunderbolt II", "DC Designs / Microsoft", "A10", "Special", 340, 4000, 1100),
}


def _discover_msfs_content_xml_installed_aircraft(
    scan_dirs: list[str] | None = None,
    extra_dyn_out: dict[str, dict] | None = None,
) -> tuple[set[str], dict[str, list[dict]]]:
    """
    Fast (<3 ms) reader for MSFS 2020 / MSFS 2024 `Content.xml` to index cloud-streamed and
    official aircraft packages (`Activated`) so the MSFS Library in My Hangar lists all flyable
    simulator aircraft without cluttering `ACTIVE HANGAR`.
    """
    found_catalog_ids: set[str] = set()
    streamed_liveries: dict[str, list[dict]] = {}

    candidate_xmls: list[str] = []
    seen_xmls: set[str] = set()

    def _add_xml_candidate(p: str):
        if not p:
            return
        np = os.path.normcase(os.path.normpath(p))
        if np not in seen_xmls and os.path.isfile(p):
            seen_xmls.add(np)
            candidate_xmls.append(p)

    active_sim_h = "2024"
    _is_2020_xml_fn = None
    try:
        import scanner as _sc_h
        active_sim_h = _sc_h.get_active_sim()
        _is_2020_xml_fn = _sc_h.is_content_xml_2020
        for sx in (_sc_h.get_content_xml_paths(sim_version=active_sim_h) or []):
            _add_xml_candidate(sx)
    except Exception:
        active_sim_h = "2024"

    for d in (scan_dirs or []):
        if not d:
            continue
        # Typically `.../LocalCache/Packages/Community` -> `.../LocalCache/Content.xml`
        p1 = os.path.dirname(os.path.normpath(d))
        p2 = os.path.dirname(p1)
        for cand_x in (os.path.join(p1, "Content.xml"), os.path.join(p2, "Content.xml")):
            if _is_2020_xml_fn is not None:
                is_20_c = _is_2020_xml_fn(cand_x)
                if (active_sim_h == "2020" and not is_20_c) or (active_sim_h == "2024" and is_20_c):
                    continue
            _add_xml_candidate(cand_x)

    local_app = os.environ.get("LOCALAPPDATA", "")
    roaming_app = os.environ.get("APPDATA", "")
    if active_sim_h == "2024":
        if local_app:
            _add_xml_candidate(os.path.join(local_app, "Packages", "Microsoft.Limitless_8wekyb3d8bbwe", "LocalCache", "Content.xml"))
        if roaming_app:
            _add_xml_candidate(os.path.join(roaming_app, "Microsoft Flight Simulator 2024", "Content.xml"))
    else:
        if local_app:
            _add_xml_candidate(os.path.join(local_app, "Packages", "Microsoft.FlightSimulator_8wekyb3d8bbwe", "LocalCache", "Content.xml"))
        if roaming_app:
            _add_xml_candidate(os.path.join(roaming_app, "Microsoft Flight Simulator", "Content.xml"))

    for cxml_path in candidate_xmls:
        try:
            with open(cxml_path, "r", encoding="utf-8-sig", errors="ignore") as f:
                txt = f.read()
        except Exception:
            continue

        for m in re.finditer(r'<Package\s+name="([^"]+)"\s+active="([^"]+)"', txt, re.IGNORECASE):
            pkg_low = m.group(1).strip().lower()
            act_low = m.group(2).strip().lower()
            if act_low not in ("activated", "true", "system"):
                continue
            if "passive" in pkg_low or "traffic" in pkg_low or "simattachment" in pkg_low:
                continue

            matched_ac_id = None
            for sub_kw, target_id in _CONTENT_XML_PACKAGE_RULES:
                if sub_kw in pkg_low:
                    matched_ac_id = target_id
                    break
            if not matched_ac_id and "-livery-" not in pkg_low:
                for extra_kw, meta_tup in _CONTENT_XML_EXTRA_LIBRARY_MAP.items():
                    if f"-aircraft-{extra_kw}" in pkg_low:
                        nm, dev, ic_t, cat_lbl, kts, min_rwy, rng = meta_tup
                        dyn_id = f"msfslib_{extra_kw.replace('-', '_')}"
                        matched_ac_id = dyn_id
                        if isinstance(extra_dyn_out, dict) and dyn_id not in extra_dyn_out:
                            fam_g = "TURBOPROP" if cat_lbl == "Turboprop" else "GA_PISTON"
                            extra_dyn_out[dyn_id] = {
                                "id": dyn_id,
                                "name": nm,
                                "developer": f"{dev} (MSFS Library)",
                                "manufacturer": nm.split()[0],
                                "icao_type": ic_t,
                                "family_group": fam_g,
                                "category": cat_lbl,
                                "cruise_kts": kts,
                                "min_runway_ft": min_rwy,
                                "max_range_nm": rng,
                                "default_favorite": False,
                                "catalog_only_until_activated": True,
                                "is_dynamic_pkg": True,
                            }
                        break
            if not matched_ac_id:
                continue

            found_catalog_ids.add(matched_ac_id)

            if "-livery-" in pkg_low:
                liv_suffix = pkg_low.split("-livery-", 1)[1].strip()
                if liv_suffix and liv_suffix not in ("01", "02", "aviators", "xbox-aviators", "kenmore", "emerald", "global", "orbit", "pacifica", "worldtravel"):
                    al_info = resolve_airline_2tier({"atc_airline": liv_suffix, "title": liv_suffix}, folder_hint=liv_suffix, pkg_hint=pkg_low)
                    if al_info and al_info.get("airline_icao"):
                        lst = streamed_liveries.setdefault(matched_ac_id, [])
                        if not any(x.get("airline_icao") == al_info["airline_icao"] for x in lst):
                            lst.append({
                                "title": f"{al_info['airline_name']} (Streamed)",
                                "registration": "",
                                "selcal": "",
                                "engine_variant": "",
                                "wingtip_variant": "",
                                "airline_icao": al_info["airline_icao"],
                                "airline_iata": al_info.get("airline_iata", ""),
                                "airline_name": al_info["airline_name"],
                                "route_db_names": al_info.get("route_db_names", []),
                                "match_tier": "STREAMED_OFFICIAL",
                                "package": m.group(1),
                                "format": "CONTENT_XML_STREAMED",
                                "is_manual": False,
                            })

    return found_catalog_ids, streamed_liveries


def _build_dynamic_aircraft_catalog_entry(pkg_name: str, airplane_folder: str, gen_sec: dict, flt_sec: dict, is_community_pkg: bool) -> dict | None:
    """Builds a clean dynamic catalog entry for any flyable installed MSFS aircraft not in BASE_AIRCRAFT_CATALOG."""
    raw_icao = str(gen_sec.get("icao_type_designator") or flt_sec.get("icao_type_designator") or "").strip().upper()
    raw_icao = re.sub(r"[^A-Z0-9]", "", raw_icao)[:4]
    ui_mfr = str(flt_sec.get("ui_manufacturer") or gen_sec.get("icao_manufacturer") or "").strip().strip('"')
    ui_type = str(flt_sec.get("ui_type") or gen_sec.get("icao_model") or flt_sec.get("title") or airplane_folder).strip().strip('"')
    ui_dev = str(flt_sec.get("ui_createdby") or ui_mfr or "Community Addon").strip().strip('"')

    # Clean localization tokens like TT:AIRCRAFT.UI_TYPE
    if ui_type.upper().startswith("TT:") or not ui_type:
        ui_type = airplane_folder.replace("_", " ").replace("-", " ").strip()
    if ui_mfr.upper().startswith("TT:"):
        ui_mfr = ""
    if ui_dev.upper().startswith("TT:") or not ui_dev:
        ui_dev = "MSFS Addon"

    low_check = f"{pkg_name} {airplane_folder} {ui_type}".lower()
    if any(skip_kw in low_check for skip_kw in ("tower", "car", "truck", "pushback", "marshaller", "boat", "ship", "animal", "parachute", "balloon", "blimp")):
        return None

    full_name = f"{ui_mfr} {ui_type}".strip() if (ui_mfr and ui_mfr.lower() not in ui_type.lower()) else ui_type
    if not full_name:
        return None

    slug = re.sub(r"[^a-z0-9]+", "_", pkg_name.lower()).strip("_")[:40]
    if not slug:
        return None
    dyn_id = f"custom_{slug}"

    # Infer reasonable performance defaults from ICAO type / name
    icao_out = raw_icao or "ACFT"
    fam = "GA_PISTON"
    cat = "General Aviation"
    kts = 140
    min_rwy = 2000
    rng = 700

    up_all = f"{icao_out} {full_name}".upper()
    if any(k in up_all for k in ("A318", "A319", "A320", "A321", "B73", "B75", "MD8", "BCS", "A220")):
        fam = "A320_FAM" if "A3" in up_all else "B737_FAM"
        cat = "Narrowbody"
        kts, min_rwy, rng = 450, 5200, 3100
    elif any(k in up_all for k in ("B74", "B76", "B77", "B78", "A33", "A34", "A35", "A38", "A300", "A310")):
        fam = "A330_FAM"
        cat = "Widebody"
        kts, min_rwy, rng = 480, 7500, 6200
    elif any(k in up_all for k in ("CRJ", "E17", "E19", "ERJ", "RJ85", "RJ1", "B46", "F28", "F70", "F100")):
        fam = "REGIONAL_JET"
        cat = "Regional"
        kts, min_rwy, rng = 430, 4600, 1600
    elif any(k in up_all for k in ("ATR", "DH8", "DHC6", "PC12", "TBM", "B350", "C208", "KODIAK", "DUKE")):
        fam = "TURBOPROP"
        cat = "Turboprop"
        kts, min_rwy, rng = 260, 2600, 1200
    elif any(k in up_all for k in ("CJ4", "C25", "C510", "C700", "GLF", "GLEX", "CL3", "CL6", "E55P", "SF50", "HJET", "LEAR")):
        fam = "BIZJET"
        cat = "Business Jet"
        kts, min_rwy, rng = 430, 3500, 2000

    # Keep GA / default aircraft catalog-inactive until user clicks '+ Add to Hangar' so Active Hangar stays clean
    catalog_only = (cat in ("General Aviation", "Historic", "Special")) or (not is_community_pkg)

    return {
        "id": dyn_id,
        "name": full_name,
        "developer": ui_dev,
        "manufacturer": ui_mfr or ui_dev,
        "icao_type": icao_out,
        "family_group": fam,
        "category": cat,
        "cruise_kts": kts,
        "min_runway_ft": min_rwy,
        "max_range_nm": rng,
        "default_favorite": False,
        "catalog_only_until_activated": catalog_only,
        "is_dynamic_pkg": True,
    }


_SKIPPED_MOUNT_WARNINGS: set[str] = set()


def _log_skipped_mount_once(path: str, exc: BaseException) -> None:
    """Logs broken junctions / untrusted Windows mount points (e.g. WinError 448) once without crashing scans."""
    norm = os.path.normcase(os.path.normpath(str(path or "")))
    if norm not in _SKIPPED_MOUNT_WARNINGS:
        _SKIPPED_MOUNT_WARNINGS.add(norm)
        print(f"[HangarScanner] Skipping inaccessible package/mount point '{path}': {exc}")


def _safe_is_dir(entry_or_path) -> bool:
    try:
        if hasattr(entry_or_path, "is_dir"):
            return bool(entry_or_path.is_dir(follow_symlinks=True))
        return bool(entry_or_path and os.path.isdir(entry_or_path))
    except OSError as exc:
        p = getattr(entry_or_path, "path", str(entry_or_path))
        _log_skipped_mount_once(p, exc)
        return False


def _safe_exists(path: str) -> bool:
    try:
        return bool(path and os.path.exists(path))
    except OSError as exc:
        _log_skipped_mount_once(path, exc)
        return False


def _safe_scandir_entries(root_dir: str) -> list:
    try:
        with os.scandir(root_dir) as it:
            return list(it)
    except OSError as exc:
        _log_skipped_mount_once(root_dir, exc)
        return []


def _safe_walk_error(exc: OSError) -> None:
    _log_skipped_mount_once(getattr(exc, "filename", "") or "", exc)


def _expand_hangar_scan_roots(custom_scan_paths: list | None = None) -> tuple[list[str], list[tuple[str, bool]]]:
    """Resolves active MSFS scan directories and expanded (root_path, is_community) pairs."""
    settings = get_settings()
    raw_paths = custom_scan_paths if custom_scan_paths is not None else settings.get("scan_paths", [])

    active_dirs: list[str] = []
    for item in raw_paths:
        if isinstance(item, dict):
            if item.get("enabled", True) and item.get("path"):
                active_dirs.append(item["path"])
        elif isinstance(item, str) and item.strip():
            active_dirs.append(item.strip())

    expanded_roots: list[tuple[str, bool]] = []
    seen_roots: set[str] = set()
    for base_dir in active_dirs:
        if not base_dir or not _safe_exists(base_dir):
            continue
        norm_b = os.path.normcase(os.path.normpath(base_dir))
        base_low = os.path.basename(norm_b).lower()
        is_comm = ("community" in base_low) and ("official" not in base_low) and ("streamed" not in base_low)
        if norm_b not in seen_roots:
            seen_roots.add(norm_b)
            expanded_roots.append((base_dir, is_comm))
        for sub_store in ("OneStore", "Steam"):
            cand_store = os.path.join(base_dir, sub_store)
            if _safe_is_dir(cand_store):
                norm_s = os.path.normcase(os.path.normpath(cand_store))
                if norm_s not in seen_roots:
                    seen_roots.add(norm_s)
                    expanded_roots.append((cand_store, False))
    return active_dirs, expanded_roots


def _compute_hangar_packages_fingerprint(custom_scan_paths: list | None = None) -> str:
    """
    Computes a fast (~75ms) SHA-1 fingerprint of installed aircraft & livery packages across
    MSFS 2020/2024 scan paths. Captures:
      - Standalone Community livery/aircraft packages added, removed, or updated
      - Multi-livery container updates (Fenix Livery Manager, iniManager, PMDG OC3) via both
        layout.json (size + mtime) AND SimObjects/Airplanes/*/liveries/* directory contents
      - Official/Streamed aircraft additions/removals & Content.xml changes
    Strictly ignores non-aircraft airport scenery packages so Route Scenery Isolation never
    triggers false Hangar rescans.
    """
    active_dirs, expanded_roots = _expand_hangar_scan_roots(custom_scan_paths)
    h = hashlib.sha1()
    for root_dir, is_comm in sorted(expanded_roots, key=lambda x: x[0].lower()):
        h.update(f"R:{root_dir.lower()}:{int(is_comm)}\n".encode("utf-8", "ignore"))
        entries = sorted(_safe_scandir_entries(root_dir), key=lambda e: e.name.lower())
        for entry in entries:
            try:
                nl = entry.name.lower()
                if nl.endswith(".disabled"):
                    continue
                if not is_comm:
                    if any(k in nl for k in ("aircraft", "livery", "liveries", "plane", "asobo", "microsoft-aircraft", "ini", "pmdg", "fnx")):
                        h.update(f"O:{nl}\n".encode("utf-8", "ignore"))
                    continue
                ap_dir = os.path.join(entry.path, "SimObjects", "Airplanes")
                if not _safe_is_dir(ap_dir):
                    continue
                try:
                    st_dir = entry.stat(follow_symlinks=True)
                    h.update(f"P:{nl}:{st_dir.st_mtime_ns}\n".encode("utf-8", "ignore"))
                except OSError:
                    h.update(f"P:{nl}:0\n".encode("utf-8", "ignore"))
                lay_path = os.path.join(entry.path, "layout.json")
                try:
                    lst = os.stat(lay_path)
                    h.update(f"L:{lst.st_size}:{lst.st_mtime_ns}\n".encode("utf-8", "ignore"))
                except OSError:
                    pass
                for sub in sorted(_safe_scandir_entries(ap_dir), key=lambda x: x.name.lower()):
                    try:
                        if not _safe_is_dir(sub):
                            continue
                        sst = sub.stat(follow_symlinks=True)
                        h.update(f"A:{sub.name.lower()}:{sst.st_mtime_ns}\n".encode("utf-8", "ignore"))
                    except OSError:
                        continue
                    lv_root = os.path.join(sub.path, "liveries")
                    if _safe_is_dir(lv_root):
                        for vend in sorted(_safe_scandir_entries(lv_root), key=lambda x: x.name.lower()):
                            try:
                                if not _safe_is_dir(vend):
                                    continue
                                vst = vend.stat(follow_symlinks=True)
                                h.update(f"V:{vend.name.lower()}:{vst.st_mtime_ns}\n".encode("utf-8", "ignore"))
                                v_names = sorted(
                                    x.name.lower() for x in _safe_scandir_entries(vend.path) if _safe_is_dir(x)
                                )
                                h.update(("N:" + ",".join(v_names) + "\n").encode("utf-8", "ignore"))
                            except OSError:
                                continue
            except OSError as exc:
                _log_skipped_mount_once(getattr(entry, "path", root_dir), exc)
                continue

    # Include MSFS Content.xml stat if adjacent to scan paths (cloud-streamed aircraft updates)
    seen_cxml: set[str] = set()
    for base_dir in active_dirs:
        if not base_dir:
            continue
        parent_dir = os.path.dirname(os.path.normpath(base_dir))
        for cand_base in (parent_dir, os.path.dirname(parent_dir)):
            cxml = os.path.join(cand_base, "Content.xml")
            norm_c = os.path.normcase(os.path.normpath(cxml))
            if norm_c in seen_cxml:
                continue
            seen_cxml.add(norm_c)
            try:
                cst = os.stat(cxml)
                h.update(f"C:{norm_c}:{cst.st_size}:{cst.st_mtime_ns}\n".encode("utf-8", "ignore"))
            except OSError:
                pass

    return h.hexdigest()


def scan_hangar_packages(custom_scan_paths: list | None = None) -> dict:
    """
    Scans MSFS 2020 and MSFS 2024 package directories for:
      1. Legacy & MSFS 2024 `SimObjects/Airplanes/*/aircraft.cfg` (and `presets/*/*/config/aircraft.cfg`)
      2. MSFS 2024 modular `SimObjects/Airplanes/*/liveries/*/*/livery.cfg`
    Applies the 2-Tier Airline Matcher and merges user Hangar preferences.
    """
    with _HANGAR_SCAN_LOCK:
        return _scan_hangar_packages_locked(custom_scan_paths=custom_scan_paths)


def _scan_hangar_packages_locked(custom_scan_paths: list | None = None) -> dict:
    global _LAST_FP_CHECK_TS
    t0 = time.time()
    active_dirs, expanded_roots = _expand_hangar_scan_roots(custom_scan_paths)
    packages_fp = _compute_hangar_packages_fingerprint(custom_scan_paths)

    detected_aircraft_ids = set()
    catalog_installed_ids = set()
    dynamic_aircraft_by_id: dict[str, dict] = {}
    # Map aircraft_id -> list of livery dicts
    liveries_by_aircraft: dict[str, list[dict]] = {ac["id"]: [] for ac in BASE_AIRCRAFT_CATALOG}
    seen_livery_keys = set()

    for base_dir, is_community_root in expanded_roots:
        if not _safe_exists(base_dir):
            continue
        pkg_entries = _safe_scandir_entries(base_dir)

        for pkg_entry in pkg_entries:
            try:
                if not _safe_is_dir(pkg_entry):
                    continue
                pkg_name = pkg_entry.name
                if _is_excluded_package(pkg_name):
                    continue

                sim_airplanes_dir = os.path.join(pkg_entry.path, "SimObjects", "Airplanes")
                if not _safe_exists(sim_airplanes_dir):
                    continue
            except OSError as exc:
                _log_skipped_mount_once(getattr(pkg_entry, "path", base_dir), exc)
                continue

            # Walk inside SimObjects/Airplanes for aircraft.cfg and livery.cfg (resilient to untrusted mount points)
            for root_dir, _, files in os.walk(sim_airplanes_dir, onerror=_safe_walk_error):
                files_lower = {f.lower(): f for f in files}

                # --- CASE A: MSFS 2024 Modular `livery.cfg` ---
                if "livery.cfg" in files_lower:
                    cfg_path = os.path.join(root_dir, files_lower["livery.cfg"])
                    rel_path = os.path.relpath(cfg_path, pkg_entry.path)
                    livery_folder = os.path.basename(root_dir)
                    sections = _parse_cfg_sections(cfg_path)

                    gen_sec = sections.get("GENERAL", {})
                    flt_sec = sections.get("FLTSIM", sections.get("FLTSIM.0", {}))
                    sel_sec = sections.get("SELECTION", {})
                    dyn_sec = sections.get("PANEL_DYNAMICPARAMETERS", {})

                    merged_fields = {}
                    merged_fields.update(gen_sec)
                    merged_fields.update(flt_sec)
                    merged_fields.update(sel_sec)
                    merged_fields.update(dyn_sec)

                    ac_id = _identify_catalog_aircraft_id(pkg_name, rel_path, gen_sec, flt_sec, sel_sec)
                    if not ac_id:
                        continue

                    cat_def = CATALOG_BY_ID.get(ac_id, {})
                    if is_community_root and not cat_def.get("catalog_only_until_activated"):
                        detected_aircraft_ids.add(ac_id)
                    else:
                        catalog_installed_ids.add(ac_id)
                    display_name = gen_sec.get("name") or flt_sec.get("title") or livery_folder
                    variation = flt_sec.get("ui_variation") or ""

                    if _is_factory_house_livery(livery_folder, display_name, variation):
                        continue

                    airline_info = resolve_airline_2tier(merged_fields, folder_hint=livery_folder, pkg_hint=pkg_name)
                    if not airline_info:
                        continue

                    reg = format_canonical_registration(_extract_registration(merged_fields, display_name, livery_folder))
                    selcal = _extract_selcal(merged_fields, display_name)
                    eng_var, wt_var = _extract_livery_variant_tags(merged_fields, display_name, livery_folder, rel_path)
                    norm_reg_key = normalize_registration(reg)
                    dedup_key = (
                        ac_id,
                        airline_info["airline_icao"],
                        norm_reg_key or display_name.lower(),
                        eng_var,
                        "SL" if wt_var == "SL" else "WT",
                    )
                    if dedup_key in seen_livery_keys:
                        continue
                    seen_livery_keys.add(dedup_key)

                    liveries_by_aircraft[ac_id].append({
                        "title": display_name,
                        "registration": reg,
                        "selcal": selcal,
                        "engine_variant": eng_var,
                        "wingtip_variant": wt_var,
                        "airline_icao": airline_info["airline_icao"],
                        "airline_iata": airline_info["airline_iata"],
                        "airline_name": airline_info["airline_name"],
                        "route_db_names": airline_info["route_db_names"],
                        "match_tier": airline_info["match_tier"],
                        "package": pkg_name,
                        "format": "MSFS2024_LIVERY_CFG",
                        "is_manual": False,
                    })

                # --- CASE B: Legacy MSFS 2020 & MSFS 2024 Preset `aircraft.cfg` ---
                if "aircraft.cfg" in files_lower:
                    cfg_path = os.path.join(root_dir, files_lower["aircraft.cfg"])
                    rel_path = os.path.relpath(cfg_path, pkg_entry.path)
                    airplane_folder = os.path.basename(root_dir)
                    sections = _parse_cfg_sections(cfg_path)
                    gen_sec = sections.get("GENERAL", {})

                    # Collect all [FLTSIM.x] sections
                    fltsim_keys = [k for k in sections.keys() if k == "FLTSIM" or k.startswith("FLTSIM.")]
                    if not fltsim_keys:
                        # Base preset config without fltsim variations
                        ac_id = _identify_catalog_aircraft_id(pkg_name, rel_path, gen_sec, {}, {})
                        if ac_id:
                            cat_def = CATALOG_BY_ID.get(ac_id, {})
                            if is_community_root and not cat_def.get("catalog_only_until_activated"):
                                detected_aircraft_ids.add(ac_id)
                            else:
                                catalog_installed_ids.add(ac_id)
                        continue

                    for fk in fltsim_keys:
                        flt_sec = sections[fk]
                        # Skip AI traffic or non-user-selectable entries
                        if str(flt_sec.get("isairtraffic", "0")).strip() == "1":
                            continue
                        if str(flt_sec.get("isuserselectable", "1")).strip() == "0":
                            continue

                        ac_id = _identify_catalog_aircraft_id(pkg_name, rel_path, gen_sec, flt_sec, {})
                        if not ac_id:
                            # Dynamic fallback for flyable Community/Official aircraft not in BASE_AIRCRAFT_CATALOG (e.g. Bagolu C172M)
                            # Only index base aircraft packages (with panel/model/flight_model.cfg or icao_type_designator), never standalone livery-only packs for unknown addons
                            has_base_simobj = any(
                                bf in files_lower for bf in ("flight_model.cfg", "engines.cfg", "systems.cfg", "cockpit.cfg")
                            ) or bool(gen_sec.get("icao_type_designator"))
                            if has_base_simobj:
                                dyn_entry = _build_dynamic_aircraft_catalog_entry(pkg_name, airplane_folder, gen_sec, flt_sec, is_community_root)
                                if dyn_entry:
                                    ac_id = dyn_entry["id"]
                                    if ac_id not in dynamic_aircraft_by_id:
                                        dynamic_aircraft_by_id[ac_id] = dyn_entry
                                    liveries_by_aircraft.setdefault(ac_id, [])
                                    if is_community_root and not dyn_entry.get("catalog_only_until_activated"):
                                        detected_aircraft_ids.add(ac_id)
                                    else:
                                        catalog_installed_ids.add(ac_id)
                            if not ac_id:
                                continue
                        else:
                            cat_def = CATALOG_BY_ID.get(ac_id, {})
                            if is_community_root and not cat_def.get("catalog_only_until_activated"):
                                detected_aircraft_ids.add(ac_id)
                            else:
                                catalog_installed_ids.add(ac_id)
                        display_name = flt_sec.get("title") or flt_sec.get("ui_variation") or airplane_folder
                        variation = flt_sec.get("ui_variation") or ""

                        if _is_factory_house_livery(airplane_folder, display_name, variation):
                            continue

                        merged_fields = {}
                        merged_fields.update(gen_sec)
                        merged_fields.update(flt_sec)

                        airline_info = resolve_airline_2tier(merged_fields, folder_hint=airplane_folder, pkg_hint=pkg_name)
                        if not airline_info:
                            continue

                        reg = format_canonical_registration(_extract_registration(merged_fields, display_name, airplane_folder))
                        selcal = _extract_selcal(merged_fields, display_name)
                        eng_var, wt_var = _extract_livery_variant_tags(merged_fields, display_name, airplane_folder, rel_path)
                        norm_reg_key = normalize_registration(reg)
                        dedup_key = (
                            ac_id,
                            airline_info["airline_icao"],
                            norm_reg_key or display_name.lower(),
                            eng_var,
                            "SL" if wt_var == "SL" else "WT",
                        )
                        if dedup_key in seen_livery_keys:
                            continue
                        seen_livery_keys.add(dedup_key)

                        liveries_by_aircraft[ac_id].append({
                            "title": display_name,
                            "registration": reg,
                            "selcal": selcal,
                            "engine_variant": eng_var,
                            "wingtip_variant": wt_var,
                            "airline_icao": airline_info["airline_icao"],
                            "airline_iata": airline_info["airline_iata"],
                            "airline_name": airline_info["airline_name"],
                            "route_db_names": airline_info["route_db_names"],
                            "match_tier": airline_info["match_tier"],
                            "package": pkg_name,
                            "format": "AIRCRAFT_CFG",
                            "is_manual": False,
                        })

    # Specialized rule: if `fnx-aircraft-319-321` is installed, mark both `fenix_a319` and `fenix_a321` as detected!
    for base_dir in active_dirs:
        if _safe_exists(os.path.join(base_dir, "fnx-aircraft-319-321")):
            detected_aircraft_ids.add("fenix_a319")
            detected_aircraft_ids.add("fenix_a321")
        if _safe_exists(os.path.join(base_dir, "inibuilds-aircraft-a350")):
            detected_aircraft_ids.add("inibuilds_a359")
            detected_aircraft_ids.add("inibuilds_a35k")

    # Also index cloud-streamed & Official MSFS 2020/2024 aircraft from Content.xml into `catalog_installed_ids`
    cxml_ids, cxml_livs = _discover_msfs_content_xml_installed_aircraft(active_dirs, dynamic_aircraft_by_id)
    for cid in cxml_ids:
        if cid not in detected_aircraft_ids:
            catalog_installed_ids.add(cid)
    for cid, s_livs in cxml_livs.items():
        target_livs = liveries_by_aircraft.setdefault(cid, [])
        existing_icaos = {x.get("airline_icao") for x in target_livs}
        for sl in s_livs:
            if sl.get("airline_icao") not in existing_icaos:
                target_livs.append(sl)
                existing_icaos.add(sl.get("airline_icao"))

    elapsed_ms = int((time.time() - t0) * 1000)

    raw_scan = {
        "schema_version": 2,
        "packages_fingerprint": packages_fp,
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "scan_duration_ms": elapsed_ms,
        "detected_aircraft_ids": sorted(detected_aircraft_ids),
        "catalog_installed_ids": sorted(catalog_installed_ids),
        "dynamic_aircraft": list(dynamic_aircraft_by_id.values()),
        "liveries_by_aircraft": liveries_by_aircraft,
    }

    with _HANGAR_LOCK:
        try:
            with open(HANGAR_CACHE_JSON_PATH, "w", encoding="utf-8") as f:
                json.dump(raw_scan, f, indent=2)
        except Exception:
            pass
    _LAST_FP_CHECK_TS = time.time()

    return build_hangar_state_payload(raw_scan)


def get_hangar_preferences() -> dict:
    """Reads non-destructively the user's Hangar preferences from settings.json."""
    settings = get_settings()
    prefs = settings.get("hangar_preferences")
    if not isinstance(prefs, dict):
        prefs = {}
    sb_map = prefs.get("simbrief_airframes")
    if not isinstance(sb_map, dict):
        sb_map = {}
    return {
        "favorite_aircraft_ids": prefs.get("favorite_aircraft_ids"),  # None until initialized
        "manual_installed_aircraft_ids": prefs.get("manual_installed_aircraft_ids", []),
        "manual_disabled_aircraft_ids": prefs.get("manual_disabled_aircraft_ids", []),
        "manual_liveries": prefs.get("manual_liveries", []),  # Preserved for backward-compatible state safety
        "disabled_liveries": prefs.get("disabled_liveries", []),  # List of "aircraft_id:airline_icao"
        "simbrief_airframes": dict(sb_map),  # Map of aircraft_id -> custom SimBrief Airframe ID ("" = AUTO addon variant)
    }


def save_hangar_preferences(new_prefs: dict) -> dict:
    """Persists Hangar preferences into settings.json atomically and returns updated Hangar state."""
    settings = get_settings()
    current = settings.get("hangar_preferences")
    if not isinstance(current, dict):
        current = {}

    if "favorite_aircraft_ids" in new_prefs and isinstance(new_prefs["favorite_aircraft_ids"], list):
        current["favorite_aircraft_ids"] = list(dict.fromkeys(new_prefs["favorite_aircraft_ids"]))
    if "manual_installed_aircraft_ids" in new_prefs and isinstance(new_prefs["manual_installed_aircraft_ids"], list):
        current["manual_installed_aircraft_ids"] = list(dict.fromkeys(new_prefs["manual_installed_aircraft_ids"]))
    if "manual_disabled_aircraft_ids" in new_prefs and isinstance(new_prefs["manual_disabled_aircraft_ids"], list):
        current["manual_disabled_aircraft_ids"] = list(dict.fromkeys(new_prefs["manual_disabled_aircraft_ids"]))
    if "manual_liveries" in new_prefs and isinstance(new_prefs["manual_liveries"], list):
        current["manual_liveries"] = new_prefs["manual_liveries"]
    if "disabled_liveries" in new_prefs and isinstance(new_prefs["disabled_liveries"], list):
        current["disabled_liveries"] = list(dict.fromkeys(new_prefs["disabled_liveries"]))
    if "simbrief_airframes" in new_prefs and isinstance(new_prefs["simbrief_airframes"], dict):
        cleaned_sb = {}
        for k, v in new_prefs["simbrief_airframes"].items():
            norm_v = normalize_simbrief_airframe_id(v)
            if norm_v:
                cleaned_sb[str(k)] = norm_v
        current["simbrief_airframes"] = cleaned_sb

    settings["hangar_preferences"] = current
    save_settings(settings)
    # Immediately invalidate dispatch_engine Hangar caches so hide/unhide & livery toggles take effect in 0ms
    try:
        import sys as _sys
        _de_mod = _sys.modules.get("dispatch_engine")
        if _de_mod is not None and hasattr(_de_mod, "invalidate_hangar_caches"):
            _de_mod.invalidate_hangar_caches()
    except Exception:
        pass
    return get_or_scan_hangar_state(force_rescan=False, check_disk=False)


def set_hangar_simbrief_airframe(aircraft_id: str, airframe_id: str) -> dict:
    """Saves a SimBrief Airframe ID / Profile override per installed addon aircraft (or '' for AUTO)."""
    ac_id = str(aircraft_id or "").strip()
    if not ac_id:
        return get_or_scan_hangar_state(force_rescan=False)
    prefs = get_hangar_preferences()
    sb_map = dict(prefs.get("simbrief_airframes") or {})
    norm_id = normalize_simbrief_airframe_id(airframe_id)
    if norm_id:
        sb_map[ac_id] = norm_id
    else:
        sb_map.pop(ac_id, None)
    return save_hangar_preferences({"simbrief_airframes": sb_map})


def toggle_hangar_livery(aircraft_id: str, airline_icao: str, livery_key: str = "") -> dict:
    """
    Toggles an installed scanned livery ON ('INSTALLED') / OFF ('EXCLUDED') for an aircraft.
    Supports both airline-group toggling (`livery_key=""`) and individual tail registration
    toggling (`livery_key="fenix_a320:AFR:FHEPI"`).
    """
    ac_id = str(aircraft_id or "").strip()
    al_icao = str(airline_icao or "").strip().upper()
    indiv_target = str(livery_key or "").strip()
    if not ac_id or not al_icao:
        return get_or_scan_hangar_state(force_rescan=False)

    prefs = get_hangar_preferences()
    disabled_set = set(prefs.get("disabled_liveries", []))
    group_key = f"{ac_id}:{al_icao}"
    group_prefix = f"{group_key}:"

    raw_scan = {}
    if os.path.exists(HANGAR_CACHE_JSON_PATH):
        with _HANGAR_LOCK:
            try:
                with open(HANGAR_CACHE_JSON_PATH, "r", encoding="utf-8") as f:
                    raw_scan = json.load(f)
            except Exception:
                raw_scan = {}

    auto_livs = [
        x for x in (raw_scan.get("liveries_by_aircraft") or {}).get(ac_id, [])
        if isinstance(x, dict) and not x.get("is_manual") and str(x.get("airline_icao") or "").upper() == al_icao
    ]
    all_tail_keys = [
        make_livery_tail_key(ac_id, al_icao, x.get("registration", ""), x.get("title", ""))
        for x in auto_livs
    ]

    if indiv_target:
        # Individual tail registration toggle
        if group_key in disabled_set:
            # Whole airline group was excluded -> re-enable ONLY this clicked tail!
            disabled_set.discard(group_key)
            for tk in all_tail_keys:
                if tk != indiv_target:
                    disabled_set.add(tk)
            disabled_set.discard(indiv_target)
        else:
            if indiv_target in disabled_set:
                disabled_set.discard(indiv_target)
            else:
                disabled_set.add(indiv_target)
                # If every single tail of this airline is now disabled, collapse cleanly to group_key
                if all_tail_keys and all(tk in disabled_set for tk in all_tail_keys):
                    for tk in all_tail_keys:
                        disabled_set.discard(tk)
                    disabled_set.add(group_key)
    else:
        # Whole airline group toggle
        any_enabled = False
        if group_key not in disabled_set:
            if not all_tail_keys:
                any_enabled = True
            else:
                any_enabled = any(tk not in disabled_set for tk in all_tail_keys)

        # Clean per-tail overrides for this airline either way
        disabled_set = {k for k in disabled_set if not k.startswith(group_prefix)}
        if any_enabled:
            disabled_set.add(group_key)
        else:
            disabled_set.discard(group_key)

    return save_hangar_preferences({
        "disabled_liveries": sorted(disabled_set),
    })


def set_hangar_aircraft_hidden(aircraft_id: str, hidden: bool | None = None) -> dict:
    """
    Moves a detected installed aircraft to HIDDEN / Inactive (`hidden=True`) or activates/restores
    it into ACTIVE HANGAR (`hidden=False`). If `hidden is None`, toggles its current active state.
    """
    ac_id = str(aircraft_id or "").strip()
    if not ac_id:
        return get_or_scan_hangar_state(force_rescan=False)

    prefs = get_hangar_preferences()
    hidden_set = set(prefs.get("manual_disabled_aircraft_ids") or [])
    manual_act_set = set(prefs.get("manual_installed_aircraft_ids") or [])

    # Check whether this aircraft is in the auto-active Community detected set
    detected_set: set[str] = set()
    if os.path.exists(HANGAR_CACHE_JSON_PATH):
        with _HANGAR_LOCK:
            try:
                with open(HANGAR_CACHE_JSON_PATH, "r", encoding="utf-8") as f:
                    detected_set = set((json.load(f) or {}).get("detected_aircraft_ids") or [])
            except Exception:
                detected_set = set()

    cat_def = CATALOG_BY_ID.get(ac_id, {})
    is_auto_active_addon = (ac_id in detected_set) and not bool(cat_def.get("catalog_only_until_activated"))
    currently_active = (ac_id not in hidden_set) if is_auto_active_addon else (ac_id in manual_act_set and ac_id not in hidden_set)

    target_hidden = currently_active if hidden is None else bool(hidden)
    if target_hidden:
        if is_auto_active_addon:
            hidden_set.add(ac_id)
            manual_act_set.discard(ac_id)
        else:
            # Catalog/streamed aircraft manually added earlier returns cleanly to ALL INSTALLED without polluting HIDDEN
            manual_act_set.discard(ac_id)
            hidden_set.discard(ac_id)
    else:
        hidden_set.discard(ac_id)
        if not is_auto_active_addon:
            manual_act_set.add(ac_id)

    return save_hangar_preferences({
        "manual_disabled_aircraft_ids": sorted(hidden_set),
        "manual_installed_aircraft_ids": sorted(manual_act_set),
    })


def build_hangar_state_payload(raw_scan: dict) -> dict:
    """
    Combines raw disk + Content.xml scan results with user preferences:
      - Community airliner addons (`detected_aircraft_ids`) default to ACTIVE HANGAR (`is_active=True`)
        unless explicitly hidden (`is_hidden=True`).
      - Official / Streamed / GA MSFS aircraft (`catalog_installed_ids` + `dynamic_aircraft`) appear in
        `ALL INSTALLED` (`is_catalog_inactive=True`) without cluttering ACTIVE HANGAR or HIDDEN, and
        can be activated in 1 click (`+ Add to Hangar`).
      - Cross-matches installed livery registrations against synced SimBrief Saved Airframes.
    """
    prefs = get_hangar_preferences()
    detected_set = set(raw_scan.get("detected_aircraft_ids", []))
    catalog_installed_set = set(raw_scan.get("catalog_installed_ids", []))
    hidden_set = set(prefs.get("manual_disabled_aircraft_ids", []))
    manual_act_set = set(prefs.get("manual_installed_aircraft_ids", []))
    disabled_liv_set = set(prefs.get("disabled_liveries", []))
    user_sb_airframes = prefs.get("simbrief_airframes") or {}
    saved_sb_list, saved_sb_synced_at = load_saved_simbrief_airframes()

    raw_liv_map = dict(raw_scan.get("liveries_by_aircraft") or {})

    # Live Content.xml enrichment (<3 ms) so existing cached Hangar states immediately populate MSFS Library
    live_cxml_dyn: dict[str, dict] = {}
    try:
        settings_now = get_settings()
        active_scan_dirs = [
            (it["path"] if isinstance(it, dict) else str(it).strip())
            for it in (settings_now.get("scan_paths") or [])
            if (isinstance(it, dict) and it.get("enabled", True) and it.get("path")) or (isinstance(it, str) and it.strip())
        ]
        live_cxml_ids, live_cxml_livs = _discover_msfs_content_xml_installed_aircraft(active_scan_dirs, live_cxml_dyn)
        for cid in live_cxml_ids:
            if cid not in detected_set:
                catalog_installed_set.add(cid)
        for cid, s_livs in live_cxml_livs.items():
            cur_l = list(raw_liv_map.get(cid) or [])
            seen_ic = {x.get("airline_icao") for x in cur_l if isinstance(x, dict)}
            for sl in s_livs:
                if sl.get("airline_icao") not in seen_ic:
                    cur_l.append(sl)
                    seen_ic.add(sl.get("airline_icao"))
            raw_liv_map[cid] = cur_l
    except Exception:
        pass

    # Merge BASE_AIRCRAFT_CATALOG with any dynamically discovered Community/Official/Content.xml aircraft
    combined_catalog: list[dict] = list(BASE_AIRCRAFT_CATALOG)
    seen_cat_ids = {c["id"] for c in combined_catalog}
    for dyn_ac in list(raw_scan.get("dynamic_aircraft") or []) + list(live_cxml_dyn.values()):
        if isinstance(dyn_ac, dict) and dyn_ac.get("id") and dyn_ac["id"] not in seen_cat_ids:
            combined_catalog.append(dyn_ac)
            seen_cat_ids.add(dyn_ac["id"])

    auto_active_base_set = {
        c["id"] for c in combined_catalog
        if (c["id"] in detected_set) and not bool(c.get("catalog_only_until_activated"))
    }
    default_active_set = auto_active_base_set - hidden_set

    # Initialize default favorites on first run: star all active auto-detected aircraft!
    fav_list = prefs.get("favorite_aircraft_ids")
    if fav_list is None:
        fav_set = set(default_active_set)
    else:
        fav_set = set(fav_list)

    # Enrich in-memory Saved Airframes with base_type / airline_icao from raw_scan registrations when missing
    ac_icao_lookup = {c["id"]: c.get("icao_type", "") for c in combined_catalog}
    scan_reg_meta: dict[str, tuple[str, str]] = {}
    for s_ac_id, s_livs in raw_liv_map.items():
        s_ic = ac_icao_lookup.get(s_ac_id, "")
        for s_lv in (s_livs or []):
            if isinstance(s_lv, dict) and not s_lv.get("is_manual"):
                nr = normalize_registration(s_lv.get("registration", ""))
                if len(nr) >= 4 and nr not in scan_reg_meta:
                    scan_reg_meta[nr] = (s_ic, str(s_lv.get("airline_icao") or "").strip().upper())
    for sa in saved_sb_list:
        nr = sa.get("norm_reg") or ""
        if nr and nr in scan_reg_meta:
            m_bt, m_al = scan_reg_meta[nr]
            if not sa.get("base_type") and m_bt:
                sa["base_type"] = m_bt
            if not sa.get("airline_icao") and m_al:
                sa["airline_icao"] = m_al

    aircraft_list = []
    all_owned_airline_icaos = set()
    all_owned_route_db_names = set()
    total_livery_count = 0

    all_installed_ids = detected_set | catalog_installed_set | manual_act_set

    for cat_item in combined_catalog:
        ac_id = cat_item["id"]
        if ac_id not in all_installed_ids:
            continue

        ac_icao_type = cat_item.get("icao_type", "A320")
        is_auto_active_addon = ac_id in auto_active_base_set
        if is_auto_active_addon:
            is_hidden = ac_id in hidden_set
            is_active = not is_hidden
            is_catalog_inactive = False
        else:
            if ac_id in manual_act_set and ac_id not in hidden_set:
                is_active = True
                is_hidden = False
                is_catalog_inactive = False
            elif ac_id in hidden_set:
                is_active = False
                is_hidden = True
                is_catalog_inactive = False
            else:
                is_active = False
                is_hidden = False
                is_catalog_inactive = True

        # Keep `is_installed == is_active` so all Dispatch active-hangar queries remain 100% backward-compatible
        is_installed = is_active
        is_favorite = is_active and (ac_id in fav_set)

        # Strictly use actual scanned/installed liveries only, canonicalizing & deduplicating registrations
        # (e.g. 'F-HEPI', 'FHEPI', and 'F HEPI' on the same aircraft/engine config merge cleanly into one 'F-HEPI')
        raw_ac_livs = [dict(x) for x in raw_liv_map.get(ac_id, []) if isinstance(x, dict) and not x.get("is_manual")]
        deduped_list: list[dict] = []
        for x in raw_ac_livs:
            orig_reg = str(x.get("registration") or "").strip()
            if orig_reg and not is_valid_aircraft_registration(orig_reg, allow_unhyphenated_icao=True):
                orig_reg = ""
            canon_reg = format_canonical_registration(orig_reg) if orig_reg else ""
            norm_r = normalize_registration(canon_reg)
            x["registration"] = canon_reg
            x["_orig_reg"] = orig_reg
            a_ic = str(x.get("airline_icao") or "").strip().upper()
            if a_ic in AIRLINE_KNOWLEDGE_BASE:
                kb_meta = AIRLINE_KNOWLEDGE_BASE[a_ic]
                x["airline_name"] = kb_meta["name"]
                if kb_meta.get("iata"):
                    x["airline_iata"] = kb_meta["iata"]
                if kb_meta.get("route_db_names"):
                    x["route_db_names"] = list(kb_meta["route_db_names"])
            elif not x.get("airline_iata") and x.get("airline_name"):
                iata_lookup = _get_airlines_iata_map()
                al_nm_clean = str(x.get("airline_name") or "").strip()
                matched_ia = iata_lookup.get(al_nm_clean)
                if not matched_ia:
                    low_nm = al_nm_clean.lower()
                    for k_nm, v_ia in iata_lookup.items():
                        if k_nm.lower() == low_nm:
                            matched_ia = v_ia
                            break
                if matched_ia:
                    x["airline_iata"] = matched_ia
            eng_v = str(x.get("engine_variant") or "").strip().upper()
            wt_v = "SL" if str(x.get("wingtip_variant") or "").strip().upper() == "SL" else (
                str(x.get("wingtip_variant") or "").strip().upper() or "WT"
            )

            matched_existing = None
            for ex in deduped_list:
                ex_aic = str(ex.get("airline_icao") or "").strip().upper()
                if ex_aic != a_ic:
                    continue
                ex_norm_r = normalize_registration(ex.get("registration") or "")
                if norm_r:
                    if ex_norm_r != norm_r:
                        continue
                    ex_eng = str(ex.get("engine_variant") or "").strip().upper()
                    ex_wt = "SL" if str(ex.get("wingtip_variant") or "").strip().upper() == "SL" else "WT"
                    cur_wt = "SL" if wt_v == "SL" else "WT"
                    # Same tail + identical engine/wingtip OR one entry lacked explicit engine metadata
                    if (ex_eng == eng_v and ex_wt == cur_wt) or not ex_eng or not eng_v:
                        matched_existing = ex
                        break
                else:
                    if not ex_norm_r and str(ex.get("title") or "").strip().lower() == str(x.get("title") or "").strip().lower():
                        matched_existing = ex
                        break

            if matched_existing is None:
                deduped_list.append(x)
            else:
                # Merge metadata into matched_existing (keeping canonical hyphenated reg, richer engine/SL tags, and selcal)
                if not matched_existing.get("engine_variant") and eng_v:
                    matched_existing["engine_variant"] = eng_v
                    matched_existing["wingtip_variant"] = x.get("wingtip_variant") or wt_v
                elif matched_existing.get("wingtip_variant") != "SL" and wt_v == "SL" and (
                    not eng_v or eng_v == str(matched_existing.get("engine_variant") or "").strip().upper()
                ):
                    matched_existing["wingtip_variant"] = "SL"
                if not matched_existing.get("selcal") and x.get("selcal"):
                    matched_existing["selcal"] = x["selcal"]
                if "-" in orig_reg and "-" not in str(matched_existing.get("_orig_reg") or ""):
                    matched_existing["_orig_reg"] = orig_reg
                    if x.get("title"):
                        matched_existing["title"] = x["title"]

        ac_liveries = []
        for v in deduped_list:
            v.pop("_orig_reg", None)
            ac_liveries.append(v)

        # Sort liveries by airline_name then registration
        ac_liveries.sort(key=lambda x: (x.get("airline_name", ""), x.get("registration", ""), x.get("title", "")))

        unique_airlines_for_ac = {}
        enabled_ac_livery_count = 0
        used_indiv_keys: set[str] = set()
        for liv in ac_liveries:
            a_icao = liv["airline_icao"]
            group_key = f"{ac_id}:{a_icao}"
            indiv_key = make_livery_tail_key(ac_id, a_icao, liv.get("registration", ""), liv.get("title", ""))
            if indiv_key in used_indiv_keys:
                eng_sfx = str(liv.get("engine_variant") or "ALT").strip().upper()
                wt_sfx = "SL" if str(liv.get("wingtip_variant") or "").strip().upper() == "SL" else "WT"
                indiv_key = f"{indiv_key}:{eng_sfx}_{wt_sfx}"
            used_indiv_keys.add(indiv_key)
            is_liv_enabled = (group_key not in disabled_liv_set) and (indiv_key not in disabled_liv_set)
            liv["livery_key"] = indiv_key
            liv["norm_reg"] = normalize_registration(liv.get("registration", ""))
            liv["is_enabled"] = is_liv_enabled

            sb_match = match_saved_simbrief_airframe(ac_icao_type, liv.get("registration", ""), saved_sb_list)
            liv["simbrief_saved_match"] = sb_match

            if is_liv_enabled:
                enabled_ac_livery_count += 1
            if a_icao not in unique_airlines_for_ac:
                unique_airlines_for_ac[a_icao] = {
                    "airline_icao": a_icao,
                    "airline_iata": liv.get("airline_iata", ""),
                    "airline_name": liv.get("airline_name", a_icao),
                    "route_db_names": liv.get("route_db_names", []),
                    "count": 0,
                    "enabled_count": 0,
                    "registrations": [],
                    "selcals": [],
                    "engine_variants": [],
                    "wingtip_variants": [],
                    "simbrief_matched_regs": [],
                    "is_enabled": False,
                }
            grp = unique_airlines_for_ac[a_icao]
            grp["count"] += 1
            if is_liv_enabled:
                grp["enabled_count"] += 1
                grp["is_enabled"] = True
            if liv.get("registration") and liv["registration"] not in grp["registrations"]:
                grp["registrations"].append(liv["registration"])
            if liv.get("selcal") and liv["selcal"] not in grp["selcals"]:
                grp["selcals"].append(liv["selcal"])
            if liv.get("engine_variant") and liv["engine_variant"] not in grp["engine_variants"]:
                grp["engine_variants"].append(liv["engine_variant"])
            if liv.get("wingtip_variant") and liv["wingtip_variant"] not in grp["wingtip_variants"]:
                grp["wingtip_variants"].append(liv["wingtip_variant"])
            if sb_match and liv.get("registration") and liv["registration"] not in grp["simbrief_matched_regs"]:
                grp["simbrief_matched_regs"].append(liv["registration"])

            if is_active and is_liv_enabled:
                all_owned_airline_icaos.add(a_icao)
                for rname in liv.get("route_db_names", []):
                    all_owned_route_db_names.add(rname)

        if is_active:
            total_livery_count += enabled_ac_livery_count

        default_basetype, default_sb_type = resolve_simbrief_airframe_spec(
            ac_id, ac_icao_type, "", "", user_sb_airframes, "", saved_sb_list
        )
        type_saved_airframes = get_saved_airframes_for_aircraft(ac_icao_type, saved_sb_list)

        aircraft_list.append({
            **cat_item,
            "is_auto_detected": is_auto_active_addon,
            "is_manual_added": ac_id in manual_act_set,
            "is_detected_on_disk": True,
            "is_catalog_inactive": is_catalog_inactive,
            "is_active": is_active,
            "is_hidden": is_hidden,
            "is_installed": is_installed,
            "is_favorite": is_favorite,
            "simbrief_airframe_id": user_sb_airframes.get(ac_id, ""),
            "simbrief_default_basetype": default_basetype,
            "simbrief_default_type": default_sb_type,
            "simbrief_presets": OFFICIAL_SIMBRIEF_AIRFRAME_PRESETS.get(ac_id, []),
            "simbrief_saved_airframes": type_saved_airframes,
            "livery_count": enabled_ac_livery_count,
            "total_detected_livery_count": len(ac_liveries),
            "airline_count": sum(1 for v in unique_airlines_for_ac.values() if v.get("is_enabled", False)),
            "airlines": list(unique_airlines_for_ac.values()),
            "liveries": ac_liveries,
        })

    # Sort aircraft: Active first, Favorites first, Airliners before GA, then by name
    cat_rank = {"Narrowbody": 0, "Widebody": 1, "Regional": 2, "Turboprop": 3, "Business Jet": 4, "Transport": 5, "General Aviation": 6, "Historic": 7, "Special": 8}
    aircraft_list.sort(key=lambda x: (not x["is_active"], not x["is_favorite"], cat_rank.get(x.get("category", ""), 9), x["name"]))

    known_airlines_dropdown = sorted(
        [
            {"icao": kb["icao"], "iata": kb["iata"], "name": kb["name"]}
            for kb in AIRLINE_KNOWLEDGE_BASE.values()
        ],
        key=lambda x: x["name"],
    )

    active_ac_count = sum(1 for a in aircraft_list if a["is_active"])
    hidden_ac_count = sum(1 for a in aircraft_list if a["is_hidden"])
    fav_ac_count = sum(1 for a in aircraft_list if a["is_active"] and a["is_favorite"])
    all_installed_count = len(aircraft_list)

    return {
        "status": "ok",
        "scanned_at": raw_scan.get("scanned_at", ""),
        "scan_duration_ms": raw_scan.get("scan_duration_ms", 0),
        "installed_aircraft_count": active_ac_count,
        "active_aircraft_count": active_ac_count,
        "all_installed_aircraft_count": all_installed_count,
        "hidden_aircraft_count": hidden_ac_count,
        "favorite_aircraft_count": fav_ac_count,
        "hidden_aircraft_ids": sorted(a["id"] for a in aircraft_list if a["is_hidden"]),
        "total_livery_count": total_livery_count,
        "owned_airline_count": len(all_owned_airline_icaos),
        "owned_airline_icaos": sorted(all_owned_airline_icaos),
        "owned_route_db_names": sorted(all_owned_route_db_names),
        "simbrief_airframes": dict(user_sb_airframes),
        "saved_simbrief_airframes": saved_sb_list,
        "saved_simbrief_airframes_synced_at": saved_sb_synced_at,
        "aircraft": aircraft_list,
        "known_airlines": known_airlines_dropdown,
    }


def get_or_scan_hangar_state(force_rescan: bool = False, check_disk: bool = True) -> dict:
    """
    Returns cached Hangar state if available and still matching the live disk fingerprint of
    aircraft/livery packages (Community, Fenix/iniBuilds/PMDG livery packs, Official/Streamed).
    Automatically rescans whenever liveries or aircraft were added, removed, or updated.
    """
    global _LAST_FP_CHECK_TS
    with _HANGAR_SCAN_LOCK:
        if not force_rescan and os.path.exists(HANGAR_CACHE_JSON_PATH):
            raw_scan = None
            with _HANGAR_LOCK:
                try:
                    with open(HANGAR_CACHE_JSON_PATH, "r", encoding="utf-8") as f:
                        raw_scan = json.load(f)
                except Exception:
                    raw_scan = None
            if (
                isinstance(raw_scan, dict)
                and "detected_aircraft_ids" in raw_scan
                and raw_scan.get("schema_version") == 2
            ):
                if not check_disk:
                    return build_hangar_state_payload(raw_scan)
                now = time.time()
                cached_fp = str(raw_scan.get("packages_fingerprint") or "").strip()
                need_fp_check = (
                    (not cached_fp)
                    or (_LAST_FP_CHECK_TS <= 0.0)
                    or ((now - _LAST_FP_CHECK_TS) >= _FP_CHECK_COOLDOWN_SEC)
                )
                if not need_fp_check:
                    return build_hangar_state_payload(raw_scan)
                try:
                    live_fp = _compute_hangar_packages_fingerprint()
                except Exception:
                    live_fp = cached_fp
                if cached_fp and live_fp == cached_fp:
                    _LAST_FP_CHECK_TS = now
                    return build_hangar_state_payload(raw_scan)
                print("[HangarScanner] Aircraft/livery changes detected on disk — auto-rescanning Hangar...")
        return _scan_hangar_packages_locked()


get_hangar_state = get_or_scan_hangar_state


# ==============================================================================
# 5. MULTI-SOURCE AIRLINE LOGO RESOLVER & LOCAL DISK CACHE (%APPDATA%\SceneryX)
# ==============================================================================
AIRLINE_LOGOS_CACHE_DIR = os.path.join(USER_DATA_DIR, "airline_logos")
_LOGO_FETCH_LOCK = threading.RLock()


def _sanitize_logo_cache_key(raw_key: str) -> str:
    cleaned = re.sub(r"[^A-Z0-9_-]", "_", str(raw_key or "").strip().upper())
    return cleaned[:48] or "UNKNOWN"


_REASSIGNED_HISTORIC_ICAOS = {"BER", "AZA", "AMC", "GWI", "GMI", "SLK", "THD", "RGE", "AIJ", "BMA", "ISK", "CYA"}


def _build_remote_logo_candidate_urls(icao: str = "", iata: str = "") -> list[str]:
    ic = str(icao or "").strip().upper()
    ia = str(iata or "").strip().upper()
    urls: list[str] = []
    if ic in _REASSIGNED_HISTORIC_ICAOS and len(ic) == 3 and ic.isalpha():
        urls.append(f"https://raw.githubusercontent.com/Jxck-S/airline-logos/main/fr24_banners/{ic}.png")
        urls.append(f"https://raw.githubusercontent.com/sexym0nk3y/airline-logos/main/logos/{ic}.png")
        urls.append(f"https://raw.githubusercontent.com/Jxck-S/airline-logos/main/radarbox_logos/{ic}.png")
        return urls
    if len(ia) == 2 and ia.isalnum():
        urls.append(f"https://pics.avs.io/300/100/{ia}.png")
    if len(ic) == 3 and ic.isalpha():
        urls.append(f"https://raw.githubusercontent.com/Jxck-S/airline-logos/main/fr24_banners/{ic}.png")
    if len(ia) == 2 and ia.isalnum():
        urls.append(f"https://images.kiwi.com/airlines/128x128/{ia}.png")
    if len(ic) == 3 and ic.isalpha():
        urls.append(f"https://raw.githubusercontent.com/sexym0nk3y/airline-logos/main/logos/{ic}.png")
        urls.append(f"https://raw.githubusercontent.com/Jxck-S/airline-logos/main/radarbox_logos/{ic}.png")
    return urls


def _fetch_and_cache_single_airline_logo(cache_key: str, icao: str = "", iata: str = "") -> str:
    import base64
    import urllib.request

    safe_key = _sanitize_logo_cache_key(cache_key)
    os.makedirs(AIRLINE_LOGOS_CACHE_DIR, exist_ok=True)
    disk_path = os.path.join(AIRLINE_LOGOS_CACHE_DIR, f"{safe_key}.png")

    if os.path.isfile(disk_path) and os.path.getsize(disk_path) > 350:
        try:
            with open(disk_path, "rb") as f:
                raw = f.read()
            if raw[:4] == b"\x89PNG":
                return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
        except Exception:
            pass

    for url in _build_remote_logo_candidate_urls(icao=icao, iata=iata):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 SceneryX/2.0"})
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                data = resp.read()
                if resp.status == 200 and len(data) > 350 and data[:4] == b"\x89PNG":
                    tmp_path = f"{disk_path}.tmp.{threading.get_ident()}"
                    try:
                        with open(tmp_path, "wb") as wf:
                            wf.write(data)
                        os.replace(tmp_path, disk_path)
                    except Exception:
                        try:
                            if os.path.exists(tmp_path):
                                os.remove(tmp_path)
                        except Exception:
                            pass
                    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")
        except Exception:
            continue
    return ""


def get_or_cache_airline_logos(items: list | None = None, allow_network: bool = True) -> dict:
    """
    Resolves airline logos from `%APPDATA%\\SceneryX\\airline_logos` first (0ms offline),
    fetching & persisting missing PNGs concurrently from multi-source ICAO/IATA providers.
    """
    import base64
    from concurrent.futures import ThreadPoolExecutor

    if not isinstance(items, list) or not items:
        return {"status": "ok", "logos": {}}

    os.makedirs(AIRLINE_LOGOS_CACHE_DIR, exist_ok=True)
    results: dict[str, str] = {}
    to_fetch: list[tuple[str, str, str, str]] = []

    for entry in items[:80]:
        if not isinstance(entry, dict):
            continue
        raw_key = str(entry.get("key") or entry.get("icao") or entry.get("iata") or entry.get("name") or "").strip()
        if not raw_key:
            continue
        ic = str(entry.get("icao") or "").strip().upper()
        ia = str(entry.get("iata") or "").strip().upper()
        if ic in AIRLINE_KNOWLEDGE_BASE and not ia:
            ia = AIRLINE_KNOWLEDGE_BASE[ic].get("iata", "")
        safe_key = _sanitize_logo_cache_key(ic or ia or raw_key)
        disk_path = os.path.join(AIRLINE_LOGOS_CACHE_DIR, f"{safe_key}.png")
        if os.path.isfile(disk_path) and os.path.getsize(disk_path) > 350:
            try:
                with open(disk_path, "rb") as f:
                    raw = f.read()
                if raw[:4] == b"\x89PNG":
                    results[raw_key] = "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
                    continue
            except Exception:
                pass
        if allow_network and (ic or ia):
            to_fetch.append((raw_key, safe_key, ic, ia))

    if to_fetch and allow_network:
        max_workers = min(6, len(to_fetch))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = {
                pool.submit(_fetch_and_cache_single_airline_logo, safe_k, ic, ia): orig_k
                for (orig_k, safe_k, ic, ia) in to_fetch
            }
            for fut, orig_k in futs.items():
                try:
                    data_uri = fut.result(timeout=6.0)
                    if data_uri:
                        results[orig_k] = data_uri
                except Exception:
                    pass

    return {"status": "ok", "logos": results}
