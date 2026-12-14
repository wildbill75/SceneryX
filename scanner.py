import sx_log
import os
import sys
import json
import re
import package_fs

# Edition Configuration Flag (True = SceneryX Lite funnel edition, False = SceneryX Pro full edition)
IS_LITE = False
APP_VERSION = "LITE_2.0.3" if IS_LITE else "PRO_2.0.3"

def get_resource_file_path(filename):
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        return os.path.join(sys._MEIPASS, filename)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), filename)

AIRPORT_DB_PATH = get_resource_file_path("airports.json")
def get_user_data_dir():
    appdata = os.environ.get('APPDATA') or os.environ.get('LOCALAPPDATA')
    if not appdata:
        appdata = os.path.expanduser('~')
    user_dir = os.path.join(appdata, 'SceneryX')
    os.makedirs(user_dir, exist_ok=True)
    return user_dir

USER_DATA_DIR = get_user_data_dir()
OUTPUT_JSON_PATH = os.path.join(USER_DATA_DIR, "installed_airports.json")
SETTINGS_JSON_PATH = os.path.join(USER_DATA_DIR, "settings.json")
RATINGS_JSON_PATH = os.path.join(USER_DATA_DIR, "ratings.json")
CUSTOM_PRICES_JSON_PATH = os.path.join(USER_DATA_DIR, "custom_prices.json")
SNAPSHOT_JSON_PATH = os.path.join(USER_DATA_DIR, "library_snapshot.json")
LEGAL_DIR = os.path.join(USER_DATA_DIR, "legal")
os.makedirs(LEGAL_DIR, exist_ok=True)

def sync_legal_documents():
    try:
        bundled_legal = get_resource_file_path("legal")
        if os.path.exists(bundled_legal) and os.path.isdir(bundled_legal):
            import shutil
            for fname in os.listdir(bundled_legal):
                src = os.path.join(bundled_legal, fname)
                dst = os.path.join(LEGAL_DIR, fname)
                if os.path.isfile(src):
                    shutil.copy2(src, dst)
    except Exception as e:
        pass

sync_legal_documents()

_CACHED_CONTENT_XML_PATH = None
_CACHED_CONTENT_XML_SIM = None

# High-Performance In-Memory Database Caches
_AIRPORT_DB_CACHE = None
_AIRLINES_DB_CACHE = None
_ROUTES_DB_CACHE = None
_RUNWAYS_DB_CACHE = None

# Precompiled Regular Expressions for High-Throughput Scanning
RE_CLEAN_PREFIX = re.compile(r'^(community|official)?(fs20|fs24)?-?', re.IGNORECASE)
RE_SPLIT_SEPARATORS = re.compile(r'[-_ ]+')
RE_SPLIT_DOT_SEPARATORS = re.compile(r'[-_.\s]+')
RE_SPLIT_NON_ALPHANUM = re.compile(r'[^a-z0-9]+')
RE_NON_ALPHANUM = re.compile(r'[^a-z0-9]')
RE_GSX_AFCAD = re.compile(r'^\s*afcad_path\s*=\s*(.+)', re.IGNORECASE)
RE_GSX_SCENARIO = re.compile(r'^\s*scenario\s*=\s*(.+)', re.IGNORECASE)
RE_GSX_CREATOR = re.compile(r'^\s*creator\s*=\s*(.+)', re.IGNORECASE)
RE_GSX_VERSION = re.compile(r'^\s*version\s*=\s*["\']?([^"\'\r\n]+)["\']?', re.IGNORECASE)
RE_GSX_GATE_COUNT = re.compile(r'\[(?:gate|rwy|parking)\s+[^\]]+\]', re.IGNORECASE)
RE_GSX_CUSTOMIZED_NAME = re.compile(r'CustomizedName\s*\(', re.IGNORECASE)
RE_GSX_COMMENT_SCENERY = re.compile(r'^(?:scenery|scene|studio|designed\s+for|for\s+scenery|for|target)\s*[-:=]\s*(.+)', re.IGNORECASE)
RE_GSX_COMMENT_AUTHOR = re.compile(r'^(?:creator|author|by|made\s+by)\s*[-:=]\s*(.+)', re.IGNORECASE)
RE_GSX_COMMENT_VERSION = re.compile(r'^version\s*[-:=]?\s*([0-9.]+)', re.IGNORECASE)
RE_AIRPORT_CLEAN_WORDS = re.compile(r'\b(airport|international|heliport|regional|airbase|field|afb|rnas|raf)\b')
RE_TOKEN_PREFIX_ICAO = re.compile(r'^([a-zA-Z]{4})(?:light|fix|lighting|night|scene|patch|jetway|taxiway|rwy|runway|\d)')
RE_ISOLATED_ICAO = re.compile(r'(?:^|[-_ \d])([A-Za-z]{4})(?=$|[-_ \d])')
RE_BGL_ICAO = re.compile(r'(?:^|[/\-_])([a-zA-Z]{4})(?:[-_.](?:airport|scenery|scene|afcad|apt|ap|ad|main|ground|gnd|rwy|runway|taxi|apron|terminal|buildings|bldg|fix|patch|v\d[0-9._]*|msfs|fs20|fs24|2020|2024))?\.bgl', re.IGNORECASE)
RE_SCENERY_ICAO = re.compile(r'scenery[/\\](?:airports[/\\])?(?:world[/\\]scenery[/\\])?(?:airport-)?([A-Za-z]{4})[._/\\]', re.IGNORECASE)

OPTIONAL_BGL_KEYWORDS = (
    'static', 'statics', 'vdgs', 'gsx', 'cars', 'people', '3dpeople', 'passengers',
    'trees', 'grass', 'lights', 'lighting', 'night', 'shadow', 'shadows', 'interior',
    'vehicles', 'boats', 'ships', 'traffic', 'birds', 'snow', 'winter', 'ortho',
    'aerial', 'photogrammetry', 'mesh', 'exclude', 'excl', 'flatten', 'jetway',
    'jetways', 'clutter', 'animated', 'anim', 'modellib', 'model_lib', 'model-lib',
    'objectlib', 'object_lib', 'object-lib', 'assetlib'
)

def _load_json_safe(file_path):
    """Reads a JSON file safely, transparently stripping any UTF-8 BOM (common in MSFS 2020 add-ons)."""
    if not file_path or not os.path.isfile(file_path):
        return None
    try:
        with open(file_path, 'r', encoding='utf-8-sig', errors='ignore') as f:
            return json.load(f)
    except Exception:
        return None

def _parse_usercfg_installed_packages_path(user_cfg_path):
    """Extracts InstalledPackagesPath from an MSFS 2020 or MSFS 2024 UserCfg.opt file."""
    if not user_cfg_path or not os.path.isfile(user_cfg_path):
        return ""
    try:
        with open(user_cfg_path, 'r', encoding='utf-8-sig', errors='ignore') as f:
            for line in f:
                s = line.strip()
                if s.startswith("InstalledPackagesPath"):
                    m = re.search(r'"([^"]+)"', s)
                    if m:
                        return os.path.normpath(m.group(1).strip())
    except Exception:
        pass
    return ""

def _detect_running_sim_version_fast():
    """Fast (~1-2 ms) check whether FlightSimulator2024.exe ('2024') or FlightSimulator.exe ('2020') is running."""
    try:
        import ctypes
        import ctypes.wintypes
        TH32CS_SNAPPROCESS = 0x00000002
        class _PE32(ctypes.Structure):
            _fields_ = [
                ("dwSize", ctypes.wintypes.DWORD),
                ("cntUsage", ctypes.wintypes.DWORD),
                ("th32ProcessID", ctypes.wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
                ("th32ModuleID", ctypes.wintypes.DWORD),
                ("cntThreads", ctypes.wintypes.DWORD),
                ("th32ParentProcessID", ctypes.wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", ctypes.wintypes.DWORD),
                ("szExeFile", ctypes.c_char * 260),
            ]
        k32 = ctypes.windll.kernel32
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == -1:
            return None
        try:
            pe = _PE32()
            pe.dwSize = ctypes.sizeof(_PE32)
            found_2024 = False
            found_2020 = False
            if k32.Process32First(snap, ctypes.byref(pe)):
                while True:
                    nm = pe.szExeFile.decode('utf-8', errors='ignore').lower()
                    if nm == 'flightsimulator2024.exe':
                        found_2024 = True
                        break
                    elif nm == 'flightsimulator.exe':
                        found_2020 = True
                    if not k32.Process32Next(snap, ctypes.byref(pe)):
                        break
            if found_2024:
                return "2024"
            if found_2020:
                return "2020"
        finally:
            k32.CloseHandle(snap)
    except Exception:
        pass
    return None

def detect_sim_environments(custom_env=None):
    """
    Accurately discovers installed MSFS 2024 and MSFS 2020 editions (MS Store / Xbox & Steam)
    by inspecting official config directories and reading `InstalledPackagesPath` from `UserCfg.opt`.
    Strictly separates MSFS 2020 paths (`Community`, `Official\\OneStore`, `Official\\Steam`)
    from MSFS 2024 paths (`Community`, `Community2024`, `StreamedPackages`, `Official2020`, `Official2024`).
    """
    env = custom_env if isinstance(custom_env, dict) else os.environ
    local_appdata = env.get('LOCALAPPDATA', '') or ''
    appdata = env.get('APPDATA', '') or ''

    specs = []
    if local_appdata:
        specs.append({
            "key": "msfs2024_store",
            "sim_version": "2024",
            "edition": "MSFS 2024",
            "platform": "MS Store",
            "label": "MSFS 2024 (MS Store)",
            "config_dir": os.path.join(local_appdata, r"Packages\Microsoft.Limitless_8wekyb3d8bbwe\LocalCache"),
        })
    if appdata:
        specs.append({
            "key": "msfs2024_steam",
            "sim_version": "2024",
            "edition": "MSFS 2024",
            "platform": "Steam",
            "label": "MSFS 2024 (Steam)",
            "config_dir": os.path.join(appdata, r"Microsoft Flight Simulator 2024"),
        })
    if local_appdata:
        specs.append({
            "key": "msfs2020_store",
            "sim_version": "2020",
            "edition": "MSFS 2020",
            "platform": "MS Store",
            "label": "MSFS 2020 (MS Store)",
            "config_dir": os.path.join(local_appdata, r"Packages\Microsoft.FlightSimulator_8wekyb3d8bbwe\LocalCache"),
        })
    if appdata:
        specs.append({
            "key": "msfs2020_steam",
            "sim_version": "2020",
            "edition": "MSFS 2020",
            "platform": "Steam",
            "label": "MSFS 2020 (Steam)",
            "config_dir": os.path.join(appdata, r"Microsoft Flight Simulator"),
        })

    editions = []
    by_version = {"2020": [], "2024": []}
    default_paths_by_sim = {"2020": [], "2024": []}
    seen_paths_by_sim = {"2020": set(), "2024": set()}

    def _add_sim_path(sv, name, path_str):
        if not path_str or not os.path.isdir(path_str):
            return
        norm_k = os.path.normcase(os.path.normpath(path_str))
        if norm_k in seen_paths_by_sim[sv]:
            return
        seen_paths_by_sim[sv].add(norm_k)
        idx_num = len(default_paths_by_sim[sv]) + 1
        default_paths_by_sim[sv].append({
            "id": f"sim{sv}_{idx_num}",
            "name": name,
            "path": os.path.normpath(path_str),
            "enabled": True,
            "sim_version": sv,
        })

    for sp in specs:
        cdir = sp["config_dir"]
        if not cdir or not os.path.isdir(cdir):
            continue
        ucfg = os.path.join(cdir, "UserCfg.opt")
        fallback_pkgs = os.path.join(cdir, "Packages")
        # Strictly require UserCfg.opt (created by MSFS itself) so empty leftover folders or
        # folders created by 3rd-party installers (GSX/Navigraph/Orbx) never trigger false dual-sim detection.
        if not os.path.isfile(ucfg):
            continue

        sv = sp["sim_version"]
        pkg_root = _parse_usercfg_installed_packages_path(ucfg)
        if not pkg_root or not os.path.isdir(pkg_root):
            pkg_root = fallback_pkgs if os.path.isdir(fallback_pkgs) else ""

        candidate_roots = []
        if pkg_root and os.path.isdir(pkg_root):
            candidate_roots.append(pkg_root)
        if os.path.isdir(fallback_pkgs):
            if not candidate_roots or os.path.normcase(os.path.normpath(fallback_pkgs)) != os.path.normcase(os.path.normpath(candidate_roots[0])):
                candidate_roots.append(fallback_pkgs)

        ed_paths = []
        sim_prefix = f"MSFS {sv}"
        if sv == "2024":
            for root_p in candidate_roots:
                for sub in ("Community", "Community2024", "StreamedPackages", "Official2020", "Official2024"):
                    sub_p = os.path.join(root_p, sub)
                    if os.path.isdir(sub_p):
                        _add_sim_path("2024", f"{sim_prefix} - {sub}", sub_p)
                        ed_paths.append(os.path.normpath(sub_p))
        else:
            for root_p in candidate_roots:
                comm_p = os.path.join(root_p, "Community")
                if os.path.isdir(comm_p):
                    _add_sim_path("2020", f"{sim_prefix} - Community", comm_p)
                    ed_paths.append(os.path.normpath(comm_p))
                off_root = os.path.join(root_p, "Official")
                if os.path.isdir(off_root):
                    found_store_sub = False
                    for store_sub in ("OneStore", "Steam"):
                        sp_sub = os.path.join(off_root, store_sub)
                        if os.path.isdir(sp_sub):
                            _add_sim_path("2020", f"{sim_prefix} - Official ({store_sub})", sp_sub)
                            ed_paths.append(os.path.normpath(sp_sub))
                            found_store_sub = True
                    if not found_store_sub:
                        _add_sim_path("2020", f"{sim_prefix} - Official", off_root)
                        ed_paths.append(os.path.normpath(off_root))

        # Ignore uninstalled ghost installations whose packages root no longer exists on disk
        if not ed_paths:
            continue

        ed_entry = {
            **sp,
            "user_cfg_path": ucfg,
            "installed_packages_path": pkg_root,
            "discovered_paths": ed_paths,
        }
        editions.append(ed_entry)
        by_version[sv].append(ed_entry)

    detected_versions = [v for v in ("2024", "2020") if by_version[v]]
    return {
        "editions": editions,
        "detected_versions": detected_versions,
        "is_dual_sim": ("2020" in detected_versions and "2024" in detected_versions),
        "by_version": by_version,
        "default_paths_by_sim": default_paths_by_sim,
    }

def infer_sim_version_from_paths(scan_paths):
    """Infers '2024' or '2020' from configured scan_paths when active_sim is not explicitly saved yet."""
    if not isinstance(scan_paths, list) or not scan_paths:
        return None
    has_2024 = False
    has_2020 = False
    for item in scan_paths:
        if isinstance(item, dict):
            if not item.get("enabled", True):
                continue
            sv = str(item.get("sim_version") or "").strip()
            if sv == "2024":
                has_2024 = True
            elif sv == "2020":
                has_2020 = True
            p_l = str(item.get("path") or "").lower()
            n_l = str(item.get("name") or "").lower()
        else:
            p_l = str(item or "").lower()
            n_l = ""
        if not p_l and not n_l:
            continue
        if (
            "limitless" in p_l
            or "flight simulator 2024" in p_l
            or "community2024" in p_l
            or "official2024" in p_l
            or "official2020" in p_l
            or "streamedpackages" in p_l
            or "msfs 2024" in n_l
            or "msfs2024" in p_l
        ):
            has_2024 = True
        elif (
            "microsoft.flightsimulator_8wekyb3d8bbwe" in p_l
            or "onestore" in p_l
            or "\\official\\steam" in p_l
            or "/official/steam" in p_l
            or ("microsoft flight simulator" in p_l and "2024" not in p_l)
            or "msfs 2020" in n_l
            or "msfs2020" in p_l
        ):
            has_2020 = True
    if has_2024 and not has_2020:
        return "2024"
    if has_2020 and not has_2024:
        return "2020"
    return None

def get_active_sim(settings=None):
    """Returns the active simulator edition ('2020' or '2024') strictly scoped for this session."""
    st = settings if isinstance(settings, dict) else get_settings()
    if isinstance(st, dict):
        sv = str(st.get("active_sim") or "").strip()
        if sv in ("2020", "2024"):
            return sv
        inferred = infer_sim_version_from_paths(st.get("scan_paths", []))
        if inferred in ("2020", "2024"):
            return inferred
    env_info = detect_sim_environments()
    vers = env_info.get("detected_versions") or []
    if len(vers) == 1:
        return vers[0]
    running = _detect_running_sim_version_fast()
    if running in ("2020", "2024"):
        return running
    return "2024"

def is_content_xml_2020(xml_path):
    """Returns True if the given Content.xml path belongs to MSFS 2020 (false for MSFS 2024)."""
    if not xml_path:
        return False
    p_l = os.path.normpath(xml_path).lower()
    if "limitless" in p_l or "2024" in p_l:
        return False
    if "microsoft.flightsimulator_8wekyb3d8bbwe" in p_l:
        return True
    if ("microsoft flight simulator" in p_l) and ("2024" not in p_l):
        return True
    if "msfs2020" in p_l or "msfs 2020" in p_l:
        return True
    return False

def is_content_xml_package_active(elem, is_2020=False):
    """
    Dialect-aware parser for MSFS Content.xml <Package> active status:
      - MSFS 2024: active="Activated" (True) vs "UserDisabled" / "SystemDisabled" (False)
      - MSFS 2020: active="true" or absent `active` (SU10+ priority-only entry) -> True;
                   active="false" / "UserDisabled" / "SystemDisabled" -> False.
    """
    raw_act = elem.get('active')
    if raw_act is None or str(raw_act).strip() == '':
        return True
    act_l = str(raw_act).strip().lower()
    if act_l in ('activated', 'true', '1', 'on', 'yes', 'system'):
        return True
    if act_l in ('userdisabled', 'systemdisabled', 'false', '0', 'off', 'disabled', 'no'):
        return False
    return True

def get_content_xml_paths(sim_version=None):
    """
    Returns Content.xml paths strictly scoped to the requested simulator ('2020' or '2024').
    When `sim_version` is omitted, scopes strictly to the currently active simulator so
    MSFS 2020 and MSFS 2024 never cross-contaminate in dual-sim installations.
    Pass `sim_version="all"` only when explicitly auditing all editions.
    """
    local_appdata = os.getenv('LOCALAPPDATA', '')
    appdata = os.getenv('APPDATA', '')
    limitless_cache = os.path.join(local_appdata, r'Packages\Microsoft.Limitless_8wekyb3d8bbwe\LocalCache')
    msfs24_steam = os.path.join(appdata, r'Microsoft Flight Simulator 2024')
    msfs20_store_xml = os.path.join(local_appdata, r'Packages\Microsoft.FlightSimulator_8wekyb3d8bbwe\LocalCache\Content.xml')
    msfs20_steam_xml = os.path.join(appdata, r'Microsoft Flight Simulator\Content.xml')

    target_sim = str(sim_version or "").strip().lower()
    if target_sim not in ("2020", "2024", "all"):
        # Resolve active_sim without recursing into get_content_xml_paths
        target_sim = ""
        if _LAST_VALID_SETTINGS and isinstance(_LAST_VALID_SETTINGS, dict):
            target_sim = str(_LAST_VALID_SETTINGS.get("active_sim") or "").strip()
        if target_sim not in ("2020", "2024") and os.path.exists(SETTINGS_JSON_PATH):
            st_raw = _load_json_safe(SETTINGS_JSON_PATH)
            if isinstance(st_raw, dict):
                target_sim = str(st_raw.get("active_sim") or "").strip()
                if target_sim not in ("2020", "2024"):
                    target_sim = infer_sim_version_from_paths(st_raw.get("scan_paths", [])) or ""
        if target_sim not in ("2020", "2024"):
            env_info = detect_sim_environments()
            vers = env_info.get("detected_versions") or []
            if len(vers) == 1:
                target_sim = vers[0]
            else:
                target_sim = _detect_running_sim_version_fast() or "2024"

    paths = []

    def _append_unique(p):
        if not p:
            return
        np = os.path.normpath(p)
        if not any(os.path.normcase(x) == os.path.normcase(np) for x in paths):
            paths.append(np)

    if target_sim in ("2024", "all"):
        # 1. MSFS 2024 Store / Game Pass (Limitless) - Dynamically discover Xbox Gamertag profile folder
        if os.path.exists(limitless_cache):
            try:
                for item in os.listdir(limitless_cache):
                    sub = os.path.join(limitless_cache, item)
                    if os.path.isdir(sub) and item not in ('Packages', 'PC', '$PC$', 'ModelLibCache', 'SceneryIndexes', 'SimObjects'):
                        sub_xml = os.path.join(sub, 'Content.xml')
                        if os.path.exists(sub_xml):
                            _append_unique(sub_xml)
            except Exception:
                pass
            _append_unique(os.path.join(limitless_cache, 'Content.xml'))

        # 2. MSFS 2024 Steam - Dynamically discover user profile folder
        if os.path.exists(msfs24_steam):
            try:
                for item in os.listdir(msfs24_steam):
                    sub = os.path.join(msfs24_steam, item)
                    if os.path.isdir(sub):
                        sub_xml = os.path.join(sub, 'Content.xml')
                        if os.path.exists(sub_xml):
                            _append_unique(sub_xml)
            except Exception:
                pass
            _append_unique(os.path.join(msfs24_steam, 'Content.xml'))

    if target_sim in ("2020", "all"):
        # 3. MSFS 2020 Store & Steam
        _append_unique(msfs20_store_xml)
        _append_unique(msfs20_steam_xml)

    # 4. Dynamically discover Content.xml relative to enabled scan_paths (strictly respecting target_sim)
    if os.path.exists(SETTINGS_JSON_PATH):
        try:
            st_data = _load_json_safe(SETTINGS_JSON_PATH) or {}
            for sp_cfg in st_data.get('scan_paths', []):
                if not isinstance(sp_cfg, dict) or not sp_cfg.get('enabled', True):
                    continue
                sp_dir = sp_cfg.get('path', '')
                if not sp_dir or not os.path.exists(sp_dir):
                    continue
                # Typical hierarchy: <LocalCache>/Packages/Community -> parent is Packages, grandparent is LocalCache
                for cand_root in [os.path.dirname(sp_dir), os.path.dirname(os.path.dirname(sp_dir))]:
                    if not cand_root or not os.path.isdir(cand_root):
                        continue
                    c_xml = os.path.join(cand_root, 'Content.xml')
                    if os.path.exists(c_xml):
                        is_20_cand = is_content_xml_2020(c_xml)
                        if target_sim == "all" or (target_sim == "2020" and is_20_cand) or (target_sim == "2024" and not is_20_cand):
                            _append_unique(c_xml)
                    if target_sim != "2020":
                        try:
                            for sub_item in os.listdir(cand_root):
                                sub_dir = os.path.join(cand_root, sub_item)
                                if os.path.isdir(sub_dir) and sub_item not in ('Packages', 'PC', '$PC$', 'ModelLibCache', 'SceneryIndexes', 'SimObjects', 'Community', 'Official', 'StreamedPackages'):
                                    sub_c_xml = os.path.join(sub_dir, 'Content.xml')
                                    if os.path.exists(sub_c_xml) and not is_content_xml_2020(sub_c_xml):
                                        _append_unique(sub_c_xml)
                        except Exception:
                            pass
        except Exception:
            pass

    return paths

def get_content_xml_path(sim_version=None):
    global _CACHED_CONTENT_XML_PATH, _CACHED_CONTENT_XML_SIM
    eff_sim = str(sim_version or "").strip().lower() or get_active_sim()
    if _CACHED_CONTENT_XML_PATH and _CACHED_CONTENT_XML_SIM == eff_sim and os.path.exists(_CACHED_CONTENT_XML_PATH):
        return _CACHED_CONTENT_XML_PATH

    paths = get_content_xml_paths(sim_version=eff_sim)
    for c in paths:
        if os.path.exists(c):
            _CACHED_CONTENT_XML_PATH = c
            _CACHED_CONTENT_XML_SIM = eff_sim
            return c
    _CACHED_CONTENT_XML_PATH = paths[0] if paths else ''
    _CACHED_CONTENT_XML_SIM = eff_sim
    return _CACHED_CONTENT_XML_PATH

def invalidate_content_xml_cache():
    global _CACHED_CONTENT_XML_PATH, _CACHED_CONTENT_XML_SIM
    _CACHED_CONTENT_XML_PATH = None
    _CACHED_CONTENT_XML_SIM = None

def sanitize_content_xml_files(sim_version=None):
    """
    Sanitizes MSFS Content.xml files strictly for the active simulator:
    1. Removes any duplicate packages.
    2. Strips any corrupt or invalid .disabled elements.
    3. Removes ghost user backup copies matching (copy, copie, backup, bak).
    """
    for xml_path in get_content_xml_paths(sim_version=sim_version):
        if not os.path.exists(xml_path):
            continue
        try:
            import xml.etree.ElementTree as ET
            is_2020_xml = is_content_xml_2020(xml_path)
            with open(xml_path, 'r', encoding='utf-8-sig', errors='ignore') as f:
                content = f.read()
            tree = ET.fromstring(content)
            changed = False
            for elem in list(tree.findall('Package')):
                name = elem.get('name', '')
                if not name:
                    continue
                if name.lower().endswith('.disabled'):
                    tree.remove(elem)
                    changed = True
                    continue
                if package_fs.is_copy_or_backup_name(name) and is_content_xml_package_active(elem, is_2020=is_2020_xml):
                    tree.remove(elem)
                    changed = True
                    continue
            if changed:
                seen_exact = set()
                for elem in list(tree.findall('Package')):
                    n = elem.get('name', '').strip().lower()
                    if n in seen_exact:
                        tree.remove(elem)
                    else:
                        seen_exact.add(n)
                ET.indent(tree, space='  ')
                xml_str = ET.tostring(tree, encoding='unicode')
                # Atomic write + one dated backup per run in %APPDATA%\SceneryX\content_xml_backups
                package_fs.write_text_atomic(
                    xml_path, '<?xml version="1.0" encoding="utf-8"?>\n' + xml_str.strip() + '\n',
                    backup_dir=os.path.join(USER_DATA_DIR, "content_xml_backups"),
                    backup_label=package_fs.label_for_path(xml_path))
        except Exception as _sx_err:
            sx_log.swallowed("scanner.sanitize_content_xml_files", _sx_err)


# Auto-migrate any existing legacy config files from local dev folder to %APPDATA%/SceneryX/
if not getattr(sys, 'frozen', False):
    for filename, target_path in [
        ("settings.json", SETTINGS_JSON_PATH),
        ("ratings.json", RATINGS_JSON_PATH),
        ("custom_prices.json", CUSTOM_PRICES_JSON_PATH),
        ("library_snapshot.json", SNAPSHOT_JSON_PATH),
        ("installed_airports.json", OUTPUT_JSON_PATH)
    ]:
        local_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), filename)
        if os.path.exists(local_path) and not os.path.exists(target_path):
            try:
                import shutil
                shutil.copy2(local_path, target_path)
            except Exception as _sx_err:
                sx_log.swallowed("scanner.<module>", _sx_err)

COMMERCIAL_PAYWARE_VENDORS = {
    # Major Publishers & Stores
    'orbx', 'orbxdirect', 'orbx simulation systems', 'orbx simulation systems pty ltd', 'orbx central',
    'contrail', 'inibuilds', 'ini-builds', 'inimanager', 'aerosoft', 'aerosoftone', 'aerosoft one',
    'justflight', 'just flight', 'simmarket', 'flightsimto_store', 'flightsimto store',

    # Tier-1, Tier-2 & Regional Commercial Scenery Studios (Global + Asia-Pacific + Oceania)
    'cloudsurf', 'cloudsurfasia', 'cloudsurf asia', 'cloudsurf asia simulations',
    'siamflight', 'siam flight',
    'wf scenery studio', 'wfscenery', 'wfscenery studio', 'wf scenery', 'wfss',
    'technobrain', 'techno brain', 'fs20-technobrain',
    'bdoaviation', 'bdo aviation',
    'samscene3d', 'samscene',
    'taimodels', 'tai models',
    'pacific islands simulation', 'pacsim', 'islandsim',
    'auscene', 'au scene',
    'nzasimulations', 'nza simulations', 'nza',
    'impulse simulations', 'impulse simulation', 'impulserc',
    'sxad',
    '29palms', '29 palms', '29palms scenery design',
    'simdesigngroup', 'sim design group', 'sdg', 'simdesigngroup-airport',
    'dominicdesignteam', 'dominic design team', 'dominic design', 'ddt',
    'flytampa', 'flytampa-amsterdam', 'flightbeam', 'flightbeam studios', 'fsdreamteam', 'fsdt',
    'drzewieckidesign', 'drzewiecki', 'drzewiecki design',
    'pyreegue', 'pyreegue dev co',
    'mkstudios', 'mk-studios', 'mk studios',
    'gaya', 'gaya simulations', 'gaya-simulations', 'gayasimulations',
    'latinvfr', 'lvfr', 'latinwings',
    'uk2000', 'uk2000scenery', 'pilotplus', 'pilot plus',
    'justsim', 'just sim',
    'francevfr', 'france vfr',
    'deimosinc', 'deimos inc', 'deimos',
    'bmw', 'bmw scenery', 'bmworld', 'bmworld & amsim', 'beautiful model of the world', 'bmtw',
    'amsim', 'fsx3d', 'lhsimulations',
    'pilotexperiencesim', 'pilot experience sim', 'pesim',
    'tailstrike', 'tailstrike designs', 'taburet', 'regesim', 'sea front simulations',
    'verticalsim', 'vertical sim',
    'boundless', 'macco', 'macco simulations', 'fsdg', 'flightsim development group',
    'tdm scenery design', 'sim-wings', 'simwings', 'sim_wings',
    'redwing', 'redwingsim', 'redwing simulations',
    'jetstream', 'jetstream designs',
    'slh', 'slhsimdesigns', 'slh_sim_designs', 'slh sim designs',
    'fly2high', 'northernsky', 'northern sky', 'northern sky studio',
    'feelthere', 'tropicalsim', 'tropical sim', 'noolaero', 'nool',
    'magmexico', 'pazscenery', 'barelli', 'barelli msfs',
    'imaginesim', 'taxi2gate', 't2g',
    'vividvis', 'vivid visual',
    'axonos', 'rdpreset', 'rdpresets', 'finch', 'finch simulation', 'dreamscenery', 'b4real',
    'x-codr', 'xcodr', 'godzone', 'chudoba', 'chudoba design', 'richard neswold', 'shining',
    'flightsim studio', 'fss', 'stardust', 'stardust simulations', 'skiathos', 'niels', 'rwytack',
    'rwy26', 'rwy26 simulations', 'flyingscenery', 'flying scenery', 'skyline simulations',
    'fsimstudio', 'fsimstudios', 'fs painter', 'skyport', 'skyport design', 'designworks',
    'airworthy designs', 'digital design', 'digitaldesign', 'funner2010', 'prealistic', 'perfect flight',
    'chilek', 'chilek scenery', 'mexicoovfr', 'mexico vfr', 'southsim', 'southsimulations',
    'scenerytr', 'scenerytrdesign', 'scenerytr design', 'scenery tr', 'agsim', 'ag-sim', 'st-designs',
    'pyszny', 'pyszny design', 'geardown', 'geardown simulations', 'vabb', 'vabb design',
    'rodriguez', 'rodriguez scenery', 'aliens', 'aliens simulations', 'aerobask', 'flyer',
    'bksim', 'shd', 'nemo', 'pilotg', 'rara-avis', 'aerodesigns', 'darkscenery', 'dark scenery',
    'romandesign', 'roman design', 'pksim', 'pk sim', 'vpilotdesigns',
    'mmsimulations', 'mm simulations', "m'm simulations", 'mm-simulations', 'm-m-simulations', 'mmsim', "m'm", 'mm',
    'simbitworld', 'bravoairspace', 'dcscenerydesign', 'fsxcenery', 'mxidesign', 'mxi design', 'sierrasim',
    'flightfx', 'ffx', 'shortfinal', 'shortfinal design', 'sfd',
    'burningbluedesign', 'burning blue design', 'burning blue',
    'iniscene', 'ini-scene', 'ini scene', 'stairport', 'stairport sceneries',
    'sofly', 'glideslope', 'glideslope pro', 'onfinal', 'onfinal studio',
    'vidandesign', 'vidan design', 'simnord', 'dreamflight', 'dreamflight studios',
    'aurascenery', 'aura scenery', 'cli4d', 'cli4d designs',
    'rfscenerybuilding', 'rfscenery', 'simaddons', 'mpscenery', 'mp scenery',
    'nyerges', 'nyerges design', 'vsim', 'ddesign'
}

VENDOR_MAP = {
    'cloudsurfasia': 'Cloudsurf Asia Simulations',
    'cloudsurf asia': 'Cloudsurf Asia Simulations',
    'cloudsurf': 'Cloudsurf Asia Simulations',
    'siamflight': 'SiamFlight',
    'siam flight': 'SiamFlight',
    'technobrain': 'TechnoBrain',
    'techno brain': 'TechnoBrain',
    'bdoaviation': 'BDOaviation',
    'bdo aviation': 'BDOaviation',
    'taimodels': 'TaiModels',
    'tai models': 'TaiModels',
    'pacsim': 'PacSim',
    'pacific islands simulation': 'PacSim',
    'islandsim': 'PacSim',
    'auscene': 'AUScene',
    'au scene': 'AUScene',
    'nzasimulations': 'NZA Simulations',
    'nza simulations': 'NZA Simulations',
    'nza': 'NZA Simulations',
    'sxad': 'SXAD',
    '29palms': '29Palms',
    '29 palms': '29Palms',
    'wfscenery': 'WF Scenery Studio',
    'wf scenery': 'WF Scenery Studio',
    'wfss': 'WF Scenery Studio',
    'romandesign': 'Roman Design',
    'roman design': 'Roman Design',
    'pksim': 'PKSim',
    'vpilotdesigns': 'VPilotDesigns',
    'mmsimulations': "M'M Simulations",
    'mm simulations': "M'M Simulations",
    "m'm simulations": "M'M Simulations",
    'mm-simulations': "M'M Simulations",
    'm-m-simulations': "M'M Simulations",
    'mmsim': "M'M Simulations",
    "m'm": "M'M Simulations",
    'mm': "M'M Simulations",
    'latinwings': 'LatinWings',
    'simbitworld': 'SimBitWorld',
    'bravoairspace': 'BravoAirspace',
    'dcscenerydesign': 'DC Scenery Design',
    'fsxcenery': 'FSXcenery',
    'mxidesign': 'MXI Design',
    'mxi design': 'MXI Design',
    'sierrasim': 'SierraSim',
    'simdesigngroup': 'Sim Design Group',
    'sim design group': 'Sim Design Group',
    'sdg': 'Sim Design Group',
    'dominicdesignteam': 'Dominic Design Team',
    'dominic design team': 'Dominic Design Team',
    'argaeus': 'Argaeus',
    'argaeus simulations': 'Argaeus',
    'argaeus studio': 'Argaeus',
    'scenerytr': 'SceneryTR Design',
    'scenerytrdesign': 'SceneryTR Design',
    'scenerytr design': 'SceneryTR Design',
    'scenery tr': 'SceneryTR Design',
    'agsim': 'AG Sim',
    'ag-sim': 'AG Sim',
    'slh': 'SLH Sim Designs',
    'slhsimdesigns': 'SLH Sim Designs',
    'slh_sim_designs': 'SLH Sim Designs',
    'slh sim designs': 'SLH Sim Designs',
    'fly2high': 'Fly2High',
    'northernsky': 'Northern Sky Studio',
    'northern sky': 'Northern Sky Studio',
    'northern sky studio': 'Northern Sky Studio',
    'feelthere': 'FeelThere',
    'tropicalsim': 'TropicalSim',
    'tropical sim': 'TropicalSim',
    'bmworld': 'BMWorld & AMSim',
    'nool': 'Nool Aeroservices',
    'noolaero': 'Nool Aeroservices',
    'impulse simulations': 'Impulse Simulations',
    'impulse simulation': 'Impulse Simulations',
    'impulse': 'Impulse Simulations',
    'impulserc': 'Impulse Simulations',
    'imaginesim': 'ImagineSim',
    'taxi2gate': 'Taxi2Gate',
    't2g': 'Taxi2Gate',
    'axonos': 'Axonos',
    'rdpreset': 'RDPresets',
    'rdpresets': 'RDPresets',
    'fsimstudio': 'FSimStudios',
    'fsimstudios': 'FSimStudios',
    'digitaldesign': 'Digital Design',
    'digital design': 'Digital Design',
    'airworthy': 'Airworthy Designs',
    'lvfr': 'LatinVFR',
    'latinvfr': 'LatinVFR',
    'simwings': 'Sim-Wings / Aerosoft',
    'sim-wings': 'Sim-Wings / Aerosoft',
    'sim_wings': 'Sim-Wings / Aerosoft',
    'aerosoft': 'Aerosoft',
    'inibuilds': 'iniBuilds',
    'ini-builds': 'iniBuilds',
    'flytampa': 'FlyTampa',
    'drzewieckidesign': 'Drzewiecki Design',
    'drzewiecki': 'Drzewiecki Design',
    'gaya-simulations': 'Gaya Simulations',
    'gayasimulations': 'Gaya Simulations',
    'gaya': 'Gaya Simulations',
    'uk2000scenery': 'UK2000 Scenery',
    'uk2000': 'UK2000 Scenery',
    'pilotplus': 'Pilot Plus',
    'justsim': 'JustSim',
    'just sim': 'JustSim',
    'francevfr': 'France VFR',
    'france vfr': 'France VFR',
    'lisium': 'Lisium',
    'lisiumsim': 'Lisium',
    'deimosinc': 'DeimoS Inc',
    'deimos': 'DeimoS Inc',
    'bmw': 'BMW Scenery',
    'amsim': 'AMSim',
    'fsx3d': 'FSX3D',
    'lhsimulations': 'LHSimulations',
    'lhsimulation': 'LHSimulations',
    'lhsim': 'LHSimulations',
    'pilotexperiencesim': 'Pilot Experience Sim',
    'pilot experience sim': 'Pilot Experience Sim',
    'pesim': 'Pilot Experience Sim',
    'orbx simulation systems': 'Orbx',
    'orbxdirect': 'Orbx',
    'orbx central': 'Orbx',
    'orbx': 'Orbx',
    'pyreegue': 'Pyreegue Dev Co',
    'flightbeam': 'Flightbeam Studios',
    'mkstudios': 'MK-Studios',
    'mk-studios': 'MK-Studios',
    'mk studios': 'MK-Studios',
    'tailstrike': 'Tailstrike Designs',
    'taburet': 'Taburet',
    'regesim': 'Regesim',
    'sea': 'Sea Front Simulations',
    'verticalsim': 'Verticalsim',
    'samscene3d': 'SamScene3D',
    'samscene': 'SamScene3D',
    'boundless': 'Boundless',
    'macco': 'Macco Simulations',
    'fsdg': 'FSDG',
    'redwing': 'Redwing Simulations',
    'jetstream': 'Jetstream Designs',
    'fsdreamteam': 'FSDreamTeam',
    'flightfx': 'FlightFX',
    'ffx': 'FlightFX',
    'shortfinal': 'ShortFinal Design',
    'shortfinal design': 'ShortFinal Design',
    'sfd': 'ShortFinal Design',
    'burningbluedesign': 'Burning Blue Design',
    'burning blue design': 'Burning Blue Design',
    'burning blue': 'Burning Blue Design',
    'iniscene': 'iniBuilds',
    'ini-scene': 'iniBuilds',
    'ini scene': 'iniBuilds',
    'stairport': 'Stairport Sceneries',
    'stairport sceneries': 'Stairport Sceneries',
    'sofly': 'SoFly',
    'glideslope': 'Glideslope Pro',
    'glideslope pro': 'Glideslope Pro',
    'onfinal': 'OnFinal Studio',
    'onfinal studio': 'OnFinal Studio',
    'vidandesign': 'Vidan Design',
    'vidan design': 'Vidan Design',
    'simnord': 'SimNord',
    'dreamflight': 'Dreamflight Studios',
    'dreamflight studios': 'Dreamflight Studios',
    'aurascenery': 'Aura Scenery',
    'aura scenery': 'Aura Scenery',
    'cli4d': 'Cli4D Designs',
    'cli4d designs': 'Cli4D Designs',
    'rfscenerybuilding': 'RFSceneryBuilding',
    'rfscenery': 'RFSceneryBuilding',
    'simaddons': 'SimAddons',
    'mpscenery': 'MP Scenery',
    'mp scenery': 'MP Scenery',
    'nyerges': 'Nyerges Design',
    'nyerges design': 'Nyerges Design',
    'vsim': 'Verticalsim',
    'ddesign': 'Drzewiecki Design',
    # Official MSFS / Asobo placed strictly LAST so 3rd-party studios (Orbx, etc.) always win precedence
    'asobo': 'Microsoft / Asobo',
    'microsoft': 'Microsoft / Asobo'
}

PAYWARE_SHORT_VENDOR_RE = {
    key: re.compile(rf'(^|[-_ .\(\[])({re.escape(key)})([-_ .\)\]]|$)')
    for key in COMMERCIAL_PAYWARE_VENDORS if len(key) <= 3
}

VENDOR_SHORT_KEYS_RE = {
    key: re.compile(rf'(^|[-_ ]){re.escape(key)}([-_ ]|$)')
    for key in VENDOR_MAP if len(key) <= 3
}
VENDOR_SHORT_KEYS_WORD_RE = {
    key: re.compile(rf'\b{re.escape(key)}\b')
    for key in VENDOR_MAP if len(key) <= 3
}

EXCLUDE_WORDS = {
    'wasm', 'logo', 'cata', 'lvar', 'data', 'nav2', 'auto', 'vfr1', 'vfr2', 'pack', 
    'mesh', 'traf', 'airc', 'livr', 'tool', 'aircraft', 'livery', 'liveries', 'cabin',
    'utility', 'sound', 'vfx', 'effect', 'effects', 'traffic', 'vdgs', 'toolbar', 'tree', 'trees',
    'interior', 'scenery', 'project', 'version', 'mode', 'model', 'text', 'texture', 'html', 'json',
    'ktx2', 'ktx2p', 'sign', 'fact', 'wall', 'link', 'pa33', 'pa34', 'pa35', 'pa36', 'pa37', 'sdv2',
    'edge', 'leaf', 'side', 'fact', 'link', 'code', 'base', 'area', 'zone', 'west', 'east', 'south',
    'north', 'city', 'park', 'port', 'view', 'main', 'road', 'hill', 'lake', 'bay',
    'farm', 'hang', 'silo', 'gate', 'bush', 'shed', 'rail', 'fuel', 'fire', 'flag', 'tile', 'male', 'barb',
    'panama', 'france', 'germany', 'spain', 'italy', 'england', 'poland', 'japan', 'china',
    'canada', 'mexico', 'brazil', 'australia', 'alaska', 'hawaii', 'california', 'texas', 'florida'
}

NON_AIRPORT_KEYWORDS = [
    'landingchallenge', 'landing-challenge', 'point-of-interest', 'pointofinterest',
    'discovery', 'passiveaircraft', 'passive-aircraft', 'challenges', 'activities', 'activity',
    'certification', 'procedural', 'trainings', 'training', 'travelbook', 'simobjects', 'ships',
    'modellib', 'library1v14', 'library2v14', 'commonlibrary', 'object-library', 'asset-library',
    'assetpack', 'asset-pack', 'sdr-pack', 'windy-things', 'palm_trees_library', 'vegetation-library',
    'totof-aircraft-library', 'dave-3d-people', 'seismic-library', 'vertical-obstructions', 'verticalobstructions', 'crowds', 'gliders',
    'asobo-aircraft', 'fs20-asobo-aircraft', 'fs24-asobo-aircraft', 'fnx-aircraft', 'flybywire-aircraft',
    'fbw-a20n', 'fnx-livery', 'livery', 'aircraft', 'utility', 'toolbar', 'disastertracker', 'fenix', 'fnx',
    'pmdg', 'a220', 'a320', 'a319', 'a321', 'a350', 'b737', 'b747', 'b777', 'b787', 'crj', 'blackbox', 'maddog', 'tfdi',
    'fleet', 'fleetpack', 'repaint', 'texturepack', 'soundpack',
    'fsdreamteam-gsx', 'gsx-pro', 'kt-gsx', 'navigraph', 'fsltl', 'airrace', 'redbull',
    'sceneryx', 'sceneryx-ingame-panel', 'wildbill75-sceneryx', 'sayintentions',
    'landmarks', 'landmark', 'cityscape', 'photogrammetry', 'seasons', 'biomes',
    'sightseeing', 'citytimes', 'city-times', 'city_times', 'citywow', 'city-wow', 'city_wow',
    'moderncities', 'modern-cities', 'modern_cities', 'citypack', 'city-pack', 'city_pack',
    'cityupdate', 'city-update', 'city_update', 'city-landmarks', 'city_landmarks', 'skyline', 'skylines',
    'vfr-landmarks', 'vfr_landmarks', 'vfr-city', 'poilocalisation', 'worldupdate', 'world-update',
    'asobo-scenery-', 'microsoft-scenery-', 'asobo-mission', 'mission-templates', 'fs-freeflight', 'freeflight',
    'microsoft-pgg', '-pgg-', 'pgg-', 'helipad-worldwide', 'monument-valley',
    '-rbr1', '-rbr2', '-rbr3', '-rbr4', '-rbr5', '-rbr6',
    'vessels', 'vessel', 'ferries', 'ferry', 'boats', 'gaist', 'seafront',
    'obstacles', 'obstacle', 'powerlines', 'powerline', 'windfarms', 'windfarm', 'windturbines', 'solarfarms',
    'cooling-towers', 'coolingtowers', 'we-love-vfr', 'welovevfr', 'mamudesign', 'puffinflight',
    'nightlighting', 'night-lighting', 'night_lighting', 'night-enhanced', 'nightenhanced', '3d-night',
    'terrain-mesh', 'elevation-mesh', 'lidar', 'coastline', 'coastlines', 'waterfix', 'water-fix', 'bijan', 'rex-accu', 'zinertek',
    'north-america-mesh', 'europe-mesh', 'south-america-mesh', 'asia-mesh', 'africa-mesh', 'oceania-mesh',
    'fs-base', 'fs24-fs-base', 'fs20-fs-base', 'coverage-map', 'coverage', 'genericairports',
    'generic-airports', 'bushtrip', 'bush-trip', 'bush', 'bushchallenge', 'bush-challenge',
    'flight-tutorials', 'tutorials', 'tutorial', 'shortto', 'shortldg', 'waterldg', 'waterto', 'watertr',
    'downdraft', 'career', 'career-mode', 'flight-lessons', 'lessons', 'examination', 'exam', 'emergency',
    'asobo-live', 'asobo-nav', 'asobo-generic', 'instruments', 'instrument', 'avionics', 'workingtitle',
    'g1000', 'g3000', 'g5000', 'wt21', 'proline'
]

ADDON_LIBRARY_KEYWORDS = [
    'interior', 'extension', 'mesh', 'aerial',
    'ortho', 'vdgs', 'lights', 'trees', 'vegetation', 'gsx', 'enhancement', 'optional'
]

FIX_PATCH_KEYWORDS = [
    'fix', 'patch', 'flatten', 'fixer', 'correction', 'enhancement', 'mod',
    'update-fix', 'gsx-fix', 'vdgs-fix', 'ils-fix', 'nav-fix', 'lighting-fix',
    'taxiway-fix', 'runway-fix', 'flatten-fix', 'zparking', 'parking', 'vdgs',
    'stalex', 'stg', 'overlay', 'exclusion', 'excl', 'profile', 'xavios',
    'jetway', 'jetways', 'gate', 'gates', 'frequency', 'frequencies', 'marking', 'markings',
    'interior', 'optional', 'extension', 'mesh', 'aerial', 'ortho', 'lights', 'lighting',
    'trees', 'vegetation', 'texture', 'textures', 'liveries', 'livery',
    'static', 'statics', 'cars', 'people'
]

# Explicit exceptions for packages whose names contain "fix" but are genuine full sceneries
MAIN_SCENERY_EXCEPTIONS = {
    'wombiiactual-airport-enbr-fleslandfix'
}

# Official MSFS Standard Edition Handcrafted Airports (Base Game Standard + World Updates I to XVIII)
ASOBO_STANDARD_ICAOS = {
    # MSFS Base Game Standard Edition Handcrafted Airports (40)
    'KASE', 'WX53', 'SPGL', 'LFLJ', 'EIDL', 'HUEN', 'LPMA', 'LXGB', 'TFFJ', 'RJTT',
    'LOWI', 'TNCS', 'EYLI', 'ZUGU', 'EYKL', 'KLAX', 'SEQM', 'NZMF', 'KSWF', 'LFMN',
    'KMCO', 'LFPG', 'VQPR', 'NZQN', 'SBGL', 'KSEZ', 'MRSN', 'YSSY', 'KTEX', 'VNLK',
    'MHTG', 'CYYZ', 'CYVR', 'KCRW', 'NZWN', 'KMPI',

    # World Update I: Japan
    'PAFR', 'RJFU', 'RJCK', 'RJTH', 'RJX8', 'ROKR', 'RORS',

    # World Update II: USA
    'KATL', 'KFHR', 'KDFW', 'C53',

    # World Update III: UK & Ireland
    'EGPR', 'EGGP', 'EGHC', 'EGCB', 'EG78',

    # World Update IV: France & Benelux
    'LFHM', 'EHRD',

    # World Update V: Nordics
    'EKRN', 'BIIS', 'ESSA', 'ENSB', 'EFVA',

    # World Update VI: Germany, Austria, Switzerland
    'LOWK', 'EDHL', 'LSZR', 'EDDS',

    # World Update VII: Australia
    'YMBT', 'YLRE', 'YPBO', 'YSHL',

    # World Update VIII: Iberia (Spain & Portugal)
    'LESU', 'LPPI', 'LPFR', 'LECO',

    # World Update IX: Italy & Malta
    'LICJ', 'LILO', 'LIRJ', 'LIPB',

    # World Update XI: Canada
    'CYCG',

    # World Update XII: New Zealand
    'NZGS', 'NZMJ', 'NZQE', 'NZRO', 'NZTL', 'NZWR', 'NZWS', 'T004',

    # World Update XIII: Oceania, Hawaii, Antarctica
    'SCIP', 'PHKO', 'AGGN', 'NTTB', 'NTTM', 'NFFN', 'PLPA', 'AYIN',

    # World Update XIV: Central Eastern Europe
    'LKKV', 'LZTT', 'LHPP', 'LJZA', 'LDRI', 'LQPD',

    # World Update XV: Nordics 2 & Greenland
    'BIAR', 'ENRA', 'ESNQ', 'EFIV', 'ENLK',

    # World Update XVI: Caribbean
    'MUCL', 'MDPP', 'MTCA', 'MKJS', 'TTCP', 'MYEH', 'TFFS',

    # World Update XVII: UK & Ireland 2
    'EGLF', 'EGSS', 'EICK', 'EGPB', 'EGFF',

    # World Update XVIII: Germany, Austria, Switzerland 2
    'LOWS', 'EDDM', 'LSZB'
}

# Deluxe Edition Specific Handcrafted Airports
ASOBO_DELUXE_ICAOS = {'EDHL', 'EGPR', 'LECO', 'LSZA', 'KDEN'}

# Premium Deluxe Specific Handcrafted Airports
ASOBO_PREMIUM_DELUXE_ICAOS = {'KSFO', 'FACT', 'HECA', 'OMAA', 'RJTH', 'EHAM', 'EGLL', 'KORD', 'LEMD', 'OMDB'}

WORLD_UPDATES_MAP = {
    # World Update I: Japan
    'PAFR': 'World Update I: Japan', 'RJFU': 'World Update I: Japan', 'RJCK': 'World Update I: Japan',
    'RJTH': 'World Update I: Japan', 'RJX8': 'World Update I: Japan', 'ROKR': 'World Update I: Japan',
    'RORS': 'World Update I: Japan', 'RJTT': 'World Update I: Japan', 'RJAA': 'World Update I: Japan',

    # World Update II: USA
    'KATL': 'World Update II: USA', 'KFHR': 'World Update II: USA', 'KDFW': 'World Update II: USA',
    'C53': 'World Update II: USA', 'KSEAT': 'World Update II: USA', 'KFRH': 'World Update II: USA',

    # World Update III: UK & Ireland
    'EGPR': 'World Update III: UK & Ireland', 'EGGP': 'World Update III: UK & Ireland',
    'EGHC': 'World Update III: UK & Ireland', 'EGCB': 'World Update III: UK & Ireland',
    'EG78': 'World Update III: UK & Ireland', 'EGLL': 'World Update III: UK & Ireland',
    'EGBB': 'World Update III: UK & Ireland', 'EGJJ': 'World Update III: UK & Ireland',

    # World Update IV: France & Benelux
    'LFHM': 'World Update IV: France & Benelux', 'EHRD': 'World Update IV: France & Benelux',
    'LFPG': 'World Update IV: France & Benelux', 'LFLB': 'World Update IV: France & Benelux',
    'LFMN': 'World Update IV: France & Benelux', 'EHAM': 'World Update IV: France & Benelux',
    'EBBR': 'World Update IV: France & Benelux', 'LFPO': 'World Update IV: France & Benelux',

    # World Update V: Nordics
    'EKRN': 'World Update V: Nordics', 'BIIS': 'World Update V: Nordics', 'ESSA': 'World Update V: Nordics',
    'ENSB': 'World Update V: Nordics', 'EFVA': 'World Update V: Nordics', 'EKCH': 'World Update V: Nordics',
    'ENGM': 'World Update V: Nordics', 'BIKF': 'World Update V: Nordics',

    # World Update VI: DACH (Germany, Austria, Switzerland)
    'LOWK': 'World Update VI: DACH', 'EDHL': 'World Update VI: DACH',
    'LSZR': 'World Update VI: DACH',
    'EDDB': 'World Update VI: DACH', 'EDDF': 'World Update VI: DACH',
    'LOWW': 'World Update VI: DACH', 'LSZH': 'World Update VI: DACH',
    'LOWI': 'World Update VI: DACH', 'LSZA': 'World Update VI: DACH',

    # World Update VII: Australia
    'YMBT': 'World Update VII: Australia', 'YLRE': 'World Update VII: Australia',
    'YPBO': 'World Update VII: Australia', 'YSHL': 'World Update VII: Australia',
    'YSSY': 'World Update VII: Australia', 'YBBN': 'World Update VII: Australia',

    # World Update VIII: Iberia (Spain & Portugal)
    'LPMA': 'World Update VIII: Iberia (Madeira)', 'LESU': 'World Update VIII: Iberia',
    'LPPI': 'World Update VIII: Iberia', 'LPFR': 'World Update VIII: Iberia',
    'LECO': 'World Update VIII: Iberia', 'LEMD': 'World Update VIII: Iberia',
    'LEBL': 'World Update VIII: Iberia', 'LPPT': 'World Update VIII: Iberia',
    'GCXO': 'World Update VIII: Iberia', 'GCTS': 'World Update VIII: Iberia',

    # World Update IX: Italy & Malta
    'LICJ': 'World Update IX: Italy & Malta', 'LILO': 'World Update IX: Italy & Malta',
    'LIRJ': 'World Update IX: Italy & Malta', 'LIPB': 'World Update IX: Italy & Malta',
    'LIRF': 'World Update IX: Italy & Malta', 'LIMC': 'World Update IX: Italy & Malta',
    'LMML': 'World Update IX: Italy & Malta',

    # World Update X: USA
    'KDEN': 'World Update X: USA', 'KSFO': 'World Update X: USA',

    # World Update XI: Canada
    'CYCG': 'World Update XI: Canada', 'CYYZ': 'World Update XI: Canada',
    'CYVR': 'World Update XI: Canada', 'CYHU': 'World Update XI: Canada',

    # World Update XII: New Zealand
    'NZGS': 'World Update XII: New Zealand', 'NZMJ': 'World Update XII: New Zealand',
    'NZQE': 'World Update XII: New Zealand', 'NZRO': 'World Update XII: New Zealand',
    'NZTL': 'World Update XII: New Zealand', 'NZWR': 'World Update XII: New Zealand',
    'NZWS': 'World Update XII: New Zealand', 'T004': 'World Update XII: New Zealand',
    'NZQN': 'World Update XII: New Zealand', 'NZAA': 'World Update XII: New Zealand',

    # World Update XIII: Oceania, Hawaii, Antarctica
    'SCIP': 'World Update XIII: Oceania', 'PHKO': 'World Update XIII: Oceania',
    'AGGN': 'World Update XIII: Oceania', 'NTTB': 'World Update XIII: Oceania',
    'NTTM': 'World Update XIII: Oceania', 'NFFN': 'World Update XIII: Oceania',
    'PLPA': 'World Update XIII: Oceania', 'AYIN': 'World Update XIII: Oceania',

    # World Update XIV: Central & Eastern Europe
    'LKKV': 'World Update XIV: Central Europe', 'LZTT': 'World Update XIV: Central Europe',
    'LHPP': 'World Update XIV: Central Europe', 'LJZA': 'World Update XIV: Central Europe',
    'LDRI': 'World Update XIV: Central Europe', 'LQPD': 'World Update XIV: Central Europe',
    'EPWA': 'World Update XIV: Central Europe', 'LKPR': 'World Update XIV: Central Europe',

    # World Update XV: Nordics II & Greenland
    'BIAR': 'World Update XV: Nordics II', 'ENRA': 'World Update XV: Nordics II',
    'ESNQ': 'World Update XV: Nordics II', 'EFIV': 'World Update XV: Nordics II',
    'ENLK': 'World Update XV: Nordics II', 'ENBR': 'World Update XV: Nordics II',

    # World Update XVI: Caribbean
    'MUCL': 'World Update XVI: Caribbean', 'MDPP': 'World Update XVI: Caribbean',
    'MTCA': 'World Update XVI: Caribbean', 'MKJS': 'World Update XVI: Caribbean',
    'TTCP': 'World Update XVI: Caribbean', 'MYEH': 'World Update XVI: Caribbean',
    'TFFS': 'World Update XVI: Caribbean', 'TNCM': 'World Update XVI: Caribbean',

    # World Update XVII: UK & Ireland II
    'EGLF': 'World Update XVII: UK & Ireland II', 'EGSS': 'World Update XVII: UK & Ireland II',
    'EICK': 'World Update XVII: UK & Ireland II', 'EGPB': 'World Update XVII: UK & Ireland II',
    'EGFF': 'World Update XVII: UK & Ireland II',

    # World Update XVIII: DACH II
    'LOWS': 'World Update XVIII: DACH II', 'EDDM': 'World Update XVIII: DACH II',
    'LSZB': 'World Update XVIII: DACH II', 'EDDN': 'World Update XVIII: DACH II',

    # City Updates
    'EGLC': 'City Update I: London', 'LFPN': 'City Update II: France',
    'EDDS': 'City Update III: Germany', 'LSGG': 'City Update IV: Switzerland',

    # Base Game Edition Handcrafted
    'KORD': 'Premium Deluxe Base', 'OMDB': 'Premium Deluxe Base',
    'FACT': 'Premium Deluxe Base', 'HECA': 'Premium Deluxe Base',
    'OMAA': 'Premium Deluxe Base', 'KLAX': 'Standard Edition Base',
    'SEQM': 'Standard Edition Base', 'NZMF': 'Standard Edition Base',
    'VQPR': 'Standard Edition Base', 'SBGL': 'Standard Edition Base',
    'KASE': 'Standard Edition Base', 'LXGB': 'Standard Edition Base',
    'TFFJ': 'Standard Edition Base', 'WX53': 'Standard Edition Base',
    'SPGL': 'Standard Edition Base', 'LFLJ': 'Standard Edition Base'
}

def get_world_update_name(icao, folder_name=""):
    if icao in WORLD_UPDATES_MAP:
        return WORLD_UPDATES_MAP[icao]
    fn = (folder_name or "").lower()
    if "iberia" in fn: return "World Update VIII: Iberia"
    if "japan" in fn: return "World Update I: Japan"
    if "nordic" in fn: return "World Update V: Nordics"
    if "france" in fn or "benelux" in fn: return "World Update IV: France & Benelux"
    if "italy" in fn or "malta" in fn: return "World Update IX: Italy & Malta"
    if "caribbean" in fn: return "World Update XVI: Caribbean"
    if "oceania" in fn: return "World Update XIII: Oceania"
    if "australia" in fn: return "World Update VII: Australia"
    if "newzealand" in fn: return "World Update XII: New Zealand"
    if "canada" in fn: return "World Update XI: Canada"
    if "uk" in fn or "ireland" in fn: return "World Update III: UK & Ireland"
    if "germany" in fn or "dach" in fn or "austria" in fn: return "World Update VI: DACH"
    if "cityupdate" in fn: return "Asobo City Update"
    if "worldupdate" in fn: return "Asobo World Update"
    return "Asobo Sim Update"

# Exhaustive France VFR Regional & Commercial Airport Packs Catalog
FRANCE_VFR_BUNDLES = {
    # 1. Airport FRANCE Pack 1 (Commercial Hubs: Bordeaux, Clermont-Ferrand, Brest, Strasbourg, Montpellier)
    'apt1': ['LFBD', 'LFLC', 'LFRB', 'LFST', 'LFMT'],
    'apt1-airportfrance-pack1': ['LFBD', 'LFLC', 'LFRB', 'LFST', 'LFMT'],
    'airport-apt1-airportfrance-pack1': ['LFBD', 'LFLC', 'LFRB', 'LFST', 'LFMT'],
    'airportfrance-pack1': ['LFBD', 'LFLC', 'LFRB', 'LFST', 'LFMT'],

    # 2. Airport FRANCE Pack 2 (Commercial Hubs: Beauvais, Chambery, Lille, Perpignan, Rennes)
    'apt2': ['LFOB', 'LFLB', 'LFQQ', 'LFMP', 'LFRN'],
    'apt2-airportfrance-pack2': ['LFOB', 'LFLB', 'LFQQ', 'LFMP', 'LFRN'],
    'airport-apt2-airportfrance-pack2': ['LFOB', 'LFLB', 'LFQQ', 'LFMP', 'LFRN'],
    'airportfrance-pack2': ['LFOB', 'LFLB', 'LFQQ', 'LFMP', 'LFRN'],

    # 3. Airport FRANCE Pack 3 (Commercial Hubs: Marseille, Bale-Mulhouse, Tarbes-Lourdes, Metz-Nancy, Caen)
    'apt3': ['LFML', 'LFSB', 'LFBT', 'LFJL', 'LFRK'],
    'apt3-airportfrance-pack3': ['LFML', 'LFSB', 'LFBT', 'LFJL', 'LFRK'],
    'airport-apt3-airportfrance-pack3': ['LFML', 'LFSB', 'LFBT', 'LFJL', 'LFRK'],
    'airportfrance-pack3': ['LFML', 'LFSB', 'LFBT', 'LFJL', 'LFRK'],

    # 4. Airport FRANCE Pack 4 (Commercial Hubs: La Rochelle, Pau, Calvi, Ajaccio, Nantes)
    'apt4': ['LFBH', 'LFBP', 'LFKC', 'LFKJ', 'LFRS'],
    'apt4-airportfrance-pack4': ['LFBH', 'LFBP', 'LFKC', 'LFKJ', 'LFRS'],
    'airport-apt4-airportfrance-pack4': ['LFBH', 'LFBP', 'LFKC', 'LFKJ', 'LFRS'],
    'airportfrance-pack4': ['LFBH', 'LFBP', 'LFKC', 'LFKJ', 'LFRS'],

    # 5. Paris VFR Airports (Ile-de-France regional aerodromes)
    'pidf-parisvfrairports': ['LFPN', 'LFPV', 'LFPQ', 'LFPT', 'LFPK', 'LFPL', 'LFPM'],
    'airport-pidf-parisvfrairports': ['LFPN', 'LFPV', 'LFPQ', 'LFPT', 'LFPK', 'LFPL', 'LFPM'],
    'parisvfrairports': ['LFPN', 'LFPV', 'LFPQ', 'LFPT', 'LFPK', 'LFPL', 'LFPM'],

    # 6. Sud-Est VFR Airports
    'sevfrairports': [
        'LFHH', 'LFHN', 'LFHS', 'LFHV', 'LFKA', 'LFKO', 'LFKS', 'LFKT', 'LFLG', 'LFLI', 'LFLP', 'LFLQ', 
        'LFLU', 'LFLY', 'LFMA', 'LFMC', 'LFMD', 'LFME', 'LFMH', 'LFMI', 'LFMO', 'LFMQ', 'LFMR', 'LFMV', 
        'LFMY', 'LFMZ', 'LFNB', 'LFNF', 'LFNR', 'LFNT', 'LFTH', 'LFTZ', 'LFYS'
    ],
    '800-sevfrairports': [
        'LFHH', 'LFHN', 'LFHS', 'LFHV', 'LFKA', 'LFKO', 'LFKS', 'LFKT', 'LFLG', 'LFLI', 'LFLP', 'LFLQ', 
        'LFLU', 'LFLY', 'LFMA', 'LFMC', 'LFMD', 'LFME', 'LFMH', 'LFMI', 'LFMO', 'LFMQ', 'LFMR', 'LFMV', 
        'LFMY', 'LFMZ', 'LFNB', 'LFNF', 'LFNR', 'LFNT', 'LFTH', 'LFTZ', 'LFYS'
    ],

    # 7. Sud-Ouest VFR Airports
    'sovfrairports': [
        'LFBA', 'LFBC', 'LFBE', 'LFBF', 'LFBG', 'LFBM', 'LFBS', 'LFBU', 'LFBX', 'LFBY', 'LFCA', 'LFCB', 
        'LFCC', 'LFCD', 'LFCH', 'LFCI', 'LFCK', 'LFCL', 'LFCN', 'LFCR', 'LFCY', 'LFCZ', 'LFDM', 'LFDN', 
        'LFDP', 'LFDT', 'LFDX', 'LFES', 'LFIT', 'LFSL', 'LFSM', 'LFTM'
    ],
    '800-sovfrairports': [
        'LFBA', 'LFBC', 'LFBE', 'LFBF', 'LFBG', 'LFBM', 'LFBS', 'LFBU', 'LFBX', 'LFBY', 'LFCA', 'LFCB', 
        'LFCC', 'LFCD', 'LFCH', 'LFCI', 'LFCK', 'LFCL', 'LFCN', 'LFCR', 'LFCY', 'LFCZ', 'LFDM', 'LFDN', 
        'LFDP', 'LFDT', 'LFDX', 'LFES', 'LFIT', 'LFSL', 'LFSM', 'LFTM'
    ],

    # 8. Nord-Ouest VFR Airports
    'novfrairports': [
        'LFAB', 'LFAE', 'LFAL', 'LFAU', 'LFEA', 'LFEB', 'LFEC', 'LFED', 'LFEQ', 'LFES', 'LFEY', 'LFJR', 
        'LFOE', 'LFOD', 'LFOO', 'LFOS', 'LFOV', 'LFRC', 'LFRD', 'LFRF', 'LFRG', 'LFRH', 'LFRI', 'LFRJ', 
        'LFRM', 'LFRO', 'LFRT', 'LFRU', 'LFRV', 'LFRW', 'LFRZ', 'LFTQ'
    ],
    '800-novfrairports': [
        'LFAB', 'LFAE', 'LFAL', 'LFAU', 'LFEA', 'LFEB', 'LFEC', 'LFED', 'LFEQ', 'LFES', 'LFEY', 'LFJR', 
        'LFOE', 'LFOD', 'LFOO', 'LFOS', 'LFOV', 'LFRC', 'LFRD', 'LFRF', 'LFRG', 'LFRH', 'LFRI', 'LFRJ', 
        'LFRM', 'LFRO', 'LFRT', 'LFRU', 'LFRV', 'LFRW', 'LFRZ', 'LFTQ'
    ],

    # 9. Nord-Est VFR Airports
    'nevfrairports': [
        'LFAC', 'LFAD', 'LFAQ', 'LFAT', 'LFGA', 'LFGB', 'LFGC', 'LFGD', 'LFGE', 'LFGJ', 'LFGK', 'LFGO', 
        'LFGP', 'LFGQ', 'LFGV', 'LFGY', 'LFHJ', 'LFHQ', 'LFHY', 'LFIG', 'LFIH', 'LFIK', 'LFJL', 'LFJS', 
        'LFJY', 'LFOB', 'LFOJ', 'LFOR', 'LFOV', 'LFQK', 'LFQT', 'LFQU', 'LFQV', 'LFQW', 'LFQX', 'LFQY', 'LFQZ'
    ],
    '800-nevfrairports': [
        'LFAC', 'LFAD', 'LFAQ', 'LFAT', 'LFGA', 'LFGB', 'LFGC', 'LFGD', 'LFGE', 'LFGJ', 'LFGK', 'LFGO', 
        'LFGP', 'LFGQ', 'LFGV', 'LFGY', 'LFHJ', 'LFHQ', 'LFHY', 'LFIG', 'LFIH', 'LFIK', 'LFJL', 'LFJS', 
        'LFJY', 'LFOB', 'LFOJ', 'LFOR', 'LFOV', 'LFQK', 'LFQT', 'LFQU', 'LFQV', 'LFQW', 'LFQX', 'LFQY', 'LFQZ'
    ],

    # 10. Centre VFR Airports
    'centrevfrairports': [
        'LFBJ', 'LFBK', 'LFCE', 'LFEF', 'LFEM', 'LFFV', 'LFGF', 'LFGI', 'LFGZ', 'LFHA', 'LFHP', 'LFHQ', 
        'LFHR', 'LFHX', 'LFHY', 'LFJO', 'LFOA', 'LFOI', 'LFOP', 'LFOT', 'LFOX', 'LFPI', 'LFRU', 'LFSU', 'LFTL', 'LFTU'
    ],
    '800-centrevfrairports': [
        'LFBJ', 'LFBK', 'LFCE', 'LFEF', 'LFEM', 'LFFV', 'LFGF', 'LFGI', 'LFGZ', 'LFHA', 'LFHP', 'LFHQ', 
        'LFHR', 'LFHX', 'LFHY', 'LFJO', 'LFOA', 'LFOI', 'LFOP', 'LFOT', 'LFOX', 'LFPI', 'LFRU', 'LFSU', 'LFTL', 'LFTU'
    ],
    'vfrcentrairports': [
        'LFBJ', 'LFBK', 'LFCE', 'LFEF', 'LFEM', 'LFFV', 'LFGF', 'LFGI', 'LFGZ', 'LFHA', 'LFHP', 'LFHQ', 
        'LFHR', 'LFHX', 'LFHY', 'LFJO', 'LFOA', 'LFOI', 'LFOP', 'LFOT', 'LFOX', 'LFPI', 'LFRU', 'LFSU', 'LFTL', 'LFTU'
    ],
    '800-vfrcentrairports': [
        'LFBJ', 'LFBK', 'LFCE', 'LFEF', 'LFEM', 'LFFV', 'LFGF', 'LFGI', 'LFGZ', 'LFHA', 'LFHP', 'LFHQ', 
        'LFHR', 'LFHX', 'LFHY', 'LFJO', 'LFOA', 'LFOI', 'LFOP', 'LFOT', 'LFOX', 'LFPI', 'LFRU', 'LFSU', 'LFTL', 'LFTU'
    ],

    # 11. Corse VFR Airports
    'corsevfrairports': ['LFKB', 'LFKF', 'LFKC', 'LFKJ', 'LFKS'],
    '800-corsevfrairports': ['LFKB', 'LFKF', 'LFKC', 'LFKJ', 'LFKS'],
    'vfrcorseairports': ['LFKB', 'LFKF', 'LFKC', 'LFKJ', 'LFKS'],
    'airport-lfkb-bastia': ['LFKB'],
    'lfkb-bastia': ['LFKB'],

    # 12. Marseille Provence
    '800-marseille': ['LFML'],
    'marseille': ['LFML'],

    # 13. iniBuilds Skydive Dubai
    'inibuilds-airport-omdu-skydive-dubai': ['OMDU'],
    'airport-omdu-skydive-dubai': ['OMDU'],
    'omdu-skydive-dubai': ['OMDU']
}

SPECIAL_BUNDLE_MAP = {}
for base_k, icaos in FRANCE_VFR_BUNDLES.items():
    SPECIAL_BUNDLE_MAP[base_k] = icaos
    clean_k = base_k[4:] if base_k.startswith('800-') else base_k
    prefixes = [
        "", "francevfr-", "fs20-francevfr-", "fs24-francevfr-",
        "community-francevfr-", "communityfs20-francevfr-", "communityfs24-francevfr-",
        "official-francevfr-", "officialfs20-francevfr-", "officialfs24-francevfr-",
        "francevfr-800-", "fs20-francevfr-800-", "fs24-francevfr-800-",
        "community-francevfr-800-", "communityfs20-francevfr-800-", "communityfs24-francevfr-800-",
        "official-francevfr-800-", "officialfs20-francevfr-800-", "officialfs24-francevfr-800-"
    ]
    for pfx in prefixes:
        SPECIAL_BUNDLE_MAP[f"{pfx}{base_k}"] = icaos
        SPECIAL_BUNDLE_MAP[f"{pfx}{clean_k}"] = icaos

BUNDLE_PACKAGE_PRICES = {
    'francevfr-airport-pidf-parisvfrairports': {'price': 29.90, 'name': 'France VFR - Paris VFR Airports Pack'},
    'fs20-francevfr-airport-pidf-parisvfrairports': {'price': 29.90, 'name': 'France VFR - Paris VFR Airports Pack'},
    'fs24-francevfr-airport-pidf-parisvfrairports': {'price': 29.90, 'name': 'France VFR - Paris VFR Airports Pack'},
    'francevfr-airport-apt1-airportfrance-pack1': {'price': 29.90, 'name': 'France VFR - Airport France Pack 1'},
    'fs20-francevfr-airport-apt1-airportfrance-pack1': {'price': 29.90, 'name': 'France VFR - Airport France Pack 1'},
    'fs24-francevfr-airport-apt1-airportfrance-pack1': {'price': 29.90, 'name': 'France VFR - Airport France Pack 1'},
    'francevfr-airport-apt2-airportfrance-pack2': {'price': 29.90, 'name': 'France VFR - Airport France Pack 2'},
    'fs20-francevfr-airport-apt2-airportfrance-pack2': {'price': 29.90, 'name': 'France VFR - Airport France Pack 2'},
    'fs24-francevfr-airport-apt2-airportfrance-pack2': {'price': 29.90, 'name': 'France VFR - Airport France Pack 2'},
    'francevfr-airport-apt3-airportfrance-pack3': {'price': 29.90, 'name': 'France VFR - Airport France Pack 3'},
    'fs20-francevfr-airport-apt3-airportfrance-pack3': {'price': 29.90, 'name': 'France VFR - Airport France Pack 3'},
    'fs24-francevfr-airport-apt3-airportfrance-pack3': {'price': 29.90, 'name': 'France VFR - Airport France Pack 3'},
    'francevfr-airport-apt4-airportfrance-pack4': {'price': 29.90, 'name': 'France VFR - Airport France Pack 4'},
    'fs20-francevfr-airport-apt4-airportfrance-pack4': {'price': 29.90, 'name': 'France VFR - Airport France Pack 4'},
    'fs24-francevfr-airport-apt4-airportfrance-pack4': {'price': 29.90, 'name': 'France VFR - Airport France Pack 4'},
    'francevfr-800-sevfrairports': {'price': 24.90, 'name': 'France VFR - Sud-Est VFR Airports Pack'},
    'fs20-francevfr-800-sevfrairports': {'price': 24.90, 'name': 'France VFR - Sud-Est VFR Airports Pack'},
    'fs24-francevfr-800-sevfrairports': {'price': 24.90, 'name': 'France VFR - Sud-Est VFR Airports Pack'},
    'francevfr-800-sovfrairports': {'price': 24.90, 'name': 'France VFR - Sud-Ouest VFR Airports Pack'},
    'fs20-francevfr-800-sovfrairports': {'price': 24.90, 'name': 'France VFR - Sud-Ouest VFR Airports Pack'},
    'fs24-francevfr-800-sovfrairports': {'price': 24.90, 'name': 'France VFR - Sud-Ouest VFR Airports Pack'},
    'francevfr-800-novfrairports': {'price': 24.90, 'name': 'France VFR - Nord-Ouest VFR Airports Pack'},
    'fs20-francevfr-800-novfrairports': {'price': 24.90, 'name': 'France VFR - Nord-Ouest VFR Airports Pack'},
    'fs24-francevfr-800-novfrairports': {'price': 24.90, 'name': 'France VFR - Nord-Ouest VFR Airports Pack'},
    'francevfr-800-nevfrairports': {'price': 24.90, 'name': 'France VFR - Nord-Est VFR Airports Pack'},
    'fs20-francevfr-800-nevfrairports': {'price': 24.90, 'name': 'France VFR - Nord-Est VFR Airports Pack'},
    'fs24-francevfr-800-nevfrairports': {'price': 24.90, 'name': 'France VFR - Nord-Est VFR Airports Pack'},
    'francevfr-800-centrevfrairports': {'price': 24.90, 'name': 'France VFR - Centre VFR Airports Pack'},
    'fs20-francevfr-800-centrevfrairports': {'price': 24.90, 'name': 'France VFR - Centre VFR Airports Pack'},
    'fs24-francevfr-800-centrevfrairports': {'price': 24.90, 'name': 'France VFR - Centre VFR Airports Pack'},
    'francevfr-800-corsevfrairports': {'price': 19.90, 'name': 'France VFR - Corse VFR Airports Pack'},
    'fs20-francevfr-800-corsevfrairports': {'price': 19.90, 'name': 'France VFR - Corse VFR Airports Pack'},
    'fs24-francevfr-800-corsevfrairports': {'price': 19.90, 'name': 'France VFR - Corse VFR Airports Pack'},
    'francevfr-800-marseille': {'price': 14.99, 'name': 'France VFR - Marseille Provence Airport'},
    'fs20-francevfr-800-marseille': {'price': 14.99, 'name': 'France VFR - Marseille Provence Airport'},
    'fs24-francevfr-800-marseille': {'price': 14.99, 'name': 'France VFR - Marseille Provence Airport'},
    'francevfr-airport-lfkb-bastia': {'price': 14.99, 'name': 'France VFR - Bastia Poretta Airport'},
    'fs20-francevfr-airport-lfkb-bastia': {'price': 14.99, 'name': 'France VFR - Bastia Poretta Airport'},
    'fs24-francevfr-airport-lfkb-bastia': {'price': 14.99, 'name': 'France VFR - Bastia Poretta Airport'},
}

# Known Real Retail Prices Catalog in EUR (€)
KNOWN_PAYWARE_PRICES = {
    # Free official releases from vendors (0.00€)
    'aerosoft-paderborn': 0.0,
    'fs20-aerosoft-paderborn': 0.0,
    'inibuilds-airport-at98-wolfsfang': 0.0,
    'inibuilds-airport-kmke-milwaukee': 0.0,
    'inibuilds-airport-omdu-skydive-dubai': 0.0,
    'at98-wolfsfang': 0.0,
    'kmke-milwaukee': 0.0,
    'omdu-skydive-dubai': 0.0,
    'inibuilds-at98': 0.0,
    'inibuilds-kmke': 0.0,
    'inibuilds-omdu': 0.0,
    'wolfsfang': 0.0,

    # Specific Package Folder Patterns
    'scenerytr-airport-ltfm-istanbul': 21.99,
    'slh_sim_designs_soca_fs24': 13.99
}

FOLDER_SIZE_CACHE_PATH = os.path.join(USER_DATA_DIR, "folder_sizes.json")

def load_folder_size_cache():
    if os.path.exists(FOLDER_SIZE_CACHE_PATH):
        try:
            with open(FOLDER_SIZE_CACHE_PATH, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def save_folder_size_cache(cache):
    try:
        with open(FOLDER_SIZE_CACHE_PATH, 'w', encoding='utf-8') as f:
            json.dump(cache, f, ensure_ascii=False, indent=2)
    except Exception as _sx_err:
        sx_log.swallowed("scanner.save_folder_size_cache", _sx_err)

def _walk_follow_symlinks(root_path):
    """
    Cycle-safe equivalent of `os.walk(root_path, followlinks=True)` so Windows junctions
    and symbolic links created by Orbx Central / MSFS Addons Linker are traversed cleanly
    without ever looping on cyclic symlinks.
    """
    if not root_path or not os.path.isdir(root_path):
        return
    visited_real = set()
    try:
        visited_real.add(os.path.normcase(os.path.realpath(root_path)))
    except OSError:
        pass
    for root, dirs, files in os.walk(root_path, followlinks=True, onerror=lambda _e: None):
        kept_dirs = []
        for d in dirs:
            dpath = os.path.join(root, d)
            try:
                rpath = os.path.normcase(os.path.realpath(dpath))
                if rpath in visited_real:
                    continue
                visited_real.add(rpath)
                kept_dirs.append(d)
            except OSError:
                continue
        dirs[:] = kept_dirs
        yield root, dirs, files


def get_folder_size_formatted(folder_path, size_cache=None):
    if not os.path.exists(folder_path):
        return ""
    try:
        mtime = os.path.getmtime(folder_path)
    except Exception:
        mtime = 0

    if size_cache is not None and folder_path in size_cache:
        cached = size_cache[folder_path]
        if cached.get('mtime') == mtime and cached.get('size_str'):
            return cached['size_str']

    try:
        total_size = 0
        if os.path.isfile(folder_path):
            total_size = os.path.getsize(folder_path)
        else:
            visited_real = set()
            try:
                visited_real.add(os.path.normcase(os.path.realpath(folder_path)))
            except OSError:
                pass
            def scan_dir(p):
                nonlocal total_size
                try:
                    with os.scandir(p) as it:
                        for entry in it:
                            try:
                                if entry.is_file(follow_symlinks=True):
                                    total_size += entry.stat(follow_symlinks=True).st_size
                                elif entry.is_dir(follow_symlinks=True):
                                    rp = os.path.normcase(os.path.realpath(entry.path))
                                    if rp not in visited_real:
                                        visited_real.add(rp)
                                        scan_dir(entry.path)
                            except OSError:
                                continue
                except OSError:
                    return
            scan_dir(folder_path)

        if total_size >= 1024 * 1024 * 1024:
            size_str = f"{total_size / (1024**3):.2f} GB"
        elif total_size >= 1024 * 1024:
            size_str = f"{total_size / (1024**2):.1f} MB"
        elif total_size >= 1024:
            size_str = f"{total_size / 1024:.0f} KB"
        else:
            size_str = f"{total_size} B"

        if size_cache is not None:
            size_cache[folder_path] = {'mtime': mtime, 'size_str': size_str}

        return size_str
    except Exception:
        return ""

def load_ratings():
    if os.path.exists(RATINGS_JSON_PATH):
        try:
            with open(RATINGS_JSON_PATH, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def save_rating(icao, rating_val):
    ratings = load_ratings()
    if rating_val > 0:
        ratings[icao] = float(rating_val)
    else:
        ratings.pop(icao, None)
        
    with open(RATINGS_JSON_PATH, 'w', encoding='utf-8') as f:
        json.dump(ratings, f, indent=2, ensure_ascii=False)
    return ratings

def load_custom_prices():
    if os.path.exists(CUSTOM_PRICES_JSON_PATH):
        try:
            with open(CUSTOM_PRICES_JSON_PATH, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def save_custom_price(icao, price_val):
    prices = load_custom_prices()
    if price_val is not None and float(price_val) >= 0:
        if icao in prices and isinstance(prices[icao], dict):
            prices[icao]['price'] = float(price_val)
        else:
            prices[icao] = {"price": float(price_val)}
    else:
        if icao in prices:
            if isinstance(prices[icao], dict):
                prices[icao].pop('price', None)
                if not prices[icao]:
                    prices.pop(icao, None)
            else:
                prices.pop(icao, None)
    with open(CUSTOM_PRICES_JSON_PATH, 'w', encoding='utf-8') as f:
        json.dump(prices, f, indent=2, ensure_ascii=False)
    return prices

def save_custom_category(icao, category):
    prices = load_custom_prices()
    if category in ["Payware", "Freeware", "Freeware / Flightsim.to"]:
        if icao not in prices:
            prices[icao] = {}
        elif not isinstance(prices[icao], dict):
            prices[icao] = {"price": float(prices[icao])}
        prices[icao]["category"] = category
    else:
        if icao in prices:
            if isinstance(prices[icao], dict):
                prices[icao].pop("category", None)
                if not prices[icao]:
                    prices.pop(icao, None)
            else:
                prices.pop(icao, None)
    with open(CUSTOM_PRICES_JSON_PATH, 'w', encoding='utf-8') as f:
        json.dump(prices, f, indent=2, ensure_ascii=False)
    return prices

def get_user_category_override(icao, custom_prices=None):
    if not icao:
        return None
    prices = custom_prices if custom_prices is not None else load_custom_prices()
    val = prices.get(icao.upper().strip())
    if isinstance(val, dict):
        cat = val.get('category')
        if cat == 'Payware':
            return 'Payware'
        if cat in ('Freeware', 'Freeware / Flightsim.to'):
            return 'Freeware'
    return None

def extract_manifest_creator(manifest_data):
    if not manifest_data or not isinstance(manifest_data, dict):
        return ""
    for key in ('creator', 'author', 'manufacturer'):
        raw = str(manifest_data.get(key, '') or '').strip()
        if raw:
            return raw
    return ""

def read_package_manifest_safe(package_path):
    if not package_path:
        return {}
    candidates = [package_path]
    if package_path.lower().endswith('.disabled'):
        candidates.append(package_path[:-9])
    else:
        candidates.append(package_path + '.disabled')
    for base_p in candidates:
        if base_p and os.path.isdir(base_p):
            for mname in ('manifest.json', 'manifest.json.disabled'):
                mp = os.path.join(base_p, mname)
                if os.path.isfile(mp):
                    data = _load_json_safe(mp)
                    if isinstance(data, dict):
                        return data
    return {}

def apply_user_scenery_audit_override(icao, category=None, price_eur="__UNCHANGED__"):
    """
    Fast (<15ms) in-place persistence & cache update for manual Payware/Freeware override
    and custom price edits. Enforces automatic rule: Price > 0 -> Payware (when previously Freeware).
    Safe for both active and parked (.disabled) community/3rd-party sceneries.
    """
    target_icao = (icao or '').upper().strip()
    if not target_icao:
        raise ValueError("Missing ICAO code")

    prices = load_custom_prices()
    entry = prices.get(target_icao)
    if entry is None:
        entry_dict = {}
    elif isinstance(entry, dict):
        entry_dict = dict(entry)
    else:
        try:
            entry_dict = {"price": float(entry)}
        except Exception:
            entry_dict = {}

    norm_cat = None
    if category is not None:
        c_clean = str(category).strip()
        if c_clean == 'Payware':
            norm_cat = 'Payware'
        elif c_clean in ('Freeware', 'Freeware / Flightsim.to'):
            norm_cat = 'Freeware'
        elif c_clean == '':
            norm_cat = ''

    p_float = "__UNCHANGED__"
    if price_eur != "__UNCHANGED__":
        if price_eur is not None and str(price_eur).strip() != '':
            p_float = max(0.0, float(price_eur))
            entry_dict['price'] = p_float
        else:
            p_float = None
            entry_dict.pop('price', None)

    airports = []
    if os.path.exists(OUTPUT_JSON_PATH):
        with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
            airports = json.load(f)

    target_ap = next((a for a in airports if str(a.get('icao', '')).upper() == target_icao), None)

    auto_switched_payware = False
    if p_float != "__UNCHANGED__" and p_float is not None and p_float > 0 and norm_cat is None:
        was_freeware = False
        if entry_dict.get('category') in ('Freeware', 'Freeware / Flightsim.to'):
            was_freeware = True
        elif target_ap is not None:
            cur_pt = str(target_ap.get('pricing_type') or '')
            if not target_ap.get('is_payware') and cur_pt not in ('Payware', 'Asobo', 'Default'):
                was_freeware = True
            else:
                for s in (target_ap.get('all_sources') or []):
                    if not s.get('is_default') and not s.get('is_asobo_official') and s.get('pricing_type') not in ('Default', 'Asobo') and not s.get('is_fix_patch'):
                        if not s.get('is_payware'):
                            was_freeware = True
                        break
        else:
            was_freeware = True

        if was_freeware:
            norm_cat = 'Payware'
            auto_switched_payware = True

    if norm_cat == 'Payware':
        entry_dict['category'] = 'Payware'
    elif norm_cat == 'Freeware':
        entry_dict['category'] = 'Freeware'
    elif norm_cat == '':
        entry_dict.pop('category', None)

    if entry_dict:
        prices[target_icao] = entry_dict
    else:
        prices.pop(target_icao, None)

    with open(CUSTOM_PRICES_JSON_PATH, 'w', encoding='utf-8') as f:
        json.dump(prices, f, indent=2, ensure_ascii=False)

    if target_ap is not None:
        all_srcs = target_ap.get('all_sources') or []
        addon_srcs = []
        for s in all_srcs:
            fn_s = str(s.get('folder_name') or '')
            is_def = bool(s.get('is_default') or s.get('pricing_type') == 'Default' or fn_s.startswith('msfs-default-'))
            is_aso = bool(s.get('is_asobo_official') or s.get('pricing_type') == 'Asobo' or s.get('vendor') == 'Microsoft / Asobo' or fn_s.lower().startswith(('asobo-', 'microsoft-', 'fs20-asobo-', 'fs20-microsoft-', 'fs24-asobo-', 'fs24-microsoft-')))
            if is_def or is_aso or s.get('is_fix_patch'):
                continue
            clean_fn = fn_s[:-9] if fn_s.lower().endswith('.disabled') else fn_s
            m_data = read_package_manifest_safe(s.get('package_path', ''))
            m_creator = extract_manifest_creator(m_data) or s.get('manifest_creator', '')
            if m_creator:
                s['manifest_creator'] = m_creator
            v_clean = get_clean_vendor(clean_fn, m_data) if m_data else (s.get('vendor') or get_clean_vendor(clean_fn, {}))
            s['vendor'] = v_clean
            pt_new, is_pay_new = determine_pricing(
                s.get('source_folder', 'Community'),
                clean_fn,
                v_clean,
                m_data,
                icao=target_icao,
                custom_prices=prices,
                package_path=s.get('package_path', '')
            )
            s['pricing_type'] = pt_new
            s['is_payware'] = is_pay_new
            addon_srcs.append(s)

        primary_addon = next((s for s in addon_srcs if not s.get('is_disabled')), None) or (addon_srcs[0] if addon_srcs else None)
        if primary_addon is not None:
            target_ap['vendor'] = primary_addon.get('vendor', target_ap.get('vendor', ''))
            if primary_addon.get('manifest_creator'):
                target_ap['manifest_creator'] = primary_addon['manifest_creator']
            # Update airport-level pricing_type if an addon is active OR if airport wasn't reverted to Default
            has_active_addon = any(not s.get('is_disabled') for s in addon_srcs)
            if has_active_addon or target_ap.get('pricing_type') not in ('Default', 'Asobo'):
                target_ap['pricing_type'] = "Payware" if primary_addon.get('is_payware') else primary_addon.get('pricing_type', 'Freeware / Flightsim.to')
                target_ap['is_payware'] = bool(primary_addon.get('is_payware'))
                target_ap['is_asobo_official'] = False

        clean_pkg_ap = str(target_ap.get('package_name') or '')
        if clean_pkg_ap.lower().endswith('.disabled'):
            clean_pkg_ap = clean_pkg_ap[:-9]
        if primary_addon is not None:
            fn_p = str(primary_addon.get('folder_name') or '')
            clean_pkg_ap = fn_p[:-9] if fn_p.lower().endswith('.disabled') else fn_p

        eff_pt = "Payware" if (primary_addon and primary_addon.get('is_payware')) else target_ap.get('pricing_type', 'Freeware / Flightsim.to')
        est_p, is_cust_p = get_estimated_price(
            target_icao,
            clean_pkg_ap,
            target_ap.get('vendor', ''),
            eff_pt,
            target_ap.get('english_type', 'Regional'),
            bool(target_ap.get('is_asobo_official')),
            prices
        )
        # If bundled and not custom price, preserve bundle share when Payware
        if not is_cust_p and target_ap.get('is_bundle') and eff_pt == "Payware":
            b_total = float(target_ap.get('bundle_total_price', 39.00))
            b_cnt = max(1, int(target_ap.get('bundle_airport_count', 1)))
            est_p = round(b_total / b_cnt, 2)
        target_ap['price_eur'] = est_p
        target_ap['is_custom_price'] = is_cust_p
        target_ap['user_category_override'] = get_user_category_override(target_icao, prices)

        compact_payload = json.dumps(airports, separators=(',', ':'), ensure_ascii=False)
        tmp_out = OUTPUT_JSON_PATH + '.tmp'
        with open(tmp_out, 'w', encoding='utf-8') as f:
            f.write(compact_payload)
        os.replace(tmp_out, OUTPUT_JSON_PATH)

    return target_ap, airports, auto_switched_payware

def reconcile_cached_addons_metadata(airports):
    """
    Lightweight startup enrichment (<25ms):
    - Syncs `operating_airlines`, `routes`, and `runways` against the 2026 static aviation databases
      so cached `installed_airports.json` never retains stale OpenFlights routes or closed hub schedules.
    - Populates `manifest_creator` and `user_category_override` on installed custom addons
    - Auto-upgrades newly recognized commercial studios (e.g. Cloudsurf Asia WSSS) to Payware
      in existing cached `installed_airports.json` unless overridden by the user in `custom_prices.json`.
    Returns True if any airport entry was updated.
    """
    if not isinstance(airports, list) or not airports:
        return False
    ensure_airlines_and_routes_loaded()
    airlines_db = _AIRLINES_DB_CACHE or {}
    routes_db = _ROUTES_DB_CACHE or {}
    runways_db = _RUNWAYS_DB_CACHE or {}
    prices = load_custom_prices()
    changed = False
    for ap in airports:
        if not isinstance(ap, dict):
            continue
        icao = str(ap.get('icao') or '').upper().strip()
        if not icao:
            continue

        new_op_al = airlines_db.get(icao, [])
        if ap.get('operating_airlines') != new_op_al:
            ap['operating_airlines'] = new_op_al
            changed = True

        new_rts = routes_db.get(icao, {})
        if ap.get('routes') != new_rts:
            ap['routes'] = new_rts
            changed = True

        if icao in runways_db and not ap.get('runways'):
            ap['runways'] = runways_db[icao]
            changed = True

        if ap.get('is_default') or ap.get('pricing_type') == 'Default':
            continue
        u_ov = get_user_category_override(icao, prices)
        if ap.get('user_category_override') != u_ov:
            ap['user_category_override'] = u_ov
            changed = True

        sources = ap.get('all_sources')
        if not isinstance(sources, list):
            continue

        addon_srcs = []
        for s in sources:
            fn_s = str(s.get('folder_name') or '')
            if s.get('is_default') or s.get('pricing_type') == 'Default' or fn_s.startswith('msfs-default-'):
                continue
            fn_s_low = fn_s.lower()
            is_3p_commercial_src = _matches_commercial_vendor(fn_s_low)
            if not is_3p_commercial_src and (s.get('is_asobo_official') or s.get('pricing_type') == 'Asobo' or s.get('vendor') == 'Microsoft / Asobo' or fn_s_low.startswith(('asobo-', 'microsoft-', 'fs20-asobo-', 'fs20-microsoft-', 'fs24-asobo-', 'fs24-microsoft-'))):
                continue
            if s.get('is_fix_patch'):
                continue

            clean_fn = fn_s[:-9] if fn_s.lower().endswith('.disabled') else fn_s
            pkg_p = s.get('package_path', '')
            m_data = read_package_manifest_safe(pkg_p)
            mc = extract_manifest_creator(m_data)
            if s.get('manifest_creator') != mc:
                s['manifest_creator'] = mc
                changed = True

            new_vendor = get_clean_vendor(clean_fn, m_data, package_path=pkg_p) if (m_data or pkg_p) else (s.get('vendor') or get_clean_vendor(clean_fn, {}))
            if new_vendor and s.get('vendor') != new_vendor:
                s['vendor'] = new_vendor
                changed = True

            pt_new, is_pay_new = determine_pricing(
                s.get('source_folder', 'Community'),
                clean_fn,
                s.get('vendor', new_vendor),
                m_data,
                icao=icao,
                custom_prices=prices,
                package_path=pkg_p
            )
            if s.get('pricing_type') != pt_new or bool(s.get('is_payware')) != bool(is_pay_new):
                s['pricing_type'] = pt_new
                s['is_payware'] = bool(is_pay_new)
                changed = True
            addon_srcs.append(s)

        if addon_srcs:
            primary_s = next((s for s in addon_srcs if not s.get('is_disabled')), None) or addon_srcs[0]
            mc_ap = primary_s.get('manifest_creator', '')
            if ap.get('manifest_creator') != mc_ap:
                ap['manifest_creator'] = mc_ap
                changed = True
            has_active_addon = any(not s.get('is_disabled') for s in addon_srcs)
            if has_active_addon or ap.get('pricing_type') not in ('Default', 'Asobo'):
                new_ap_pt = "Payware" if primary_s.get('is_payware') else primary_s.get('pricing_type', 'Freeware / Flightsim.to')
                new_ap_pay = bool(primary_s.get('is_payware'))
                new_ap_ven = primary_s.get('vendor', ap.get('vendor', ''))
                if ap.get('pricing_type') != new_ap_pt or bool(ap.get('is_payware')) != new_ap_pay or ap.get('vendor') != new_ap_ven:
                    ap['pricing_type'] = new_ap_pt
                    ap['is_payware'] = new_ap_pay
                    ap['vendor'] = new_ap_ven
                    fn_p = str(primary_s.get('folder_name') or '')
                    clean_fn_p = fn_p[:-9] if fn_p.lower().endswith('.disabled') else fn_p
                    est_p, is_cust_p = get_estimated_price(
                        icao,
                        clean_fn_p,
                        new_ap_ven,
                        new_ap_pt,
                        ap.get('english_type', 'Regional'),
                        False,
                        prices
                    )
                    ap['price_eur'] = est_p
                    ap['is_custom_price'] = is_cust_p
                    changed = True

    return changed

def get_estimated_price(icao, folder_name, vendor, pricing_type, english_type, is_asobo, custom_prices):
    if icao in custom_prices:
        val = custom_prices[icao]
        if isinstance(val, dict):
            if 'price' in val:
                return float(val['price']), True
        elif isinstance(val, (int, float, str)):
            try:
                return float(val), True
            except Exception:
                pass

    if is_asobo or pricing_type in ["Asobo", "Asobo / MS", "Freeware", "Freeware / Flightsim.to"] or "freeware" in str(pricing_type).lower():
        return 0.0, False

    fn_lower = folder_name.lower()
    v_lower = str(vendor).lower()

    # Free official promotional releases from payware vendors (remain in Payware category with 0.00€)
    if icao in ['KMKE', 'AT98'] and ('inibuilds' in fn_lower or 'inibuilds' in v_lower or 'wolf' in fn_lower):
        return 0.0, False

    if fn_lower in KNOWN_PAYWARE_PRICES:
        return KNOWN_PAYWARE_PRICES[fn_lower], False

    for key, price in KNOWN_PAYWARE_PRICES.items():
        if len(key) > 4 and key in fn_lower:
            return price, False

    if english_type == "International":
        return 19.99, False
    elif english_type == "Regional":
        return 14.99, False
    elif english_type == "General Aviation":
        return 9.99, False
    elif english_type == "Heli / Water":
        return 7.99, False

    return 14.99, False

def auto_detect_default_paths(sim_version=None):
    """
    Auto-detects MSFS package directories by reading UserCfg.opt InstalledPackagesPath
    (MSFS 2024 Store/Steam & MSFS 2020 Store/Steam) with safe fallback to standard AppData roots.
    Strictly returns paths for the requested simulator version (never mixing 2020 & 2024).
    """
    env_info = detect_sim_environments()
    by_sim = env_info.get("default_paths_by_sim") or {}
    sv = str(sim_version or "").strip()
    if sv in ("2020", "2024"):
        return list(by_sim.get(sv, []))
    detected_vers = env_info.get("detected_versions") or []
    if len(detected_vers) == 1:
        return list(by_sim.get(detected_vers[0], []))
    running = _detect_running_sim_version_fast()
    if running in ("2020", "2024") and by_sim.get(running):
        return list(by_sim.get(running, []))
    if by_sim.get("2024"):
        return list(by_sim["2024"])
    if by_sim.get("2020"):
        return list(by_sim["2020"])
    return []

def get_default_gsx_path():
    appdata = os.getenv('APPDATA', '')
    if appdata:
        gsx_p = os.path.join(appdata, r'Virtuali\GSX\MSFS')
        if os.path.exists(gsx_p):
            return gsx_p
    return r"C:\Users\%USERNAME%\AppData\Roaming\Virtuali\GSX\MSFS"

def extract_icao_from_gsx_filename(filename, valid_icaos=None, file_path=None):
    if not filename:
        return None
    clean_f = filename.lower()
    if clean_f.endswith('.disabled'):
        clean_f = clean_f[:-9]
    if not clean_f.endswith('.ini') and not clean_f.endswith('.py'):
        return None
    name_no_ext = os.path.splitext(clean_f)[0]

    # Exclude non-airport system ini files
    if name_no_ext in ['configuration', 'flywithlua', 'fwl_prefs', 'saveinitialassignments', 'user']:
        return None

    # Priority 1: Exact 4-letter ICAO prefix (e.g. EGLL.ini, LFPG-addon.ini, KJFK_gsx.ini)
    m = re.match(r'^([a-zA-Z]{4})(?:[_\-.\s0-9]|$)', clean_f)
    if m:
        candidate = m.group(1).upper()
        if valid_icaos is None or candidate in valid_icaos:
            return candidate

    # Priority 2: Look for valid 4-letter ICAO token anywhere in the filename
    # e.g. ScotFlight_EGPE_GSX_Profile_v1.0.ini -> 'EGPE', GSX-eghi-inibuilds.ini -> 'EGHI'
    tokens = re.split(r'[-_.\s]+', clean_f)
    ignore_tokens = {
        'gsx', 'msfs', 'pro', 'vfr', 'pack', 'free', 'base', 'user', 'data',
        'mesh', 'true', 'full', 'lite', 'afcad', 'safe', 'vdgs', 'dock',
        'scot', 'flight', 'scenery', 'profile', 'addon', 'prep', 'test',
        'ini', 'disabled', 'copy', 'copie'
    }
    for t in tokens:
        if len(t) == 4 and t.isalpha() and t not in ignore_tokens:
            cand = t.upper()
            if valid_icaos is None or cand in valid_icaos:
                return cand

    # Priority 3: Inspect file content if path available
    if file_path and os.path.exists(file_path):
        try:
            with open(file_path, 'r', encoding='utf-8', errors='ignore') as fh:
                content = fh.read(4096)
                afcad_m = re.search(r'afcad_path\s*=\s*(.+)', content)
                if afcad_m:
                    afcad_line = afcad_m.group(1).lower()
                    for t in re.split(r'[/\\_\-.\s]+', afcad_line):
                        if len(t) == 4 and t.isalpha() and t not in ignore_tokens:
                            cand = t.upper()
                            if valid_icaos is None or cand in valid_icaos:
                                return cand
        except Exception:
            pass

    return None

def scan_gsx_profiles(gsx_dir):
    if not gsx_dir or not os.path.exists(gsx_dir):
        return {}
    
    gsx_map = {}
    valid_db = None
    try:
        db_res = load_airport_database()
        if isinstance(db_res, tuple) and len(db_res) > 0 and isinstance(db_res[0], dict):
            valid_db = db_res[0]
        elif isinstance(db_res, dict):
            valid_db = db_res
    except Exception:
        pass

    try:
        ini_files = sorted([f for f in os.listdir(gsx_dir) if f.lower().endswith('.ini') and f.lower() != 'configuration.ini'])
        for f in ini_files:
            fp = os.path.join(gsx_dir, f)
            icao = extract_icao_from_gsx_filename(f, valid_icaos=valid_db, file_path=fp)
            if icao:
                if icao not in gsx_map:
                    gsx_map[icao] = {
                        'filename': f,
                        'path': fp,
                        'all_filenames': [f]
                    }
                else:
                    if f not in gsx_map[icao]['all_filenames']:
                        gsx_map[icao]['all_filenames'].append(f)
    except Exception:
        pass
    return gsx_map

def find_bundled_gsx(package_path, icao=None):
    """
    Scans a scenery package directory for official bundled GSX profiles
    (e.g. 'Official GSX Profile', 'GSX profile', 'GSXProfile', etc.).
    Returns dict with ini_path, filename, rel_dir, companions, is_installed.
    """
    if not package_path or not os.path.exists(package_path):
        return None

    target_icao = (icao or '').upper().strip()

    try:
        candidates = []
        for root, dirs, files in _walk_follow_symlinks(package_path):
            rel = os.path.relpath(root, package_path)
            depth = rel.count(os.sep) if rel != '.' else 0
            if depth >= 3:
                dirs.clear()
                continue

            # Fast pruning: skip heavy 3D scenery, textures, sounds and materials
            dirs[:] = [
                d for d in dirs 
                if d.lower() not in (
                    'scenery', 'texture', 'model', 'modellib', 'sound',
                    'material-libs', 'html_ui', 'effects', 'simobjects',
                    'vegetation', 'cgl', 'world'
                )
            ]

            r_name = os.path.basename(root).lower()
            is_gsx_dir = 'gsx' in r_name

            ini_files = [
                f for f in files 
                if f.lower().endswith(('.ini', '.py')) 
                and f.lower() not in ('configuration.ini', 'sound.ini', 'cameras.ini', 'flight_model.ini')
                and not f.lower().endswith('_handler.py')
            ]

            if not ini_files:
                continue

            for f in ini_files:
                f_path = os.path.join(root, f)
                f_lower = f.lower()
                
                is_profile = False
                if is_gsx_dir or 'gsx' in f_lower:
                    is_profile = True
                else:
                    try:
                        with open(f_path, 'r', encoding='utf-8', errors='ignore') as chk:
                            head = chk.read(2048).lower()
                            if 'afcad_path' in head or '[gate' in head or 'customizedname' in head:
                                is_profile = True
                    except Exception:
                        pass

                if not is_profile:
                    continue

                if target_icao and len(target_icao) >= 3:
                    f_icao = extract_icao_from_gsx_filename(f, file_path=f_path)
                    if f_icao and f_icao != target_icao:
                        continue

                candidates.append((f_path, f, root))

        if not candidates:
            return None

        def candidate_score(c):
            f_path, f, root = c
            score = 0
            if f.lower().endswith('.ini'):
                score += 10
            if target_icao and target_icao.lower() in f.lower():
                score += 20
            if 'official' in root.lower():
                score += 5
            return score

        candidates.sort(key=candidate_score, reverse=True)
        best_path, best_filename, best_root = candidates[0]

        companions = []
        try:
            for s in os.listdir(best_root):
                if s.lower() == best_filename.lower() or s.lower() == 'configuration.ini':
                    continue
                if s.lower().endswith('.py'):
                    companions.append(s)
        except Exception:
            pass

        return {
            'ini_path': best_path,
            'filename': best_filename,
            'rel_dir': os.path.relpath(best_root, package_path),
            'companions': companions,
            'is_installed': False
        }
    except Exception as e:
        print(f"Error checking bundled GSX in {package_path}:", e)
        return None

KNOWN_STUDIO_ALIASES = {
    'francevfr': ['francevfr', 'fvfr', 'france vfr'],
    'fsdreamteam': ['fsdreamteam', 'fsdt', 'virtuali'],
    'latinvfr': ['latinvfr', 'lvfr', 'latin vfr'],
    'flytampa': ['flytampa', 'fly tampa', 'ft ams', 'ft eham', 'ft lgav', 'ft ekch', 'ft klga', 'ftyb', 'ft-ams', 'ft_ams', 'ftams', 'ft eham', 'ft-eham'],
    'mkstudios': ['mkstudios', 'mk studios', 'mk-studios', 'mk'],
    'drzewiecki': ['drzewiecki', 'drzewiecki design', 'drzewieckidesign', 'dd'],
    'pyreegue': ['pyreegue', 'pyreegue dev co', 'pyreegue dev co.'],
    'flightbeam': ['flightbeam', 'flightbeam studios'],
    'nza': ['nza', 'nza simulations', 'nzasimulations'],
    'justsim': ['justsim', 'just sim'],
    'digitaldesign': ['digitaldesign', 'digital design'],
    'simwings': ['simwings', 'sim-wings', 'sim wings', 'aerosoft'],
    'uk2000': ['uk2000', 'uk2000 scenery', 'uk2000scenery'],
    'redwing': ['redwing', 'redwings', 'redwing simulations'],
    'amsim': ['amsim', 'am sim'],
    'bmworld': ['bmworld', 'bm world', 'bma', 'bmw-amsim', 'bmw amsim', 'bmw/amsim'],
    'fly2high': ['fly2high', 'fly 2 high'],
    'scenerytr': ['scenerytr', 'scenerytr design', 'scenery tr'],
    'gaya': ['gaya', 'gaya simulations', 'gaya-simulations'],
    'pilotplus': ['pilotplus', 'pilot plus'],
    'verticalsim': ['verticalsim', 'vertical sim'],
    'tailstrike': ['tailstrike', 'tailstrike designs'],
    'orbx': ['orbx', 'orbxdirect', 'orbx simulation systems', 'orbx central'],
    'northernsky': ['northernsky', 'northern sky', 'northern sky studio'],
    'inibuilds': ['inibuilds', 'iniscene', 'ini scene'],
    'aerosoft': ['aerosoft'],
    'fsx3d': ['fsx3d', 'fsx 3d'],
    'lisium': ['lisium'],
    'deimos': ['deimos', 'deimos inc'],
    'lhsimulations': ['lhsimulations', 'lh simulations', 'lhsim'],
    'macco': ['macco', 'macco simulations'],
    'slhsimdesigns': ['slhsimdesigns', 'slh'],
    'justflight': ['justflight', 'just flight', 'jf', 'jspco'],
    'euroscene': ['euroscene', 'euro scene'],
    'burningblue': ['burningblue', 'burningbluedesign', 'burning blue'],
    'feelthere': ['feelthere', 'feel there'],
    'flightsimdevelopment': ['flightsimdevelopment', 'fsdg'],
    'samscene': ['samscene', 'samscene3d', 'sam scene'],
    'cloudsurfasia': ['cloudsurfasia', 'cloudsurf asia', 'cloudsurf', 'cloudsurf-asia'],
    'siamflight': ['siamflight', 'siam flight', 'siam-flight'],
    'blackbean': ['blackbean', 'black bean', 'black-bean'],
    'philscenerydev': ['philscenerydev', 'phil scenery dev', 'philscenery'],
    'taimodels': ['taimodels', 'tai models', 'tai-models'],
    'dominicdesign': ['dominicdesignteam', 'dominic design team', 'dominicdesign', 'ddt'],
    'wfscenery': ['wfscenery', 'wf scenery studio', 'wfscenery studio'],
    'rdpresets': ['rdpresets', 'rdpreset'],
    'fsimstudios': ['fsimstudios', 'fsimstudio', 'fss'],
    'axonos': ['axonos'],
    'taxi2gate': ['taxi2gate', 't2g'],
    'imaginesim': ['imaginesim'],
    'atelic': ['atelic', 'atelic simulations', 'atelic-simulations', 'atelicsim'],
    'bmw': ['bmw', 'bmw scenery', 'bmw-scenery']
}

STUDIO_DISPLAY_NAMES = {
    'francevfr': 'France VFR',
    'fsdreamteam': 'FSDreamTeam',
    'latinvfr': 'LatinVFR',
    'flytampa': 'FlyTampa',
    'mkstudios': 'MK-Studios',
    'drzewiecki': 'Drzewiecki Design',
    'pyreegue': 'Pyreegue Dev Co.',
    'flightbeam': 'Flightbeam Studios',
    'nza': 'NZA Simulations',
    'justsim': 'JustSim',
    'digitaldesign': 'Digital Design',
    'simwings': 'Sim-Wings',
    'uk2000': 'UK2000 Scenery',
    'redwing': 'Redwing Simulations',
    'amsim': 'AMSim',
    'bmworld': 'BMWorld & AMSim',
    'fly2high': 'Fly2High',
    'scenerytr': 'SceneryTR Design',
    'gaya': 'Gaya Simulations',
    'pilotplus': 'Pilot Plus',
    'verticalsim': 'Verticalsim',
    'tailstrike': 'Tailstrike Designs',
    'orbx': 'Orbx',
    'northernsky': 'Northern Sky Studio',
    'inibuilds': 'iniBuilds',
    'aerosoft': 'Aerosoft',
    'fsx3d': 'FSX3D',
    'lisium': 'Lisium',
    'deimos': 'DeimoS Inc',
    'lhsimulations': 'LHSimulations',
    'macco': 'Macco Simulations',
    'slhsimdesigns': 'SLH Sim Designs',
    'justflight': 'Just Flight',
    'euroscene': 'EuroScene',
    'burningblue': 'Burning Blue Design',
    'feelthere': 'FeelThere',
    'flightsimdevelopment': 'FSDG',
    'samscene': 'SamScene3D',
    'cloudsurfasia': 'Cloudsurf Asia',
    'siamflight': 'SiamFlight',
    'blackbean': 'Blackbean',
    'philscenerydev': 'Philscenerydev',
    'taimodels': 'TaiModels',
    'dominicdesign': 'Dominic Design Team',
    'wfscenery': 'WF Scenery Studio',
    'rdpresets': 'RDPresets',
    'fsimstudios': 'FSimStudios',
    'axonos': 'Axonos',
    'taxi2gate': 'Taxi2Gate',
    'imaginesim': 'ImagineSim',
    'atelic': 'Atelic',
    'bmw': 'BMW Scenery'
}

GENERIC_GSX_WORDS = {
    'airport', 'airports', 'scenery', 'sceneries', 'scene', 'msfs', 'msfs2020', 'msfs2024',
    'fs20', 'fs24', 'fs2020', 'fs2024', 'microsoft', 'asobo', 'gsx', 'profile', 'profiles',
    'pro', 'vfr', 'addon', 'package', 'pack', 'version', 'ver', 'community', 'official',
    'streamedpackages', 'onestore', 'steam', 'bgl', 'ini', 'py', 'disabled', 'by', 'for',
    'customized', 'terminal', 'gate', 'parking', 'stand', 'freeware', 'payware', 'default',
    'full', 'lite', 'safe', 'dock', 'vdgs', 'asvdgs', 'asxvdgs', 'gsxvdgs', 'international',
    'intl', 'intercontinental', 'national', 'regional', 'municipal'
}

def extract_distinctive_tokens(text, icao=None, geo_tokens=None):
    if not text:
        return set()
    cleaned = text.lower().replace('-', ' ').replace('_', ' ').replace('.', ' ')
    raw_tokens = re.split(r'[^a-z0-9]+', cleaned)
    icao_l = (icao or '').lower()
    geo_set = geo_tokens or set()
    res = set()
    for t in raw_tokens:
        if len(t) >= 3 and t not in GENERIC_GSX_WORDS and t != icao_l and t not in geo_set:
            res.add(t)
    return res

def _normalize_pkg(pkg_name):
    if not pkg_name:
        return ''
    cleaned = pkg_name.lower().replace('-', '').replace('_', '').replace(' ', '')
    cleaned = re.sub(r'^(community|official|streamedpackages|fs20|fs24|msfs2020|msfs2024|msfs)', '', cleaned)
    cleaned = re.sub(r'(airport|scenery|scene)$', '', cleaned)
    return cleaned

def detect_studio_from_text(text):
    if not text:
        return None
    cleaned = re.sub(r'[^a-z0-9]', '', text.lower())
    t_lower = text.lower()
    for studio_key, aliases in KNOWN_STUDIO_ALIASES.items():
        for alias in aliases:
            clean_alias = re.sub(r'[^a-z0-9]', '', alias)
            if len(clean_alias) >= 3 and (clean_alias in cleaned or alias in t_lower):
                return studio_key
    return None

def evaluate_gsx_studio_match(pf, ap):
    """
    Evaluates whether a GSX profile matches the installed airport scenery.
    Returns (status, reason)
    status is one of: 'MATCHED', 'MISMATCH_VERSION', 'MISMATCH_DEFAULT', 'GENERIC', 'ORPHAN'
    """
    if not ap:
        return ('ORPHAN', 'Airport not found in your MSFS library.')

    target_pkg = pf.get('target_pkg')
    filename = pf.get('filename') or ''
    scenario = pf.get('scenario') or ''
    creator = pf.get('creator') or ''
    afcad = pf.get('afcad_path') or ''
    comment_scenery = pf.get('comment_scenery') or ''
    comment_author = pf.get('comment_author') or ''
    icao = (ap.get('icao') or '').upper()

    pricing_type = ap.get('pricing_type', 'Default')
    is_asobo = bool(ap.get('is_asobo') or (ap.get('vendor') or '').lower() in ('asobo', 'microsoft / asobo', 'microsoft') or any(s.get('is_asobo_official') for s in ap.get('all_sources', [])))
    asobo_desc = ap.get('package_name') or 'Asobo Handcrafted Scenery'

    active_src = next((s for s in ap.get('all_sources', []) if not s.get('is_disabled') and not s.get('is_fix_patch') and not s.get('is_addon')), None)
    active_folder = (active_src.get('folder_name') or '').lower() if active_src else ''
    active_vendor = (active_src.get('vendor') or ap.get('vendor') or '').strip() if active_src else (ap.get('vendor') or '').strip()
    active_manifest_creator = (active_src.get('manifest_creator') or ap.get('manifest_creator') or '').strip() if active_src else (ap.get('manifest_creator') or '').strip()
    active_pkg_name = (active_src.get('package_name') or ap.get('package_name') or '').strip() if active_src else (ap.get('package_name') or '').strip()
    active_desc = active_vendor if (active_vendor and active_vendor != 'Unknown') else (active_pkg_name or active_folder or 'Custom Scenery')

    # 1. Default / Stock MSFS target detection
    is_default_target = (
        (target_pkg and any(k in target_pkg.lower() for k in ('default', 'stock', 'fs-base', 'genericairports', 'asobo-base'))) or
        (filename and any(k in filename.lower() for k in ('default', 'stock'))) or
        (afcad and any(k in afcad.lower() for k in ('fs-base', 'genericairports', 'microsoft-base')))
    )
    if is_default_target:
        if pricing_type != 'Default' and not is_asobo:
            return ('MISMATCH_DEFAULT', f'Profile designed for Default MSFS, but active scenery is "{active_desc}".')
        return ('MATCHED', 'Profile designed for Default MSFS airport.')

    # 2. Extract geographic tokens for this airport (to exclude city/airport/region name false matches)
    geo_tokens = set()
    for field in [icao, ap.get('iata'), ap.get('city'), ap.get('name'), ap.get('country')]:
        if field:
            for t in re.split(r'[^a-z0-9]+', str(field).lower()):
                if len(t) >= 3 and t not in KNOWN_STUDIO_ALIASES:
                    geo_tokens.add(t)

    # 3. Detect known studios (creator and comment_author are community profile authors, never treated as publisher studios)
    prof_studio = (
        detect_studio_from_text(target_pkg) or
        detect_studio_from_text(comment_scenery) or
        detect_studio_from_text(scenario) or
        detect_studio_from_text(filename) or
        detect_studio_from_text(afcad)
    )
    act_studio = (
        detect_studio_from_text(active_vendor) or
        detect_studio_from_text(active_manifest_creator) or
        detect_studio_from_text(active_folder) or
        detect_studio_from_text(active_pkg_name)
    )

    # Direct AFCAD Package comparison (Tier 1)
    if target_pkg and active_folder:
        clean_target = re.sub(r'[^a-z0-9]', '', target_pkg.lower())
        clean_active = re.sub(r'[^a-z0-9]', '', active_folder.lower())
        if clean_target == clean_active or clean_target in clean_active or clean_active in clean_target or _normalize_pkg(target_pkg) == _normalize_pkg(active_folder):
            return ('MATCHED', f'Profile perfectly aligned with active scenery ({active_desc}).')

    # Studio conflict check (Tier 2) - MUST run before generic token checks!
    if prof_studio and act_studio:
        if prof_studio == act_studio:
            return ('MATCHED', f'Profile perfectly aligned with active scenery ({active_desc}).')
        else:
            prof_disp = STUDIO_DISPLAY_NAMES.get(prof_studio, prof_studio.title())
            return ('MISMATCH_VERSION', f'Profile designed for "{prof_disp}", but active scenery is "{active_desc}".')

    if prof_studio and not act_studio:
        prof_disp = STUDIO_DISPLAY_NAMES.get(prof_studio, prof_studio.title())
        if pricing_type == 'Default' and not is_asobo:
            return ('MISMATCH_DEFAULT', f'Profile designed for "{prof_disp}", but active scenery is "Microsoft Flight Simulator (Default)".')
        elif is_asobo and prof_studio != 'gaya':
            return ('MISMATCH_VERSION', f'Profile designed for "{prof_disp}", but active scenery is "{asobo_desc}".')
        elif not is_asobo and (active_vendor or active_folder):
            return ('MISMATCH_VERSION', f'Profile designed for "{prof_disp}", but active scenery is "{active_desc}".')

    # 4. Token-based matching (excluding geographic tokens)
    scenery_tokens = extract_distinctive_tokens(f"{active_vendor} {active_folder} {active_pkg_name}", icao=icao, geo_tokens=geo_tokens)
    pkg_tokens = extract_distinctive_tokens(target_pkg, icao=icao, geo_tokens=geo_tokens)
    scen_tokens = extract_distinctive_tokens(scenario, icao=icao, geo_tokens=geo_tokens)
    comment_tokens = extract_distinctive_tokens(comment_scenery, icao=icao, geo_tokens=geo_tokens)
    fn_tokens = extract_distinctive_tokens(filename, icao=icao, geo_tokens=geo_tokens)
    afcad_tokens = extract_distinctive_tokens(afcad, icao=icao, geo_tokens=geo_tokens)

    if afcad_tokens and (afcad_tokens & scenery_tokens):
        return ('MATCHED', f'Profile aligned with active scenery ({active_desc}).')

    if fn_tokens and (fn_tokens & scenery_tokens):
        return ('MATCHED', f'Profile aligned with active scenery ({active_desc}).')

    if pkg_tokens and (pkg_tokens & scenery_tokens):
        return ('MATCHED', f'Profile aligned with active scenery ({active_desc}).')

    if (scen_tokens | comment_tokens) & scenery_tokens:
        return ('MATCHED', f'Profile aligned with active scenery ({active_desc}).')

    # If target_pkg has studio tokens that don't match active
    if target_pkg and active_folder:
        if pkg_tokens and not (pkg_tokens & scenery_tokens):
            target_disp = STUDIO_DISPLAY_NAMES.get(detect_studio_from_text(target_pkg), target_pkg)
            if pricing_type == 'Default' and not is_asobo:
                return ('MISMATCH_DEFAULT', f'Profile designed for "{target_disp}", but active scenery is "Microsoft Flight Simulator (Default)".')
            return ('MISMATCH_VERSION', f'Profile designed for "{target_disp}", but active scenery is "{active_desc}".')

    # 5. Asobo / Gaya partner check
    if is_asobo:
        fn_lower = filename.lower()
        if prof_studio == 'gaya':
            return ('MATCHED', f'Profile aligned with Asobo handcrafted scenery by Gaya Simulations ({asobo_desc}).')
        if any(k in fn_lower for k in ('asobo', 'microsoft', 'worldupdate', 'world-update', 'wu1', 'wu2', 'wu3', 'wu4', 'wu5', 'wu6', 'wu7', 'wu8', 'wu9')):
            return ('MATCHED', f'Profile aligned with active scenery ({asobo_desc}).')

    # 6. Residual scenario mismatch if scenario explicitly mentions a studio not in active
    if comment_scenery or scenario:
        target_name = comment_scenery or scenario
        scen_studio = detect_studio_from_text(target_name)
        if scen_studio:
            prof_disp = STUDIO_DISPLAY_NAMES.get(scen_studio, target_name)
            if pricing_type == 'Default' and not is_asobo:
                return ('MISMATCH_DEFAULT', f'Profile designed for "{prof_disp}", but active scenery is "Microsoft Flight Simulator (Default)".')
            return ('MISMATCH_VERSION', f'Profile designed for "{prof_disp}", but active scenery is "{active_desc}".')

    if pricing_type == 'Default' and not is_asobo:
        return ('MATCHED', 'Profile active for Default MSFS airport.')

    return ('MATCHED', f'Profile aligned with active scenery ({active_desc}).')

def parse_single_gsx_ini(content='', filename='', file_path='', is_disabled=False):
    afcad = None
    scenario = None
    creator = None
    gates_count = 0
    target_pkg = None
    ver_str = None
    comment_scenery = None
    comment_author = None
    mtime_str = None
    mtime_ts = 0

    if file_path and os.path.exists(file_path):
        try:
            import datetime
            mtime_ts = os.path.getmtime(file_path)
            mtime_str = datetime.datetime.fromtimestamp(mtime_ts).strftime('%Y-%m-%d')
        except Exception:
            pass

    if content:
        for line in content.splitlines():
            line_s = line.strip()
            if not line_s:
                continue
            if line_s.startswith(('#', ';', '//', '--')):
                c_text = line_s.lstrip('#;/ -').strip()
                m_scen = RE_GSX_COMMENT_SCENERY.search(c_text)
                if m_scen and not comment_scenery:
                    comment_scenery = m_scen.group(1).strip()
                m_auth = RE_GSX_COMMENT_AUTHOR.search(c_text)
                if m_auth and not comment_author:
                    comment_author = m_auth.group(1).strip()
                m_ver = RE_GSX_COMMENT_VERSION.search(c_text)
                if m_ver and not ver_str:
                    ver_str = m_ver.group(1).strip()
            
            afcad_m = RE_GSX_AFCAD.search(line_s)
            if afcad_m and not afcad:
                afcad = afcad_m.group(1).strip()
            scen_m = RE_GSX_SCENARIO.search(line_s)
            if scen_m and not scenario:
                scenario = scen_m.group(1).strip()
            creat_m = RE_GSX_CREATOR.search(line_s)
            if creat_m and not creator:
                creator = creat_m.group(1).strip()
            v_m = RE_GSX_VERSION.search(line_s)
            if v_m and not ver_str:
                ver_str = v_m.group(1).strip()

        gates_count = len(RE_GSX_GATE_COUNT.findall(content))
        if gates_count == 0:
            gates_count = len(RE_GSX_CUSTOMIZED_NAME.findall(content))

    if afcad:
        parts = afcad.replace('/', '\\').split('\\')
        for i, p in enumerate(parts):
            p_l = p.lower()
            if p_l in ('community', 'official', 'streamedpackages'):
                if i + 1 < len(parts):
                    next_p = parts[i + 1]
                    if next_p.lower() in ('onestore', 'steam') and i + 2 < len(parts):
                        target_pkg = parts[i + 2]
                    else:
                        target_pkg = next_p
                    break

    f_lower = (filename or '').lower()
    is_2024 = '2024' in f_lower or bool(re.search(r'msfs2024only\s*=\s*1', content or ''))
    is_2020 = '2020' in f_lower

    vdgs_type = None
    if 'asvdgs' in f_lower or 'asxvdgs' in f_lower:
        vdgs_type = 'Aerosoft VDGS'
    elif 'gsxvdgs' in f_lower:
        vdgs_type = 'GSX SafeDock'

    if not creator and comment_author:
        creator = comment_author

    return {
        'filename': filename,
        'path': file_path,
        'is_disabled': is_disabled or (filename.lower().endswith('.disabled') if filename else False),
        'afcad_path': afcad,
        'target_pkg': target_pkg,
        'scenario': scenario,
        'creator': creator,
        'comment_scenery': comment_scenery,
        'comment_author': comment_author,
        'gates_count': gates_count,
        'mtime': mtime_str,
        'mtime_ts': mtime_ts,
        'version': ver_str,
        'is_2024': is_2024,
        'is_2020': is_2020,
        'vdgs_type': vdgs_type,
        'is_recommended': False,
        'recommend_reason': None
    }

def _is_fsto_hash_token(token):
    if not token or len(token) < 5 or len(token) > 7:
        return False
    has_alpha = any(c.isalpha() for c in token)
    has_digit = any(c.isdigit() for c in token)
    if not (has_alpha and has_digit):
        return False
    if re.match(r'^(msfs|fs20|fs24|uk2000|fsx3d|fly2high|taxi2gate|samscene|asvdgs|asxvdgs|gsxvdgs|v\d+|rwy\d+|term\d+)', token):
        return False
    return True

def _normalize_gsx_stem(stem):
    if not stem:
        return ''
    tokens = [t for t in re.split(r'[-_.\s]+', stem.lower()) if t]
    filtered = [t for t in tokens if not _is_fsto_hash_token(t)]
    return '-'.join(filtered) if filtered else stem.lower()

def _auto_heal_split_gsx_companion(gsx_dir, file_entries):
    """
    If an airport has an active .py script but its companion .ini was previously disabled
    by a false duplicate resolution (leaving 0 active .ini files), automatically re-enable
    the companion .ini so both files work together as intended by GSX Pro.
    """
    if not gsx_dir or not file_entries:
        return file_entries
    active_inis = [e for e in file_entries if not e.get('is_disabled') and e['filename'].lower().endswith('.ini')]
    active_pys = [e for e in file_entries if not e.get('is_disabled') and e['filename'].lower().endswith('.py') and not e['filename'].lower().endswith('_handler.py')]
    disabled_inis = [e for e in file_entries if e.get('is_disabled') and e['filename'].lower().endswith('.ini.disabled')]
    if len(active_inis) == 0 and len(active_pys) >= 1 and len(disabled_inis) == 1:
        dis_ini = disabled_inis[0]
        old_fn = dis_ini['filename']
        new_fn = old_fn[:-9]
        if not package_fs.is_copy_or_backup_name(os.path.splitext(new_fn)[0]):
            old_p = os.path.join(gsx_dir, old_fn)
            new_p = os.path.join(gsx_dir, new_fn)
            try:
                if os.path.exists(old_p) and not os.path.exists(new_p):
                    os.replace(old_p, new_p)
                    dis_ini['filename'] = new_fn
                    dis_ini['is_disabled'] = False
                    if 'path' in dis_ini:
                        dis_ini['path'] = new_p
            except Exception as _sx_err:
                sx_log.swallowed("scanner._auto_heal_split_gsx_companion", _sx_err)
    return file_entries

def bundle_gsx_files(file_entries):
    """
    Groups files for an ICAO into primary profiles and attaches companion files (.py scripts, handlers).
    Handles Flightsim.to random hash tokens (e.g. lpma-7ryin1-amsim-zwackelpeter.ini + lpma-amsim-zwackelpeter.py)
    so a .ini + .py pair for the same airport is bundled into a single profile instead of a false DUPLICATE.
    Returns list of primary profile entries with 'companion_files' and 'has_python_script'.
    """
    ini_entries = [e for e in file_entries if e['filename'].lower().endswith(('.ini', '.ini.disabled'))]
    py_entries = [e for e in file_entries if e['filename'].lower().endswith(('.py', '.py.disabled'))]

    primary_entries = []
    paired_py_filenames = set()

    def _entry_info(e):
        fn = e['filename']
        clean = fn[:-9] if fn.lower().endswith('.disabled') else fn
        stem = os.path.splitext(clean)[0].lower()
        norm_stem = _normalize_gsx_stem(stem)
        is_copy = package_fs.is_copy_or_backup_name(stem)
        is_dis = bool(e.get('is_disabled', fn.lower().endswith('.disabled')))
        is_handler = clean.lower().endswith('_handler.py')
        tokens = {
            t for t in re.split(r'[-_.\s]+', norm_stem)
            if len(t) >= 3 and t not in GENERIC_GSX_WORDS and not (len(t) == 4 and t.isalpha())
        }
        return fn, clean, stem, norm_stem, is_copy, is_dis, is_handler, tokens

    ini_meta = [(ini_e, *_entry_info(ini_e)) for ini_e in ini_entries]
    py_meta = [(py_e, *_entry_info(py_e)) for py_e in py_entries]
    companions_by_ini = {ini_e['filename']: [] for ini_e in ini_entries}

    # Pass 1: Exact, separator-normalized, or Flightsim.to hash-stripped stem match
    for ini_e, ini_fn, _, ini_stem, ini_norm, ini_copy, ini_dis, _, _ in ini_meta:
        for py_e, py_fn, _, py_stem, py_norm, py_copy, py_dis, _, _ in py_meta:
            if py_fn in paired_py_filenames or ini_copy != py_copy or ini_dis != py_dis:
                continue
            if (py_stem == ini_stem or
                py_stem.replace('-', '_') == ini_stem.replace('-', '_') or
                py_stem.replace('_', '-') == ini_stem.replace('_', '-') or
                py_stem.startswith(ini_stem + '_') or
                py_stem.startswith(ini_stem + '-') or
                ini_stem.startswith(py_stem + '_') or
                ini_stem.startswith(py_stem + '-') or
                (ini_norm and py_norm and (
                    py_norm == ini_norm or
                    py_norm.startswith(ini_norm + '-') or
                    ini_norm.startswith(py_norm + '-')
                ))):
                companions_by_ini[ini_fn].append(py_fn)
                paired_py_filenames.add(py_fn)

    # Pass 2: Shared studio/creator token match (e.g. 'amsim', 'zwackelpeter') with same active/disabled state
    for py_e, py_fn, _, py_stem, py_norm, py_copy, py_dis, py_handler, py_tokens in py_meta:
        if py_fn in paired_py_filenames or py_handler or not py_tokens:
            continue
        best_ini_fn = None
        best_overlap = 0
        for ini_e, ini_fn, _, ini_stem, ini_norm, ini_copy, ini_dis, _, ini_tokens in ini_meta:
            if ini_copy != py_copy or ini_dis != py_dis:
                continue
            overlap = len(py_tokens & ini_tokens)
            if overlap > best_overlap:
                best_overlap = overlap
                best_ini_fn = ini_fn
        if best_ini_fn and best_overlap >= 1:
            companions_by_ini[best_ini_fn].append(py_fn)
            paired_py_filenames.add(py_fn)

    # Pass 3: If there is only a single .ini (with same copy & disabled state) for this ICAO,
    # any remaining unpaired .py or _handler.py in the same state is its companion script
    for py_e, py_fn, _, py_stem, py_norm, py_copy, py_dis, py_handler, _ in py_meta:
        if py_fn in paired_py_filenames:
            continue
        matching_inis = [
            ini_fn for _, ini_fn, _, _, _, ini_copy, ini_dis, _, _ in ini_meta
            if ini_copy == py_copy and ini_dis == py_dis
        ]
        if len(matching_inis) == 1:
            companions_by_ini[matching_inis[0]].append(py_fn)
            paired_py_filenames.add(py_fn)

    for ini_e in ini_entries:
        companions = companions_by_ini.get(ini_e['filename'], [])
        ini_e['companion_files'] = companions
        ini_e['has_python_script'] = len(companions) > 0
        primary_entries.append(ini_e)

    # Any remaining standalone PY entries (e.g. VTBS-Fuwarii.py without .ini)
    for py_e in py_entries:
        py_fn = py_e['filename']
        if py_fn not in paired_py_filenames:
            if py_fn.lower().endswith(('_handler.py', '_handler.py.disabled')):
                continue
            py_clean = py_fn[:-9] if py_fn.lower().endswith('.disabled') else py_fn
            py_stem = os.path.splitext(py_clean)[0].lower()
            companions = [
                other['filename'] for other in py_entries
                if other['filename'] != py_fn
                and other['filename'] not in paired_py_filenames
                and other['filename'].lower().endswith(('_handler.py', '_handler.py.disabled'))
                and (py_stem in other['filename'].lower() or _normalize_gsx_stem(py_stem) in _normalize_gsx_stem(other['filename'].lower()))
            ]
            for c in companions:
                paired_py_filenames.add(c)
            py_e['companion_files'] = companions
            py_e['has_python_script'] = True
            primary_entries.append(py_e)

    return primary_entries

def audit_all_gsx_profiles(gsx_dir=None, installed_airports=None):
    if not gsx_dir:
        gsx_dir = get_default_gsx_path()
    if not gsx_dir or not os.path.exists(gsx_dir):
        return {'summary': {'total_files': 0, 'total_icaos': 0, 'matched': 0, 'duplicate': 0, 'mismatch': 0, 'orphan': 0, 'invalid': 0}, 'by_icao': {}, 'non_icao_files': []}

    installed_map = {}
    if installed_airports is not None:
        if isinstance(installed_airports, dict):
            installed_map = installed_airports
        elif isinstance(installed_airports, list):
            installed_map = {ap['icao']: ap for ap in installed_airports if isinstance(ap, dict) and 'icao' in ap}
    elif os.path.exists(OUTPUT_JSON_PATH):
        try:
            with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                installed_list = json.load(f)
                installed_map = {ap['icao']: ap for ap in installed_list if isinstance(ap, dict) and 'icao' in ap}
        except Exception:
            pass

    try:
        all_dir_files = os.listdir(gsx_dir)
    except Exception:
        all_dir_files = []

    active_ini_files = [f for f in all_dir_files if (f.endswith('.ini') or f.endswith('.py')) and f.lower() != 'configuration.ini' and not f.lower().endswith('_handler.py')]
    disabled_ini_files = [f for f in all_dir_files if f.lower().endswith('.disabled') and not f.lower().startswith('configuration') and not f.lower().endswith('_handler.py.disabled')]

    airports_db = {}
    try:
        db_res = load_airport_database()
        if isinstance(db_res, tuple) and len(db_res) > 0 and isinstance(db_res[0], dict):
            airports_db = db_res[0]
        elif isinstance(db_res, dict):
            airports_db = db_res
    except Exception:
        pass

    all_valid_icaos = set(airports_db.keys()) if airports_db else set()
    all_valid_icaos.update(installed_map.keys())

    by_icao = {}
    non_icao_files = []

    for f in active_ini_files:
        fp = os.path.join(gsx_dir, f)
        icao = extract_icao_from_gsx_filename(f, valid_icaos=all_valid_icaos, file_path=fp)
        if not icao:
            non_icao_files.append(f)
            continue
        by_icao.setdefault(icao, []).append({'filename': f, 'is_disabled': False})

    for f in disabled_ini_files:
        fp = os.path.join(gsx_dir, f)
        icao = extract_icao_from_gsx_filename(f, valid_icaos=all_valid_icaos, file_path=fp)
        if icao:
            by_icao.setdefault(icao, []).append({'filename': f, 'is_disabled': True})
        else:
            non_icao_files.append(f)

    results = {}
    summary = {
        'total_files': len(active_ini_files),
        'total_icaos': len(by_icao),
        'matched': 0,
        'duplicate': 0,
        'mismatch': 0,
        'orphan': 0,
        'disabled': len(disabled_ini_files),
        'invalid': len(non_icao_files)
    }

    import datetime
    all_paired_companions = set()

    for icao, file_entries in by_icao.items():
        ap = installed_map.get(icao)
        active_src = next((s for s in ap.get('all_sources', []) if not s.get('is_disabled') and not s.get('is_fix_patch') and not s.get('is_addon')), None) if ap else None
        
        # Bundle companion files (.ini + companion .py scripts)
        file_entries = _auto_heal_split_gsx_companion(gsx_dir, file_entries)
        bundled_entries = bundle_gsx_files(file_entries)
        for b_e in bundled_entries:
            for c_fn in b_e.get('companion_files', []):
                all_paired_companions.add(c_fn)
        parsed_files = []
        active_entries = [e for e in bundled_entries if not e['is_disabled']]

        for entry in bundled_entries:
            f = entry['filename']
            fp = os.path.join(gsx_dir, f)
            content = ""
            try:
                with open(fp, 'r', encoding='utf-8', errors='ignore') as file_h:
                    content = file_h.read()
            except Exception:
                pass
            p_obj = parse_single_gsx_ini(content, filename=f, file_path=fp, is_disabled=entry['is_disabled'])
            p_obj['companion_files'] = entry.get('companion_files', [])
            p_obj['has_python_script'] = entry.get('has_python_script', False)
            parsed_files.append(p_obj)

        db_ap = airports_db.get(icao, {}) if airports_db else {}
        is_known_world_airport = bool(db_ap)

        # Diagnosis logic
        if len(active_entries) == 0:
            status = 'DISABLED'
            reason = 'GSX profile(s) currently disabled.'
        elif not ap and not is_known_world_airport:
            status = 'ORPHAN'
            reason = 'Airport not found in your MSFS library.'
            summary['orphan'] += 1
        elif len(active_entries) > 1:
            status = 'DUPLICATE'
            active_names = [e['filename'] for e in active_entries]
            reason = f'{len(active_entries)} conflicting active profiles found for this airport ({", ".join(active_names)}).'
            summary['duplicate'] += 1

                        # Smart duplicate recommendation analysis
            for pf in parsed_files:
                f_status, f_reason = evaluate_gsx_studio_match(pf, ap)
                pf['match_status'] = f_status
                pf['match_reason'] = f_reason

                score = 0
                reasons = []
                if f_status == 'MATCHED':
                    score += 200
                    reasons.append("Aligned with active scenery")
                elif f_status in ('MISMATCH_STUDIO', 'MISMATCH_VERSION'):
                    score -= 200
                    reasons.append("Designed for a different scenery add-on")
                elif f_status == 'MISMATCH_DEFAULT':
                    score -= 150
                    reasons.append("Designed for default MSFS")

                # Edition match aligned with active simulator (MSFS 2020 vs MSFS 2024)
                active_sim_gsx = get_active_sim()
                if active_sim_gsx == "2020":
                    if pf.get('is_2020'):
                        score += 50
                        reasons.append("MSFS 2020 edition")
                    elif pf.get('is_2024') and any(other.get('is_2020') for other in parsed_files):
                        score -= 50
                else:
                    if pf.get('is_2024'):
                        score += 50
                        reasons.append("MSFS 2024 edition")
                    elif pf.get('is_2020') and any(other.get('is_2024') for other in parsed_files):
                        score -= 50

                # Recency
                ts = pf.get('mtime_ts') or 0
                score += int(ts / (86400 * 30))

                # Gates
                gates = pf.get('gates_count') or 0
                score += min(50, gates)
                if gates >= 50:
                    reasons.append(f"{gates} gates configured")

                pf['score'] = score
                pf['score_reasons'] = reasons

            active_cands = [p for p in parsed_files if not p['is_disabled']]
            sorted_cand = sorted(active_cands if active_cands else parsed_files, key=lambda x: x.get('score', 0), reverse=True)
            if sorted_cand:
                sorted_cand[0]['is_recommended'] = True
                top_reasons = [r for r in sorted_cand[0].get('score_reasons', []) if not r.startswith('Designed for')]
                sorted_cand[0]['recommend_reason'] = ", ".join(top_reasons) if top_reasons else "Best matching profile"
        else:
            pf = next((p for p in parsed_files if not p['is_disabled']), parsed_files[0])
            status, reason = evaluate_gsx_studio_match(pf, ap)
            for other in parsed_files:
                if 'match_status' not in other or not other.get('match_status'):
                    o_status, o_reason = evaluate_gsx_studio_match(other, ap)
                    other['match_status'] = o_status
                    other['match_reason'] = o_reason
            if status == 'MATCHED':
                summary['matched'] += 1
            elif status in ('MISMATCH_STUDIO', 'MISMATCH_VERSION', 'MISMATCH_DEFAULT'):
                summary['mismatch'] += 1
            elif status == 'ORPHAN':
                summary['orphan'] += 1

        results[icao] = {
            'icao': icao,
            'name': ap.get('name') if (ap and ap.get('name')) else db_ap.get('name', f"{icao} Airport"),
            'city': ap.get('city') if (ap and ap.get('city')) else db_ap.get('city', ''),
            'country': ap.get('country') if (ap and ap.get('country')) else db_ap.get('country', ''),
            'lat': ap.get('lat') if ap else float(db_ap.get('lat', 0.0) or 0.0),
            'lon': ap.get('lon') if ap else float(db_ap.get('lon', 0.0) or 0.0),
            'pricing_type': ap.get('pricing_type') if ap else ('Default' if is_known_world_airport else 'Unknown'),
            'vendor': ap.get('vendor') if ap else ('Microsoft / Asobo' if is_known_world_airport else ''),
            'version': ap.get('version') if ap else None,
            'package_name': ap.get('package_name') if ap else None,
            'addon_vendor': (active_src.get('vendor') if active_src else ap.get('vendor')) if ap else None,
            'addon_version': (active_src.get('version') if active_src else ap.get('version')) if ap else None,
            'addon_name': (active_src.get('folder_name') if active_src else ap.get('package_name')) if ap else None,
            'addon_size': (active_src.get('size_str') if active_src else ap.get('size_str')) if ap else None,
            'is_asobo': bool(ap.get('is_asobo')) if ap else False,
            'is_freeware': (ap.get('pricing_type') == 'Freeware / Flightsim.to') if ap else False,
            'is_payware': (ap.get('pricing_type') == 'Payware') if ap else False,
            'bundled_gsx_profile': ap.get('bundled_gsx_profile') if ap else None,
            'status': status,
            'reason': reason,
            'files': parsed_files
        }

    # Detect installed airports without any GSX profile (active or disabled)
    installed_missing = []
    for icao, ap in installed_map.items():
        has_profile = icao in by_icao and len(by_icao[icao]) > 0
        if not has_profile:
            pt = ap.get('pricing_type', '')
            is_payware = bool(ap.get('is_payware') or pt == 'Payware')
            is_asobo = bool(ap.get('is_asobo_official') or pt == 'Asobo' or (ap.get('vendor') == 'Microsoft / Asobo'))
            is_freeware = bool((pt == 'Freeware' or pt == 'Freeware / Flightsim.to' or ap.get('is_freeware')) and not is_asobo and not is_payware)

            if is_payware or is_freeware or is_asobo:
                installed_missing.append({
                    'icao': icao,
                    'name': ap.get('name', icao),
                    'city': ap.get('city', ''),
                    'country': ap.get('country', ''),
                    'lat': ap.get('lat'),
                    'lon': ap.get('lon'),
                    'vendor': ap.get('vendor', ''),
                    'pricing_type': 'Payware' if is_payware else ('Asobo' if is_asobo else 'Freeware'),
                    'is_payware': is_payware,
                    'is_asobo': is_asobo,
                    'is_freeware': is_freeware,
                    'bundled_gsx_profile': ap.get('bundled_gsx_profile')
                })

    missing_rank = {'Payware': 1, 'Freeware': 2, 'Asobo': 3}
    installed_missing.sort(key=lambda x: (missing_rank.get(x['pricing_type'], 9), x['icao']))

    summary['missing_addons'] = len([m for m in installed_missing if not m['is_asobo']])
    summary['missing_asobo'] = len([m for m in installed_missing if m['is_asobo']])

    disabled_profiles = []
    for f in disabled_ini_files:
        fp = os.path.join(gsx_dir, f)
        if f in all_paired_companions or not os.path.exists(fp):
            continue
        icao = extract_icao_from_gsx_filename(f, valid_icaos=all_valid_icaos, file_path=fp) or ''
        ap = installed_map.get(icao)
        db_ap = airports_db.get(icao, {}) if airports_db else {}
        ap_name = ap.get('name') if ap else db_ap.get('name', icao)
        city = ap.get('city') if ap else db_ap.get('city', '')
        country = ap.get('country') if ap else db_ap.get('country', '')
        lat = ap.get('lat') if ap else db_ap.get('lat')
        lon = ap.get('lon') if ap else db_ap.get('lon')

        mtime_str = None
        try:
            mtime_ts = os.path.getmtime(fp)
            mtime_str = datetime.datetime.fromtimestamp(mtime_ts).strftime('%Y-%m-%d')
        except Exception:
            pass

        disabled_profiles.append({
            'filename': f,
            'path': fp,
            'icao': icao,
            'name': ap_name or icao,
            'city': city,
            'country': country,
            'lat': lat,
            'lon': lon,
            'mtime': mtime_str
        })

    disabled_profiles.sort(key=lambda x: (x['icao'] or 'ZZZZ', x['filename']))
    summary['disabled'] = len(disabled_profiles)

    audit_payload = {
        'summary': summary,
        'by_icao': results,
        'non_icao_files': non_icao_files,
        'missing_profiles': installed_missing,
        'disabled_profiles': disabled_profiles
    }

    # Save cache file
    try:
        audit_cache_file = os.path.join(USER_DATA_DIR, 'gsx_audit.json')
        with open(audit_cache_file, 'w', encoding='utf-8') as f:
            json.dump(audit_payload, f, indent=2)
    except Exception as _sx_err:
        sx_log.swallowed("scanner.audit_all_gsx_profiles", _sx_err)

    return audit_payload

def audit_single_airport_gsx(icao, gsx_dir=None, ap=None, airports_db=None):
    if not icao:
        return {'status': 'NONE', 'files': [], 'reason': 'No ICAO provided.'}
    target_icao = icao.upper().strip()
    if not gsx_dir:
        gsx_dir = get_default_gsx_path()
    if not gsx_dir or not os.path.exists(gsx_dir):
        return {'status': 'NONE', 'files': [], 'reason': 'GSX directory not found.'}

    if ap is None and os.path.exists(OUTPUT_JSON_PATH):
        try:
            with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                installed_list = json.load(f)
                for item in installed_list:
                    if item.get('icao') == target_icao:
                        ap = item
                        break
        except Exception:
            pass

    try:
        all_files = os.listdir(gsx_dir)
    except Exception:
        all_files = []

    matching_files = []
    for f in all_files:
        f_lower = f.lower()
        if f_lower == 'configuration.ini' or f_lower.endswith('_handler.py') or f_lower.endswith('_handler.py.disabled'):
            continue
        if not (f_lower.endswith('.ini') or f_lower.endswith('.py') or f_lower.endswith('.disabled')):
            continue
        fp = os.path.join(gsx_dir, f)
        f_icao = extract_icao_from_gsx_filename(f, valid_icaos={target_icao}, file_path=fp)
        if f_icao == target_icao:
            matching_files.append({
                'filename': f,
                'path': fp,
                'is_disabled': f.endswith('.disabled')
            })

    if not matching_files:
        return {
            'status': 'NONE', 
            'files': [], 
            'reason': 'No GSX profile installed.',
            'bundled_gsx_profile': ap.get('bundled_gsx_profile') if ap else None
        }

    import datetime
    # Bundle companion files (.ini + companion .py scripts)
    matching_files = _auto_heal_split_gsx_companion(gsx_dir, matching_files)
    bundled_matches = bundle_gsx_files(matching_files)
    parsed_files = []
    active_entries = [e for e in bundled_matches if not e['is_disabled']]

    for entry in bundled_matches:
        f = entry['filename']
        fp = entry['path']
        content = ""
        try:
            with open(fp, 'r', encoding='utf-8', errors='ignore') as file_h:
                content = file_h.read()
        except Exception:
            pass
        p_obj = parse_single_gsx_ini(content, filename=f, file_path=fp, is_disabled=entry['is_disabled'])
        p_obj['companion_files'] = entry.get('companion_files', [])
        p_obj['has_python_script'] = entry.get('has_python_script', False)
        parsed_files.append(p_obj)

    if len(active_entries) == 0:
        status = 'DISABLED'
        reason = 'GSX profile(s) currently disabled.'
        for pf in parsed_files:
            f_status, f_reason = evaluate_gsx_studio_match(pf, ap)
            pf['match_status'] = f_status
            pf['match_reason'] = f_reason
    elif not ap:
        status = 'ORPHAN'
        reason = 'Airport not found in your MSFS library.'
        for pf in parsed_files:
            pf['match_status'] = 'ORPHAN'
            pf['match_reason'] = 'Airport not found in your MSFS library.'
    elif len(active_entries) > 1:
        status = 'DUPLICATE'
        active_names = [e['filename'] for e in active_entries]
        reason = f'{len(active_entries)} conflicting active profiles found for this airport ({", ".join(active_names)}).'
        for pf in parsed_files:
            f_status, f_reason = evaluate_gsx_studio_match(pf, ap)
            pf['match_status'] = f_status
            pf['match_reason'] = f_reason
            score = 0
            reasons = []
            if f_status == 'MATCHED':
                score += 200
                reasons.append("Aligned with active scenery")
            elif f_status in ('MISMATCH_STUDIO', 'MISMATCH_VERSION'):
                score -= 200
                reasons.append("Designed for a different scenery add-on")
            elif f_status == 'MISMATCH_DEFAULT':
                score -= 150
                reasons.append("Designed for default MSFS")
            active_sim_gsx = get_active_sim()
            if active_sim_gsx == "2020":
                if pf.get('is_2020'):
                    score += 50
                    reasons.append("MSFS 2020 edition")
                elif pf.get('is_2024') and any(other.get('is_2020') for other in parsed_files):
                    score -= 50
            else:
                if pf.get('is_2024'):
                    score += 50
                    reasons.append("MSFS 2024 edition")
                elif pf.get('is_2020') and any(other.get('is_2024') for other in parsed_files):
                    score -= 50
            ts = pf.get('mtime_ts') or 0
            score += int(ts / (86400 * 30))
            gates = pf.get('gates_count') or 0
            score += min(50, gates)
            if gates >= 50:
                reasons.append(f"{gates} gates configured")
            pf['score'] = score
            pf['score_reasons'] = reasons

        active_cands = [p for p in parsed_files if not p['is_disabled']]
        sorted_cand = sorted(active_cands if active_cands else parsed_files, key=lambda x: x.get('score', 0), reverse=True)
        if sorted_cand:
            sorted_cand[0]['is_recommended'] = True
            top_reasons = [r for r in sorted_cand[0].get('score_reasons', []) if not r.startswith('Designed for')]
            sorted_cand[0]['recommend_reason'] = ", ".join(top_reasons) if top_reasons else "Best matching profile"
    else:
        active_f = active_entries[0]
        active_pf = next((pf for pf in parsed_files if pf['filename'] == active_f['filename']), None)
        status, reason = evaluate_gsx_studio_match(active_pf, ap)
        for other in parsed_files:
            o_status, o_reason = evaluate_gsx_studio_match(other, ap)
            other['match_status'] = o_status
            other['match_reason'] = o_reason

    return {
        'status': status,
        'reason': reason,
        'files': parsed_files,
        'bundled_gsx_profile': ap.get('bundled_gsx_profile') if ap else None
    }

def detect_system_language_and_currency():
    """
    Detects user language ('en' or 'fr') and currency ('USD' or 'EUR')
    from installer registry or Windows UI language.
    """
    det_lang = "en"
    det_curr = "USD"
    # 1. Check registry key written during Inno Setup installation
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\SceneryX") as k:
            inst_lang, _ = winreg.QueryValueEx(k, "InstallerLanguage")
            if inst_lang:
                inst_lang = str(inst_lang).lower()
                if "french" in inst_lang or inst_lang == "fr":
                    det_lang = "fr"
                    det_curr = "EUR"
                elif "german" in inst_lang or "spanish" in inst_lang:
                    det_curr = "EUR"
                elif "english" in inst_lang or "en" in inst_lang:
                    det_lang = "en"
                    det_curr = "USD"
    except Exception:
        pass

    # 2. Check Windows UI language for fallback
    try:
        import ctypes
        lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
        if lang_id == 12:  # French
            det_lang = "fr"
            det_curr = "EUR"
        elif lang_id in (7, 10):  # German, Spanish
            det_curr = "EUR"
        elif lang_id == 9:  # English
            det_curr = "USD"
    except Exception:
        pass

    # 3. Check Python locale
    try:
        import locale
        loc = locale.getdefaultlocale()[0] or ""
        loc_l = loc.lower()
        if loc_l.startswith("fr"):
            det_lang = "fr"
            det_curr = "EUR"
        elif loc_l.startswith("de") or loc_l.startswith("es"):
            det_curr = "EUR"
    except Exception:
        pass

    return det_lang, det_curr

import threading as _threading
import copy as _copy
import time as _time

_SETTINGS_LOCK = _threading.RLock()
_LAST_VALID_SETTINGS = None

def get_sim_scoped_cache_path(base_path, sim_version):
    sv = str(sim_version or "").strip()
    if sv not in ("2020", "2024"):
        return base_path
    root, ext = os.path.splitext(base_path)
    return f"{root}_{sv}{ext}"

def get_simulator_environment_summary(settings=None):
    """
    Returns clean UI-ready summary of detected simulators and current active workspace:
      - detected_versions: ['2024'], ['2020'], ['2024', '2020'], or []
      - editions: list of detected edition descriptors (MS Store / Steam, packages path)
      - is_dual_sim: True iff both MSFS 2020 and MSFS 2024 are detected
      - active_sim: '2020' or '2024'
      - running_sim: '2020', '2024', or None
      - running_mismatch: True iff running_sim is set and running_sim != active_sim
    """
    st = settings if isinstance(settings, dict) else get_settings()
    env_info = detect_sim_environments()
    active_sim = get_active_sim(st)
    running_sim = _detect_running_sim_version_fast()
    detected_vers = env_info.get("detected_versions") or []

    editions_out = []
    for ed in env_info.get("editions", []):
        editions_out.append({
            "key": ed.get("key", ""),
            "sim_version": ed.get("sim_version", ""),
            "edition": ed.get("edition", ""),
            "platform": ed.get("platform", ""),
            "label": ed.get("label", ""),
            "installed_packages_path": ed.get("installed_packages_path", ""),
            "path_count": len(ed.get("discovered_paths") or []),
        })

    active_editions = [e for e in editions_out if e["sim_version"] == active_sim]
    primary_label = active_editions[0]["label"] if active_editions else f"MSFS {active_sim}"

    return {
        "active_sim": active_sim,
        "primary_label": primary_label,
        "detected_versions": detected_vers,
        "is_dual_sim": bool(env_info.get("is_dual_sim", False)),
        "editions": editions_out,
        "running_sim": running_sim,
        "running_mismatch": bool(running_sim in ("2020", "2024") and running_sim != active_sim),
    }

def _normalize_loaded_settings(settings):
    env_info = detect_sim_environments()
    detected_vers = env_info.get("detected_versions") or []
    default_by_sim = env_info.get("default_paths_by_sim") or {"2020": [], "2024": []}

    active_sim = str(settings.get("active_sim") or "").strip()
    if active_sim not in ("2020", "2024"):
        inferred = infer_sim_version_from_paths(settings.get("scan_paths", []))
        if inferred in ("2020", "2024"):
            active_sim = inferred
        elif len(detected_vers) == 1:
            active_sim = detected_vers[0]
        else:
            running = _detect_running_sim_version_fast()
            if running in ("2020", "2024"):
                active_sim = running
            elif "2024" in detected_vers:
                active_sim = "2024"
            elif "2020" in detected_vers:
                active_sim = "2020"
            else:
                active_sim = "2024"
    settings["active_sim"] = active_sim

    sp_by_sim = settings.get("scan_paths_by_sim")
    if not isinstance(sp_by_sim, dict):
        sp_by_sim = {}
    else:
        sp_by_sim = {k: list(v) for k, v in sp_by_sim.items() if k in ("2020", "2024") and isinstance(v, list)}

    cur_paths = settings.get("scan_paths")
    if not isinstance(cur_paths, list):
        cur_paths = []
    if not cur_paths and sp_by_sim.get(active_sim):
        cur_paths = list(sp_by_sim[active_sim])
    elif not cur_paths and default_by_sim.get(active_sim):
        cur_paths = _copy.deepcopy(default_by_sim[active_sim])

    for item in cur_paths:
        if isinstance(item, dict):
            if not item.get("name"):
                sub = os.path.basename(os.path.normpath(item.get("path", "")))
                item["name"] = f"MSFS {active_sim} - {sub}" if sub else f"MSFS {active_sim}"
            if item.get("sim_version") not in ("2020", "2024"):
                item["sim_version"] = active_sim

    settings["scan_paths"] = cur_paths
    sp_by_sim[active_sim] = _copy.deepcopy(cur_paths)
    other_sim = "2020" if active_sim == "2024" else "2024"
    if other_sim not in sp_by_sim and default_by_sim.get(other_sim):
        sp_by_sim[other_sim] = _copy.deepcopy(default_by_sim[other_sim])
    settings["scan_paths_by_sim"] = sp_by_sim

    rc_by_sim = settings.get("resolved_conflicts_by_sim")
    if not isinstance(rc_by_sim, dict):
        rc_by_sim = {}
    if active_sim not in rc_by_sim and isinstance(settings.get("resolved_conflicts"), dict):
        rc_by_sim[active_sim] = dict(settings.get("resolved_conflicts") or {})
    settings["resolved_conflicts_by_sim"] = rc_by_sim

    if not settings.get("gsx_profile_path"):
        settings["gsx_profile_path"] = get_default_gsx_path()
    if "navigation_style" not in settings:
        settings["navigation_style"] = "classic"
    if "has_seen_onboarding" not in settings:
        settings["has_seen_onboarding"] = False
    if "camera_airport_zoom" not in settings:
        settings["camera_airport_zoom"] = 8.0
    if "camera_pan_duration" not in settings:
        settings["camera_pan_duration"] = 1.1
    det_lang, det_curr = detect_system_language_and_currency()
    if "currency" not in settings:
        settings["currency"] = det_curr
    if settings.get("language") not in ("en", "fr"):
        settings["language"] = det_lang
    settings["is_lite"] = IS_LITE
    settings["app_version"] = APP_VERSION
    return settings

def switch_active_sim_workspace(target_sim):
    """
    Atomically switches SceneryX's active simulator workspace ('2020' <-> '2024'):
      - Persists current simulator's scan_paths, resolved_conflicts, airport cache, snapshot, and GSX audit cache.
      - Loads the target simulator's isolated scan_paths, resolved_conflicts, and cached library (if present).
      - Keeps shared pilot data (Logbook, Career, Pilot Hub, ratings, custom prices, SimBrief, UI settings) untouched.
    Returns (updated_settings, cache_restored_bool).
    """
    import shutil
    target = str(target_sim or "").strip()
    if target not in ("2020", "2024"):
        raise ValueError(f"Unsupported simulator version: {target_sim}")

    with _SETTINGS_LOCK:
        st = get_settings()
        old_sim = get_active_sim(st)
        if old_sim == target:
            return st, os.path.exists(OUTPUT_JSON_PATH)

        # 1. Save outgoing simulator caches so switching back is instantaneous
        for canonical_p in (
            OUTPUT_JSON_PATH,
            SNAPSHOT_JSON_PATH,
            os.path.join(USER_DATA_DIR, "gsx_audit.json"),
        ):
            if os.path.isfile(canonical_p):
                try:
                    shutil.copy2(canonical_p, get_sim_scoped_cache_path(canonical_p, old_sim))
                except Exception as _sx_err:
                    sx_log.swallowed("scanner.switch_active_sim_workspace", _sx_err)

        # 2. Save outgoing simulator scan_paths and resolved_conflicts
        sp_by_sim = dict(st.get("scan_paths_by_sim") or {})
        sp_by_sim[old_sim] = _copy.deepcopy(st.get("scan_paths") or [])
        rc_by_sim = dict(st.get("resolved_conflicts_by_sim") or {})
        rc_by_sim[old_sim] = dict(st.get("resolved_conflicts") or {})

        # 3. Load target simulator scan_paths (auto-detect via UserCfg.opt if never populated)
        target_paths = sp_by_sim.get(target)
        if not isinstance(target_paths, list) or len(target_paths) == 0:
            target_paths = auto_detect_default_paths(sim_version=target)
        sp_by_sim[target] = _copy.deepcopy(target_paths)
        target_rc = dict(rc_by_sim.get(target) or {})
        rc_by_sim[target] = target_rc

        # 4. Update active_sim & invalidate Content.xml cache
        st["active_sim"] = target
        st["scan_paths"] = _copy.deepcopy(target_paths)
        st["scan_paths_by_sim"] = sp_by_sim
        st["resolved_conflicts"] = target_rc
        st["resolved_conflicts_by_sim"] = rc_by_sim
        invalidate_content_xml_cache()
        saved = save_settings(st)

        # 5. Swap per-sim caches into canonical paths (or clear stale cache if target was never scanned)
        cache_restored = False
        for canonical_p in (
            OUTPUT_JSON_PATH,
            SNAPSHOT_JSON_PATH,
            os.path.join(USER_DATA_DIR, "gsx_audit.json"),
        ):
            scoped_p = get_sim_scoped_cache_path(canonical_p, target)
            if os.path.isfile(scoped_p):
                try:
                    shutil.copy2(scoped_p, canonical_p)
                    if canonical_p == OUTPUT_JSON_PATH:
                        cache_restored = True
                except Exception as _sx_err:
                    sx_log.swallowed("scanner.switch_active_sim_workspace", _sx_err)
            else:
                if os.path.isfile(canonical_p):
                    try:
                        os.remove(canonical_p)
                    except Exception as _sx_err:
                        sx_log.swallowed("scanner.switch_active_sim_workspace", _sx_err)

        return saved, cache_restored

def get_settings():
    global _LAST_VALID_SETTINGS
    with _SETTINGS_LOCK:
        bak_path = SETTINGS_JSON_PATH + ".bak"
        for candidate in (SETTINGS_JSON_PATH, bak_path):
            if os.path.exists(candidate):
                for _attempt in range(3):
                    try:
                        with open(candidate, 'r', encoding='utf-8') as f:
                            raw = f.read().strip()
                        if raw:
                            settings = json.loads(raw)
                            if isinstance(settings, dict):
                                settings = _normalize_loaded_settings(settings)
                                _LAST_VALID_SETTINGS = _copy.deepcopy(settings)
                                return settings
                    except Exception:
                        _time.sleep(0.02)

        # If settings.json exists on disk but had a transient read error, return last valid in-memory settings
        # NEVER overwrite an existing settings.json file with factory defaults!
        if _LAST_VALID_SETTINGS is not None:
            return _copy.deepcopy(_LAST_VALID_SETTINGS)
        if os.path.exists(SETTINGS_JSON_PATH) and os.path.getsize(SETTINGS_JSON_PATH) > 0:
            det_lang, det_curr = detect_system_language_and_currency()
            return _normalize_loaded_settings({
                "auto_scan_on_startup": True,
                "scan_paths": auto_detect_default_paths(),
                "gsx_profile_path": get_default_gsx_path(),
                "navigation_style": "classic",
                "has_seen_onboarding": True,
                "language": det_lang,
                "currency": det_curr,
                "camera_airport_zoom": 8.0,
                "camera_pan_duration": 1.1,
                "disclaimer_accepted": True,
                "is_lite": IS_LITE,
                "app_version": APP_VERSION
            })

        default_paths = auto_detect_default_paths()
        has_existing_db = os.path.exists(OUTPUT_JSON_PATH) and os.path.getsize(OUTPUT_JSON_PATH) > 1000
        det_lang, det_curr = detect_system_language_and_currency()
        settings = _normalize_loaded_settings({
            "auto_scan_on_startup": True,
            "scan_paths": default_paths,
            "gsx_profile_path": get_default_gsx_path(),
            "navigation_style": "classic",
            "has_seen_onboarding": False,
            "language": det_lang,
            "currency": det_curr,
            "camera_airport_zoom": 8.0,
            "camera_pan_duration": 1.1,
            "disclaimer_accepted": True if has_existing_db else False,
            "is_lite": IS_LITE,
            "app_version": APP_VERSION
        })
        return save_settings(settings)

load_settings = get_settings

def save_settings(settings_data, partial=False):
    global _LAST_VALID_SETTINGS
    with _SETTINGS_LOCK:
        merged = {}
        if _LAST_VALID_SETTINGS and isinstance(_LAST_VALID_SETTINGS, dict):
            merged.update(_copy.deepcopy(_LAST_VALID_SETTINGS))
        elif os.path.exists(SETTINGS_JSON_PATH):
            try:
                with open(SETTINGS_JSON_PATH, 'r', encoding='utf-8') as f:
                    on_disk = json.load(f)
                if isinstance(on_disk, dict):
                    merged.update(on_disk)
            except Exception:
                pass
        if isinstance(settings_data, dict):
            merged.update(settings_data)
            if not partial:
                for transient_key in ("pending_changelog_version", "ofxr_prev_max_frame_rate"):
                    if transient_key in merged and transient_key not in settings_data:
                        merged.pop(transient_key, None)

        # Keep scan_paths_by_sim and resolved_conflicts_by_sim synchronized with active_sim
        act_sim_save = str(merged.get("active_sim") or "").strip()
        if act_sim_save not in ("2020", "2024"):
            act_sim_save = infer_sim_version_from_paths(merged.get("scan_paths", [])) or "2024"
            merged["active_sim"] = act_sim_save
        if isinstance(merged.get("scan_paths"), list):
            sp_map = merged.get("scan_paths_by_sim")
            if not isinstance(sp_map, dict):
                sp_map = {}
            sp_map[act_sim_save] = _copy.deepcopy(merged["scan_paths"])
            merged["scan_paths_by_sim"] = sp_map
        if isinstance(merged.get("resolved_conflicts"), dict):
            rc_map = merged.get("resolved_conflicts_by_sim")
            if not isinstance(rc_map, dict):
                rc_map = {}
            rc_map[act_sim_save] = _copy.deepcopy(merged["resolved_conflicts"])
            merged["resolved_conflicts_by_sim"] = rc_map

        invalidate_content_xml_cache()
        _LAST_VALID_SETTINGS = _copy.deepcopy(merged)
        tmp_path = SETTINGS_JSON_PATH + ".tmp"
        bak_path = SETTINGS_JSON_PATH + ".bak"
        try:
            with open(tmp_path, 'w', encoding='utf-8') as f:
                json.dump(merged, f, indent=2, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            if os.path.exists(SETTINGS_JSON_PATH) and os.path.getsize(SETTINGS_JSON_PATH) > 10:
                try:
                    import shutil as _shutil
                    _shutil.copy2(SETTINGS_JSON_PATH, bak_path)
                except Exception as _sx_err:
                    sx_log.swallowed("scanner.save_settings", _sx_err)
            os.replace(tmp_path, SETTINGS_JSON_PATH)
        except Exception:
            try:
                with open(SETTINGS_JSON_PATH, 'w', encoding='utf-8') as f:
                    json.dump(merged, f, indent=2, ensure_ascii=False)
            except Exception as _sx_err:
                sx_log.swallowed("scanner.save_settings", _sx_err)
        return merged

def load_airport_database():
    global _AIRPORT_DB_CACHE
    if _AIRPORT_DB_CACHE is not None:
        return _AIRPORT_DB_CACHE

    if not os.path.exists(AIRPORT_DB_PATH):
        return {}, {}, {}
    
    with open(AIRPORT_DB_PATH, 'r', encoding='utf-8') as f:
        airports = json.load(f)

    city_index = {}
    name_index = {}

    # In-memory alias injection for well-known community/addon ICAOs
    if 'OMDU' not in airports:
        airports['OMDU'] = {
            'ident': 'OMDU',
            'name': 'Skydive Dubai Airport',
            'city': 'Dubai',
            'country': 'AE',
            'lat': 25.090037,
            'lon': 55.132345,
            'elevation': 3,
            'type': 'small_airport',
            'iata': ''
        }

    if 'EDDT' not in airports:
        airports['EDDT'] = {
            'ident': 'EDDT',
            'name': 'Berlin Tegel Airport',
            'city': 'Berlin',
            'country': 'DE',
            'lat': 52.5597,
            'lon': 13.2877,
            'elevation': 122,
            'type': 'large_airport',
            'iata': 'TXL'
        }

    msfs_bespoke_airports = {
        'VHHX': ('Kai Tak International Airport', 'Hong Kong', 'HK', 22.3169, 114.2026, 28, 'large_airport', 'HKG'),
        'KCGX': ('Merrill C. Meigs Field', 'Chicago', 'US', 41.8588, -87.6079, 593, 'medium_airport', 'CGX'),
        'EGZM': ('Aboyne Airfield', 'Aboyne', 'GB', 57.0764, -2.8414, 460, 'small_airport', ''),
        'LJZA': ('Zagorje ob Savi Airfield', 'Zagorje ob Savi', 'SI', 46.1286, 14.9781, 820, 'small_airport', ''),
        'C53': ('Lower Loon Creek Airport', 'Challis', 'US', 44.8085, -114.8083, 4120, 'small_airport', ''),
        'EG78': ('Out Skerries Airfield', 'Out Skerries', 'GB', 60.4256, -0.7478, 70, 'small_airport', ''),
        'FXME': ('Matekane Air Strip', 'Matekane', 'LS', -29.6992, 28.1494, 7545, 'small_airport', ''),
        'RJX7': ('Satsuma Iojima Airport', 'Mishima', 'JP', 30.7844, 130.2708, 495, 'small_airport', ''),
        'RJX8': ('Suwanosejima Airport', 'Toshima', 'JP', 29.6072, 129.7011, 219, 'small_airport', ''),
        'WX53': ('Bugalaga Airstrip', 'Bugalaga', 'ID', -3.6281, 136.8553, 5600, 'small_airport', ''),
        'AT07': ('Davis Plateau Skiway', 'Davis Plateau', 'AQ', -68.5760, 77.9690, 200, 'small_airport', ''),
        'AYLK': ('Kokoda Airfield', 'Kokoda', 'PG', -8.8878, 147.7311, 1260, 'small_airport', ''),
        'JP0052': ('Hokkaido Spaceport / Taiki Airfield', 'Taiki', 'JP', 42.5019, 143.4569, 98, 'small_airport', ''),
        'NZQE': ('Gorge River Airstrip', 'Haast', 'NZ', -44.1983, 168.1969, 15, 'small_airport', ''),
        'PTMO': ('Mokil Airfield', 'Mokil', 'FM', 6.6817, 159.7600, 5, 'small_airport', ''),
        'PTNG': ('Sapwuahfik Airfield', 'Sapwuahfik', 'FM', 5.7878, 157.1681, 5, 'small_airport', ''),
        'PTPI': ('Pingelap Airfield', 'Pingelap', 'FM', 6.2089, 160.7031, 5, 'small_airport', ''),
        'T004': ('Quintin Lodge Airstrip', 'Milford Track', 'NZ', -44.8014, 167.7758, 1200, 'small_airport', ''),
    }
    for b_code, (b_name, b_city, b_ctry, b_lat, b_lon, b_elev, b_type, b_iata) in msfs_bespoke_airports.items():
        if b_code not in airports:
            airports[b_code] = {
                'ident': b_code,
                'name': b_name,
                'city': b_city,
                'country': b_ctry,
                'lat': b_lat,
                'lon': b_lon,
                'elevation': b_elev,
                'type': b_type,
                'iata': b_iata
            }

    for icao, ap in airports.items():
        city = ap.get('city')
        if city:
            c_lower = city.lower().strip()
            if len(c_lower) > 3 and c_lower not in EXCLUDE_WORDS:
                if c_lower not in city_index:
                    city_index[c_lower] = []
                city_index[c_lower].append(ap)
                
        name = ap.get('name')
        if name:
            n_lower = name.lower().strip()
            clean_n = RE_AIRPORT_CLEAN_WORDS.sub('', n_lower).strip()
            if len(clean_n) > 3:
                if clean_n not in name_index:
                    name_index[clean_n] = []
                name_index[clean_n].append(ap)
                
    _AIRPORT_DB_CACHE = (airports, city_index, name_index)
    return _AIRPORT_DB_CACHE

def get_clean_vendor(folder_name, manifest_data, package_path=None):
    fn_lower = (folder_name or '').lower().replace("’", "'").replace("`", "'")

    # Strip system prefixes (e.g. communityfs20-, fs24-, etc.)
    clean_fn = RE_CLEAN_PREFIX.sub('', fn_lower)
    clean_fn_no_apos = clean_fn.replace("'", "")

    def _match_vendor_map(text_a, text_b, allow_asobo=True, use_word_boundary=False):
        for key, pretty_name in VENDOR_MAP.items():
            if not allow_asobo and pretty_name == 'Microsoft / Asobo':
                continue
            if len(key) <= 3:
                pat = (VENDOR_SHORT_KEYS_WORD_RE if use_word_boundary else VENDOR_SHORT_KEYS_RE).get(key)
                if pat and (pat.search(text_a) or pat.search(text_b)):
                    return pretty_name
            elif key in text_a or key in text_b:
                return pretty_name
        return None

    # 1. Check cleaned folder name against 3rd-party studios first (before Asobo/Microsoft)
    fn_vendor_3p = _match_vendor_map(clean_fn, clean_fn_no_apos, allow_asobo=False, use_word_boundary=False)
    if fn_vendor_3p:
        return fn_vendor_3p

    # 2. Check manifest creator / author / manufacturer against 3rd-party studios before falling back to Asobo/Microsoft
    if manifest_data and isinstance(manifest_data, dict):
        creator = str(manifest_data.get('creator', '')).strip()
        author = str(manifest_data.get('author', '')).strip()
        manufacturer = str(manifest_data.get('manufacturer', '')).strip()
        title_str = str(manifest_data.get('title', '')).strip()

        c_check = f"{creator} {author} {manufacturer}".lower().replace("’", "'").replace("`", "'")
        c_check_no_apos = c_check.replace("'", "")

        m_vendor_3p = _match_vendor_map(c_check, c_check_no_apos, allow_asobo=False, use_word_boundary=True)
        if m_vendor_3p:
            return m_vendor_3p

        # 2b. Check manifest title for explicit known 3rd-party studio name (e.g. "Orbx PAKT Ketchikan")
        if title_str:
            t_check = title_str.lower().replace("’", "'").replace("`", "'")
            t_vendor_3p = _match_vendor_map(t_check, t_check.replace("'", ""), allow_asobo=False, use_word_boundary=True)
            if t_vendor_3p:
                return t_vendor_3p

        # 2c. Check store installer receipt files in package_path (e.g. Orbx Central .orbx / orbx_*.json)
        if package_path and os.path.isdir(package_path):
            try:
                for entry in os.listdir(package_path):
                    el = entry.lower()
                    if el.endswith('.orbx') or (el.startswith('orbx_') and el.endswith(('.json', '.txt', '.cfg', '.xml'))):
                        return 'Orbx'
            except OSError:
                pass

        # 2d. Now allow official Asobo / Microsoft match from folder name or manifest fields
        fn_vendor_any = _match_vendor_map(clean_fn, clean_fn_no_apos, allow_asobo=True, use_word_boundary=False)
        if fn_vendor_any:
            return fn_vendor_any
        m_vendor_any = _match_vendor_map(c_check, c_check_no_apos, allow_asobo=True, use_word_boundary=True)
        if m_vendor_any:
            return m_vendor_any

        # 3. Only accept manifest candidate if it has a real brand name (> 3 chars, not 2-3 letter dev initials like "HB", "AB", "MS")
        for candidate in [creator, author, manufacturer]:
            if candidate and len(candidate) > 3 and candidate.lower() not in ['handcrafted', 'scenery', 'airport', 'default', 'none', 'unknown', 'france', 'asobo', 'microsoft', 'community creator', 'builder']:
                return candidate
    else:
        if package_path and os.path.isdir(package_path):
            try:
                for entry in os.listdir(package_path):
                    el = entry.lower()
                    if el.endswith('.orbx') or (el.startswith('orbx_') and el.endswith(('.json', '.txt', '.cfg', '.xml'))):
                        return 'Orbx'
            except OSError:
                pass
        fn_vendor_any = _match_vendor_map(clean_fn, clean_fn_no_apos, allow_asobo=True, use_word_boundary=False)
        if fn_vendor_any:
            return fn_vendor_any

    # 4. Fallback for Asobo / Microsoft
    if any(k in clean_fn for k in ['asobo', 'microsoft']):
        return "Microsoft / Asobo"

    # 5. Extract first valid segment from cleaned folder name
    parts = clean_fn.split('-')
    if parts:
        for p in parts:
            if p and p not in ['airport', 'scenery', 'handcrafted', 'france', 'pack', 'project', 'z', 'zzz', 'zzzz', 'msfs2024', 'msfs2020', 'msfs', 'fs20', 'fs24']:
                return p.capitalize()

    return 'Community Creator'

def _matches_commercial_vendor(text_lower):
    if not text_lower:
        return False
    norm_txt = str(text_lower).lower().replace("’", "'").replace("`", "'")
    norm_no_apos = norm_txt.replace("'", "")
    for p in COMMERCIAL_PAYWARE_VENDORS:
        if len(p) <= 3:
            pat = PAYWARE_SHORT_VENDOR_RE.get(p)
            if pat and (pat.search(norm_txt) or pat.search(norm_no_apos)):
                return True
        elif p in norm_txt or p in norm_no_apos:
            return True
    return False

def _is_real_commercial_business_json(file_path):
    """
    Distinguishes an authentic commercial MSFS Marketplace `Business.json` from the
    boilerplate MSFS SDK `SimpleScenery` sample template (`ThirdPartyShortName: "mycompany"`,
    `PriceInUSD: 0.25`, `ThirdPartyUaid: ""`, `releaseDate: "2020-1-1"`) left inside
    many Flightsim.to freeware builds (such as Blackbean VTBS).
    """
    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            bdata = json.load(f)
        if not isinstance(bdata, dict):
            return False
        short_name = str(bdata.get('ThirdPartyShortName') or bdata.get('thirdPartyShortName') or '').strip().lower()
        uaid = str(bdata.get('ThirdPartyUaid') or bdata.get('thirdPartyUaid') or '').strip()
        rel_date = str(bdata.get('releaseDate') or '').strip()
        raw_price = bdata.get('PriceInUSD')
        if raw_price is None:
            raw_price = bdata.get('price')
        price_val = float(raw_price) if raw_price is not None else 0.0

        sdk_placeholder_names = {
            '', 'mycompany', 'my_company', 'my company', 'companyname',
            'default', 'sample', 'test', 'unknown', 'asobo', 'microsoft'
        }
        if short_name in sdk_placeholder_names:
            return False
        if rel_date in ('2020-1-1', '2020-01-01') and not uaid and price_val <= 1.0:
            return False
        return bool(uaid) or price_val > 1.0
    except Exception:
        return False

def has_commercial_package_indicators(package_path, manifest_data=None):
    """
    Detects commercial MSFS Marketplace / DRM / Store installer indicators inside a scenery package:
    - Encrypted `.fsarchive` containers (root, `scenery/`, or `content/`)
    - Verified commercial `Business.json` entitlement descriptor (ignoring SDK sample templates)
    - Store installer receipt metadata (`.orbx`, `orbx_*.json`, `contrail`, `inimanager`, `simmarket`, `aerosoft_one`)
    """
    if manifest_data and isinstance(manifest_data, dict):
        rel_notes = str(manifest_data.get('release_notes', '') or '').lower()
        if any(k in rel_notes for k in ('simmarket', 'orbxdirect', 'contrail', 'inimanager', 'aerosoft one')):
            return True

    if not package_path:
        return False

    inspect_dir = package_path
    if not os.path.isdir(inspect_dir):
        if inspect_dir.lower().endswith('.disabled') and os.path.isdir(inspect_dir[:-9]):
            inspect_dir = inspect_dir[:-9]
        elif os.path.isdir(inspect_dir + '.disabled'):
            inspect_dir = inspect_dir + '.disabled'
        else:
            return False

    try:
        top_entries = os.listdir(inspect_dir)
    except Exception:
        return False

    receipt_exact = {
        'contrail.json', '.contrail', 'layout_contrail.json',
        'inimanager.json', '.inimanager', 'manifest_inimanager.json',
        'aerosoft_one.json', '.aerosoft_one', '.simmarket', 'manifest_store.json', '.fsstore'
    }
    for entry in top_entries:
        el = entry.lower()
        if el in ('business.json', 'business.json.disabled'):
            if _is_real_commercial_business_json(os.path.join(inspect_dir, entry)):
                return True
            continue
        if el in receipt_exact:
            return True
        if el.endswith(('.fsarchive', '.fsarchive.disabled', '.orbx')):
            return True
        if el.startswith(('orbx_', 'simmarket_', 'contrail_', 'inimanager_')) and el.endswith(('.json', '.txt', '.cfg', '.xml')):
            return True

    for sub in ('scenery', 'Scenery', 'scenery.disabled', 'content', 'Content'):
        sub_dir = os.path.join(inspect_dir, sub)
        if os.path.isdir(sub_dir):
            try:
                for f in os.listdir(sub_dir):
                    if f.lower().endswith(('.fsarchive', '.fsarchive.disabled')):
                        return True
            except Exception:
                pass

    return False

def determine_pricing(source_folder, folder_name, vendor, manifest_data, icao=None, custom_prices=None, package_path=None):
    fn_lower = (folder_name or '').lower()
    v_lower = (vendor or '').lower()
    creator = str(manifest_data.get('creator', '') if isinstance(manifest_data, dict) else '').lower()
    author = str(manifest_data.get('author', '') if isinstance(manifest_data, dict) else '').lower()
    manufacturer = str(manifest_data.get('manufacturer', '') if isinstance(manifest_data, dict) else '').lower()
    manifest_meta_lower = f"{creator} {author} {manufacturer}".strip()

    # Check if an explicit 3rd-party commercial studio (Orbx, FlyTampa, iniBuilds, etc.) is present
    # so Marketplace / StreamedPackages wrappers (e.g. creator="Microsoft / Orbx") never downgrade Payware to Asobo.
    is_explicit_3p_commercial = (
        _matches_commercial_vendor(fn_lower)
        or _matches_commercial_vendor(v_lower)
        or _matches_commercial_vendor(manifest_meta_lower)
    )

    # Pure Asobo / MS default handcrafted sceneries always remain Asobo (unless a known 3rd-party studio is present)
    if not is_explicit_3p_commercial and (
        vendor == 'Microsoft / Asobo'
        or 'asobo studio' in manifest_meta_lower
        or 'microsoft' in creator
        or any(fn_lower.startswith(p) for p in ['asobo-', 'microsoft-', 'fs20-asobo-', 'fs20-microsoft-', 'fs24-asobo-', 'fs24-microsoft-'])
    ):
        return "Asobo", False

    # 1. Explicit user category override OR user custom price > 0 rule
    if icao and custom_prices and icao in custom_prices:
        val = custom_prices[icao]
        if isinstance(val, dict):
            user_cat = val.get('category')
            if user_cat == 'Payware':
                return "Payware", True
            elif user_cat in ['Freeware', 'Freeware / Flightsim.to']:
                return "Freeware / Flightsim.to", False
            if 'price' in val:
                try:
                    if float(val['price']) > 0:
                        return "Payware", True
                except Exception:
                    pass
        elif isinstance(val, (int, float, str)):
            try:
                if float(val) > 0:
                    return "Payware", True
            except Exception:
                pass

    s_lower = (source_folder or '').lower()

    # 2. Known Official Freeware Releases (Paderborn Aerosoft, iniBuilds AT98, KMKE & OMDU giveaways)
    if 'paderborn' in fn_lower:
        return "Freeware / Flightsim.to", False
    if icao in ['AT98', 'KMKE', 'OMDU'] and ('wolf' in fn_lower or 'at98' in fn_lower or 'milwaukee' in fn_lower or 'kmke' in fn_lower or 'skydive' in fn_lower or 'omdu' in fn_lower):
        return "Freeware / Flightsim.to", False

    # 3. 3rd-Party Commercial Payware Studios (Cloudsurf Asia, Gaya, Orbx, FlyTampa, iniBuilds, SiamFlight, etc.)
    if (
        _matches_commercial_vendor(fn_lower)
        or _matches_commercial_vendor(v_lower)
        or _matches_commercial_vendor(manifest_meta_lower)
    ):
        return "Payware", True

    # 4. Encrypted .fsarchive / Marketplace Business.json / Store receipt indicators inside package folder
    if has_commercial_package_indicators(package_path, manifest_data):
        return "Payware", True

    if 'official' in s_lower or 'streamed' in s_lower:
        return "Payware", True

    if 'community' in fn_lower or fn_lower.startswith('community'):
        return "Freeware / Flightsim.to", False

    return "Freeware / Flightsim.to", False

def ensure_airlines_and_routes_loaded():
    global _AIRLINES_DB_CACHE, _ROUTES_DB_CACHE, _RUNWAYS_DB_CACHE
    if _AIRLINES_DB_CACHE is None:
        p = get_resource_file_path("airport_airlines.json")
        if os.path.exists(p):
            try:
                with open(p, 'r', encoding='utf-8') as f:
                    _AIRLINES_DB_CACHE = json.load(f)
            except Exception as e:
                print("Error loading airport_airlines.json:", e)
                _AIRLINES_DB_CACHE = {}
        else:
            _AIRLINES_DB_CACHE = {}

    if _ROUTES_DB_CACHE is None:
        p = get_resource_file_path("airport_routes.json")
        if os.path.exists(p):
            try:
                with open(p, 'r', encoding='utf-8') as f:
                    _ROUTES_DB_CACHE = json.load(f)
            except Exception as e:
                print("Error loading airport_routes.json:", e)
                _ROUTES_DB_CACHE = {}
        else:
            _ROUTES_DB_CACHE = {}

    if _RUNWAYS_DB_CACHE is None:
        p = get_resource_file_path("airport_runways.json")
        if os.path.exists(p):
            try:
                with open(p, 'r', encoding='utf-8') as f:
                    _RUNWAYS_DB_CACHE = json.load(f)
            except Exception as e:
                print("Error loading airport_runways.json:", e)
                _RUNWAYS_DB_CACHE = {}
        else:
            _RUNWAYS_DB_CACHE = {}

def create_default_procedural_airport(d_icao: str, ap_info: dict = None, ratings: dict = None) -> dict:
    """Synthesizes on-demand metadata for any default MSFS procedural airport in the world."""
    ensure_airlines_and_routes_loaded()
    clean_icao = (d_icao or '').strip().upper()
    if not clean_icao:
        return {}
    if not ap_info:
        airports_db, _, _ = load_airport_database()
        ap_info = airports_db.get(clean_icao) if airports_db else None
    if not ap_info:
        return None
    if ratings is None:
        ratings = load_ratings()

    raw_type = ap_info.get('type', 'airport')
    if raw_type == 'large_airport':
        english_type = "International"
    elif raw_type == 'medium_airport':
        english_type = "Regional"
    else:
        english_type = "General Aviation"

    airlines_db = _AIRLINES_DB_CACHE or {}
    routes_db = _ROUTES_DB_CACHE or {}
    runways_db = _RUNWAYS_DB_CACHE or {}

    return {
        "icao": clean_icao,
        "ident": clean_icao,
        "name": ap_info.get('name', ''),
        "city": ap_info.get('city', ''),
        "country": ap_info.get('country', ''),
        "lat": ap_info.get('lat', 0.0),
        "lon": ap_info.get('lon', 0.0),
        "type": raw_type,
        "english_type": english_type,
        "vendor": "Microsoft Flight Simulator (Default)",
        "pricing_type": "Default",
        "is_payware": False,
        "is_asobo_official": False,
        "is_default": True,
        "is_custom_price": False,
        "price_eur": 0.0,
        "package_name": f"msfs-default-{clean_icao.lower()}",
        "package_path": "",
        "source_folder": "MSFS - Default Procedural",
        "version": "",
        "size_str": "Default",
        "match_source": "Default MSFS Procedural",
        "all_sources": [{
            "folder_name": f"msfs-default-{clean_icao.lower()}",
            "package_path": "",
            "source_folder": "MSFS - Default Procedural",
            "match_source": "Default MSFS Procedural",
            "vendor": "Microsoft Flight Simulator (Default)",
            "pricing_type": "Default",
            "is_payware": False,
            "is_asobo_official": False,
            "is_default": True,
            "is_disabled": False,
            "is_addon": False,
            "is_fix_patch": False,
            "version": "",
            "size_str": "Default"
        }],
        "is_disabled": False,
        "has_conflict": False,
        "conflict_count": 1,
        "rating": ratings.get(clean_icao, 0.0),
        "operating_airlines": airlines_db.get(clean_icao, []),
        "routes": routes_db.get(clean_icao, {}),
        "runways": runways_db.get(clean_icao, []),
        "has_gsx_profile": False,
        "gsx_profile_filename": "",
        "gsx_profile_path": "",
        "bundled_gsx_profile": None
    }

def _iter_package_dirs(root_dir, max_depth=4, max_dirs=4000):
    """
    Yields (folder_name, full_path) for MSFS packages inside `root_dir`.
    Fast path (depth 1): any direct child directory containing manifest.json / layout.json /
    scenery / SimObjects / .fsarchive / .disabled is yielded immediately with zero extra descent.
    Category folder fallback (e.g. MSFS Addons Linker or Orbx Central Library trees):
    descends up to `max_depth` ONLY into intermediate folders that are not themselves packages,
    following Windows junctions/symlinks safely with cycle protection.
    """
    visited_dirs = 0
    visited_realpaths = set()
    try:
        visited_realpaths.add(os.path.normcase(os.path.realpath(root_dir)))
    except OSError:
        pass
    skip_intermediates = {
        'onestore', 'steam', '.git', 'scenery', 'texture', 'textures',
        'simobjects', 'html_ui', 'modellib', 'effects', 'sound', 'content',
        'materiallibs', 'material-libs', 'vegetation', 'cgl', 'world'
    }

    def _looks_like_msfs_package(dir_path, dir_name):
        dl = dir_name.lower()
        if dl.endswith('.disabled'):
            return True
        for marker in ('manifest.json', 'manifest.json.disabled', 'layout.json', 'layout.json.disabled'):
            if os.path.isfile(os.path.join(dir_path, marker)):
                return True
        for sub_m in ('scenery', 'Scenery', 'scenery.disabled', 'SimObjects', 'content', 'Content'):
            if os.path.isdir(os.path.join(dir_path, sub_m)):
                return True
        try:
            for entry in os.listdir(dir_path):
                if entry.lower().endswith(('.fsarchive', '.fsarchive.disabled')):
                    return True
        except OSError:
            pass
        return False

    def _walk_level(cur_dir, depth):
        nonlocal visited_dirs
        try:
            items = os.listdir(cur_dir)
        except OSError as exc:
            print(f"[Scanner] Skipping inaccessible scan root '{cur_dir}': {exc}")
            return
        for item in items:
            if visited_dirs >= max_dirs:
                return
            try:
                ipath = os.path.join(cur_dir, item)
                item_l = item.lower()
                if item_l in ('onestore', 'steam') or 'projectairports' in item_l:
                    continue
                if not os.path.isdir(ipath):
                    continue
                visited_dirs += 1
                if _looks_like_msfs_package(ipath, item):
                    yield item, ipath
                elif depth < max_depth and item_l not in skip_intermediates and not item.startswith('.'):
                    # Cycle-safe descent into intermediate category folders (Addons Linker / Orbx Library)
                    rp = os.path.normcase(os.path.realpath(ipath))
                    if rp in visited_realpaths:
                        continue
                    visited_realpaths.add(rp)
                    yielded_child = False
                    for c_name, c_path in _walk_level(ipath, depth + 1):
                        yielded_child = True
                        yield c_name, c_path
                    if not yielded_child and depth == 1:
                        # Preserve legacy depth-1 behavior for empty/unusual packages
                        yield item, ipath
                elif depth == 1:
                    yield item, ipath
            except OSError as exc:
                print(f"[Scanner] Skipping inaccessible package/mount point '{os.path.join(cur_dir, item)}': {exc}")
                continue

    yield from _walk_level(root_dir, 1)

def run_scan():
    settings = get_settings()
    active_sim = get_active_sim(settings)
    sanitize_content_xml_files(sim_version=active_sim)
    airports, city_index, name_index = load_airport_database()
    if not airports:
        print("Airport database not found!")
        return []

    ratings = load_ratings()
    custom_prices = load_custom_prices()
    folder_size_cache = load_folder_size_cache()
    scan_paths_cfg = settings.get("scan_paths", [])
    flight_mode_cfg = settings.get("flight_mode", {})
    flight_mode_active = bool(flight_mode_cfg.get("active", False))
    flight_keep_icaos = set(k.upper() for k in flight_mode_cfg.get("icaos", []))

    resolved_conflicts = settings.get("resolved_conflicts", {})
    if not isinstance(resolved_conflicts, dict):
        resolved_conflicts = {}

    content_xml_status = {}
    content_xml_packages = []
    disabled_in_xml = set()
    pkg_names_scanned = set()
    seen_xml_pkg_entries = {}
    for content_xml_path in get_content_xml_paths(sim_version=active_sim):
        if not os.path.exists(content_xml_path):
            continue
        try:
            import xml.etree.ElementTree as ET
            is_2020_xml = is_content_xml_2020(content_xml_path)
            with open(content_xml_path, 'r', encoding='utf-8-sig', errors='ignore') as xf:
                tree_root = ET.fromstring(xf.read())
            for p in tree_root.findall('Package'):
                pkg_name = p.get('name', '')
                if not pkg_name:
                    continue
                clean_pkg = pkg_name.lower()
                pkg_names_scanned.add(clean_pkg)
                act = p.get('active')
                act_l = str(act or '').strip().lower()
                clean_folder = pkg_name[:-9] if pkg_name.lower().endswith('.disabled') else pkg_name
                clean_lower = clean_folder.lower()
                folder_norm = RE_CLEAN_PREFIX.sub('', clean_lower)
                is_active = is_content_xml_package_active(p, is_2020=is_2020_xml)

                if not is_active:
                    disabled_in_xml.add(clean_lower)
                    disabled_in_xml.add(folder_norm)
                    content_xml_status[clean_lower] = False
                    content_xml_status[folder_norm] = False
                else:
                    if clean_lower not in disabled_in_xml:
                        content_xml_status[clean_lower] = True
                    if folder_norm not in disabled_in_xml:
                        content_xml_status[folder_norm] = True

                if act_l == 'systemdisabled':
                    continue
                seen_xml_pkg_entries[clean_lower] = (pkg_name, clean_folder, clean_lower in disabled_in_xml or folder_norm in disabled_in_xml)
        except Exception:
            pass
    content_xml_packages = list(seen_xml_pkg_entries.values())

    all_packages = []
    seen_pkg_realpaths = set()

    for cfg in scan_paths_cfg:
        if not cfg.get('enabled', True):
            continue
        dp = cfg.get('path', '')
        if not dp or not os.path.exists(dp):
            continue

        category_label = cfg.get('name', os.path.basename(dp))
        target_dirs = []
        for store_sub in ('OneStore', 'Steam'):
            sub_p = os.path.join(dp, store_sub)
            if os.path.isdir(sub_p):
                target_dirs.append(sub_p)
        target_dirs.append(dp)

        for td in target_dirs:
            for item, ipath in _iter_package_dirs(td, max_depth=4):
                try:
                    norm_ip = os.path.normcase(os.path.abspath(ipath))
                    if norm_ip in seen_pkg_realpaths:
                        continue
                    seen_pkg_realpaths.add(norm_ip)
                    clean_folder = item[:-9] if item.lower().endswith('.disabled') else item
                    clean_f_low = clean_folder.lower()
                    clean_f_norm = RE_CLEAN_PREFIX.sub('', clean_f_low)
                    xml_active = content_xml_status.get(clean_f_low, content_xml_status.get(clean_f_norm, True))
                    is_disabled = item.lower().endswith('.disabled') or os.path.exists(os.path.join(ipath, 'manifest.json.disabled')) or not xml_active
                    all_packages.append((category_label, item, ipath, is_disabled))
                except OSError as exc:
                    print(f"[Scanner] Skipping inaccessible package/mount point '{ipath}': {exc}")
                    continue

    # Dynamic discovery of StreamedPackages & Official packages listed in Content.xml (STRICTLY MSFS 2024 ONLY)
    def _normalize_streamed_pkg(f_name):
        c = f_name[:-9] if f_name.lower().endswith('.disabled') else f_name
        n = RE_CLEAN_PREFIX.sub('', c.lower())
        n = re.sub(r'-(airport|scenery|pack|project)-', '-', n)
        n = re.sub(r'-(munich|istanbul|london|paris|frankfurt|berlin|tokyo|chicago|newyork|barcelona|madrid|rome)-', '-', n)
        return n

    if active_sim == "2024":
        existing_norms = {_normalize_streamed_pkg(f) for _, f, _, _ in all_packages}
        for pkg_name, clean_f, is_dis in content_xml_packages:
            p_lower = pkg_name.lower()
            # Ignore uninstalled 3rd-party community packages and user backup copies left over in Content.xml
            if 'community' in p_lower or package_fs.is_copy_or_backup_name(p_lower):
                continue
            # In MSFS 2024, genuine StreamedPackages (both Official Asobo/MS and Marketplace 3rd-party sceneries) are prefixed with fs20-/fs24-/asobo-/microsoft- in Content.xml
            if not p_lower.startswith(('fs20-', 'fs24-', 'asobo-', 'microsoft-')):
                continue
            fn_norm = _normalize_streamed_pkg(clean_f)
            if fn_norm not in existing_norms:
                all_packages.append(("MSFS 2024 - StreamedPackages", clean_f, "", is_dis))
                existing_norms.add(fn_norm)

    detected_map = {}

    def get_source_priority(cat_name):
        c_lower = cat_name.lower()
        if 'community' in c_lower:
            return 5
        if 'official' in c_lower:
            return 4
        if 'streamed' in c_lower:
            return 1
        return 2

    for cat, folder_name, full_path, is_disabled_pkg in all_packages:
        clean_folder = folder_name[:-9] if folder_name.lower().endswith('.disabled') else folder_name
        fn_lower = clean_folder.lower()
        fn_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', fn_lower)

        is_disabled = is_disabled_pkg
        
        is_explicit_airport_folder = (
            any(w in fn_lower for w in ['-airport-', '_airport_', 'airport-', '-airfield-', '-aerodrome-', '-heliport-'])
            and not any(lib_w in fn_lower for lib_w in ['modellib', 'model-lib', 'model_lib', 'commonlibrary', 'genericairports', 'generic-airports', 'projectairports', 'travelbook', 'landingchallenge', 'landing-challenge'])
            and not fn_lower.endswith(('-models', '_models', '-library', '_library'))
        )
        is_tai_models_pkg = ('tai-models' in fn_lower or 'tai_models' in fn_lower or 'taimodels' in fn_lower)
        if not is_explicit_airport_folder and (
            any(k in fn_lower for k in NON_AIRPORT_KEYWORDS)
            or fn_lower.endswith(('-library', '_library', '-assetpack', '_assetpack', '-asset-pack', '-models', '_models'))
            or (
                not is_tai_models_pkg
                and bool(re.search(r'(?:^|[-_\d])(models|modellib|model-lib|model_lib|library|libraries|assetpack|asset-pack|assets|objectlib|objects-lib)(?:$|[-_\d])', fn_lower))
            )
            or '-livery-' in fn_lower
            or '-aircraft-' in fn_lower
        ):
            continue
            
        found_ap_list = []
        manifest_ctype = ""
        manifest_title = ""
        manifest_data = None
        
        inspect_path = full_path
        try:
            if full_path and not os.path.isdir(full_path):
                continue
        except OSError as exc:
            print(f"[Scanner] Skipping inaccessible package '{full_path}': {exc}")
            continue

        mpath = os.path.join(inspect_path, 'manifest.json')
        if not os.path.exists(mpath):
            mpath = os.path.join(inspect_path, 'manifest.json.disabled')

        pkg_order_hint = ""
        if os.path.exists(mpath):
            m_loaded = _load_json_safe(mpath)
            if isinstance(m_loaded, dict):
                manifest_data = m_loaded
                manifest_ctype = str(manifest_data.get('content_type', '') or '').strip().upper()
                manifest_title = str(manifest_data.get('title', '') or '')
                pkg_order_hint = str(manifest_data.get('package_order_hint', '') or '').lower()
                
        has_scenery_dir = (
            os.path.isdir(os.path.join(inspect_path, 'scenery')) 
            or os.path.isdir(os.path.join(inspect_path, 'Scenery'))
            or os.path.isdir(os.path.join(inspect_path, 'scenery.disabled'))
            or os.path.isdir(os.path.join(inspect_path, 'Scenery.disabled'))
        )

        # Pre-read layout.json once (UTF-8 BOM safe) for both structural checks and BGL ICAO discovery
        layout_data_cached = None
        if inspect_path:
            lpath_pre = os.path.join(inspect_path, 'layout.json')
            if not os.path.exists(lpath_pre):
                lpath_pre = os.path.join(inspect_path, 'layout.json.disabled')
            if os.path.exists(lpath_pre):
                ld_pre = _load_json_safe(lpath_pre)
                if isinstance(ld_pre, dict):
                    layout_data_cached = ld_pre

        has_layout_bgl = False
        if layout_data_cached is not None:
            has_layout_bgl = any(
                str(c.get('path', '')).lower().endswith(('.bgl', '.bgl.disabled'))
                for c in layout_data_cached.get('content', [])
                if isinstance(c, dict)
            )

        # ABSOLUTE IMMUNITY: Non-scenery packages (Aircraft, Liveries, Tools, Avionics, Core)
        # must NEVER be registered or treated as airports, regardless of folder name or title tokens.
        if manifest_ctype in ['AIRCRAFT', 'LIVERY', 'TOOL', 'INSTRUMENT', 'CORE', 'LIBRARY', 'AVIONICS', 'MODEL', 'TEXTURE', 'UI'] or (manifest_ctype == 'MISC' and not has_scenery_dir and not has_layout_bgl):
            continue

        # Structural check: Packages containing aircraft, rotorcraft or boat SimObjects are strictly immune
        # EXCEPT genuine airport sceneries that ship static parked aircraft / coastal boats alongside compiled BGL scenery
        # (including legacy MSFS 2020 sceneries whose manifest.json has empty/MISC/CUSTOM content_type).
        has_simobjects_aircraft = (
            os.path.isdir(os.path.join(inspect_path, 'SimObjects', 'Airplanes'))
            or os.path.isdir(os.path.join(inspect_path, 'SimObjects', 'Rotorcraft'))
            or os.path.isdir(os.path.join(inspect_path, 'SimObjects', 'Airplanes.disabled'))
            or os.path.isdir(os.path.join(inspect_path, 'SimObjects', 'Rotorcraft.disabled'))
            or os.path.isdir(os.path.join(inspect_path, 'SimObjects', 'Boats'))
            or os.path.isdir(os.path.join(inspect_path, 'SimObjects', 'Boats.disabled'))
        )
        if has_simobjects_aircraft and not (
            (has_scenery_dir or has_layout_bgl)
            and manifest_ctype in ('SCENERY', '', 'MISC', 'CUSTOM', 'AIRPORT')
            and not any(k in fn_lower for k in ['-aircraft-', '-livery-', 'fsltl', 'aig-', 'justflight-traffic', 'gaist', 'seafront', 'vessels'])
        ):
            continue

        # Check if package is streamed, dynamically discovered from Content.xml, or packaged in .fsarchive containers
        is_streamed = 'streamed' in cat.lower() or 'streamed' in full_path.lower() or not full_path
        has_fsarchive = False
        if inspect_path and os.path.isdir(inspect_path):
            try:
                has_fsarchive = any(
                    f.lower().endswith(('.fsarchive', '.fsarchive.disabled'))
                    for f in os.listdir(inspect_path)
                    if os.path.isfile(os.path.join(inspect_path, f))
                )
                if not has_fsarchive:
                    for arch_sub in ('content', 'Content', 'scenery', 'Scenery', 'scenery.disabled'):
                        arch_dir = os.path.join(inspect_path, arch_sub)
                        if not os.path.isdir(arch_dir):
                            continue
                        for a_root, a_dirs, a_files in _walk_follow_symlinks(arch_dir):
                            if any(af.lower().endswith(('.fsarchive', '.fsarchive.disabled')) for af in a_files):
                                has_fsarchive = True
                                break
                            rel_a = os.path.relpath(a_root, arch_dir)
                            if rel_a != '.' and rel_a.count(os.sep) >= 2:
                                a_dirs.clear()
                        if has_fsarchive:
                            break
            except Exception:
                pass

        # A loose scenery package in Community MUST have a scenery directory or compiled scenery .bgl files
        if not is_streamed and not has_fsarchive:
            if not has_scenery_dir:
                has_bgl = has_layout_bgl
                if not has_bgl:
                    for root, dirs, files in _walk_follow_symlinks(inspect_path):
                        if any(fl.lower().endswith(('.bgl', '.bgl.disabled')) for fl in files):
                            has_bgl = True
                            break
                if not has_bgl:
                    continue

        # Structural check on layout.json: pure 3D model / asset library packages (containing only modellib/objectlib BGLs and no airport/scene BGLs) must be excluded
        if inspect_path and not is_streamed and not has_fsarchive and layout_data_cached is not None:
            try:
                bgl_entries = [
                    str(c.get('path', '')).lower().replace('\\', '/')
                    for c in layout_data_cached.get('content', [])
                    if isinstance(c, dict) and str(c.get('path', '')).lower().endswith(('.bgl', '.bgl.disabled'))
                ]
                if bgl_entries:
                    def _is_pure_modellib_bgl(p):
                        bname = p.rsplit('/', 1)[-1]
                        return (
                            any(tag in bname for tag in ('modellib', 'model_lib', 'model-lib', 'objectlib', 'object_lib', 'object-lib', 'assetlib', 'asset_lib', 'asset-lib', 'assetpack'))
                            or bool(re.search(r'(?:^|/)models[a-z0-9_-]*/', p))
                        )
                    if all(_is_pure_modellib_bgl(p) for p in bgl_entries):
                        continue
            except Exception as _sx_err:
                sx_log.swallowed("scanner.run_scan", _sx_err)

        tokens = re.split(r'[-_ ]+', fn_lower)
        # Never match ICAO on tokens that indicate aircraft models or liveries (e.g. fnxa320 -> FNXA)
        safe_tokens = [
            t for t in tokens
            if not any(k in t.lower() for k in [
                'fnx', 'fenix', 'a320', 'a319', 'a321', 'a350', 'a220', 'b737', 'b747',
                'b777', 'b787', 'crj', 'pmdg', 'fslabs', 'fleet', 'livery', 'liveries'
            ])
        ]
        has_explicit_icao = any(len(t) == 4 and t.isalpha() and t.upper() in airports and t.lower() not in EXCLUDE_WORDS for t in safe_tokens)

        if not has_explicit_icao:
            for t in safe_tokens:
                m = re.match(r'^([a-zA-Z]{4})(?:light|fix|lighting|night|scene|patch|jetway|taxiway|rwy|runway|\d)', t)
                if m and m.group(1).upper() in airports and m.group(1).lower() not in EXCLUDE_WORDS:
                    has_explicit_icao = True
                    break

        if not has_explicit_icao and manifest_title:
            m_tokens = re.findall(r'(?:^|[-_ \d])([A-Za-z]{4})(?=$|[-_ \d])', manifest_title)
            if any(tok.upper() in airports and tok.lower() not in EXCLUDE_WORDS for tok in m_tokens):
                has_explicit_icao = True

        # Filter out generic global asset libraries that have no ICAO code in folder name
        if any(k in fn_lower for k in ['assetpack', 'vegetation-library', 'windy-things', 'palm_trees_library', 'fly-in-library', 'libraryv14', 'object-library', 'objects-library']):
            if not has_explicit_icao:
                continue
        
        # Check if this package is a fix/patch or a model library/interior/mesh addon rather than a main scenery
        m_title_lower = manifest_title.lower() if manifest_title else ""

        # Strict exclusion for non-airport scenery packs (City packs, Sightseeing, Landmarks, POI, Night Lighting, Mesh, Vessels, Obstacles)
        has_explicit_airport_word = any(
            w in fn_lower or w in m_title_lower
            for w in ['airport', 'airports', 'airfield', 'aerodrome', 'aerodromo', 'aeroport', 'flughafen', 'flugplatz', 'heliport', 'airbase']
        )
        if not has_explicit_airport_word:
            if any(
                kw in fn_lower or kw in m_title_lower
                for kw in [
                    'sightseeing', 'city times', 'city wow', 'modern cities', 'city pack', 'city update',
                    'city landmarks', 'landmarks', 'landmark', 'point of interest', 'points of interest',
                    'photogrammetry', 'night lighting', 'night enhanced', 'night3d', 'terrain mesh', 'dem mesh',
                    'elevation mesh', 'vessels', 'powerlines', 'obstacles', 'bridges', 'harbor', 'harbour', 'marina', 'marinas', 'seaport', 'we love vfr'
                ]
            ):
                continue
            if ('samscene' in fn_lower or 'samscene' in m_title_lower or 'taburet' in fn_lower or 'taburet' in m_title_lower) and not has_explicit_icao:
                continue

        clean_hint = pkg_order_hint
        for hint_term in ['custom_airport_patch', 'bespoke_airport_patch', 'community_airport_patch', 'official_airport_patch', 'airport_patch', 'custom_airport', 'bespoke_airport', 'community_airport']:
            clean_hint = clean_hint.replace(hint_term, '')

        is_official_asobo_base = (
            fn_lower.startswith(('asobo-airport-', 'microsoft-airport-', 'fs20-asobo-airport-', 'fs20-microsoft-airport-', 'fs24-asobo-airport-', 'fs24-microsoft-airport-'))
            or 'asobo-airport-' in fn_lower
            or 'microsoft-airport-' in fn_lower
        )

        is_fix_patch = (
            not is_official_asobo_base
            and fn_lower not in MAIN_SCENERY_EXCEPTIONS
            and (
                any(re.search(rf'\b{re.escape(k)}\b', fn_lower) for k in FIX_PATCH_KEYWORDS)
                or any(fn_lower.endswith(f"_{k}") or fn_lower.endswith(f"-{k}") for k in FIX_PATCH_KEYWORDS)
                or any(k in clean_hint for k in ['patch', 'fix', 'enhancement', 'correction', 'overlay'])
                or any(k in m_title_lower for k in ['fix', 'patch', 'enhancement', 'flatten', 'correction', 'overlay'])
            )
        )
        is_addon_package = (not is_official_asobo_base and fn_lower not in MAIN_SCENERY_EXCEPTIONS) and (is_fix_patch or any(k in fn_lower for k in ADDON_LIBRARY_KEYWORDS))

        bundle_icaos = SPECIAL_BUNDLE_MAP.get(fn_lower) or SPECIAL_BUNDLE_MAP.get(fn_norm)
        if bundle_icaos:
            for icao in bundle_icaos:
                if icao in airports:
                    found_ap_list.append((airports[icao], f"Special Bundle Map ({icao})"))

        def _resolve_ap_entry(code_u):
            ap_obj = airports[code_u]
            if len(code_u) == 4 and code_u.isalpha() and ap_obj.get('ident') != code_u:
                return {**ap_obj, 'ident': code_u}
            return ap_obj

        # Explicit "-airport-<code>" pattern matching (supports 3 to 6 char alphanumeric airport codes like N15, KEB, WX53, JP0052)
        explicit_airport_code_token = None
        m_ap_code = re.search(r'(?:^|[-_])airport[-_]([a-z0-9]{3,6})(?:[-_](.+))?$', fn_lower)
        if m_ap_code:
            cand_ap_code = m_ap_code.group(1).upper()
            cand_tail = (m_ap_code.group(2) or '').replace('-', ' ').replace('_', ' ').strip().title()
            if cand_ap_code.lower() not in EXCLUDE_WORDS and cand_ap_code.lower() not in VENDOR_MAP and cand_ap_code.lower() not in ('generic', 'glider', 'common', 'base', 'services'):
                explicit_airport_code_token = cand_ap_code
                if not found_ap_list:
                    if cand_ap_code in airports:
                        found_ap_list.append((_resolve_ap_entry(cand_ap_code), f"Folder ICAO ({cand_ap_code})"))
                    elif any(ch.isdigit() for ch in cand_ap_code) or len(cand_ap_code) == 4:
                        synth_name = manifest_title or (f"{cand_tail} Airport" if cand_tail else f"{cand_ap_code} Airport")
                        synth_ap = {
                            'ident': cand_ap_code,
                            'name': synth_name,
                            'city': cand_tail or cand_ap_code,
                            'country': '',
                            'lat': 0.0,
                            'lon': 0.0,
                            'elevation': 0,
                            'type': 'small_airport',
                            'iata': ''
                        }
                        airports[cand_ap_code] = synth_ap
                        found_ap_list.append((synth_ap, f"Folder ICAO ({cand_ap_code})"))

        # Primary token matching on folder name
        if not found_ap_list:
            for t in safe_tokens:
                t_upper = t.upper()
                if len(t_upper) == 4 and t_upper in airports and t.lower() not in EXCLUDE_WORDS:
                    found_ap_list.append((_resolve_ap_entry(t_upper), f"Folder ICAO ({t_upper})"))
                    break

        # Folder prefix matching (e.g. lirflightfix20 -> LIRF)
        if not found_ap_list:
            for t in safe_tokens:
                m = re.match(r'^([a-zA-Z]{4})(?:light|fix|lighting|night|scene|patch|jetway|taxiway|rwy|runway|\d)', t)
                if m:
                    cand = m.group(1).upper()
                    if (
                        cand in airports
                        and cand.lower() not in EXCLUDE_WORDS
                        and not any(k in t.lower() for k in ['fnx', 'fenix', 'a320', 'a319', 'a321', 'a350', 'a220', 'b737', 'b738', 'fleet', 'livery'])
                        and not any(k in cand.lower() for k in ['fnx', 'fen'])
                    ):
                        found_ap_list.append((_resolve_ap_entry(cand), f"Folder Prefix ICAO ({cand})"))
                        break

        # Manifest Title explicit ICAO matching
        if not found_ap_list and manifest_title:
            m_tokens = re.findall(r'(?:^|[-_ \d])([A-Za-z]{4})(?=$|[-_ \d])', manifest_title)
            for tok in m_tokens:
                tok_u = tok.upper()
                if tok_u in airports and tok.lower() not in EXCLUDE_WORDS:
                    found_ap_list.append((_resolve_ap_entry(tok_u), f"Manifest Title ({tok_u})"))
                    break

        # Layout BGL path matching (only inspect actual compiled .bgl files; UTF-8 BOM safe)
        is_bundle_candidate = any(k in fn_lower for k in ['vfr', 'airports', 'pack', 'bundle', 'francevfr', 'fvfr'])
        if not found_ap_list or is_bundle_candidate:
            ldata = layout_data_cached
            if ldata is None and full_path:
                lpath = os.path.join(full_path, 'layout.json')
                if not os.path.exists(lpath):
                    lpath = os.path.join(full_path, 'layout.json.disabled')
                if os.path.exists(lpath):
                    ldata = _load_json_safe(lpath)
            if isinstance(ldata, dict):
                try:
                    entries = ldata.get('content', [])
                    bgl_entries = [
                        str(c.get('path', ''))
                        for c in entries
                        if isinstance(c, dict) and str(c.get('path', '')).lower().endswith(('.bgl', '.bgl.disabled'))
                    ]
                    bgl_icaos = set()
                    for bpath in bgl_entries:
                        bpath_clean = bpath[:-9] if bpath.lower().endswith('.disabled') else bpath
                        bname_l = bpath_clean.replace('\\', '/').rsplit('/', 1)[-1].lower()
                        if any(lib_tag in bname_l for lib_tag in ('modellib', 'model_lib', 'model-lib', 'objectlib', 'object_lib', 'object-lib')):
                            continue
                        m = RE_BGL_ICAO.findall(bpath_clean)
                        bgl_icaos.update(m)
                        m_obj = re.findall(r'obj_([a-zA-Z]{4})\.bgl', bpath_clean, re.IGNORECASE)
                        bgl_icaos.update(m_obj)
                        m2 = RE_SCENERY_ICAO.findall(bpath_clean)
                        bgl_icaos.update(m2)
                    for tok in bgl_icaos:
                        tok_u = tok.upper()
                        if tok_u in airports and tok.lower() not in EXCLUDE_WORDS and tok.lower() not in VENDOR_MAP:
                            if not any(ap_item[0]['ident'] == tok_u for ap_item in found_ap_list):
                                found_ap_list.append((_resolve_ap_entry(tok_u), f"Layout BGL ({tok_u})"))
                except Exception as _sx_err:
                    sx_log.swallowed("scanner.run_scan", _sx_err)

            # Physical directory scan fallback for multi-airport packs or packages without valid layout.json match
            if (is_bundle_candidate or not found_ap_list) and full_path and os.path.isdir(full_path):
                try:
                    disk_bgl_icaos = set()
                    for root, dirs, files in _walk_follow_symlinks(full_path):
                        dirs[:] = [d for d in dirs if d.lower() not in ('texture', 'textures', 'materiallibs', 'sound', 'modellib', 'html_ui', 'model', 'effects', 'weather', 'visualeffects', 'ai')]
                        for f in files:
                            f_l = f.lower()
                            if f_l.endswith('.bgl') or f_l.endswith('.bgl.disabled'):
                                if any(lib_tag in f_l for lib_tag in ('modellib', 'model_lib', 'model-lib', 'objectlib', 'object_lib', 'object-lib')):
                                    continue
                                f_clean = f_l[:-9] if f_l.endswith('.disabled') else f_l
                                if is_bundle_candidate:
                                    m_d = re.findall(r'(?:^|[/\-_]|obj_)([a-zA-Z]{4})(?:[-_.].*)?\.bgl', f_clean)
                                else:
                                    m_d = RE_BGL_ICAO.findall(f_clean)
                                disk_bgl_icaos.update(m_d)
                    for tok in disk_bgl_icaos:
                        tok_u = tok.upper()
                        if tok_u in airports and tok.lower() not in EXCLUDE_WORDS and tok.lower() not in VENDOR_MAP:
                            if not any(ap_item[0]['ident'] == tok_u for ap_item in found_ap_list):
                                found_ap_list.append((_resolve_ap_entry(tok_u), f"Disk BGL Scan ({tok_u})"))
                except Exception:
                    pass

        # City / Name Fallback Matching (strictly guarded: only for genuine airport packages, never city/POI/scenery packs)
        if not found_ap_list and not explicit_airport_code_token:
            has_non_airport_token = any(
                bad_tok in tokens
                for bad_tok in [
                    'scenery', 'sightseeing', 'city', 'cities', 'landmark', 'landmarks', 'poi', 'pois',
                    'bridge', 'bridges', 'harbor', 'harbour', 'marina', 'vessel', 'vessels', 'ship', 'ships',
                    'boat', 'boats', 'night', 'lighting', 'mesh', 'dem', 'terrain', 'photogrammetry', 'pgg',
                    'aerial', 'ortho', 'tree', 'trees', 'season', 'seasons', 'biome', 'biomes', 'obstacle',
                    'obstacles', 'powerline', 'powerlines', 'windfarm', 'solar', 'mission', 'missions',
                    'freeflight', 'helipad', 'worldwide', 'monument', 'discovery', 'bushtrip', 'challenge', 'activity'
                ]
            )
            is_known_airport_studio = (
                _matches_commercial_vendor(fn_lower)
                or any(
                    v in fn_lower
                    for v in [
                        'aerosoft', 'flytampa', 'lvfr', 'latinvfr', 'inibuilds', 'flightbeam', 'fsdreamteam',
                        'mkstudios', 'pyreegue', 'uk2000', 'justsim', 'drzewieckidesign', 'fsimstudios',
                        'francevfr', 'pilotplus', 'jetstream', 'redwing', 'tailstrike', 'amsim', 'bmworld',
                        'wfscenery', 'pacsim', 'imaginesim', 'taxi2gate', 'fsdg', 'digitaldesign', 'orbx',
                        'gaya', 'simwings', 'taimodels', 'nza', 'scenerytr', 'slh', 'fly2high', 'tropicalsim',
                        'feelthere', 'verticalsim', 'boundless', 'shortfinal', 'burningblue'
                    ]
                )
            )
            if not has_non_airport_token and (has_explicit_airport_word or 'airport' in pkg_order_hint or is_known_airport_studio):
                # 1. Multi-word phrase match (handles 2-word cities/names such as "Marsa Alam" -> HEMA)
                non_vendor_tokens = [
                    t.strip() for t in tokens
                    if t.strip() and t.strip() not in VENDOR_MAP and t.strip() not in EXCLUDE_WORDS
                    and t.strip() not in ('fs20', 'fs24', 'msfs', 'msfs2020', 'msfs2024', 'airport', 'airports', 'pack', 'edition', 'vfr', 'hd', 'sd', 'v1', 'v2', 'v3')
                ]
                for span_len in (3, 2):
                    if found_ap_list or len(non_vendor_tokens) < span_len:
                        break
                    for i_tok in range(len(non_vendor_tokens) - span_len + 1):
                        phrase = ' '.join(non_vendor_tokens[i_tok:i_tok + span_len])
                        if phrase in city_index:
                            candidates = city_index[phrase]
                            major = [c for c in candidates if c.get('type') in ['large_airport', 'medium_airport']]
                            chosen = major[0] if major else candidates[0]
                            found_ap_list.append((chosen, f"City Match ('{phrase}' -> {chosen['ident']})"))
                            break
                        elif phrase in name_index:
                            candidates = name_index[phrase]
                            major = [c for c in candidates if c.get('type') in ['large_airport', 'medium_airport']]
                            chosen = major[0] if major else candidates[0]
                            found_ap_list.append((chosen, f"Name Match ('{phrase}' -> {chosen['ident']})"))
                            break

                # 2. Single-token city / airport-name fallback (including slash-separated airport names like "Leipzig/Halle")
                if not found_ap_list:
                    for t in tokens:
                        t_clean = t.strip()
                        if t_clean in VENDOR_MAP or len(t_clean) <= 3 or t_clean in EXCLUDE_WORDS or t_clean in ['fs20', 'fs24', 'msfs', 'airport', 'airports', 'pack', 'edition', 'vfr', 'hd', 'sd']:
                            continue
                        if t_clean in city_index:
                            candidates = city_index[t_clean]
                            major = [c for c in candidates if c.get('type') in ['large_airport', 'medium_airport']]
                            chosen = major[0] if major else candidates[0]
                            found_ap_list.append((chosen, f"City Match ('{t_clean}' -> {chosen['ident']})"))
                            break
                        elif t_clean in name_index:
                            candidates = name_index[t_clean]
                            major = [c for c in candidates if c.get('type') in ['large_airport', 'medium_airport']]
                            chosen = major[0] if major else candidates[0]
                            found_ap_list.append((chosen, f"Name Match ('{t_clean}' -> {chosen['ident']})"))
                            break
                        elif len(t_clean) >= 5:
                            # Match leading/slash component of major airport names (e.g. 'leipzig' -> 'leipzig/halle' -> EDDP)
                            slash_cands = []
                            for n_key, n_list in name_index.items():
                                if '/' in n_key and t_clean in [part.strip() for part in n_key.split('/')]:
                                    slash_cands.extend(n_list)
                            if slash_cands:
                                major = [c for c in slash_cands if c.get('type') in ['large_airport', 'medium_airport']]
                                chosen = major[0] if major else slash_cands[0]
                                found_ap_list.append((chosen, f"Name Match ('{t_clean}' -> {chosen['ident']})"))
                                break

        seen_in_pkg = set()
        for found_ap, match_source in found_ap_list:
            icao = found_ap['ident']
            if icao in seen_in_pkg:
                continue
            seen_in_pkg.add(icao)

            vendor = get_clean_vendor(clean_folder, manifest_data, package_path=inspect_path)
            manifest_creator = extract_manifest_creator(manifest_data)
            pricing_type, is_payware = determine_pricing(
                cat, clean_folder, vendor, manifest_data,
                icao=icao, custom_prices=custom_prices, package_path=inspect_path
            )
            is_asobo_official = (pricing_type in ("Asobo", "Asobo / MS") or vendor == "Microsoft / Asobo")

            raw_type = found_ap.get('type', 'airport')
            if raw_type == 'large_airport':
                english_type = "International"
            elif raw_type == 'medium_airport':
                english_type = "Regional"
            elif raw_type in ['small_airport', 'closed']:
                english_type = "General Aviation"
            elif raw_type in ['heliport', 'seaplane_base']:
                english_type = "Heli / Water"
            else:
                english_type = "General Aviation"

            user_rating = ratings.get(icao, 0.0)

            # Price estimation
            price_eur, is_custom_price = get_estimated_price(
                icao, clean_folder, vendor, pricing_type, english_type, is_asobo_official, custom_prices
            )

            pkg_version = ""
            if manifest_data and isinstance(manifest_data, dict):
                raw_v = str(manifest_data.get('package_version', '')).strip()
                if raw_v:
                    pkg_version = f"v{raw_v}" if not raw_v.lower().startswith('v') else raw_v

            if 'streamed' in cat.lower():
                pkg_size_str = "Streamed"
            else:
                pkg_size_str = get_folder_size_formatted(inspect_path, folder_size_cache)

            # Check per-ICAO BGL disabled state inside active multi-airport packages
            # Strictly ignores optional feature BGLs (e.g. statics/VDGS/GSX/trees disabled by FSDG/Contrail/Orbx configurators)
            source_is_disabled = is_disabled
            if not source_is_disabled and full_path and os.path.exists(full_path):
                icao_l = icao.lower()
                is_multi_ap_pkg = len(found_ap_list) > 1
                has_active_icao_bgl = False
                has_disabled_core_icao_bgl = False
                has_any_active_core_bgl = False
                for root, dirs, files in _walk_follow_symlinks(full_path):
                    for f in files:
                        f_l = f.lower()
                        if not (f_l.endswith('.bgl') or f_l.endswith('.bgl.disabled')):
                            continue
                        is_opt = any(kw in f_l for kw in OPTIONAL_BGL_KEYWORDS)
                        if f_l.endswith('.bgl'):
                            if not is_opt:
                                has_any_active_core_bgl = True
                            if icao_l in f_l:
                                has_active_icao_bgl = True
                        elif f_l.endswith('.bgl.disabled'):
                            if icao_l in f_l and not is_opt:
                                has_disabled_core_icao_bgl = True
                if is_multi_ap_pkg:
                    if has_disabled_core_icao_bgl and not has_active_icao_bgl:
                        source_is_disabled = True
                else:
                    if has_disabled_core_icao_bgl and not has_active_icao_bgl and not has_any_active_core_bgl:
                        source_is_disabled = True

            user_cat_override = get_user_category_override(icao, custom_prices)

            new_source = {
                "folder_name": folder_name,
                "package_path": full_path,
                "source_folder": cat,
                "match_source": match_source,
                "vendor": vendor,
                "manifest_creator": manifest_creator,
                "pricing_type": pricing_type,
                "is_payware": is_payware,
                "is_asobo_official": is_asobo_official,
                "is_disabled": source_is_disabled,
                "is_addon": False if (is_asobo_official or is_official_asobo_base or (is_payware and not any(k in fn_lower for k in ADDON_LIBRARY_KEYWORDS))) else is_addon_package,
                "is_fix_patch": False if (is_asobo_official or is_official_asobo_base or is_payware) else (is_fix_patch or is_addon_package),
                "version": pkg_version,
                "size_str": pkg_size_str,
                "world_update_name": get_world_update_name(icao, folder_name)
            }

            if icao not in detected_map:
                detected_map[icao] = {
                    "icao": icao,
                    "name": found_ap.get('name', 'Airport'),
                    "city": found_ap.get('city', ''),
                    "country": found_ap.get('country', ''),
                    "lat": found_ap.get('lat', 0.0),
                    "lon": found_ap.get('lon', 0.0),
                    "elevation": found_ap.get('elevation', 0),
                    "elevation_ft": found_ap.get('elevation', 0),
                    "type": raw_type,
                    "english_type": english_type,
                    "iata": found_ap.get('iata', ''),
                    "package_name": folder_name,
                    "package_path": full_path,
                    "source_folder": cat,
                    "match_source": match_source,
                    "vendor": vendor,
                    "manifest_creator": manifest_creator,
                    "user_category_override": user_cat_override,
                    "pricing_type": pricing_type,
                    "is_payware": is_payware,
                    "is_asobo_official": is_asobo_official,
                    "version": pkg_version,
                    "size_str": pkg_size_str,
                    "rating": user_rating,
                    "price_eur": price_eur,
                    "is_custom_price": is_custom_price,
                    "all_sources": [new_source],
                    "has_conflict": False,
                    "conflict_count": 1
                }
            else:
                existing = detected_map[icao]
                def _canon_pkg_sig(src_obj):
                    fn_raw = str(src_obj.get('folder_name', '')).strip()
                    if fn_raw.lower().endswith('.disabled'):
                        fn_raw = fn_raw[:-9]
                    fn_raw = re.sub(r'[-_\s.(]+(copy|copie|backup|bak)(\b|\d*|\))*$', '', fn_raw, flags=re.IGNORECASE).strip()
                    fn_clean = RE_CLEAN_PREFIX.sub('', fn_raw.lower())
                    v_clean = str(src_obj.get('vendor', '')).strip().lower()
                    ver_clean = str(src_obj.get('version', '')).strip().lower()
                    return (fn_clean, v_clean, ver_clean)

                def _norm_real(p_str):
                    if not p_str:
                        return ""
                    try:
                        return os.path.normcase(os.path.realpath(p_str))
                    except Exception:
                        return os.path.normcase(os.path.abspath(p_str))

                norm_full = _norm_real(full_path)
                new_sig = _canon_pkg_sig(new_source)
                dup_idx = None
                for idx_s, s in enumerate(existing["all_sources"]):
                    s_real = _norm_real(s.get('package_path', ''))
                    if norm_full and s_real and norm_full == s_real:
                        dup_idx = idx_s
                        break
                    if s.get('is_asobo_official') and new_source.get('is_asobo_official'):
                        dup_idx = idx_s
                        break
                    if _canon_pkg_sig(s) == new_sig and new_sig[0]:
                        dup_idx = idx_s
                        break

                if dup_idx is None:
                    existing["all_sources"].append(new_source)
                else:
                    old_s = existing["all_sources"][dup_idx]
                    # Prefer active over disabled, and primary Community over secondary/backup folders
                    old_active = not old_s.get('is_disabled', False)
                    new_active = not new_source.get('is_disabled', False)
                    old_prio = get_source_priority(old_s.get('source_folder', '')) + (1 if old_s.get('source_folder', '').endswith('Community') else 0)
                    new_prio = get_source_priority(new_source.get('source_folder', '')) + (1 if new_source.get('source_folder', '').endswith('Community') else 0)
                    if (new_active and not old_active) or (new_active == old_active and new_prio > old_prio):
                        existing["all_sources"][dup_idx] = new_source

                p_existing = get_source_priority(existing["source_folder"])
                p_new = get_source_priority(cat)

                if p_new > p_existing or (not existing["is_asobo_official"] and is_asobo_official):
                    existing["package_name"] = folder_name
                    existing["package_path"] = full_path
                    existing["source_folder"] = cat
                    existing["match_source"] = match_source
                    existing["vendor"] = vendor
                    existing["pricing_type"] = pricing_type
                    existing["is_payware"] = is_payware
                    existing["version"] = pkg_version
                    existing["size_str"] = pkg_size_str
                    if is_asobo_official:
                        existing["is_asobo_official"] = True

    # Dynamic discovery of future World Updates & City Updates from packages & Content.xml
    # STRICTLY MSFS 2024 ONLY (MSFS 2020 has no StreamedPackages; its Official airports are physical folders on disk in Official\OneStore or Official\Steam)
    if active_sim == "2024":
        dynamic_asobo_set = set(ASOBO_STANDARD_ICAOS)
        msfs_edition = settings.get("msfs_edition", "Standard")
        if msfs_edition in ["Deluxe", "Premium Deluxe"]:
            dynamic_asobo_set.update(ASOBO_DELUXE_ICAOS)
        if msfs_edition == "Premium Deluxe":
            dynamic_asobo_set.update(ASOBO_PREMIUM_DELUXE_ICAOS)

        # Scan package names from Content.xml and physical/streamed folders for new official airports
        for _, f_item, _, _ in all_packages:
            pkg_names_scanned.add(f_item.lower())

        for p_name in pkg_names_scanned:
            if any(k in p_name for k in ['asobo-airport-', 'microsoft-airport-', 'worldupdate', 'cityupdate']):
                tokens = RE_SPLIT_SEPARATORS.split(p_name)
                for t in tokens:
                    t_u = t.upper()
                    if len(t_u) == 4 and t_u in airports and t_u not in dynamic_asobo_set:
                        if t.lower() not in ['fs20', 'fs24', 'vfra', 'pack', 'aero', 'vfr', 'mesh', 'tree', 'data', 'area', 'zone', 'city']:
                            dynamic_asobo_set.add(t_u)

        for h_icao in dynamic_asobo_set:
            h_u = h_icao.upper()
            if h_u in airports:
                rc_entry = resolved_conflicts.get(h_u)
                rc_disables_asobo = False
                if isinstance(rc_entry, dict) and rc_entry.get("chosen"):
                    c_low = str(rc_entry.get("chosen", "")).lower()
                    if c_low and "asobo" not in c_low and "microsoft" not in c_low:
                        rc_disables_asobo = True

                is_asobo_dis = rc_disables_asobo or any(
                    d == f"fs24-asobo-airport-{h_icao.lower()}" 
                    or d == f"asobo-airport-{h_icao.lower()}" 
                    or d == f"microsoft-airport-{h_icao.lower()}"
                    or h_icao.lower() in re.split(r'[-_ ]+', d)
                    for d in disabled_in_xml
                )
                asobo_src = {
                    "folder_name": f"fs24-asobo-airport-{h_icao.lower()}",
                    "package_path": "",
                    "source_folder": "MSFS 2024 - StreamedPackages",
                    "match_source": "Default Asobo Handcrafted",
                    "vendor": "Microsoft / Asobo",
                    "pricing_type": "Asobo",
                    "is_payware": False,
                    "is_asobo_official": True,
                    "is_disabled": is_asobo_dis,
                    "is_addon": False,
                    "is_fix_patch": False,
                    "version": "",
                    "size_str": "Streamed",
                    "world_update_name": get_world_update_name(h_u, f"fs24-asobo-airport-{h_icao.lower()}")
                }
                if h_u not in detected_map:
                    ap_info = airports[h_u]
                    raw_type = ap_info.get('type', 'airport')
                    if raw_type == 'large_airport':
                        english_type = "International"
                    elif raw_type == 'medium_airport':
                        english_type = "Regional"
                    elif raw_type in ['small_airport', 'closed']:
                        english_type = "General Aviation"
                    elif raw_type in ['heliport', 'seaplane_base']:
                        english_type = "Heli / Water"
                    else:
                        english_type = "General Aviation"

                    user_rating = ratings.get(h_u, 0.0)
                    price_eur, is_custom_price = get_estimated_price(
                        h_u, f"fs24-asobo-airport-{h_icao.lower()}", "Microsoft / Asobo", "Asobo", english_type, True, custom_prices
                    )
                    detected_map[h_u] = {
                        "icao": h_u,
                        "name": ap_info.get('name', 'Unknown Airport'),
                        "city": ap_info.get('city') or ap_info.get('municipality', ''),
                        "country": ap_info.get('country') or ap_info.get('iso_country', ''),
                        "lat": float(ap_info.get('lat') if ap_info.get('lat') is not None else ap_info.get('latitude_deg', 0.0)),
                        "lon": float(ap_info.get('lon') if ap_info.get('lon') is not None else ap_info.get('longitude_deg', 0.0)),
                        "type": ap_info.get('type', 'airport'),
                        "english_type": english_type,
                        "elevation": int(float(ap_info.get('elevation') if ap_info.get('elevation') is not None else ap_info.get('elevation_ft', 0))) if (ap_info.get('elevation') is not None or ap_info.get('elevation_ft') is not None) else None,
                        "elevation_ft": int(float(ap_info.get('elevation') if ap_info.get('elevation') is not None else ap_info.get('elevation_ft', 0))) if (ap_info.get('elevation') is not None or ap_info.get('elevation_ft') is not None) else None,
                        "iata": ap_info.get('iata', ''),
                        "has_custom_scenery": True,
                        "package_name": f"fs24-asobo-airport-{h_icao.lower()}",
                        "package_path": "",
                        "source_folder": "MSFS 2024 - StreamedPackages",
                        "match_source": "Default Asobo Handcrafted",
                        "vendor": "Microsoft / Asobo",
                        "pricing_type": "Asobo",
                        "is_payware": False,
                        "is_asobo_official": True,
                        "is_disabled": is_asobo_dis,
                        "is_addon": False,
                        "is_fix_patch": False,
                        "rating": user_rating,
                        "price_eur": price_eur,
                        "is_custom_price": is_custom_price,
                        "version": "",
                        "size_str": "Streamed",
                        "world_update_name": get_world_update_name(h_u, f"fs24-asobo-airport-{h_icao.lower()}"),
                        "all_sources": [asobo_src]
                    }
                else:
                    existing = detected_map[h_u]
                    if not any(s.get('is_asobo_official') or s.get('pricing_type') == 'Asobo' or 'asobo-airport-' in s.get('folder_name', '').lower() for s in existing["all_sources"]):
                        existing["all_sources"].append(asobo_src)

    # Process each detected airport and resolve primary package & classification
    for icao, item in detected_map.items():
        # Deduplicate virtual StreamedPackages sources that already exist as physical folders on disk
        if len(item['all_sources']) > 1:
            unique_srcs = []
            seen_norms = set()
            seen_paths = set()
            sorted_srcs = sorted(
                item['all_sources'], 
                key=lambda s: (0 if s.get('package_path') else 1, 0 if 'streamed' not in s.get('source_folder', '').lower() else 1)
            )
            for s in sorted_srcs:
                fn = s.get('folder_name', '')
                fn_norm = _normalize_streamed_pkg(fn)
                pkg_p = s.get('package_path', '')
                if pkg_p:
                    norm_p = os.path.normcase(os.path.abspath(pkg_p))
                    if norm_p not in seen_paths:
                        seen_paths.add(norm_p)
                        seen_norms.add(fn_norm)
                        unique_srcs.append(s)
                else:
                    if fn_norm not in seen_norms:
                        seen_norms.add(fn_norm)
                        unique_srcs.append(s)
            item['all_sources'] = unique_srcs

        # 0. Apply user's persisted conflict resolution choice from settings.json (if no new unknown primary scenery was added)
        rc_cfg = resolved_conflicts.get(icao.upper())
        if isinstance(rc_cfg, dict) and rc_cfg.get("chosen"):
            primary_srcs = [s for s in item['all_sources'] if not s.get('is_addon') and not s.get('is_fix_patch') and not s.get('is_default')]
            if len(primary_srcs) > 1:
                rc_chosen = str(rc_cfg.get("chosen", "")).strip().lower()
                rc_chosen_norm = str(rc_cfg.get("chosen_norm") or RE_CLEAN_PREFIX.sub('', rc_chosen)).strip().lower()
                rc_sources = {str(x).strip().lower() for x in rc_cfg.get("sources", []) if x}
                non_asobo_norms = [
                    RE_CLEAN_PREFIX.sub('', (s.get('folder_name', '')[:-9] if s.get('folder_name', '').lower().endswith('.disabled') else s.get('folder_name', '')).lower())
                    for s in primary_srcs if not s.get('is_asobo_official')
                ]
                no_new_3p = (not rc_sources) or all(n in rc_sources for n in non_asobo_norms)
                if no_new_3p:
                    if rc_chosen == 'default':
                        for s in primary_srcs:
                            s['is_disabled'] = True
                    else:
                        matched_chosen = None
                        for s in primary_srcs:
                            fn_c = s.get('folder_name', '')
                            fn_c = fn_c[:-9] if fn_c.lower().endswith('.disabled') else fn_c
                            fn_c_low = fn_c.lower()
                            fn_c_norm = RE_CLEAN_PREFIX.sub('', fn_c_low)
                            if (
                                fn_c_low == rc_chosen
                                or fn_c_norm == rc_chosen_norm
                                or (s.get('is_asobo_official') and ('asobo' in rc_chosen or 'microsoft' in rc_chosen))
                            ):
                                matched_chosen = s
                                break
                        if matched_chosen is not None:
                            for s in primary_srcs:
                                s['is_disabled'] = (s is not matched_chosen)

        # 1. Determine if this airport has an Official Asobo/Microsoft base scenery in ANY source (including StreamedPackages)
        has_asobo = (icao in ['LFPB', 'LFPG']) or any(
            s.get('is_asobo_official') 
            or s.get('pricing_type') == 'Asobo' 
            or s.get('vendor') == 'Microsoft / Asobo'
            or s.get('folder_name', '').lower().startswith(('asobo-', 'microsoft-', 'fs20-asobo-', 'fs20-microsoft-', 'fs24-asobo-', 'fs24-microsoft-'))
            for s in item['all_sources']
        )
        
        # 2. Determine if this airport has an active Payware package
        active_payware = any(
            s.get('is_payware') and not s.get('is_disabled') and not s.get('is_fix_patch') and not s.get('is_addon')
            for s in item['all_sources']
        )

        # 3. Determine if this airport has an active Official Asobo/Microsoft package
        active_asobo = any(
            (s.get('is_asobo_official') 
             or s.get('pricing_type') == 'Asobo' 
             or s.get('vendor') == 'Microsoft / Asobo'
             or s.get('folder_name', '').lower().startswith(('asobo-', 'microsoft-', 'fs20-asobo-', 'fs20-microsoft-', 'fs24-asobo-', 'fs24-microsoft-')))
            and not s.get('is_disabled') and not s.get('is_fix_patch') and not s.get('is_addon')
            for s in item['all_sources']
        )

        if item['all_sources']:
            def get_package_score(s):
                score = 0 if s.get('is_disabled') else 100
                score += get_source_priority(s.get('source_folder', ''))
                
                if active_payware:
                    if s.get('is_payware') and not s.get('is_disabled'):
                        score += 500
                elif active_asobo:
                    if (s.get('is_asobo_official') or s.get('pricing_type') == 'Asobo' or s.get('vendor') == 'Microsoft / Asobo') and not s.get('is_disabled'):
                        score += 500
                
                if s.get('is_fix_patch'):
                    score -= 1000
                elif s.get('is_addon'):
                    score -= 500
                else:
                    score += 20
                return score

            item['all_sources'].sort(key=get_package_score, reverse=True)
            primary = item['all_sources'][0]
            
            item['package_name'] = primary['folder_name']
            item['package_path'] = primary['package_path']
            item['source_folder'] = primary['source_folder']
            
            if active_payware:
                item['vendor'] = primary['vendor']
                item['pricing_type'] = "Payware"
                item['is_payware'] = True
                item['is_asobo_official'] = False
            elif active_asobo:
                item['vendor'] = "Microsoft / Asobo"
                item['pricing_type'] = "Asobo"
                item['is_payware'] = False
                item['is_asobo_official'] = True
            else:
                item['vendor'] = primary['vendor']
                item['pricing_type'] = primary['pricing_type']
                item['is_payware'] = primary['is_payware']
                item['is_asobo_official'] = False

            item['match_source'] = primary['match_source']
            item['manifest_creator'] = primary.get('manifest_creator', item.get('manifest_creator', ''))
            item['user_category_override'] = get_user_category_override(icao, custom_prices)
            item['version'] = primary.get('version', '')
            item['size_str'] = primary.get('size_str', '')
            item['world_update_name'] = primary.get('world_update_name') or get_world_update_name(icao, primary['folder_name'])

            if not item.get('is_custom_price'):
                p_price, p_cust = get_estimated_price(
                    icao, primary['folder_name'], item['vendor'], item['pricing_type'], item['english_type'], item['is_asobo_official'], custom_prices
                )
                item['price_eur'] = p_price
                item['is_custom_price'] = p_cust

        # Active sources calculation
        active_sources = [s for s in item['all_sources'] if not s.get('is_disabled')]

        if flight_mode_active and flight_keep_icaos:
            if item['icao'].upper() not in flight_keep_icaos:
                item['is_disabled'] = True
                for s in item['all_sources']:
                    s['is_disabled'] = True
            else:
                item['is_disabled'] = False
        else:
            non_default_sources = [s for s in item['all_sources'] if not (s.get('is_default') or (s.get('folder_name') and s.get('folder_name', '').startswith('msfs-default-')))]
            if non_default_sources and all(s.get('is_disabled') for s in non_default_sources):
                item['is_disabled'] = True
            else:
                item['is_disabled'] = False

        # Detect TRUE Scenery Conflicts (multiple active PRIMARY main scenery packages)
        active_primary_installs = [s for s in item['all_sources'] if not s.get('is_disabled') and not s.get('is_addon') and not s.get('is_fix_patch')]

        if len(active_primary_installs) > 1:
            item['has_conflict'] = True
            item['conflict_count'] = len(active_primary_installs)
        else:
            item['has_conflict'] = False
            item['conflict_count'] = len(active_sources)

    # Process bundle package pricing allocation
    bundle_counts = {}
    for icao, item in detected_map.items():
        pkg_name = (item.get('package_name') or '').lower()
        for b_key in BUNDLE_PACKAGE_PRICES:
            if b_key in pkg_name:
                bundle_counts[b_key] = bundle_counts.get(b_key, 0) + 1
                item['is_bundle'] = True
                item['bundle_id'] = b_key
                item['bundle_name'] = BUNDLE_PACKAGE_PRICES[b_key]['name']
                item['bundle_total_price'] = BUNDLE_PACKAGE_PRICES[b_key]['price']
                break

    for icao, item in detected_map.items():
        if item.get('is_bundle'):
            b_key = item.get('bundle_id')
            b_count = bundle_counts.get(b_key, 1)
            b_total = item.get('bundle_total_price', 39.00)
            item['bundle_airport_count'] = b_count
            if not item.get('is_custom_price'):
                item['price_eur'] = round(b_total / max(1, b_count), 2)

    # Load Operating Airlines Database & Routes Database (In-Memory Cached)
    global _AIRLINES_DB_CACHE, _ROUTES_DB_CACHE, _RUNWAYS_DB_CACHE
    if _AIRLINES_DB_CACHE is None:
        AIRLINES_DB_PATH = get_resource_file_path("airport_airlines.json")
        if os.path.exists(AIRLINES_DB_PATH):
            try:
                with open(AIRLINES_DB_PATH, 'r', encoding='utf-8') as f:
                    _AIRLINES_DB_CACHE = json.load(f)
            except Exception as e:
                print("Error loading airport_airlines.json:", e)
                _AIRLINES_DB_CACHE = {}
        else:
            _AIRLINES_DB_CACHE = {}
    AIRLINES_DB = _AIRLINES_DB_CACHE

    if _ROUTES_DB_CACHE is None:
        ROUTES_DB_PATH = get_resource_file_path("airport_routes.json")
        if os.path.exists(ROUTES_DB_PATH):
            try:
                with open(ROUTES_DB_PATH, 'r', encoding='utf-8') as f:
                    _ROUTES_DB_CACHE = json.load(f)
            except Exception as e:
                print("Error loading airport_routes.json:", e)
                _ROUTES_DB_CACHE = {}
        else:
            _ROUTES_DB_CACHE = {}
    ROUTES_DB = _ROUTES_DB_CACHE

    if _RUNWAYS_DB_CACHE is None:
        RUNWAYS_DB_PATH = get_resource_file_path("airport_runways.json")
        if os.path.exists(RUNWAYS_DB_PATH):
            try:
                with open(RUNWAYS_DB_PATH, 'r', encoding='utf-8') as f:
                    _RUNWAYS_DB_CACHE = json.load(f)
            except Exception as e:
                print("Error loading airport_runways.json:", e)
                _RUNWAYS_DB_CACHE = {}
        else:
            _RUNWAYS_DB_CACHE = {}
    RUNWAYS_DB = _RUNWAYS_DB_CACHE

    # Scan GSX Profiles
    gsx_path_cfg = settings.get("gsx_profile_path", get_default_gsx_path())
    gsx_map = scan_gsx_profiles(gsx_path_cfg)

    # Include all 4-letter ICAO default procedural MSFS airports from airports.json that are not already in detected_map
    for d_icao, ap_info in airports.items():
        if len(d_icao) == 4 and d_icao.isalpha() and d_icao not in detected_map:
            raw_type = ap_info.get('type', 'airport')
            if raw_type not in ['large_airport', 'medium_airport', 'small_airport']:
                continue

            if raw_type == 'large_airport':
                english_type = "International"
            elif raw_type == 'medium_airport':
                english_type = "Regional"
            else:
                english_type = "General Aviation"

            detected_map[d_icao] = {
                "icao": d_icao,
                "ident": d_icao,
                "name": ap_info.get('name', ''),
                "city": ap_info.get('city', ''),
                "country": ap_info.get('country', ''),
                "lat": ap_info.get('lat', 0.0),
                "lon": ap_info.get('lon', 0.0),
                "type": raw_type,
                "english_type": english_type,
                "vendor": "Microsoft Flight Simulator (Default)",
                "pricing_type": "Default",
                "is_payware": False,
                "is_asobo_official": False,
                "is_default": True,
                "is_custom_price": False,
                "price_eur": 0.0,
                "package_name": f"msfs-default-{d_icao.lower()}",
                "package_path": "",
                "source_folder": "MSFS - Default Procedural",
                "version": "",
                "size_str": "Default",
                "match_source": "Default MSFS Procedural",
                "all_sources": [{
                    "folder_name": f"msfs-default-{d_icao.lower()}",
                    "package_path": "",
                    "source_folder": "MSFS - Default Procedural",
                    "match_source": "Default MSFS Procedural",
                    "vendor": "Microsoft Flight Simulator (Default)",
                    "pricing_type": "Default",
                    "is_payware": False,
                    "is_asobo_official": False,
                    "is_default": True,
                    "is_disabled": False,
                    "is_addon": False,
                    "is_fix_patch": False,
                    "version": "",
                    "size_str": "Default"
                }],
                "is_disabled": False,
                "has_conflict": False,
                "conflict_count": 1,
                "rating": ratings.get(d_icao, 0.0)
            }

    visits_map = {}
    try:
        import dispatch_engine
        visits_map = dispatch_engine.load_scenery_visits() or {}
    except Exception:
        visits_map = {}

    for icao, item in detected_map.items():
        v_entry = visits_map.get(icao) if isinstance(visits_map, dict) else None
        item['visit_count'] = int(v_entry.get('visit_count', 0)) if isinstance(v_entry, dict) else 0
        item['last_visited_at'] = v_entry.get('last_visited_at') if isinstance(v_entry, dict) else None
        item['operating_airlines'] = AIRLINES_DB.get(icao, [])
        item['routes'] = ROUTES_DB.get(icao, {})
        item['runways'] = RUNWAYS_DB.get(icao, [])
        if icao in gsx_map:
            item['has_gsx_profile'] = True
            item['gsx_profile_filename'] = gsx_map[icao]['filename']
            item['gsx_profile_path'] = gsx_map[icao]['path']
            item['gsx_profile_filenames'] = gsx_map[icao].get('all_filenames', [gsx_map[icao]['filename']])
        else:
            item['has_gsx_profile'] = False
            item['gsx_profile_filename'] = ''
            item['gsx_profile_path'] = ''
            item['gsx_profile_filenames'] = []

        # Detect bundled GSX profiles in scenery package folders
        bundled_prof = None
        for s in item.get('all_sources', []):
            pkg_p = s.get('package_path')
            if pkg_p and os.path.exists(pkg_p):
                found_b = find_bundled_gsx(pkg_p, icao=icao)
                if found_b:
                    bundled_prof = found_b
                    break
        if bundled_prof:
            b_fn = bundled_prof['filename']
            if gsx_path_cfg and os.path.exists(gsx_path_cfg):
                installed_p = os.path.join(gsx_path_cfg, b_fn)
                bundled_prof['is_installed'] = os.path.exists(installed_p)
            item['bundled_gsx_profile'] = bundled_prof
        else:
            item['bundled_gsx_profile'] = None

    detected_airports = list(detected_map.values())

    # Fast single-pass compact serialization (saves ~9 seconds and 10+ MB disk space)
    compact_payload = json.dumps(detected_airports, separators=(',', ':'), ensure_ascii=False)
    with open(OUTPUT_JSON_PATH, 'w', encoding='utf-8') as f:
        f.write(compact_payload)
    # Mirror to simulator-scoped cache for instant dual-sim workspace switching
    try:
        scoped_out = get_sim_scoped_cache_path(OUTPUT_JSON_PATH, active_sim)
        if scoped_out != OUTPUT_JSON_PATH:
            with open(scoped_out, 'w', encoding='utf-8') as sf:
                sf.write(compact_payload)
    except Exception as _sx_err:
        sx_log.swallowed("scanner.run_scan", _sx_err)

    if not getattr(sys, 'frozen', False):
        local_json = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'installed_airports.json')
        if os.path.exists(local_json) and os.path.abspath(local_json) != os.path.abspath(OUTPUT_JSON_PATH):
            try:
                with open(local_json, 'w', encoding='utf-8') as f:
                    f.write(compact_payload)
            except Exception as _sx_err:
                sx_log.swallowed("scanner.run_scan", _sx_err)

    save_folder_size_cache(folder_size_cache)
    print(f"Scan complete: {len(detected_airports)} unique sceneries saved.")
    return detected_airports

def build_library_snapshot(airports):
    """
    Extracts all custom scenery packages and GSX profiles into a dictionary
    keyed by unique clean identifier.
    Clean names strip '.disabled' so toggling within SceneryX never counts as an external add/remove.
    """
    snapshot = {}
    for ap in airports:
        icao = ap.get('icao', '')
        name = ap.get('name', '') or ap.get('city', '') or icao

        # 1. Scenery packages from all_sources
        for s in ap.get('all_sources', []):
            fn = s.get('folder_name', '')
            if not fn or fn.startswith('msfs-default-') or s.get('pricing_type') == 'Default':
                continue

            src_folder = s.get('source_folder', '')
            clean_fn = fn[:-9] if fn.lower().endswith('.disabled') else fn
            fn_l = clean_fn.lower()
            pkg_path = s.get('package_path', '')

            # In MSFS 2024 StreamedPackages, skip virtual base Asobo/Microsoft Content.xml entries without a physical folder on disk,
            # while tracking all Marketplace 3rd-party streamed sceneries and all physical StreamedPackages folders.
            if 'streamed' in src_folder.lower():
                is_asobo_virtual = (
                    s.get('is_asobo_official', False)
                    or s.get('pricing_type') in ('Asobo', 'Asobo / MS')
                    or fn_l.startswith(('asobo-', 'microsoft-', 'fs20-asobo-', 'fs20-microsoft-', 'fs24-asobo-', 'fs24-microsoft-'))
                )
                if is_asobo_virtual and (not pkg_path or not os.path.isdir(pkg_path)):
                    continue

            clean_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', fn_l)
            key = f"pkg:{icao.lower()}:{clean_norm}"
            if key in snapshot:
                key = f"pkg:{icao.lower()}:{clean_norm}:{(src_folder or '').lower()}"
                dup_idx = 2
                while key in snapshot:
                    key = f"pkg:{icao.lower()}:{clean_norm}:{(src_folder or '').lower()}:{dup_idx}"
                    dup_idx += 1

            p_type = s.get('pricing_type') or ('Payware' if s.get('is_payware') else ('Asobo' if s.get('is_asobo_official') else 'Freeware'))

            snapshot[key] = {
                "key": key,
                "kind": "scenery",
                "folder_name": clean_fn,
                "icao": icao,
                "name": name,
                "type": p_type,
                "vendor": s.get('vendor', '') or ap.get('vendor', ''),
                "source_folder": src_folder or ap.get('source_folder', ''),
                "package_path": pkg_path,
                "is_patch": s.get('is_fix_patch', False) or s.get('is_addon', False)
            }

        # 2. GSX Profiles
        if ap.get('has_gsx_profile'):
            gsx_fns = ap.get('gsx_profile_filenames') or ([ap.get('gsx_profile_filename')] if ap.get('gsx_profile_filename') else [])
            for g_fn in gsx_fns:
                if not g_fn:
                    continue
                key = f"gsx:{icao.lower()}:{g_fn.lower()}"
                snapshot[key] = {
                    "key": key,
                    "kind": "gsx",
                    "folder_name": g_fn,
                    "icao": icao,
                    "name": name,
                    "type": "GSX Profile",
                    "vendor": "GSX Pro",
                    "source_folder": "GSX Profiles",
                    "is_patch": False
                }

    return snapshot

def compute_scan_delta(new_airports, update_snapshot=True):
    """
    Compares the newly scanned airports with the stored library_snapshot.json.
    Returns a dict with 'added', 'removed', and 'total_changes'.
    Updates the snapshot on disk if update_snapshot is True.
    """
    current_snapshot = build_library_snapshot(new_airports)

    if not os.path.exists(SNAPSHOT_JSON_PATH):
        # Initial launch: save snapshot and return 0 changes
        if update_snapshot:
            try:
                with open(SNAPSHOT_JSON_PATH, 'w', encoding='utf-8') as f:
                    json.dump(current_snapshot, f, separators=(',', ':'), ensure_ascii=False)
            except Exception as e:
                print("Error saving initial library snapshot:", e)
        return {"added": [], "removed": [], "total_changes": 0}

    try:
        with open(SNAPSHOT_JSON_PATH, 'r', encoding='utf-8') as f:
            prev_snapshot = json.load(f)
    except Exception as e:
        print("Error reading library_snapshot.json:", e)
        prev_snapshot = {}

    # Backward-compatible migration: if prev_snapshot was saved before StreamedPackages (or Asobo World Update StreamedPackages) tracking,
    # only report StreamedPackages folders created/updated within the last 24 hours as newly added,
    # while silently seeding older pre-existing folders into the snapshot.
    import time
    had_streamed_in_prev = any('streamed' in (v.get('source_folder') or '').lower() for v in prev_snapshot.values() if isinstance(v, dict))
    had_asobo_streamed_in_prev = any(
        'streamed' in (v.get('source_folder') or '').lower() and v.get('type') in ('Asobo', 'Asobo / MS')
        for v in prev_snapshot.values() if isinstance(v, dict)
    )
    now_ts = time.time()

    added = []
    for k, item in current_snapshot.items():
        if k not in prev_snapshot:
            is_streamed_item = 'streamed' in (item.get('source_folder') or '').lower()
            is_asobo_item = item.get('type') in ('Asobo', 'Asobo / MS')
            if is_streamed_item and ((not had_streamed_in_prev) or (is_asobo_item and not had_asobo_streamed_in_prev)):
                p_path = item.get('package_path', '')
                if p_path and os.path.exists(p_path):
                    try:
                        st = os.stat(p_path)
                        age_hours = (now_ts - max(st.st_ctime, st.st_mtime)) / 3600.0
                        if age_hours > 24.0:
                            continue
                    except Exception:
                        pass
                else:
                    continue
            added.append(item)

    def _norm_snap_fn(fn_s):
        s = (fn_s or '').lower().strip()
        if s.endswith('.disabled'):
            s = s[:-9]
        s = re.sub(r'(?:[-_ ]+copy(?:\s*\(\d+\))?)+$', '', s, flags=re.I)
        return re.sub(r'^(community|official)?(fs20|fs24)?-?', '', s)

    # Precompute active (icao, clean_folder) pairs in current_snapshot to suppress false removals from deduplicated copies
    current_clean_pairs = set()
    for cur_item in current_snapshot.values():
        if isinstance(cur_item, dict):
            c_icao = (cur_item.get('icao') or '').upper()
            c_fn = _norm_snap_fn(cur_item.get('folder_name') or '')
            if c_icao and c_fn:
                current_clean_pairs.add((c_icao, c_fn))

    removed = []
    for k, item in prev_snapshot.items():
        if not isinstance(item, dict):
            continue
        fn_l = (item.get('folder_name') or '').lower()
        # Never report filtered non-airport / model library packages as removed sceneries
        if (
            any(kw in fn_l for kw in NON_AIRPORT_KEYWORDS)
            or fn_l.endswith(('-library', '_library', '-assetpack', '_assetpack', '-asset-pack', '-models', '_models'))
            or bool(re.search(r'(?:^|[-_\d])(models|modellib|model-lib|model_lib|library|libraries|assetpack|asset-pack|assets|objectlib|objects-lib)(?:$|[-_\d])', fn_l))
        ):
            continue
        if 'streamed' in (item.get('source_folder') or '').lower():
            is_asobo_base = (
                item.get('type') in ('Asobo', 'Asobo / MS')
                or fn_l.startswith(('asobo-', 'microsoft-', 'fs20-asobo-', 'fs20-microsoft-', 'fs24-asobo-', 'fs24-microsoft-'))
                or 'asobo-airport-' in fn_l
                or 'microsoft-airport-' in fn_l
            )
            if is_asobo_base:
                continue
        if k not in current_snapshot:
            # If the same airport still has this package installed (e.g., duplicate copy across folders was deduplicated), do not flag as removed
            p_icao = (item.get('icao') or '').upper()
            p_fn = _norm_snap_fn(fn_l)
            if (p_icao, p_fn) in current_clean_pairs:
                continue
            removed.append(item)

    delta = {
        "added": added,
        "removed": removed,
        "total_changes": len(added) + len(removed)
    }

    if update_snapshot:
        try:
            with open(SNAPSHOT_JSON_PATH, 'w', encoding='utf-8') as f:
                json.dump(current_snapshot, f, separators=(',', ':'), ensure_ascii=False)
        except Exception as e:
            print("Error updating library snapshot:", e)

    return delta

if __name__ == "__main__":
    run_scan()
