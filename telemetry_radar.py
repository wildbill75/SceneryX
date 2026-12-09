#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
Scenery X 2.0 — Mini-Batch 16B: Companion Process Footprint Radar,
Community Heavy Mod Scanner & SQLite Historical Benchmark Store (`telemetry_runs`).

Design invariants:
- External process sampling runs lazily every 8.0s on a low-priority daemon thread
  (< 0.2% CPU overhead, zero impact on MSFS MainThread).
- Single-pass snapshot runs in < 40 ms.
- Community heavy mod scanner inspects active (non-.disabled, non-UserDisabled)
  packages without walking large folder trees (uses Scenery X folder_sizes.json cache).
- SQLite `telemetry_runs` runs in WAL mode under %APPDATA%\SceneryX\telemetry_history.db
  (accepts explicit db_path override for isolated testing).
- All diagnostic text is strictly English and free of middle-dot separators.
"""

from __future__ import annotations

import ctypes
import fnmatch
import json
import os
import re
import sqlite3
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

try:
    import psutil
except Exception:
    psutil = None

_DB_LOCK = threading.RLock()

# ============================================================================
# 1. EXTERNAL COMPANION PROCESS SIGNATURES (SAMPLED EVERY 8 SECONDS)
# ============================================================================

COMPANION_PROCESS_SPECS: List[Dict[str, Any]] = [
    {
        "key": "gsx_couatl",
        "display_name": "GSX Pro (Couatl)",
        "category": "GROUND_RAMP",
        "patterns": ("couatl64_msfs.exe", "couatl64_msfs2024.exe", "couatl64*.exe"),
    },
    {
        "key": "fenix_systems",
        "display_name": "Fenix Aircraft Systems",
        "category": "AIRCRAFT_SYSTEMS",
        "patterns": ("fenixsystem.exe", "fenixbootstrapper.exe", "fnx*.exe"),
    },
    {
        "key": "beyond_atc",
        "display_name": "BeyondATC",
        "category": "AI_ATC_TRAFFIC",
        "patterns": ("beyondatc.exe", "beyondatc*.exe"),
    },
    {
        "key": "say_intentions",
        "display_name": "SayIntentions.AI",
        "category": "AI_ATC_TRAFFIC",
        "patterns": ("sayintentions*.exe",),
    },
    {
        "key": "fsltl_injector",
        "display_name": "FSLTL Traffic Injector",
        "category": "AI_ATC_TRAFFIC",
        "patterns": ("fsltl-trafficinjector.exe", "fsltl*injector*.exe"),
    },
    {
        "key": "aig_traffic",
        "display_name": "AIG Traffic Controller",
        "category": "AI_ATC_TRAFFIC",
        "patterns": ("aigtech*.exe",),
    },
    {
        "key": "vpilot",
        "display_name": "vPilot (VATSIM)",
        "category": "AI_ATC_TRAFFIC",
        "patterns": ("vpilot.exe",),
    },
    {
        "key": "fs2crew",
        "display_name": "FS2Crew",
        "category": "CREW_UTILITY",
        "patterns": ("fs2crew*.exe",),
    },
    {
        "key": "simapppro",
        "display_name": "SimAppPro (WinWing)",
        "category": "HARDWARE_UTILITY",
        "patterns": ("simapppro.exe",),
    },
    {
        "key": "pimax_client",
        "display_name": "Pimax Play / Client",
        "category": "VR_RUNTIME",
        "patterns": ("pimaxclient*.exe", "pi_server*.exe"),
    },
    {
        "key": "openxr_tools",
        "display_name": "OpenXR Runtime / Toolkit",
        "category": "VR_RUNTIME",
        "patterns": ("openxr*.exe",),
    },
]

# Pre-compile lowercased exact vs glob matchers for ultra-fast (< 20 ms) process scans
_COMPANION_EXACT_MAP: Dict[str, Dict[str, Any]] = {}
_COMPANION_GLOB_LIST: List[Tuple[str, Dict[str, Any]]] = []
for _spec in COMPANION_PROCESS_SPECS:
    for _pat in _spec["patterns"]:
        _pl = _pat.lower()
        if "*" in _pl or "?" in _pl:
            _COMPANION_GLOB_LIST.append((_pl, _spec))
        else:
            _COMPANION_EXACT_MAP[_pl] = _spec


def _match_companion_spec(exe_name: str) -> Optional[Dict[str, Any]]:
    if not exe_name:
        return None
    low = exe_name.strip().lower()
    hit = _COMPANION_EXACT_MAP.get(low)
    if hit is not None:
        return hit
    for pat, spec in _COMPANION_GLOB_LIST:
        if fnmatch.fnmatchcase(low, pat):
            return spec
    return None


def _set_current_thread_low_priority() -> None:
    """Drops the sampler thread to BELOW_NORMAL priority on Windows so it never competes with MSFS."""
    if os.name != "nt":
        return
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetCurrentThread()
        # THREAD_PRIORITY_BELOW_NORMAL = -1
        kernel32.SetThreadPriority(handle, -1)
    except Exception:
        pass


def sample_companion_processes_once(
    proc_cache: Optional[Dict[int, Any]] = None,
) -> Dict[str, Dict[str, Any]]:
    """
    Performs one ultra-lightweight snapshot of active flight-sim companion .exe processes.
    Uses a persistent PID -> psutil.Process cache so cpu_percent(interval=None) yields accurate
    non-blocking delta CPU% normalized across logical CPU cores.
    Runs in < 40 ms on typical Windows systems.
    """
    if psutil is None:
        return {}

    cpu_count = max(1, int(os.cpu_count() or 1))
    cache = proc_cache if proc_cache is not None else {}
    live_pids: set = set()
    grouped: Dict[str, Dict[str, Any]] = {}

    try:
        # Query ONLY ['pid', 'name'] across all OS processes (~4-8 ms total on Windows),
        # then call memory_info() & cpu_percent() ONLY on matched flight-sim companions!
        for proc in psutil.process_iter(attrs=["pid", "name"]):
            info = proc.info
            name = info.get("name") or ""
            spec = _match_companion_spec(name)
            if spec is None:
                continue

            pid = int(info.get("pid") or 0)
            if pid <= 0:
                continue
            live_pids.add(pid)

            cached_proc = cache.get(pid)
            if cached_proc is None:
                cached_proc = proc
                cache[pid] = cached_proc
                try:
                    # Prime baseline cpu_times without blocking
                    cached_proc.cpu_percent(interval=None)
                    norm_cpu = 0.0
                except Exception:
                    norm_cpu = 0.0
            else:
                try:
                    raw_cpu = float(cached_proc.cpu_percent(interval=None) or 0.0)
                    norm_cpu = round(min(100.0, max(0.0, raw_cpu / cpu_count)), 2)
                except Exception:
                    norm_cpu = 0.0

            try:
                mem_info = cached_proc.memory_info()
                ram_mb = round((float(mem_info.rss) / (1024.0 * 1024.0)), 1) if mem_info else 0.0
            except Exception:
                ram_mb = 0.0

            key = spec["key"]
            entry = grouped.get(key)
            if entry is None:
                entry = {
                    "key": key,
                    "display_name": spec["display_name"],
                    "category": spec["category"],
                    "exe_names": [],
                    "pids": [],
                    "cpu_pct": 0.0,
                    "ram_mb": 0.0,
                }
                grouped[key] = entry
            if name not in entry["exe_names"]:
                entry["exe_names"].append(name)
            entry["pids"].append(pid)
            entry["cpu_pct"] = round(entry["cpu_pct"] + norm_cpu, 2)
            entry["ram_mb"] = round(entry["ram_mb"] + ram_mb, 1)
    except Exception:
        pass

    # Prune dead PIDs from persistent cache
    if proc_cache is not None:
        for stale_pid in list(cache.keys()):
            if stale_pid not in live_pids:
                cache.pop(stale_pid, None)

    return grouped


class CompanionProcessSampler:
    """
    Background low-priority daemon sampler that polls active flight-sim companion
    executables every `interval_sec` (default 8.0s) with negligible (< 0.2%) CPU overhead.
    """

    def __init__(
        self,
        interval_sec: float = 8.0,
        is_ground_phase_fn: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.interval_sec = max(2.0, float(interval_sec))
        self._is_ground_phase_fn = is_ground_phase_fn
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._proc_cache: Dict[int, Any] = {}
        self._stats: Dict[str, Dict[str, Any]] = {}
        self._tick_count: int = 0
        self._last_sample_ms: float = 0.0

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="SceneryX-CompanionRadar-8s",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 1.5) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._thread = None

    def _record_tick(self, snapshot: Dict[str, Dict[str, Any]], is_ground: bool) -> None:
        with self._lock:
            self._tick_count += 1
            for key, item in snapshot.items():
                st = self._stats.get(key)
                if st is None:
                    st = {
                        "key": key,
                        "display_name": item["display_name"],
                        "category": item["category"],
                        "exe_names": list(item["exe_names"]),
                        "samples_count": 0,
                        "cpu_sum": 0.0,
                        "cpu_peak": 0.0,
                        "gate_taxi_cpu_peak": 0.0,
                        "ram_sum": 0.0,
                        "ram_peak": 0.0,
                    }
                    self._stats[key] = st
                else:
                    for ex in item["exe_names"]:
                        if ex not in st["exe_names"]:
                            st["exe_names"].append(ex)

                cpu_v = float(item.get("cpu_pct") or 0.0)
                ram_v = float(item.get("ram_mb") or 0.0)
                st["samples_count"] += 1
                st["cpu_sum"] += cpu_v
                if cpu_v > st["cpu_peak"]:
                    st["cpu_peak"] = cpu_v
                if is_ground and cpu_v > st["gate_taxi_cpu_peak"]:
                    st["gate_taxi_cpu_peak"] = cpu_v
                st["ram_sum"] += ram_v
                if ram_v > st["ram_peak"]:
                    st["ram_peak"] = ram_v

    def sample_now(self) -> Dict[str, Dict[str, Any]]:
        t0 = time.perf_counter()
        snap = sample_companion_processes_once(self._proc_cache)
        self._last_sample_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        is_ground = True
        if self._is_ground_phase_fn is not None:
            try:
                is_ground = bool(self._is_ground_phase_fn())
            except Exception:
                is_ground = True
        self._record_tick(snap, is_ground=is_ground)
        return snap

    def _run_loop(self) -> None:
        _set_current_thread_low_priority()
        # First pass primes CPU deltas immediately
        try:
            self.sample_now()
        except Exception:
            pass
        while not self._stop_event.wait(self.interval_sec):
            try:
                self.sample_now()
            except Exception:
                pass

    def get_summary(self) -> List[Dict[str, Any]]:
        with self._lock:
            out: List[Dict[str, Any]] = []
            for st in self._stats.values():
                cnt = max(1, int(st["samples_count"]))
                out.append({
                    "key": st["key"],
                    "display_name": st["display_name"],
                    "category": st["category"],
                    "exe_names": list(st["exe_names"]),
                    "samples_count": st["samples_count"],
                    "cpu_pct_avg": round(st["cpu_sum"] / cnt, 2),
                    "cpu_pct_peak": round(st["cpu_peak"], 2),
                    "gate_taxi_cpu_pct_peak": round(st["gate_taxi_cpu_peak"], 2),
                    "ram_mb_avg": round(st["ram_sum"] / cnt, 1),
                    "ram_mb_peak": round(st["ram_peak"], 1),
                })
            out.sort(
                key=lambda x: (
                    -float(x["gate_taxi_cpu_pct_peak"]),
                    -float(x["cpu_pct_peak"]),
                    -float(x["ram_mb_peak"]),
                    x["key"],
                )
            )
            return out


# ============================================================================
# 2. INTERNAL `Community` HEAVY MOD SCANNER (APRON LIFE, GSX, TRAFFIC, GLOBAL)
# ============================================================================

HEAVY_COMMUNITY_MOD_RULES: List[Dict[str, Any]] = [
    {
        "mod_key": "apron_life",
        "display_name": "Apron Life / Ramp Life",
        "category": "GROUND_ANIMATION",
        "folder_globs": (
            "*apron-life*",
            "*apronlife*",
            "*airport-life*",
            "*ground-life*",
            "*living-world*",
        ),
        "exclude_globs": ("*seafront*", "*gaist*", "*vessel*", "*ship*"),
        "manifest_keywords": ("apron life", "apronlife", "airport life", "ground life", "living world"),
        "manifest_exclude": ("seafront", "vessels", "shipping", "maritime"),
        "impact_hint": "High ramp SimObject & MainThread draw-call multiplier at dense gates.",
    },
    {
        "mod_key": "gsx_world",
        "display_name": "GSX Pro / World of Jetways",
        "category": "GROUND_ANIMATION",
        "folder_globs": ("fsdreamteam-gsx-*",),
        "exclude_globs": (),
        "manifest_keywords": (),
        "manifest_exclude": (),
        "impact_hint": "Animated ground vehicles, passengers, and jetway SimObjects at terminal stands.",
    },
    {
        "mod_key": "fsltl_traffic_base",
        "display_name": "FSLTL Traffic Base",
        "category": "AI_TRAFFIC",
        "folder_globs": ("*fsltl-traffic-base*",),
        "exclude_globs": (),
        "manifest_keywords": ("fsltl traffic base",),
        "manifest_exclude": (),
        "impact_hint": "AI aircraft 4K liveries & SimObjects adding VRAM and MainThread load at busy hubs.",
    },
    {
        "mod_key": "aig_ai_traffic",
        "display_name": "AIG AI Traffic",
        "category": "AI_TRAFFIC",
        "folder_globs": ("*aig-aitraffic*", "*aig-traffic*"),
        "exclude_globs": (),
        "manifest_keywords": ("aig ai traffic", "aig-aitraffic"),
        "manifest_exclude": (),
        "impact_hint": "High-density AI aircraft fleet & SimObject animations at major hubs.",
    },
    {
        "mod_key": "justflight_traffic",
        "display_name": "Just Flight FS Traffic",
        "category": "AI_TRAFFIC",
        "folder_globs": ("*justflight-aircraft-traffic*", "*justflight-fstraffic*"),
        "exclude_globs": (),
        "manifest_keywords": ("just flight fs traffic", "fs traffic"),
        "manifest_exclude": (),
        "impact_hint": "AI traffic models & airport ground movements consuming MainThread & VRAM.",
    },
    {
        "mod_key": "global_ship_traffic",
        "display_name": "Global Ship Traffic (GAIST / Seafront)",
        "category": "GLOBAL_SIMOBJECTS",
        "folder_globs": ("*gaist*", "*seafront*"),
        "exclude_globs": (),
        "manifest_keywords": ("global ai ship traffic", "vessels: global shipping"),
        "manifest_exclude": (),
        "impact_hint": "Global maritime SimObjects active near coastal airports (e.g. NYC, London, Tokyo).",
    },
    {
        "mod_key": "global_tree_season_mod",
        "display_name": "Global Trees / Seasons Mod (Bijan)",
        "category": "GLOBAL_SCENERY",
        "folder_globs": ("*bijan*", "*global-trees*", "*accuseason*", "*trees-lod*"),
        "exclude_globs": (),
        "manifest_keywords": ("bijan", "4 season pack", "seasons enhanced"),
        "manifest_exclude": (),
        "impact_hint": "Custom global vegetation meshes increasing GPU/VRAM & TLOD pressure.",
    },
]

_SIZE_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(TB|GB|MB|KB|B)", re.IGNORECASE)


def _parse_size_to_mb(val: Any) -> float:
    if isinstance(val, (int, float)):
        return round(float(val), 2)
    s = str(val or "").strip()
    m = _SIZE_RE.search(s)
    if not m:
        return 0.0
    num = float(m.group(1))
    u = m.group(2).upper()
    if u == "TB":
        return round(num * 1024.0 * 1024.0, 2)
    if u == "GB":
        return round(num * 1024.0, 2)
    if u == "MB":
        return round(num, 2)
    if u == "KB":
        return round(num / 1024.0, 2)
    return round(num / (1024.0 * 1024.0), 4)


def _get_sceneryx_appdata_dir() -> str:
    appdata = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    user_dir = os.path.join(appdata, "SceneryX")
    os.makedirs(user_dir, exist_ok=True)
    return user_dir


def _load_folder_sizes_lookup() -> Dict[str, Tuple[float, str]]:
    out: Dict[str, Tuple[float, str]] = {}
    p = os.path.join(_get_sceneryx_appdata_dir(), "folder_sizes.json")
    if not os.path.isfile(p):
        return out
    try:
        with open(p, "r", encoding="utf-8", errors="ignore") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            for k, v in raw.items():
                clean_k = str(k).lower()
                if clean_k.endswith(".disabled"):
                    clean_k = clean_k[:-9]
                sz_str = str(v.get("size_str") or "") if isinstance(v, dict) else str(v or "")
                sz_mb = _parse_size_to_mb(sz_str)
                if clean_k not in out or sz_mb > out[clean_k][0]:
                    out[clean_k] = (sz_mb, sz_str)
    except Exception:
        pass
    return out


def _load_user_disabled_packages_from_content_xml() -> set:
    """Returns lowercased package names marked active='UserDisabled' or 'false' in MSFS Content.xml."""
    disabled: set = set()
    xml_paths: List[str] = []
    try:
        import scanner as _sc
        xml_paths = list(_sc.get_content_xml_paths() or [])
    except Exception:
        local_appdata = os.environ.get("LOCALAPPDATA", "")
        lim = os.path.join(local_appdata, r"Packages\Microsoft.Limitless_8wekyb3d8bbwe\LocalCache")
        if os.path.isdir(lim):
            for sub in os.listdir(lim):
                cand = os.path.join(lim, sub, "Content.xml")
                if os.path.isfile(cand):
                    xml_paths.append(cand)
            root_xml = os.path.join(lim, "Content.xml")
            if os.path.isfile(root_xml):
                xml_paths.append(root_xml)

    for xp in xml_paths:
        if not os.path.isfile(xp):
            continue
        try:
            tree = ET.parse(xp)
            root = tree.getroot()
            for elem in root.findall("Package"):
                active = str(elem.get("active") or "").strip().lower()
                if active in ("userdisabled", "false", "disabled", "off", "0"):
                    name = str(elem.get("name") or "").strip().lower()
                    if name:
                        disabled.add(name)
                        # Strip standard MSFS Content.xml prefix (e.g. community- / communityfs24-)
                        stripped = re.sub(r"^(?:community|official)(?:fs20|fs24)?[-_]", "", name)
                        if stripped:
                            disabled.add(stripped)
        except Exception:
            continue
    return disabled


def get_active_community_directories() -> List[str]:
    """Resolves enabled MSFS Community directories from Scenery X settings.json (with safe defaults)."""
    dirs: List[str] = []
    seen: set = set()

    settings_path = os.path.join(_get_sceneryx_appdata_dir(), "settings.json")
    if os.path.isfile(settings_path):
        try:
            with open(settings_path, "r", encoding="utf-8", errors="ignore") as f:
                st = json.load(f)
            for sp in st.get("scan_paths") or []:
                if not isinstance(sp, dict) or sp.get("enabled") is False:
                    continue
                name_l = str(sp.get("name") or "").lower()
                path_s = str(sp.get("path") or "").strip()
                if not path_s or not os.path.isdir(path_s):
                    continue
                if "community" in name_l or "community" in os.path.basename(path_s).lower():
                    norm = os.path.normcase(os.path.abspath(path_s))
                    if norm not in seen:
                        seen.add(norm)
                        dirs.append(path_s)
        except Exception:
            pass

    if not dirs:
        local_appdata = os.environ.get("LOCALAPPDATA", "")
        appdata = os.environ.get("APPDATA", "")
        active_sim_t = "2024"
        try:
            import scanner as _sc_t
            active_sim_t = _sc_t.get_active_sim()
        except Exception:
            pass
        cands_24 = [
            os.path.join(local_appdata, r"Packages\Microsoft.Limitless_8wekyb3d8bbwe\LocalCache\Packages\Community"),
            os.path.join(local_appdata, r"Packages\Microsoft.Limitless_8wekyb3d8bbwe\LocalCache\Packages\Community2024"),
            os.path.join(appdata, r"Microsoft Flight Simulator 2024\Packages\Community"),
        ]
        cands_20 = [
            os.path.join(local_appdata, r"Packages\Microsoft.FlightSimulator_8wekyb3d8bbwe\LocalCache\Packages\Community"),
            os.path.join(appdata, r"Microsoft Flight Simulator\Packages\Community"),
        ]
        ordered_cands = (cands_20 if active_sim_t == "2020" else cands_24)
        for cand in ordered_cands:
            if cand and os.path.isdir(cand):
                norm = os.path.normcase(os.path.abspath(cand))
                if norm not in seen:
                    seen.add(norm)
                    dirs.append(cand)
    return dirs


def _read_manifest_meta(folder_path: str) -> Tuple[str, str]:
    mp = os.path.join(folder_path, "manifest.json")
    if not os.path.isfile(mp):
        return "", ""
    try:
        with open(mp, "r", encoding="utf-8-sig", errors="ignore") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return str(data.get("title") or "").strip(), str(data.get("creator") or "").strip()
    except Exception:
        pass
    return "", ""


def scan_active_heavy_community_mods(
    community_dirs: Optional[Sequence[str]] = None,
    disabled_packages: Optional[set] = None,
    folder_sizes: Optional[Dict[str, Tuple[float, str]]] = None,
) -> List[Dict[str, Any]]:
    """
    Scans active (non-disabled) MSFS Community directories for known MainThread/VRAM-heavy
    global or ramp add-ons running inside FlightSimulator2024.exe (Apron Life, GSX, FSLTL,
    AIG, Just Flight FS Traffic, GAIST/Seafront, Bijan/Global Trees).
    """
    dirs = list(community_dirs) if community_dirs is not None else get_active_community_directories()
    if disabled_packages is None:
        disabled_set = _load_user_disabled_packages_from_content_xml() if community_dirs is None else set()
    else:
        disabled_set = {str(x).strip().lower() for x in disabled_packages}

    sizes_lookup = folder_sizes if folder_sizes is not None else _load_folder_sizes_lookup()
    found: List[Dict[str, Any]] = []
    seen_folders: set = set()

    for c_dir in dirs:
        if not c_dir or not os.path.isdir(c_dir):
            continue
        try:
            entries = sorted(os.listdir(c_dir))
        except Exception:
            continue

        for entry in entries:
            full_path = os.path.join(c_dir, entry)
            if not os.path.isdir(full_path):
                continue

            low = entry.strip().lower()
            # Skip disabled or backup folders
            if (
                low.endswith(".disabled")
                or low.endswith("_disabled")
                or low.endswith(".bak")
                or low.startswith(".")
                or low in disabled_set
            ):
                continue

            if low in seen_folders:
                continue

            # Step 1: Fast folder-name glob match
            matched_rule: Optional[Dict[str, Any]] = None
            for rule in HEAVY_COMMUNITY_MOD_RULES:
                if any(fnmatch.fnmatchcase(low, ex) for ex in rule["exclude_globs"]):
                    continue
                if any(fnmatch.fnmatchcase(low, pat) for pat in rule["folder_globs"]):
                    matched_rule = rule
                    break

            # Step 2: Inspect manifest.json (lightweight single-file read) to catch renamed folders
            # e.g., a folder named `custom-ramp-pack` whose manifest title contains "Apron Life"!
            m_title, m_creator = _read_manifest_meta(full_path)
            if matched_rule is None and (m_title or m_creator):
                m_blob = f"{m_title} {m_creator}".lower()
                for rule in HEAVY_COMMUNITY_MOD_RULES:
                    if not rule["manifest_keywords"]:
                        continue
                    if any(ex in m_blob for ex in rule["manifest_exclude"]):
                        continue
                    if any(kw in m_blob for kw in rule["manifest_keywords"]):
                        matched_rule = rule
                        break

            if matched_rule is None:
                continue

            seen_folders.add(low)
            sz_mb, sz_str = sizes_lookup.get(low, (0.0, ""))
            found.append({
                "mod_key": matched_rule["mod_key"],
                "display_name": matched_rule["display_name"],
                "category": matched_rule["category"],
                "folder_name": entry,
                "folder_path": full_path,
                "manifest_title": m_title,
                "manifest_creator": m_creator,
                "disk_size_mb": round(float(sz_mb), 2),
                "size_label": sz_str or (f"{sz_mb:.1f} MB" if sz_mb > 0 else "Active"),
                "impact_hint": matched_rule["impact_hint"],
            })

    # Prioritize GROUND_ANIMATION (Apron Life, GSX) -> AI_TRAFFIC -> GLOBAL_SIMOBJECTS -> GLOBAL_SCENERY
    cat_rank = {
        "GROUND_ANIMATION": 0,
        "AI_TRAFFIC": 1,
        "GLOBAL_SIMOBJECTS": 2,
        "GLOBAL_SCENERY": 3,
    }
    found.sort(key=lambda x: (cat_rank.get(x["category"], 9), 0 if x["mod_key"] == "apron_life" else 1, x["folder_name"].lower()))
    return found


# ============================================================================
# 3. REPORT META SIDECAR (`Report_..._meta.json`) & SQLITE `telemetry_runs`
# ============================================================================

def get_report_meta_sidecar_path(csv_path: str) -> str:
    stem, _ = os.path.splitext(csv_path)
    return stem + "_meta.json"


def write_report_meta_sidecar(
    csv_path: str,
    meta_payload: Dict[str, Any],
) -> Optional[str]:
    """Atomically writes `Report_..._meta.json` beside the flight benchmark CSV."""
    if not csv_path:
        return None
    meta_path = get_report_meta_sidecar_path(csv_path)
    try:
        os.makedirs(os.path.dirname(os.path.abspath(meta_path)), exist_ok=True)
        tmp_path = meta_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(meta_payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, meta_path)
        return meta_path
    except Exception as e:
        print(f"[TelemetryRadar] Sidecar meta write warning: {e}")
        return None


def load_report_meta_sidecar(csv_path: str) -> Dict[str, Any]:
    """Loads `Report_..._meta.json` if present beside a CSV benchmark report."""
    if not csv_path:
        return {}
    meta_path = get_report_meta_sidecar_path(csv_path)
    if not os.path.isfile(meta_path):
        return {}
    try:
        with open(meta_path, "r", encoding="utf-8", errors="ignore") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_default_telemetry_db_path() -> str:
    return os.path.join(_get_sceneryx_appdata_dir(), "telemetry_history.db")


def init_telemetry_runs_db(db_path: Optional[str] = None) -> str:
    """Initializes the local SQLite database with the `telemetry_runs` table (WAL mode)."""
    target = db_path or get_default_telemetry_db_path()
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    with _DB_LOCK:
        conn = sqlite3.connect(target, timeout=10.0)
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS telemetry_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    csv_path TEXT UNIQUE,
                    dep_icao TEXT,
                    dep_is_payware INTEGER DEFAULT 0,
                    arr_icao TEXT,
                    aircraft TEXT,
                    vr_active INTEGER DEFAULT 0,
                    isolation_mode TEXT,
                    gate_base_fps REAL,
                    gate_fps_p5 REAL,
                    gate_mainthread_ms REAL,
                    gate_vram_pct REAL,
                    taxi_base_fps REAL,
                    cruise_base_fps REAL,
                    active_mods_json TEXT,
                    external_procs_json TEXT
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_tr_dep_payware ON telemetry_runs(dep_is_payware, dep_icao)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_tr_timestamp ON telemetry_runs(timestamp DESC)")
            conn.commit()
        finally:
            conn.close()
    return target


def record_telemetry_run(
    analysis_v2: Dict[str, Any],
    session_info: Optional[Dict[str, Any]] = None,
    csv_path: Optional[str] = None,
    external_companions: Optional[List[Dict[str, Any]]] = None,
    active_heavy_mods: Optional[List[Dict[str, Any]]] = None,
    db_path: Optional[str] = None,
) -> Optional[int]:
    """
    Persists a completed benchmark run into SQLite `telemetry_runs`.
    Idempotent on `csv_path` via INSERT OR REPLACE.
    """
    if not isinstance(analysis_v2, dict):
        return None
    si = session_info or {}
    target = init_telemetry_runs_db(db_path)

    route = analysis_v2.get("route") or {}
    sc = analysis_v2.get("scenery_correlation") or {}
    origin = sc.get("origin") or {}
    ctx = analysis_v2.get("pacing_context") or {}
    phases = {p.get("phase_id"): p for p in (analysis_v2.get("phases") or []) if isinstance(p, dict)}

    gate = phases.get("GATE_APRON") or {}
    taxi = phases.get("TAXI_OUT") or {}
    cruise = phases.get("CRUISE") or {}

    # Fallback to TAXI_OUT for gate metrics if session started already rolling on taxiway
    gate_src = gate if gate.get("present") else (taxi if taxi.get("present") else {})

    dep_icao = str(route.get("dep") or si.get("dep") or "").strip().upper()
    arr_icao = str(route.get("arr") or si.get("arr") or "").strip().upper()
    dep_is_payware = 1 if str(origin.get("source_type") or "").upper() == "PAYWARE" else 0
    aircraft = str(route.get("aircraft") or si.get("aircraft") or "").strip()
    vr_active = 1 if bool(ctx.get("is_vr") or si.get("has_vr")) else 0
    isolation_mode = str(sc.get("isolation_mode") or "ALL_ACTIVE").strip().upper()
    ts = str(si.get("start_time") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))

    mods_list = active_heavy_mods if active_heavy_mods is not None else (si.get("active_heavy_community_mods") or [])
    procs_list = external_companions if external_companions is not None else (si.get("external_companions") or [])

    with _DB_LOCK:
        conn = sqlite3.connect(target, timeout=10.0)
        try:
            cur = conn.execute(
                """
                INSERT OR REPLACE INTO telemetry_runs (
                    timestamp, csv_path, dep_icao, dep_is_payware, arr_icao, aircraft,
                    vr_active, isolation_mode,
                    gate_base_fps, gate_fps_p5, gate_mainthread_ms, gate_vram_pct,
                    taxi_base_fps, cruise_base_fps,
                    active_mods_json, external_procs_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    os.path.abspath(csv_path) if csv_path else None,
                    dep_icao,
                    dep_is_payware,
                    arr_icao,
                    aircraft,
                    vr_active,
                    isolation_mode,
                    gate_src.get("base_fps_avg"),
                    gate_src.get("base_fps_p5"),
                    gate_src.get("mainthread_ms_avg"),
                    gate_src.get("vram_pct_peak"),
                    taxi.get("base_fps_avg") if taxi.get("present") else None,
                    cruise.get("base_fps_avg") if cruise.get("present") else None,
                    json.dumps(mods_list, ensure_ascii=False),
                    json.dumps(procs_list, ensure_ascii=False),
                ),
            )
            conn.commit()
            return int(cur.lastrowid or 0)
        except Exception as e:
            print(f"[TelemetryRadar] SQLite record_telemetry_run warning: {e}")
            return None
        finally:
            conn.close()


def _extract_mod_keys_from_json(mods_json: Optional[str]) -> set:
    if not mods_json:
        return set()
    try:
        raw = json.loads(mods_json)
        keys = set()
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, dict):
                    mk = str(item.get("mod_key") or "").strip().lower()
                    fn = str(item.get("folder_name") or "").strip().lower()
                    if mk:
                        keys.add(mk)
                    if "apron" in fn:
                        keys.add("apron_life")
                elif isinstance(item, str):
                    keys.add(item.strip().lower())
        return keys
    except Exception:
        return set()


def query_historical_ab_for_mod(
    mod_key: str,
    dep_is_payware: Optional[bool] = None,
    dep_icao: Optional[str] = None,
    vr_active: Optional[bool] = None,
    exclude_csv_path: Optional[str] = None,
    current_run_gate_mt_ms: Optional[float] = None,
    current_run_gate_fps: Optional[float] = None,
    current_run_has_mod: bool = False,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Queries SQLite `telemetry_runs` to compare Gate MainThread (ms) and Gate Base FPS
    across historical flights WITH vs WITHOUT `mod_key` (e.g. `apron_life`).
    When `dep_is_payware=True`, compares Payware hub flights first for apples-to-apples accuracy.
    Includes the current run in the appropriate cohort if not already present in the DB.
    """
    mk = str(mod_key or "").strip().lower()
    target = db_path or get_default_telemetry_db_path()
    norm_exclude = os.path.normcase(os.path.abspath(exclude_csv_path)) if exclude_csv_path else None

    rows: List[Tuple[Any, ...]] = []
    if os.path.isfile(target):
        with _DB_LOCK:
            conn = sqlite3.connect(target, timeout=10.0)
            try:
                clauses = ["gate_mainthread_ms IS NOT NULL"]
                params: List[Any] = []
                if dep_is_payware is True:
                    clauses.append("dep_is_payware = 1")
                if dep_icao and dep_is_payware is None:
                    clauses.append("dep_icao = ?")
                    params.append(dep_icao.strip().upper())
                if vr_active is not None:
                    clauses.append("vr_active = ?")
                    params.append(1 if vr_active else 0)
                sql = (
                    "SELECT csv_path, dep_icao, dep_is_payware, vr_active, "
                    "gate_base_fps, gate_mainthread_ms, active_mods_json "
                    f"FROM telemetry_runs WHERE {' AND '.join(clauses)} "
                    "ORDER BY id DESC LIMIT 200"
                )
                rows = conn.execute(sql, params).fetchall()
            except Exception:
                rows = []
            finally:
                conn.close()

    with_mt: List[float] = []
    with_fps: List[float] = []
    without_mt: List[float] = []
    without_fps: List[float] = []
    current_already_in_db = False

    for r_csv, _r_dep, _r_pw, _r_vr, r_fps, r_mt, r_mods_json in rows:
        if norm_exclude and r_csv and os.path.normcase(os.path.abspath(str(r_csv))) == norm_exclude:
            current_already_in_db = True
        if r_mt is None:
            continue
        mod_keys = _extract_mod_keys_from_json(r_mods_json)
        if mk in mod_keys:
            with_mt.append(float(r_mt))
            if r_fps is not None:
                with_fps.append(float(r_fps))
        else:
            without_mt.append(float(r_mt))
            if r_fps is not None:
                without_fps.append(float(r_fps))

    # Include the in-flight / just-completed run if not yet committed to SQLite
    if not current_already_in_db and current_run_gate_mt_ms is not None:
        if current_run_has_mod:
            with_mt.append(float(current_run_gate_mt_ms))
            if current_run_gate_fps is not None:
                with_fps.append(float(current_run_gate_fps))
        else:
            without_mt.append(float(current_run_gate_mt_ms))
            if current_run_gate_fps is not None:
                without_fps.append(float(current_run_gate_fps))

    with_cnt = len(with_mt)
    without_cnt = len(without_mt)
    total_cnt = with_cnt + without_cnt

    avg_with_mt = round(sum(with_mt) / with_cnt, 1) if with_cnt else None
    avg_without_mt = round(sum(without_mt) / without_cnt, 1) if without_cnt else None
    delta_mt = round(avg_with_mt - avg_without_mt, 1) if (avg_with_mt is not None and avg_without_mt is not None) else None

    avg_with_fps = round(sum(with_fps) / len(with_fps), 1) if with_fps else None
    avg_without_fps = round(sum(without_fps) / len(without_fps), 1) if without_fps else None
    delta_fps = round(avg_with_fps - avg_without_fps, 1) if (avg_with_fps is not None and avg_without_fps is not None) else None

    return {
        "mod_key": mk,
        "scope": "payware_hubs" if dep_is_payware else "all_airports",
        "with_mod_count": with_cnt,
        "without_mod_count": without_cnt,
        "total_comparative_runs": total_cnt,
        "has_comparative_ab": bool(with_cnt >= 1 and without_cnt >= 1 and total_cnt >= 2),
        "with_mod_gate_mt_ms": avg_with_mt,
        "without_mod_gate_mt_ms": avg_without_mt,
        "delta_gate_mt_ms": delta_mt,
        "with_mod_gate_fps": avg_with_fps,
        "without_mod_gate_fps": avg_without_fps,
        "delta_gate_fps": delta_fps,
    }


# ============================================================================
# 4. SAFE 1-CLICK `Community` HEAVY MOD A/B QUARANTINE TOGGLE (16C)
# ============================================================================

def is_msfs_running() -> bool:
    """Fast (< 6 ms) check whether FlightSimulator2024.exe or FlightSimulator.exe is running."""
    if psutil is None:
        return False
    try:
        for p in psutil.process_iter(attrs=["name"]):
            nm = str(p.info.get("name") or "").strip().lower()
            if nm in ("flightsimulator2024.exe", "flightsimulator.exe"):
                return True
    except Exception:
        pass
    return False


def _read_manifest_meta_any(folder_path: str) -> Tuple[str, str]:
    for fname in ("manifest.json", "manifest.json.disabled"):
        mp = os.path.join(folder_path, fname)
        if os.path.isfile(mp):
            try:
                with open(mp, "r", encoding="utf-8", errors="ignore") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return str(data.get("title") or "").strip(), str(data.get("creator") or "").strip()
            except Exception:
                pass
    return "", ""


def _match_heavy_mod_rule(clean_folder_name: str, folder_path: str) -> Tuple[Optional[Dict[str, Any]], str, str]:
    low = clean_folder_name.strip().lower()
    matched_rule: Optional[Dict[str, Any]] = None
    for rule in HEAVY_COMMUNITY_MOD_RULES:
        if any(fnmatch.fnmatchcase(low, ex) for ex in rule["exclude_globs"]):
            continue
        if any(fnmatch.fnmatchcase(low, pat) for pat in rule["folder_globs"]):
            matched_rule = rule
            break

    m_title, m_creator = _read_manifest_meta_any(folder_path)
    if matched_rule is None and (m_title or m_creator):
        m_blob = f"{m_title} {m_creator}".lower()
        for rule in HEAVY_COMMUNITY_MOD_RULES:
            if not rule["manifest_keywords"]:
                continue
            if any(ex in m_blob for ex in rule["manifest_exclude"]):
                continue
            if any(kw in m_blob for kw in rule["manifest_keywords"]):
                matched_rule = rule
                break
    return matched_rule, m_title, m_creator


def scan_all_heavy_community_mods_with_status(
    community_dirs: Optional[Sequence[str]] = None,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Scans MSFS Community folders for BOTH active and A/B-quarantined (.disabled) heavy
    ground-animation & traffic mods so the Desktop Telemetry panel can safely toggle and re-enable them.
    """
    dirs = list(community_dirs) if community_dirs is not None else get_active_community_directories()
    sizes_lookup = _load_folder_sizes_lookup()
    found: List[Dict[str, Any]] = []
    seen_clean: set = set()
    ab_cache: Dict[str, Dict[str, Any]] = {}

    for c_dir in dirs:
        if not c_dir or not os.path.isdir(c_dir):
            continue
        try:
            entries = sorted(os.listdir(c_dir))
        except Exception:
            continue

        for entry in entries:
            full_path = os.path.join(c_dir, entry)
            if not os.path.isdir(full_path):
                continue
            if entry.startswith(".") or entry.lower().endswith(".bak"):
                continue

            is_dis = entry.lower().endswith(".disabled")
            clean_name = entry[:-9] if is_dis else entry
            low_clean = clean_name.strip().lower()
            if low_clean in seen_clean:
                continue

            matched_rule, m_title, m_creator = _match_heavy_mod_rule(clean_name, full_path)
            if matched_rule is None:
                continue

            seen_clean.add(low_clean)
            sz_mb, sz_str = sizes_lookup.get(low_clean, (0.0, ""))
            mk = matched_rule["mod_key"]
            if mk not in ab_cache:
                ab_cache[mk] = query_historical_ab_for_mod(mk, dep_is_payware=None, db_path=db_path)
            ab_info = ab_cache[mk]

            found.append({
                "mod_key": mk,
                "display_name": matched_rule["display_name"],
                "category": matched_rule["category"],
                "folder_name": clean_name,
                "actual_folder_name": entry,
                "folder_path": full_path,
                "is_disabled": is_dis,
                "manifest_title": m_title,
                "manifest_creator": m_creator,
                "disk_size_mb": round(float(sz_mb), 2),
                "size_label": sz_str or (f"{sz_mb:.1f} MB" if sz_mb > 0 else "Installed"),
                "impact_hint": matched_rule["impact_hint"],
                "historical_ab": ab_info if ab_info.get("has_comparative_ab") else None,
            })

    cat_rank = {
        "GROUND_ANIMATION": 0,
        "AI_TRAFFIC": 1,
        "GLOBAL_SIMOBJECTS": 2,
        "GLOBAL_SCENERY": 3,
    }
    found.sort(key=lambda x: (
        cat_rank.get(x["category"], 9),
        0 if x["mod_key"] == "apron_life" else 1,
        1 if "efb" in x["folder_name"].lower() else 0,
        x["folder_name"].lower(),
    ))
    return found


def toggle_heavy_community_mod_quarantine(
    folder_path: str,
    enable: bool,
    community_dirs: Optional[Sequence[str]] = None,
    force_msfs_check: bool = True,
) -> Dict[str, Any]:
    """
    Safely disables (`.disabled` + `manifest.json.disabled` / `layout.json.disabled`) or
    re-enables a detected heavy Community ground/traffic mod for A/B benchmarking.
    STRICTLY refuses to run while MSFS 2024 / 2020 is running or on any non-whitelisted folder.
    """
    if force_msfs_check and is_msfs_running():
        return {
            "status": "blocked_msfs_running",
            "message": "Microsoft Flight Simulator is currently running. Close MSFS before toggling Community mods for A/B testing.",
        }

    if not folder_path:
        return {"status": "error", "message": "Missing folder path."}

    abs_p = os.path.abspath(folder_path)
    clean_p = abs_p[:-9] if abs_p.lower().endswith(".disabled") else abs_p
    dis_p = clean_p + ".disabled"

    # Security & non-regression guard: parent dir MUST be a configured Community directory
    allowed_dirs = list(community_dirs) if community_dirs is not None else get_active_community_directories()
    norm_parent = os.path.normcase(os.path.dirname(clean_p))
    allowed_norms = {os.path.normcase(os.path.abspath(d)) for d in allowed_dirs if d}
    if norm_parent not in allowed_norms:
        return {
            "status": "error",
            "message": "Target folder is outside configured MSFS Community directories.",
        }

    cur_path = clean_p if os.path.isdir(clean_p) else (dis_p if os.path.isdir(dis_p) else None)
    if not cur_path:
        return {"status": "error", "message": f"Package folder not found: {os.path.basename(clean_p)}"}

    clean_name = os.path.basename(clean_p)
    matched_rule, _, _ = _match_heavy_mod_rule(clean_name, cur_path)
    if matched_rule is None:
        return {
            "status": "error",
            "message": f"Refusing to toggle non-radar package '{clean_name}' (safety guard).",
        }

    try:
        if not enable:
            # Disable / Quarantine for next flight (100% lossless)
            if os.path.isdir(clean_p) and not os.path.exists(dis_p):
                os.rename(clean_p, dis_p)
            target_dir = dis_p
            if os.path.isdir(target_dir):
                for mf in ("manifest.json", "layout.json"):
                    src = os.path.join(target_dir, mf)
                    dst = os.path.join(target_dir, mf + ".disabled")
                    if os.path.isfile(src) and not os.path.exists(dst):
                        os.rename(src, dst)
            return {
                "status": "ok",
                "action": "disabled",
                "is_disabled": True,
                "folder_name": clean_name,
                "folder_path": target_dir,
                "message": f"{matched_rule['display_name']} ({clean_name}) disabled for next flight (A/B test).",
            }
        else:
            # Re-Enable cleanly
            if os.path.isdir(dis_p) and not os.path.exists(clean_p):
                os.rename(dis_p, clean_p)
            target_dir = clean_p
            if os.path.isdir(target_dir):
                for mf in ("manifest.json", "layout.json"):
                    src = os.path.join(target_dir, mf + ".disabled")
                    dst = os.path.join(target_dir, mf)
                    if os.path.isfile(src) and not os.path.exists(dst):
                        os.rename(src, dst)
            return {
                "status": "ok",
                "action": "enabled",
                "is_disabled": False,
                "folder_name": clean_name,
                "folder_path": target_dir,
                "message": f"{matched_rule['display_name']} ({clean_name}) re-enabled.",
            }
    except Exception as e:
        return {"status": "error", "message": f"Failed to toggle package '{clean_name}': {e}"}

